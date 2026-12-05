"""Thread-safe in-memory store for tickets and rate limiting (Cloud Run --max-instances 1)."""
from __future__ import annotations

import os
import threading
import time
from collections import deque

from app.models import Ticket, TicketState

LOCK = threading.Lock()
TICKETS: dict[str, Ticket] = {}
RUN_STARTS: deque[float] = deque()

MAX_RUNS_PER_HOUR = 10
WINDOW_SECONDS = 3600


def save_ticket(ticket: Ticket) -> Ticket:
    with LOCK:
        TICKETS[ticket.id] = ticket
        return ticket


def get_ticket(ticket_id: str) -> Ticket | None:
    with LOCK:
        return TICKETS.get(ticket_id)


def list_tickets() -> list[Ticket]:
    with LOCK:
        return list(TICKETS.values())


def active_build_count() -> int:
    with LOCK:
        return sum(
            1
            for t in TICKETS.values()
            if t.state in (TicketState.building, TicketState.checking) and not t.recorded_demo
        )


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
