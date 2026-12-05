"""Unified DAG Wave Scheduler, Upfront Budget Proposal, and Disk-Backed `.factory/coms/` Artifact Bus."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class BudgetNodeAllocation(BaseModel):
    id: str
    role: str
    title: str
    model: str
    wave: int
    depends_on: list[str] = Field(default_factory=list)
    write_files: list[str] = Field(default_factory=list)
    estimated_tokens: int = 0
    estimated_usd: float = 0.0


class BudgetProposal(BaseModel):
    complexity_tier: str = "standard"
    approval_mode: Literal["pending", "auto_approved", "step_gated", "lights_out"] = "auto_approved"
    prefix_hash: str = ""
    prefix_tokens_saved_est: int = 0
    total_estimated_tokens: int = 0
    estimated_cost_usd: float = 0.0
    parallel_waves: list[list[str]] = Field(default_factory=list)
    nodes: list[BudgetNodeAllocation] = Field(default_factory=list)


def _coms_root() -> Path:
    raw = os.environ.get("WORKSPACES_ROOT", "").strip()
    base = Path(raw) if raw else (Path(__file__).resolve().parent.parent / "workspaces")
    return (base / "_coms").resolve()


class ComsBus:
    """Durable file-backed communication bus (`workspaces/_coms/{ticket_id}/.factory/coms/`) for DAG handoffs."""

    def __init__(self, ticket_id: str) -> None:
        safe_id = "".join(ch for ch in ticket_id if ch.isalnum() or ch in ("-", "_"))
        self.dir = _coms_root() / safe_id / ".factory" / "coms"

    def write_json(self, rel_name: str, payload: Any) -> str:
        dest = (self.dir / rel_name).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        tmp.replace(dest)
        return rel_name

    def list_artifacts(self) -> dict[str, Any]:
        if not self.dir.exists():
            return {}
        out: dict[str, Any] = {}
        for p in sorted(self.dir.rglob("*.json")):
            rel = p.relative_to(self.dir).as_posix()
            try:
                out[rel] = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                out[rel] = p.read_text(encoding="utf-8")
        return out


def compute_parallel_waves(subtasks: list[dict[str, Any]]) -> list[list[str]]:
    """Compute topological execution waves for a subtask DAG.
    Guarantees:
    1. Every dependency in `depends_on` finishes in an earlier wave.
    2. Two subtasks in the SAME parallel wave NEVER share overlapping `write_files` (auto-serialized if they do).
    3. Legacy subtasks with empty `depends_on` that were sequentially emitted without explicit DAG edges:
       if `st[0]` is `test_author` and `st[1:]` have empty `depends_on`, keep `st[0]` in Wave 1 first;
       if multiple `module_impl` subtasks have disjoint `write_files` and identical `depends_on`, run them in PARALLEL!
    """
    if not subtasks:
        return []

    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for st in subtasks:
        sid = str(st["id"])
        by_id[sid] = st
        order.append(sid)

    # Normalize depends_on: ignore unknown IDs; if node 0 is test_author and later nodes omitted depends_on,
    # automatically make them depend on node 0 so Red tests exist before module implementation!
    first_id = order[0]
    first_is_test = by_id[first_id].get("role") == "test_author"
    deps: dict[str, set[str]] = {}
    for sid in order:
        raw_deps = [str(d) for d in (by_id[sid].get("depends_on") or []) if str(d) in by_id and str(d) != sid]
        if not raw_deps and first_is_test and sid != first_id:
            raw_deps = [first_id]
        deps[sid] = set(raw_deps)

    completed: set[str] = set()
    remaining = list(order)
    waves: list[list[str]] = []

    while remaining:
        ready = [sid for sid in remaining if deps[sid].issubset(completed)]
        if not ready:
            # Break accidental planner cycle deterministically by picking next in order
            ready = [remaining[0]]

        # Enforce disjoint write_files within a single parallel wave
        wave: list[str] = []
        claimed_writes: set[str] = set()
        for sid in ready:
            wfiles = {str(w).strip().lstrip("/") for w in (by_id[sid].get("write_files") or []) if str(w).strip()}
            if not (wfiles & claimed_writes):
                wave.append(sid)
                claimed_writes |= wfiles

        if not wave:
            wave = [ready[0]]

        waves.append(wave)
        for sid in wave:
            completed.add(sid)
            remaining.remove(sid)

    return waves


def estimate_usd_for_tokens(model: str, tokens: int) -> float:
    m = (model or "").lower()
    if "lite" in m or "flash" in m or "mini" in m:
        rate_per_m = 0.35
    elif "decision" in m:
        rate_per_m = 0.50
    else:
        rate_per_m = 2.20
    return round(max(0.0001, (tokens / 1_000_000.0) * rate_per_m), 4)


def build_budget_proposal(
    *,
    complexity_tier: str,
    subtasks: list[dict[str, Any]],
    prefix_hash: str,
    prefix_tokens_est: int,
    worker_model: str,
    review_model: str | None,
    checker_model: str,
    require_approval: bool,
) -> BudgetProposal:
    waves = compute_parallel_waves(subtasks)
    wave_lookup: dict[str, int] = {}
    for w_idx, w_nodes in enumerate(waves, 1):
        for nid in w_nodes:
            wave_lookup[nid] = w_idx

    allocs: list[BudgetNodeAllocation] = []
    total_tok = 0
    total_usd = 0.0

    for st in subtasks:
        sid = str(st["id"])
        est_tok = int(st.get("estimated_tokens") or 4000)
        usd = estimate_usd_for_tokens(worker_model, est_tok)
        total_tok += est_tok
        total_usd += usd
        allocs.append(
            BudgetNodeAllocation(
                id=sid,
                role=str(st.get("role", "module_impl")),
                title=str(st.get("title", sid)),
                model=worker_model,
                wave=wave_lookup.get(sid, 1),
                depends_on=list(st.get("depends_on") or []),
                write_files=list(st.get("write_files") or []),
                estimated_tokens=est_tok,
                estimated_usd=usd,
            )
        )

    next_wave = len(waves) + 1
    if review_model:
        rev_tok = 3500
        rev_usd = estimate_usd_for_tokens(review_model, rev_tok)
        total_tok += rev_tok
        total_usd += rev_usd
        allocs.append(
            BudgetNodeAllocation(
                id="tier_review",
                role="stronger_review",
                title="Stronger-Tier Code Review",
                model=review_model,
                wave=next_wave,
                depends_on=waves[-1] if waves else [],
                write_files=[],
                estimated_tokens=rev_tok,
                estimated_usd=rev_usd,
            )
        )
        next_wave += 1

    chk_tok = 1800
    chk_usd = estimate_usd_for_tokens(checker_model, chk_tok)
    total_tok += chk_tok
    total_usd += chk_usd
    allocs.append(
        BudgetNodeAllocation(
            id="calibrated_check",
            role="calibrated_judge",
            title="Independent Calibrated Rubric Check",
            model=checker_model,
            wave=next_wave,
            depends_on=["tier_review"] if review_model else (waves[-1] if waves else []),
            write_files=[],
            estimated_tokens=chk_tok,
            estimated_usd=chk_usd,
        )
    )

    reused_hits = max(0, len(subtasks) - 1 + (1 if review_model else 0))
    saved_est = int(reused_hits * prefix_tokens_est * 0.75)

    return BudgetProposal(
        complexity_tier=complexity_tier or "standard",
        approval_mode="pending" if require_approval else "auto_approved",
        prefix_hash=prefix_hash,
        prefix_tokens_saved_est=saved_est,
        total_estimated_tokens=total_tok,
        estimated_cost_usd=round(total_usd, 4),
        parallel_waves=waves,
        nodes=allocs,
    )
