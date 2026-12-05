"""Thread-safe + optionally disk-persisted store for tickets, per-ticket locks, FIFO queue, and budget."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path

from app.models import Ticket, TicketState

LOCK = threading.RLock()
TICKET_LOCKS: dict[str, threading.RLock] = {}
TICKETS: dict[str, Ticket] = {}
RUN_STARTS: deque[float] = deque()
BUDGET_LEDGER: dict[str, int] = {}
WORKER_HEARTBEAT: dict[str, float | int] = {"last_tick_at": 0.0, "ticks": 0}

MAX_RUNS_PER_HOUR = 10
WINDOW_SECONDS = 3600
# Conservative blended rate ($3.00 per 1M tokens across intake/builder/holdout)
USD_PER_MILLION_TOKENS = {
    "intake": 2.00,
    "builder": 3.50,
    "holdout": 2.00,
    "checker": 0.50,
}


def _state_file_path() -> Path | None:
    raw = os.environ.get("FACTORY_STATE_FILE", "").strip()
    if not raw:
        return None
    return Path(raw)


def flush_state_to_disk() -> None:
    path = _state_file_path()
    if path is None:
        return
    try:
        from app.policy import get_policy

        with LOCK:
            payload = {
                "tickets": [t.model_dump(mode="json") for t in TICKETS.values() if not t.recorded_demo],
                "budget_ledger": dict(BUDGET_LEDGER),
                "policy": get_policy().model_dump(mode="json"),
            }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def load_persisted_state() -> int:
    path = _state_file_path()
    if path is None or not path.exists():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        with LOCK:
            for item in raw.get("tickets", []):
                t = Ticket.model_validate(item)
                TICKETS[t.id] = t
            for role, tok in raw.get("budget_ledger", {}).items():
                BUDGET_LEDGER[role] = int(tok)
        if "policy" in raw:
            from app.policy import ProductPolicy, set_policy

            try:
                pol_dict = dict(raw["policy"])
                # Auto-upgrade legacy 50k cap that prematurely truncated 3-criterion PayNow builds
                if pol_dict.get("max_builder_tokens") == 50000:
                    pol_dict["max_builder_tokens"] = 120000
                set_policy(ProductPolicy.model_validate(pol_dict), persist=False)
            except Exception:
                pass
        return len(TICKETS)
    except Exception:
        return 0


def get_ticket_lock(ticket_id: str) -> threading.RLock:
    with LOCK:
        lk = TICKET_LOCKS.get(ticket_id)
        if lk is None:
            lk = threading.RLock()
            TICKET_LOCKS[ticket_id] = lk
        return lk


def save_ticket(ticket: Ticket) -> Ticket:
    with LOCK:
        TICKETS[ticket.id] = ticket
    flush_state_to_disk()
    return ticket


def get_ticket(ticket_id: str) -> Ticket | None:
    with LOCK:
        return TICKETS.get(ticket_id)


def list_tickets() -> list[Ticket]:
    with LOCK:
        items = list(TICKETS.values())
    return sorted(items, key=lambda t: t.created_at, reverse=True)


def queued_tickets() -> list[Ticket]:
    with LOCK:
        q = [t for t in TICKETS.values() if t.state == TicketState.queued and not t.recorded_demo]
    return sorted(q, key=lambda t: t.created_at)


def active_build_count() -> int:
    with LOCK:
        return sum(
            1
            for t in TICKETS.values()
            if t.state in (TicketState.building, TicketState.checking) and not t.recorded_demo
        )


def record_token_spend(role: str, tokens: int | None) -> None:
    if not tokens or tokens <= 0:
        return
    with LOCK:
        BUDGET_LEDGER[role] = BUDGET_LEDGER.get(role, 0) + int(tokens)
    flush_state_to_disk()


def total_tokens_spent() -> int:
    with LOCK:
        return sum(BUDGET_LEDGER.values())


def estimated_spend_usd() -> float:
    with LOCK:
        usd = 0.0
        for role, tok in BUDGET_LEDGER.items():
            rate = USD_PER_MILLION_TOKENS.get(role, 3.00)
            usd += (tok / 1_000_000.0) * rate
        return round(usd, 4)


def is_over_budget(max_budget_usd: float) -> bool:
    return estimated_spend_usd() >= max_budget_usd


def record_worker_heartbeat() -> None:
    with LOCK:
        WORKER_HEARTBEAT["last_tick_at"] = time.time()
        WORKER_HEARTBEAT["ticks"] = int(WORKER_HEARTBEAT.get("ticks", 0)) + 1


def check_and_record_run_slot(now: float | None = None) -> tuple[bool, str | None]:
    """Enforce max concurrent runs (MAX_PARALLEL, default 1) and max 10 runs/hour."""
    ts = now if now is not None else time.time()
    max_parallel = int(os.environ.get("MAX_PARALLEL", "1"))
    with LOCK:
        while RUN_STARTS and ts - RUN_STARTS[0] > WINDOW_SECONDS:
            RUN_STARTS.popleft()
        running = sum(
            1
            for t in TICKETS.values()
            if t.state in (TicketState.building, TicketState.checking) and not t.recorded_demo
        )
        if running >= max_parallel:
            return False, "Wah, kitchen full. Wait a while."
        if len(RUN_STARTS) >= MAX_RUNS_PER_HOUR:
            return False, "Wah, kitchen full. Wait a while."
        RUN_STARTS.append(ts)
        return True, None
