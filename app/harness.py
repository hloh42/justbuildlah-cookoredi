"""Deterministic factory harness with live AgentSpan telemetry (context, model, tool calls, tokens)."""
from __future__ import annotations

import json
import os
import time
from typing import Any

from app.adapters.registry import resolve_worker_runtime
from app.builder import (
    BuilderEvidence,
    DEFAULT_MAX_TOTAL_TOKENS,
    continue_builder_run,
    delete_environment_best_effort,
    diff_touches_existing_tests,
    extract_evidence_json,
    poll_builder_run,
    start_builder_run,
)
from app.dag_runner import (
    dispatch_dag_wave,
    get_ticket_waves,
    poll_and_merge_dag_wave,
    run_stronger_tier_review,
)
from app.ports import WorkerReceipt
from app.worktree import GitWorktreeManager, ScopeViolationError
from app.checker import (
    evaluate_pass_rule,
    generate_holdout_test_with_span,
    get_last_checker_meta,
    get_last_verifier_steps,
    grade_criteria,
    verify_diff_locally,
)
from app.models import AgentSpan, StepTrace, Ticket, TicketState, TimelineEvent, TokenBreakdown
from app.notify import notify_ticket_event
from app.policy import get_policy
from app.pr import check_pr_merged, open_github_pr
from app.store import (
    active_build_count,
    check_and_record_run_slot,
    estimated_spend_usd,
    get_ticket,
    get_ticket_lock,
    is_over_budget,
    list_tickets,
    queued_tickets,
    record_token_spend,
    record_worker_heartbeat,
    save_ticket,
)
from app.telemetry import upsert_span

DEFAULT_MAX_BUILD_WALL_SECONDS = 600.0
MAX_QUEUE_DEPTH = 20


def start_cooking(
    ticket: Ticket,
    client: Any,
    allow_queue: bool | None = None,
) -> tuple[Ticket, int | None, str | None]:
    """Transition a planned/queued ticket to building (or FIFO queued) with budget & rate-limit guards."""
    with get_ticket_lock(ticket.id):
        if ticket.state == TicketState.building:
            return ticket, None, None  # idempotent
        if ticket.state not in (TicketState.planned, TicketState.queued):
            return ticket, 409, f"Cannot start cooking from state '{ticket.state.value}'."

        policy = get_policy()
        if is_over_budget(policy.max_budget_usd):
            spent = estimated_spend_usd()
            return (
                ticket,
                429,
                f"Factory budget cap reached (${spent:.2f} / ${policy.max_budget_usd:.2f}). Raise cap in Factory Rules.",
            )

        allowed, reason = check_and_record_run_slot()
        if not allowed:
            should_queue = policy.queue_when_busy if allow_queue is None else allow_queue
            if should_queue and len(queued_tickets()) < MAX_QUEUE_DEPTH:
                if ticket.state != TicketState.queued:
                    pos = len(queued_tickets()) + 1
                    ticket.state = TicketState.queued
                    ticket.timeline.append(
                        TimelineEvent(
                            state=TicketState.queued.value,
                            message=f"Kitchen busy — order queued (#{pos} in FIFO line).",
                        )
                    )
                    save_ticket(ticket)
                return ticket, None, None
            return ticket, 429, reason

        env_override = os.environ.get("MAX_BUILDER_TOKENS")
        max_tokens = int(env_override) if env_override else int(policy.max_builder_tokens or DEFAULT_MAX_TOTAL_TOKENS)
        now = time.time()

        # Platform-Agnostic Parallel DAG Wave Execution (ADR-001 + Static-Prefix KV Cache)
        if ticket.subtasks:
            ticket.attempt = 1
            ticket.started_at = now
            ticket.state = TicketState.building
            dispatch_dag_wave(
                ticket=ticket,
                wave_idx=0,
                policy=policy,
                client=client,
                max_tokens=max_tokens,
            )
            save_ticket(ticket)
            return ticket, None, None

        started = start_builder_run(
            client=client,
            ticket_id=ticket.id,
            title=ticket.title,
            criteria=ticket.criteria,
            repo_url=ticket.repo_url,
            max_total_tokens=max_tokens,
            sabotage_c3=ticket.sabotage_c3,
            product_focus=policy.product_focus,
            rules=policy.rules,
            custom_context=policy.custom_context,
            builder_agent=policy.builder_agent,
            prompt_override=policy.prompt_overrides.get("managed_builder"),
        )
        ticket.attempt = 1
        ticket.interaction_id = started["interaction_id"]
        ticket.environment_id = started["environment_id"]
        ticket.started_at = now
        ticket.state = TicketState.building

        upsert_span(
            ticket,
            AgentSpan(
                span_id="builder_1",
                stage="builder",
                title=f"02 · Managed Builder (Attempt 1 · cap {max_tokens:,} tok)",
                model=started["agent"],
                status="running",
                interaction_id=started["interaction_id"],
                environment_id=started["environment_id"],
                started_at=now,
                system_prompt=started["system_prompt"],
                context_preview=started["full_prompt"][:6000],
                context_files=[ticket.repo_url],
            ),
        )
        ticket.timeline.append(
            TimelineEvent(
                state=TicketState.building.value,
                message=f"Builder ({started['agent']}) started Attempt 1 in remote sandbox.",
            )
        )
        save_ticket(ticket)
        return ticket, None, None


def advance_ticket(ticket: Ticket, client: Any) -> Ticket:
    """Thread-safe state machine updating live AgentSpan steps/tokens/context at every stage."""
    if ticket.recorded_demo:
        return ticket

    with get_ticket_lock(ticket.id):
        latest = get_ticket(ticket.id)
        if latest is not None:
            ticket = latest

        if ticket.state == TicketState.waiting_for_pr_merge and ticket.pr_number:
            pat = os.environ.get("GITHUB_DEMO_PAT")
            if check_pr_merged(ticket.repo_url, ticket.pr_number, pat):
                ticket.state = TicketState.completed
                ticket.timeline.append(
                    TimelineEvent(
                        state=TicketState.completed.value,
                        message=f"PR #{ticket.pr_number} merged on GitHub! Order completed.",
                    )
                )
                save_ticket(ticket)
                notify_ticket_event(ticket, "completed")
            return ticket

        if ticket.state != TicketState.building or not ticket.interaction_id:
            return ticket

        now = time.time()
        b_span_id = (
            f"subtask_{ticket.subtask_index + 1}"
            if (ticket.subtasks and ticket.attempt == 1)
            else f"builder_{max(1, ticket.attempt)}"
        )
        b_span = next((s for s in ticket.spans if s.span_id == b_span_id), None)

        max_wall = float(os.environ.get("MAX_BUILD_WALL_SECONDS", str(DEFAULT_MAX_BUILD_WALL_SECONDS)))
        if ticket.started_at:
            ticket.elapsed_s = round(now - ticket.started_at, 1)
            if b_span and b_span.started_at:
                b_span.elapsed_s = round(now - b_span.started_at, 1)
            if (now - ticket.started_at) > max_wall:
                ticket.state = TicketState.failed
                ticket.failure_reason = f"Alamak, kitchen timed out (> {int(max_wall)}s)."
                if b_span:
                    b_span.status = "failed"
                ticket.timeline.append(
                    TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason)
                )
                delete_environment_best_effort(client, ticket.environment_id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

        active_policy = get_policy()
        wave_receipts: list[WorkerReceipt] = []
        if ticket.subtasks and ticket.attempt == 1:
            try:
                wave_state, wave_receipts, wave_err = poll_and_merge_dag_wave(
                    ticket=ticket,
                    policy=active_policy,
                    client=client,
                )
            except ScopeViolationError as exc:
                ticket.state = TicketState.failed
                ticket.failure_reason = f"Alamak, {exc}"
                ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
                resolve_worker_runtime(active_policy, client).cleanup(None, ticket.environment_id)
                GitWorktreeManager().cleanup(ticket.id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

            if wave_state == "in_progress":
                save_ticket(ticket)
                return ticket

            if wave_state == "failed":
                ticket.state = TicketState.failed
                ticket.failure_reason = wave_err or "Alamak, kitchen stopped."
                ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
                resolve_worker_runtime(active_policy, client).cleanup(None, ticket.environment_id)
                GitWorktreeManager().cleanup(ticket.id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

            waves = get_ticket_waves(ticket)
            if (ticket.wave_index + 1) < len(waves):
                env_override = os.environ.get("MAX_BUILDER_TOKENS")
                max_tokens = int(env_override) if env_override else int(active_policy.max_builder_tokens or DEFAULT_MAX_TOTAL_TOKENS)
                dispatch_dag_wave(
                    ticket=ticket,
                    wave_idx=ticket.wave_index + 1,
                    policy=active_policy,
                    client=client,
                    max_tokens=max_tokens,
                )
                save_ticket(ticket)
                return ticket

            ticket.state = TicketState.checking
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.checking.value,
                    message=f"All {len(waves)} DAG wave(s) built — running verification pipeline.",
                )
            )
            save_ticket(ticket)

            allowed_writes = [w for st in ticket.subtasks for w in (st.get("write_files") or [])]
            wt_mgr = GitWorktreeManager()
            runtime = resolve_worker_runtime(active_policy, client)
            computed_diff = ""
            try:
                if active_policy.worker_backend == "local_worktree_cli":
                    wt_mgr.audit_worktree_changes(ticket.id, allowed_writes)
                    computed_diff = wt_mgr.compute_diff(ticket.id)
                else:
                    changed_candidates = list(
                        dict.fromkeys([f for r in wave_receipts for f in r.files_changed] + allowed_writes)
                    )
                    pulled = runtime.pull_files(ticket.environment_id, changed_candidates)
                    if pulled:
                        wt_mgr.prepare_worktree(ticket.id, ticket.repo_url)
                        wt_mgr.apply_synced_files(ticket.id, pulled, allowed_writes)
                        computed_diff = wt_mgr.compute_diff(ticket.id)
                    else:
                        for r in reversed(wave_receipts):
                            if r.diff:
                                computed_diff = r.diff
                                break
            except ScopeViolationError as exc:
                ticket.state = TicketState.failed
                ticket.failure_reason = f"Alamak, {exc}"
                ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
                runtime.cleanup(None, ticket.environment_id)
                wt_mgr.cleanup(ticket.id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

            if not computed_diff or not computed_diff.strip():
                ticket.state = TicketState.failed
                ticket.failure_reason = "Alamak, worker produced no file changes in worktree."
                ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
                runtime.cleanup(None, ticket.environment_id)
                wt_mgr.cleanup(ticket.id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

            last_rec = wave_receipts[-1] if wave_receipts else WorkerReceipt()
            any_red_false = any(r.red_confirmed is False for r in wave_receipts)
            ev = BuilderEvidence(
                summary=last_rec.summary or "Synced files from DAG workspace",
                diff=computed_diff,
                test_command=f"pytest {active_policy.pytest_args}",
                test_exit_code=0,
                test_output="",
                red_then_green=not any_red_false,
            )
            wt_mgr.cleanup(ticket.id)
        else:
            polled = poll_builder_run(client, ticket.interaction_id)
            if polled.get("environment_id"):
                ticket.environment_id = polled["environment_id"]

            if b_span is None:
                b_span = AgentSpan(
                    span_id=b_span_id,
                    stage="builder",
                    title=f"02 · Managed Builder (Attempt {max(1, ticket.attempt)})",
                    model=get_policy().builder_agent,
                    status="running",
                    interaction_id=ticket.interaction_id,
                    environment_id=ticket.environment_id,
                    started_at=ticket.started_at or now,
                )
                upsert_span(ticket, b_span)

            b_span.environment_id = ticket.environment_id
            if polled.get("steps"):
                b_span.steps = polled["steps"]
            if polled.get("token_breakdown") and polled["token_breakdown"].total_tokens > 0:
                b_span.tokens = polled["token_breakdown"]

            status = polled["status"]
            if status in ("queued", "in_progress"):
                save_ticket(ticket)
                return ticket

            if polled.get("total_tokens"):
                tok = int(polled["total_tokens"])
                ticket.tokens_used += tok
                record_token_spend("builder", tok)

            b_span.raw_output = (polled.get("output_text") or "")[:6000]
            if b_span.started_at:
                b_span.elapsed_s = round(time.time() - b_span.started_at, 2)

            if status != "completed":
                b_span.status = "failed"
                ticket.state = TicketState.failed
                ticket.failure_reason = f"Alamak, kitchen stopped ({polled.get('failure_reason') or status})."
                ticket.timeline.append(
                    TimelineEvent(
                        state=TicketState.failed.value,
                        message=ticket.failure_reason,
                        tokens=polled.get("total_tokens"),
                    )
                )
                delete_environment_best_effort(client, ticket.environment_id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

            b_span.status = "completed"
            ticket.state = TicketState.checking
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.checking.value,
                    message=f"Attempt {ticket.attempt} built — running verification pipeline.",
                    tokens=polled.get("total_tokens"),
                )
            )
            save_ticket(ticket)

            try:
                ev = extract_evidence_json(polled["output_text"])
            except Exception as exc:
                b_span.status = "failed"
                ticket.state = TicketState.failed
                ticket.failure_reason = f"Alamak, builder output wasn't valid JSON ({exc})."
                ticket.test_output = (polled["output_text"] or "")[:2000]
                ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
                delete_environment_best_effort(client, ticket.environment_id)
                save_ticket(ticket)
                notify_ticket_event(ticket, "failed")
                return ticket

        ticket.diff = ev.diff
        ticket.builder_summary = ev.summary
        ticket.test_command = ev.test_command
        ticket.red_then_green = ev.red_then_green

        touched_old = diff_touches_existing_tests(ev.diff, ticket.id)
        policy = get_policy()

        # Optional Stage B-pre: Stronger-Tier Code Review (1 tier above worker, sharing KV prefix!)
        tier_review_fail: str | None = None
        if policy.enable_tier_review and not touched_old:
            rev_ok, tier_review_fail, rev_span = run_stronger_tier_review(
                ticket=ticket,
                diff_text=ev.diff,
                policy=policy,
                client=client,
            )
            ticket.review_passed = rev_ok
            upsert_span(ticket, rev_span)

        # Optional Stage B0: generate independent hidden Holdout QA suite
        holdout_code: str | None = None
        if policy.holdout_checks and not touched_old:
            try:
                holdout_code, h_span = generate_holdout_test_with_span(
                    client=client,
                    criteria=ticket.criteria,
                    diff_text=ev.diff,
                    rules=policy.rules,
                    model_name=policy.holdout_model,
                    prompt_override=policy.prompt_overrides.get("holdout_qa"),
                )
                ticket.tokens_used += h_span.tokens.total_tokens
                upsert_span(ticket, h_span)
            except Exception as exc:
                upsert_span(
                    ticket,
                    AgentSpan(
                        span_id="holdout_qa",
                        stage="holdout_qa",
                        title="03 · Hidden Holdout QA Spec",
                        model=policy.holdout_model,
                        status="failed",
                        raw_output=f"{type(exc).__name__}: {exc}",
                    ),
                )
        else:
            upsert_span(
                ticket,
                AgentSpan(
                    span_id="holdout_qa",
                    stage="holdout_qa",
                    title="03 · Hidden Holdout QA Spec",
                    model=policy.holdout_model,
                    status="skipped",
                    raw_output="Disabled in Pipeline Settings (enable 'Hidden Holdout QA' in Studio).",
                ),
            )

        # Stage B: independent local git apply + red-then-green split + pytest (+ hidden holdout if enabled)
        v_t0 = time.time()
        if holdout_code:
            real_exit_code, real_test_output = verify_diff_locally(ticket.repo_url, ev.diff, holdout_code)
            ticket.holdout_passed = real_exit_code == 0
        else:
            real_exit_code, real_test_output = verify_diff_locally(ticket.repo_url, ev.diff)
        v_elapsed = round(time.time() - v_t0, 2)
        ticket.test_exit_code = real_exit_code
        ticket.test_output = real_test_output

        v_steps = get_last_verifier_steps()
        if touched_old:
            v_steps.insert(
                0,
                StepTrace(
                    index=0,
                    kind="gate",
                    name="anti_gaming_existing_tests",
                    summary="Builder modified existing test file -> REFUSED",
                    is_error=True,
                ),
            )
        if not v_steps:
            v_steps = [
                StepTrace(
                    index=1,
                    kind="local_cmd",
                    name="pytest (replay)",
                    summary=f"pytest {policy.pytest_args} -> exit {real_exit_code}",
                    detail=real_test_output,
                    is_error=(real_exit_code != 0),
                )
            ]

        upsert_span(
            ticket,
            AgentSpan(
                span_id=f"verifier_{ticket.attempt}",
                stage="verifier",
                title=f"04 · Sandbox Replay & Static Gates (Attempt {ticket.attempt})",
                model=f"python + git + pytest {policy.pytest_args}",
                status="completed" if (real_exit_code == 0 and not touched_old) else "failed",
                started_at=v_t0,
                elapsed_s=v_elapsed,
                system_prompt="Deterministic Python harness: anti-gaming test lock, secret/skip scan, Red->Green patch split, isolated env pytest replay.",
                context_preview=ev.diff[:6000],
                context_files=[ticket.repo_url],
                raw_output=real_test_output,
                steps=v_steps,
            ),
        )

        # Stage C: independent calibrated grader (gemini-decision-1, NEVER receives builder summary)
        scores = grade_criteria(
            client,
            ticket.criteria,
            ev.diff,
            real_test_output,
            pass_threshold=policy.pass_threshold,
            rules=policy.rules,
            checker_model=policy.checker_model,
            prompt_override=policy.prompt_overrides.get("checker"),
        )
        ticket.scores = scores
        c_meta = get_last_checker_meta()
        c_tokens = c_meta.get("tokens") or TokenBreakdown()
        ticket.tokens_used += c_tokens.total_tokens

        # Stage D: deterministic PASS rule in Python using Product Owner's configured threshold
        passed, fail_reason = evaluate_pass_rule(
            test_exit_code=real_exit_code,
            red_then_green=ev.red_then_green,
            touched_existing_tests=touched_old,
            scores=scores,
            pass_threshold=policy.pass_threshold,
        )
        if tier_review_fail:
            passed = False
            fail_reason = tier_review_fail
        elif not passed and real_exit_code != 0 and "hidden holdout suite failed" in real_test_output.lower():
            fail_reason = "Alamak, hidden holdout QA suite failed."

        c_steps = [
            StepTrace(
                index=s.index,
                kind="gate",
                name=f"criterion_{s.index}_noul",
                summary=f"C{s.index}: P(yes)={int(round(s.prob * 100))}% (bar {int(round(policy.pass_threshold * 100))}%) -> {'PASS' if s.passed else 'FAIL'}",
                detail=s.criterion,
                is_error=not s.passed,
            )
            for s in scores
        ]
        upsert_span(
            ticket,
            AgentSpan(
                span_id=f"checker_{ticket.attempt}",
                stage="checker",
                title=f"05 · Independent Checker (Attempt {ticket.attempt})",
                model=c_meta.get("model") or policy.checker_model,
                status="completed" if passed else "failed",
                elapsed_s=c_meta.get("elapsed_s"),
                system_prompt=c_meta.get("system_prompt") or "",
                context_preview=c_meta.get("context_preview") or f"=== CODE DIFF ===\n{ev.diff[:3000]}",
                raw_output=json.dumps([s.model_dump() for s in scores], indent=2),
                tokens=c_tokens,
                steps=c_steps,
            ),
        )

        if passed:
            ticket.state = TicketState.passed
            ticket.failure_reason = None
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.passed.value,
                    message=f"Cook oredi! Confirm plus chop ✅ All criteria >= {int(round(policy.pass_threshold * 100))}%.",
                )
            )
            save_ticket(ticket)
            if policy.auto_open_pr or ticket.lights_out:
                ticket, _, _ = accept_ticket(ticket, client)
                notify_ticket_event(ticket, "auto_pr_opened")
            else:
                notify_ticket_event(ticket, "passed")
            return ticket

        # Self-healing auto-retry governed by policy.max_retries (skipped when sabotage_c3 is on)
        max_attempts = 1 + policy.max_retries
        if ticket.attempt < max_attempts and not ticket.sabotage_c3 and ticket.environment_id:
            score_summary = "\n".join(
                f"- Criterion {s.index} ({int(round(s.prob * 100))}%): {s.criterion}"
                for s in scores
            )
            feedback = (
                f"Reason: {fail_reason}\n"
                f"Independent pytest exit code: {real_exit_code}\n"
                f"Independent pytest output:\n{real_test_output[:1500]}\n\n"
                f"Criterion scores:\n{score_summary}"
            )
            env_override = os.environ.get("MAX_BUILDER_TOKENS")
            max_tokens = int(env_override) if env_override else int(policy.max_builder_tokens or DEFAULT_MAX_TOTAL_TOKENS)
            restarted = continue_builder_run(
                client=client,
                ticket_id=ticket.id,
                environment_id=ticket.environment_id,
                previous_interaction_id=ticket.interaction_id,
                feedback=feedback,
                max_total_tokens=max_tokens,
                builder_agent=policy.builder_agent,
            )
            ticket.attempt += 1
            ticket.interaction_id = restarted["interaction_id"]
            ticket.state = TicketState.building
            ticket.failure_reason = fail_reason
            upsert_span(
                ticket,
                AgentSpan(
                    span_id=f"builder_{ticket.attempt}",
                    stage="builder",
                    title=f"02b · Self-Heal Retry (Attempt {ticket.attempt} · same sandbox)",
                    model=restarted["agent"],
                    status="running",
                    interaction_id=restarted["interaction_id"],
                    environment_id=ticket.environment_id,
                    started_at=time.time(),
                    system_prompt="Same-sandbox continuation via previous_interaction_id",
                    context_preview=restarted["prompt"][:6000],
                ),
            )
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.building.value,
                    message=f"Sent back to kitchen (Attempt {ticket.attempt}): {fail_reason}",
                )
            )
            save_ticket(ticket)
            return ticket

        # Terminal FAIL
        ticket.state = TicketState.failed
        ticket.failure_reason = fail_reason or "Alamak, not cooked yet."
        ticket.timeline.append(
            TimelineEvent(
                state=TicketState.failed.value,
                message=f"{ticket.failure_reason} Never left the kitchen; nothing applied.",
            )
        )
        delete_environment_best_effort(client, ticket.environment_id)
        save_ticket(ticket)
        notify_ticket_event(ticket, "failed")
        return ticket


def run_factory_tick(client: Any) -> dict[str, int]:
    """Autonomous server-side Dark Factory heartbeat: advances builds, merges PRs, and dequeues FIFO orders."""
    record_worker_heartbeat()
    advanced = 0
    dequeued = 0

    for t in list_tickets():
        if t.recorded_demo:
            continue
        if t.state in (TicketState.building, TicketState.waiting_for_pr_merge):
            try:
                advance_ticket(t, client)
                advanced += 1
            except Exception as exc:
                t.timeline.append(TimelineEvent(state=t.state.value, message=f"Worker notice: {type(exc).__name__}"))
                save_ticket(t)

    max_parallel = int(os.environ.get("MAX_PARALLEL", "1"))
    for q_ticket in queued_tickets():
        if active_build_count() >= max_parallel:
            break
        _, err_code, _ = start_cooking(q_ticket, client, allow_queue=False)
        if err_code is None:
            dequeued += 1
        else:
            break

    return {"advanced": advanced, "dequeued": dequeued}


def accept_ticket(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Apply verified diff via GitHub PR (or .patch fallback) and delete sandbox."""
    with get_ticket_lock(ticket.id):
        if ticket.state in (TicketState.waiting_for_pr_merge, TicketState.completed):
            return ticket, None, None  # idempotent
        if ticket.state != TicketState.passed:
            return ticket, 409, f"Can only Tapau a passed order (current state: {ticket.state.value})."

        pat = os.environ.get("GITHUB_DEMO_PAT", "").strip()
        if pat:
            try:
                pr_url, pr_num, branch = open_github_pr(ticket, pat)
                ticket.pr_url = pr_url
                ticket.pr_number = pr_num
                ticket.pr_branch = branch
                ticket.state = TicketState.waiting_for_pr_merge
                upsert_span(
                    ticket,
                    AgentSpan(
                        span_id="delivery",
                        stage="delivery",
                        title="06 · GitHub PR Delivery",
                        model="git + GitHub REST API",
                        status="completed",
                        raw_output=pr_url,
                        steps=[
                            StepTrace(
                                index=1,
                                kind="local_cmd",
                                name="git push + PR",
                                summary=f"Opened PR #{pr_num} on branch {branch}",
                                detail=pr_url,
                            )
                        ],
                    ),
                )
                ticket.timeline.append(
                    TimelineEvent(
                        state=TicketState.waiting_for_pr_merge.value,
                        message=f"Tapau! Opened GitHub PR #{pr_num} ({branch}) — waiting for PR merge.",
                    )
                )
            except Exception as exc:
                ticket.state = TicketState.completed
                ticket.timeline.append(
                    TimelineEvent(
                        state=TicketState.completed.value,
                        message=f"Tapau! PR unavailable ({type(exc).__name__}); verified .patch ready to download.",
                    )
                )
        else:
            ticket.state = TicketState.completed
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.completed.value,
                    message="Tapau! Verified .patch ready to download (add GITHUB_DEMO_PAT for 1-click PR).",
                )
            )

        delete_environment_best_effort(client, ticket.environment_id)
        save_ticket(ticket)
        return ticket, None, None


def cancel_ticket(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Immediately stop an active/queued run, cancel remote interaction, and delete sandbox."""
    with get_ticket_lock(ticket.id):
        if ticket.state in (TicketState.rejected, TicketState.failed, TicketState.completed):
            return ticket, None, None
        if ticket.interaction_id:
            try:
                client.interactions.cancel(ticket.interaction_id)
            except Exception:
                pass
        delete_environment_best_effort(client, ticket.environment_id)
        for sp in ticket.spans:
            if sp.status == "running":
                sp.status = "failed"
        ticket.state = TicketState.rejected
        ticket.failure_reason = "Stopped by operator."
        ticket.timeline.append(
            TimelineEvent(state=TicketState.rejected.value, message="Run stopped by operator; sandbox cleaned up.")
        )
        save_ticket(ticket)
        return ticket, None, None


def reject_ticket(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Human Gate: refuse the change, leave repo untouched, delete sandbox."""
    with get_ticket_lock(ticket.id):
        if ticket.state == TicketState.rejected:
            return ticket, None, None  # idempotent
        if ticket.state not in (TicketState.passed, TicketState.planned, TicketState.queued):
            return ticket, 409, f"Cannot reject order in state '{ticket.state.value}'."

        ticket.state = TicketState.rejected
        ticket.timeline.append(
            TimelineEvent(
                state=TicketState.rejected.value,
                message="Don't want liao — rejected by owner. Repo untouched.",
            )
        )
        delete_environment_best_effort(client, ticket.environment_id)
        save_ticket(ticket)
        return ticket, None, None
