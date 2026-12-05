"""Deterministic factory harness driving build -> independent check -> auto-retry -> PR merge."""
from __future__ import annotations

import os
import time
from typing import Any

from app.builder import (
    DEFAULT_MAX_TOTAL_TOKENS,
    continue_builder_run,
    delete_environment_best_effort,
    diff_touches_existing_tests,
    extract_evidence_json,
    poll_builder_run,
    start_builder_run,
)
from app.checker import evaluate_pass_rule, grade_criteria, verify_diff_locally
from app.models import Ticket, TicketState, TimelineEvent
from app.policy import get_policy
from app.pr import check_pr_merged, open_github_pr
from app.store import check_and_record_run_slot, save_ticket

MAX_ATTEMPTS = 2


def start_cooking(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Transition a planned ticket to building with rate-limit enforcement."""
    if ticket.state == TicketState.building:
        return ticket, None, None  # idempotent
    if ticket.state != TicketState.planned:
        return ticket, 409, f"Cannot start cooking from state '{ticket.state.value}'."

    allowed, reason = check_and_record_run_slot()
    if not allowed:
        return ticket, 429, reason

    policy = get_policy()
    max_tokens = int(os.environ.get("MAX_BUILDER_TOKENS", str(DEFAULT_MAX_TOTAL_TOKENS)))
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
    )
    ticket.attempt = 1
    ticket.interaction_id = started["interaction_id"]
    ticket.environment_id = started["environment_id"]
    ticket.started_at = time.time()
    ticket.state = TicketState.building
    ticket.timeline.append(
        TimelineEvent(
            state=TicketState.building.value,
            message="Kitchen started cooking (Attempt 1) in remote sandbox.",
        )
    )
    save_ticket(ticket)
    return ticket, None, None


def advance_ticket(ticket: Ticket, client: Any) -> Ticket:
    """Request-driven state machine called on every GET /api/tickets/{id}."""
    if ticket.recorded_demo:
        return ticket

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
        return ticket

    if ticket.state != TicketState.building or not ticket.interaction_id:
        return ticket

    if ticket.started_at:
        ticket.elapsed_s = round(time.time() - ticket.started_at, 1)

    polled = poll_builder_run(client, ticket.interaction_id)
    if polled.get("environment_id"):
        ticket.environment_id = polled["environment_id"]

    status = polled["status"]
    if status in ("queued", "in_progress"):
        save_ticket(ticket)
        return ticket

    if polled.get("total_tokens"):
        ticket.tokens_used += int(polled["total_tokens"])

    if status != "completed":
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
        return ticket

    # Transition to checking
    ticket.state = TicketState.checking
    ticket.timeline.append(
        TimelineEvent(
            state=TicketState.checking.value,
            message=f"Attempt {ticket.attempt} built — running independent pytest & Auntie check.",
            tokens=polled.get("total_tokens"),
        )
    )
    save_ticket(ticket)

    # Stage A: parse builder JSON
    try:
        ev = extract_evidence_json(polled["output_text"])
    except Exception as exc:
        ticket.state = TicketState.failed
        ticket.failure_reason = f"Alamak, builder output wasn't valid JSON ({exc})."
        ticket.test_output = (polled["output_text"] or "")[:2000]
        ticket.timeline.append(TimelineEvent(state=TicketState.failed.value, message=ticket.failure_reason))
        delete_environment_best_effort(client, ticket.environment_id)
        save_ticket(ticket)
        return ticket

    ticket.diff = ev.diff
    ticket.builder_summary = ev.summary
    ticket.test_command = ev.test_command
    ticket.red_then_green = ev.red_then_green

    touched_old = diff_touches_existing_tests(ev.diff, ticket.id)

    # Stage B: independent local git apply + pytest replay
    real_exit_code, real_test_output = verify_diff_locally(ticket.repo_url, ev.diff)
    ticket.test_exit_code = real_exit_code
    ticket.test_output = real_test_output

    policy = get_policy()

    # Stage C: independent calibrated grader (gemini-decision-1, NEVER receives builder summary)
    scores = grade_criteria(
        client,
        ticket.criteria,
        ev.diff,
        real_test_output,
        pass_threshold=policy.pass_threshold,
        rules=policy.rules,
    )
    ticket.scores = scores

    # Stage D: deterministic PASS rule in Python using Product Owner's configured threshold
    passed, fail_reason = evaluate_pass_rule(
        test_exit_code=real_exit_code,
        red_then_green=ev.red_then_green,
        touched_existing_tests=touched_old,
        scores=scores,
        pass_threshold=policy.pass_threshold,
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
        max_tokens = int(os.environ.get("MAX_BUILDER_TOKENS", str(DEFAULT_MAX_TOTAL_TOKENS)))
        restarted = continue_builder_run(
            client=client,
            ticket_id=ticket.id,
            environment_id=ticket.environment_id,
            previous_interaction_id=ticket.interaction_id,
            feedback=feedback,
            max_total_tokens=max_tokens,
        )
        ticket.attempt += 1
        ticket.interaction_id = restarted["interaction_id"]
        ticket.state = TicketState.building
        ticket.failure_reason = fail_reason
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
    return ticket


def accept_ticket(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Human Gate: apply verified diff via GitHub PR (or .patch fallback) and delete sandbox."""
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
            ticket.timeline.append(
                TimelineEvent(
                    state=TicketState.waiting_for_pr_merge.value,
                    message=f"Tapau! Opened GitHub PR #{pr_num} ({branch}) — waiting for PR merge.",
                )
            )
        except Exception as exc:
            # Graceful fallback to .patch download if GitHub push fails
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


def reject_ticket(ticket: Ticket, client: Any) -> tuple[Ticket, int | None, str | None]:
    """Human Gate: refuse the change, leave repo untouched, delete sandbox."""
    if ticket.state == TicketState.rejected:
        return ticket, None, None  # idempotent
    if ticket.state not in (TicketState.passed, TicketState.planned):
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
