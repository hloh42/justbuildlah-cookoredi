"""Parallel DAG Wave Executor, Child-Worktree Merger, `.factory/coms/` Recorder, & Stronger-Tier Reviewer."""
from __future__ import annotations

import json
import time
from typing import Any

from pydantic import BaseModel, Field

from app.adapters.registry import resolve_llm, resolve_worker_runtime
from app.coms import ComsBus, compute_parallel_waves
from app.context_gate import SubTaskSpec
from app.context_pack import build_node_context_pack, get_or_build_ast_index
from app.models import AgentSpan, StepTrace, Ticket, TicketState, TimelineEvent
from app.policy import ProductPolicy
from app.ports import WorkerReceipt, parse_worker_receipt
from app.store import record_token_spend
from app.telemetry import upsert_span
from app.worktree import GitWorktreeManager


class TierReviewVerdict(BaseModel):
    approved: bool = True
    summary: str = ""
    issues: list[str] = Field(default_factory=list)


def subtask_pos_map(ticket: Ticket) -> dict[str, tuple[int, dict[str, Any]]]:
    return {str(st["id"]): (idx, st) for idx, st in enumerate(ticket.subtasks)}


def get_ticket_waves(ticket: Ticket) -> list[list[str]]:
    if ticket.budget_proposal and ticket.budget_proposal.get("parallel_waves"):
        return list(ticket.budget_proposal["parallel_waves"])
    return compute_parallel_waves(ticket.subtasks)


def dispatch_dag_wave(
    *,
    ticket: Ticket,
    wave_idx: int,
    policy: ProductPolicy,
    client: Any,
    max_tokens: int,
) -> None:
    """Dispatch ALL subtasks in `waves[wave_idx]` concurrently (parallel child worktrees for local CLI,
    shared or parallel remote sandboxes for cloud workers), sharing a byte-identical static prefix!"""
    waves = get_ticket_waves(ticket)
    wave_node_ids = waves[wave_idx]
    pos_map = subtask_pos_map(ticket)
    ast_idx, _ = get_or_build_ast_index(ticket.repo_url)
    runtime = resolve_worker_runtime(policy, client)
    wt_mgr = GitWorktreeManager()
    bus = ComsBus(ticket.id)

    is_last_wave = (wave_idx + 1) == len(waves)
    active_runs: dict[str, str] = {}
    now = time.time()

    for pos_in_wave, nid in enumerate(wave_node_ids):
        sub_idx, st_dict = pos_map[nid]
        st_obj = SubTaskSpec.model_validate(st_dict)
        is_final_worker = is_last_wave and (pos_in_wave + 1 == len(wave_node_ids))

        pack = build_node_context_pack(
            ast_index=ast_idx,
            ticket_id=ticket.id,
            title=ticket.title,
            criteria=ticket.criteria,
            rules=policy.rules,
            node_id=st_obj.id,
            node_role=st_obj.role,
            instructions=st_obj.instructions,
            read_files=st_obj.read_files,
            write_files=st_obj.write_files,
            target_symbols=st_obj.target_symbols,
            is_final_worker=is_final_worker,
            sabotage_c3=ticket.sabotage_c3,
        )
        ticket.prefix_hash = pack.prefix_hash

        bus.write_json(
            f"nodes/{st_obj.id}.spec.json",
            {
                "node_id": st_obj.id,
                "wave": wave_idx + 1,
                "role": st_obj.role,
                "read_files": st_obj.read_files,
                "write_files": st_obj.write_files,
                "target_symbols": st_obj.target_symbols,
                "prefix_hash": pack.prefix_hash,
                "prefix_tokens_est": pack.prefix_tokens_est,
                "dynamic_tokens_est": pack.dynamic_tokens_est,
            },
        )

        wt_path: str | None = None
        if policy.worker_backend == "local_worktree_cli":
            wt_path = str(wt_mgr.prepare_child_worktree(ticket.id, st_obj.id, ticket.repo_url))

        dispatched = runtime.dispatch(
            ticket_id=ticket.id,
            repo_url=ticket.repo_url,
            worktree_path=wt_path,
            prompt=pack.full_prompt,
            system_prompt=pack.system_prompt,
            workspace_id=ticket.environment_id,
            max_tokens=min(max_tokens, policy.safe_worker_tokens),
            allowed_write_files=st_obj.write_files,
        )
        active_runs[st_obj.id] = dispatched.run_id
        if dispatched.workspace_id and policy.worker_backend != "local_worktree_cli":
            ticket.environment_id = dispatched.workspace_id
        elif wt_path and not ticket.environment_id:
            ticket.environment_id = str(wt_mgr.worktree_path(ticket.id))

        ticket.subtask_index = sub_idx
        ticket.interaction_id = dispatched.run_id

        wave_tag = f"Wave {wave_idx + 1}/{len(waves)}" + (" · PARALLEL" if len(wave_node_ids) > 1 else "")
        upsert_span(
            ticket,
            AgentSpan(
                span_id=f"subtask_{sub_idx + 1}",
                stage="builder",
                title=f"02 · Subtask {sub_idx + 1}/{len(ticket.subtasks)} ({wave_tag}): {st_obj.title}",
                model=dispatched.model_or_cmd,
                status="running",
                interaction_id=dispatched.run_id,
                environment_id=ticket.environment_id,
                started_at=now,
                system_prompt=f"[KV Prefix #{pack.prefix_hash}]\n{pack.system_prompt}",
                context_preview=pack.full_prompt[:6000],
                context_files=st_obj.read_files,
            ),
        )

    ticket.wave_index = wave_idx
    ticket.active_wave_runs = active_runs
    mode_lbl = f"in parallel ({', '.join(wave_node_ids)})" if len(wave_node_ids) > 1 else wave_node_ids[0]
    ticket.timeline.append(
        TimelineEvent(
            state=TicketState.building.value,
            message=f"Dispatched DAG Wave {wave_idx + 1}/{len(waves)}: {mode_lbl} [prefix #{ticket.prefix_hash}].",
        )
    )


def poll_and_merge_dag_wave(
    *,
    ticket: Ticket,
    policy: ProductPolicy,
    client: Any,
) -> tuple[str, list[WorkerReceipt], str | None]:
    """Poll all active runs in the current wave.
    Returns ('in_progress' | 'wave_completed' | 'failed', receipts, failure_reason).
    """
    pos_map = subtask_pos_map(ticket)
    runtime = resolve_worker_runtime(policy, client)
    wt_mgr = GitWorktreeManager()
    bus = ComsBus(ticket.id)

    active = dict(ticket.active_wave_runs)
    if not active and ticket.interaction_id and ticket.subtasks:
        # Backwards fallback if ticket was persisted mid-run before active_wave_runs existed
        cur_st = ticket.subtasks[min(ticket.subtask_index, len(ticket.subtasks) - 1)]
        active = {str(cur_st["id"]): ticket.interaction_id}

    still_running = False
    receipts: list[WorkerReceipt] = []
    completed_this_poll: list[tuple[str, Any, dict[str, Any], AgentSpan]] = []

    for nid, run_id in list(active.items()):
        sub_idx, st_dict = pos_map[nid]
        span_id = f"subtask_{sub_idx + 1}"
        span = next((s for s in ticket.spans if s.span_id == span_id), None)

        rp = runtime.poll(run_id)
        if rp.workspace_id and policy.worker_backend != "local_worktree_cli":
            ticket.environment_id = rp.workspace_id

        if span is not None:
            span.environment_id = ticket.environment_id
            if rp.steps:
                span.steps = rp.steps
            if rp.tokens.total_tokens > 0:
                span.tokens = rp.tokens
            if span.started_at:
                span.elapsed_s = round(time.time() - span.started_at, 2)

        if rp.status in ("queued", "in_progress"):
            still_running = True
            continue

        if rp.tokens.total_tokens > 0:
            ticket.tokens_used += rp.tokens.total_tokens
            record_token_spend("builder", rp.tokens.total_tokens)

        if span is not None:
            span.raw_output = (rp.output_text or "")[:6000]

        if rp.status != "completed":
            if span is not None:
                span.status = "failed"
            ticket.active_wave_runs.clear()
            return "failed", [], f"Alamak, kitchen stopped ({rp.failure_reason or rp.status})."

        if span is not None:
            span.status = "completed"
        completed_this_poll.append((nid, rp, st_dict, span))

    # Merge completed child worktrees immediately & remove from active_wave_runs
    for nid, rp, st_dict, _span in completed_this_poll:
        allowed_node_writes = list(st_dict.get("write_files") or [])
        receipt = parse_worker_receipt(rp.output_text, fallback_files=allowed_node_writes)
        merged_files: list[str] = []
        if policy.worker_backend == "local_worktree_cli":
            merged_files = wt_mgr.merge_child_worktree(ticket.id, nid, allowed_node_writes)
        bus.write_json(
            f"nodes/{nid}.result.json",
            {
                "node_id": nid,
                "status": receipt.status,
                "summary": receipt.summary,
                "files_changed": merged_files or receipt.files_changed,
                "red_confirmed": receipt.red_confirmed,
                "tokens": rp.tokens.model_dump(),
            },
        )
        receipts.append(receipt)
        ticket.active_wave_runs.pop(nid, None)

    if still_running or ticket.active_wave_runs:
        return "in_progress", receipts, None

    return "wave_completed", receipts, None


def run_stronger_tier_review(
    *,
    ticket: Ticket,
    diff_text: str,
    policy: ProductPolicy,
    client: Any,
) -> tuple[bool, str | None, AgentSpan]:
    """Execute Stronger-Tier Code Review (1 tier above worker) sharing the ticket's static KV-cache prefix."""
    t0 = time.time()
    ast_idx, _ = get_or_build_ast_index(ticket.repo_url)
    pack = build_node_context_pack(
        ast_index=ast_idx,
        ticket_id=ticket.id,
        title=ticket.title,
        criteria=ticket.criteria,
        rules=policy.rules,
        node_id="tier_review",
        node_role="review",
        instructions="Verify all 3 acceptance criteria, rounding/boundary safety, and cross-module integration.",
        read_files=[],
        write_files=[],
        extra_dynamic_context=f"=== UNIFIED GIT DIFF TO REVIEW ===\n{diff_text[:12000]}",
    )
    llm = resolve_llm(policy, client)
    raw, r_tok, _steps, inter_id = llm.generate_structured(
        model=policy.review_model,
        system_prompt=pack.system_prompt,
        user_text=pack.full_prompt,
        json_schema=TierReviewVerdict.model_json_schema(),
        temperature=0.1,
    )
    elapsed = round(time.time() - t0, 2)
    record_token_spend("checker", r_tok.total_tokens)
    ticket.tokens_used += r_tok.total_tokens

    verdict = TierReviewVerdict.model_validate_json(raw)
    ComsBus(ticket.id).write_json("04_review.json", verdict.model_dump())

    steps = [
        StepTrace(
            index=1,
            kind="gate",
            name="tier_review_verdict",
            summary=f"{policy.review_model}: {'APPROVED' if verdict.approved else 'REJECTED'} — {verdict.summary[:120]}",
            detail="\n".join(verdict.issues) if verdict.issues else verdict.summary,
            is_error=not verdict.approved,
        )
    ]
    span = AgentSpan(
        span_id="tier_review",
        stage="verifier",
        title=f"03b · Stronger-Tier Code Review ({policy.review_model})",
        model=policy.review_model,
        status="completed" if verdict.approved else "failed",
        interaction_id=inter_id,
        started_at=t0,
        elapsed_s=elapsed,
        system_prompt=f"[KV Prefix #{pack.prefix_hash}]\n{pack.system_prompt}",
        context_preview=pack.full_prompt[:6000],
        raw_output=raw,
        tokens=r_tok,
        steps=steps,
    )
    fail_msg = None
    if not verdict.approved:
        issue_str = "; ".join(verdict.issues[:2]) if verdict.issues else verdict.summary
        fail_msg = f"Alamak, stronger-tier review ({policy.review_model}) rejected patch: {issue_str}"
    return verdict.approved, fail_msg, span
