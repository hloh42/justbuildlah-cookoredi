"""Planner + Pre-Work Decider + Context-Budget Gate before any remote sandbox is spawned."""
from __future__ import annotations

import base64
import json
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.adapters.registry import resolve_judge, resolve_llm
from app.coms import ComsBus, build_budget_proposal
from app.context_gate import (
    ContextGateResult,
    SubTaskSpec,
    evaluate_and_gate_subtasks,
)
from app.context_pack import build_static_ticket_prefix, get_or_build_ast_index
from app.models import (
    AgentSpan,
    CriterionScore,
    StepTrace,
    Ticket,
    TicketState,
    TimelineEvent,
    TokenBreakdown,
)
from app.policy import get_policy
from app.store import record_token_spend
from app.telemetry import extract_steps_from_interaction, extract_token_breakdown

PROMPTS_DIR = Path(__file__).parent / "prompts"


class ExecutionPlan(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    summary: str = Field(..., min_length=1, max_length=500)
    criteria: list[str] = Field(..., min_length=3, max_length=3)
    needs_clarification: str | None = None
    complexity_tier: Literal["quick", "standard", "complex"] = "standard"
    subtasks: list[SubTaskSpec] = Field(..., min_length=1, max_length=6)


def load_planner_prompt(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    return (PROMPTS_DIR / "planner.txt").read_text(encoding="utf-8").strip()


def decide_plan_readiness(
    client: Any,
    user_request: str,
    sig_map: str,
    plan: ExecutionPlan,
    gated_subtasks: list[SubTaskSpec],
    threshold: float = 0.75,
    decider_model: str = "gemini-decision-1",
) -> tuple[bool, list[CriterionScore], str | None, AgentSpan]:
    """Pre-work calibrated Decider (gemini-decision-1): approves or blocks plan BEFORE sandbox spawn."""
    t0 = time.time()
    subtask_lines = "\n".join(
        f"- {st.id} [{st.role}]: write={st.write_files}, read={st.read_files}, est_tokens={st.estimated_tokens} — {st.instructions}"
        for st in gated_subtasks
    )
    crit_lines = "\n".join(f"{i}. {c}" for i, c in enumerate(plan.criteria, 1))
    evidence = (
        f"=== USER REQUEST ===\n{user_request}\n\n"
        f"=== REPO SIGNATURE MAP ===\n{sig_map[:4000]}\n\n"
        f"=== PROPOSED CRITERIA ===\n{crit_lines}\n\n"
        f"=== GATED SUBTASKS ===\n{subtask_lines}"
    )

    questions_list = [
        (
            "d1_clear_spec",
            "Criteria are concrete & testable",
            "Are the 3 proposed acceptance criteria concrete, testable behavioral outcomes rather than vague placeholders?",
        ),
        (
            "d2_criteria_covered",
            "Subtasks cover all 3 criteria (TDD)",
            "Do the proposed subtasks concretely cover writing tests first and implementing all 3 acceptance criteria?",
        ),
        (
            "d3_scoped_files",
            "File boundaries cleanly scoped",
            "Is every subtask cleanly scoped to specific target files without modifying existing repository test files?",
        ),
    ]

    judge = resolve_judge(get_policy(), client)
    checks, c_tok = judge.score_questions(
        model=decider_model,
        evidence=evidence,
        questions=questions_list,
        pass_threshold=threshold,
    )
    elapsed = round(time.time() - t0, 2)

    steps: list[StepTrace] = [
        StepTrace(
            index=c.index,
            kind="gate",
            name=questions_list[c.index - 1][0],
            summary=f"{c.criterion}: P(yes)={int(round(c.prob * 100))}% (bar {int(round(threshold * 100))}%) -> {'PASS' if c.passed else 'BLOCK'}",
            is_error=not c.passed,
        )
        for c in checks
    ]

    record_token_spend("checker", c_tok.total_tokens)
    weakest = min(checks, key=lambda c: c.prob)
    approved = all(c.passed for c in checks)
    block_reason = (
        None
        if approved
        else f"Decider blocked plan before sandbox spawn: '{weakest.criterion}' scored only {int(round(weakest.prob * 100))}% (< {int(round(threshold * 100))}%)."
    )

    span = AgentSpan(
        span_id="decider",
        stage="intake",
        title="01c · Pre-Work Plan Decider",
        model=decider_model,
        status="completed" if approved else "failed",
        started_at=t0,
        elapsed_s=elapsed,
        system_prompt="Calibrated pre-spawn plan readiness gate. Blocks weak or unscoped plans before any worker is spawned.",
        context_preview=evidence[:6000],
        raw_output=json.dumps([c.model_dump() for c in checks], indent=2),
        tokens=c_tok,
        steps=steps,
    )
    return approved, checks, block_reason, span


def plan_and_gate_intake(
    client: Any,
    audio_bytes: bytes | None,
    mime: str | None,
    text: str | None = None,
    source: Literal["web", "telegram"] = "web",
    reply_to: str = "web",
    repo_url: str | None = None,
    auto_cook: bool = True,
    sabotage_c3: bool = False,
) -> Ticket:
    """Phase 0 Orchestrator: AST Signature Map -> Planner -> Context-Budget Gate -> Calibrated Decider."""
    if not audio_bytes and not (text and text.strip()):
        raise ValueError("Provide either an audio recording or text order.")

    t0 = time.time()
    policy = get_policy()
    effective_repo = (repo_url.strip() if repo_url else "") or policy.repo_url
    planner_model = (policy.planner_model or policy.intake_model or "gemini-4-hydrogen").strip()

    ast_idx, cache_hit = get_or_build_ast_index(effective_repo)
    sig_map = ast_idx.signature_map
    file_contents = ast_idx.files
    sys_prompt = load_planner_prompt(policy.prompt_overrides.get("planner"))
    policy_block = f"Product focus: {policy.product_focus}\nProduct rules: {policy.rules}"
    if policy.custom_context and policy.custom_context.strip():
        policy_block += f"\nCustom operator context:\n{policy.custom_context.strip()}"

    user_desc = text.strip() if (text and text.strip()) else "(Spoken audio request)"
    blocks: list[dict[str, Any]] = []
    if audio_bytes:
        clean_mime = (mime or "audio/webm").strip()
        blocks.append(
            {
                "type": "audio",
                "data": base64.b64encode(audio_bytes).decode("utf-8"),
                "mime_type": clean_mime,
            }
        )
    task_text = (
        f"Feature request: {user_desc}\n"
        f"{policy_block}\n"
        f"Repository: {effective_repo}\n\n"
        f"=== COMPACT REPO AST SIGNATURE MAP ===\n{sig_map}"
    )
    blocks.append({"type": "text", "text": task_text})

    llm = resolve_llm(policy, client)
    raw, p_tok, p_steps, p_inter_id = llm.generate_structured(
        model=planner_model,
        system_prompt=sys_prompt,
        user_text=task_text,
        json_schema=ExecutionPlan.model_json_schema(),
        audio_bytes=audio_bytes,
        audio_mime=mime,
        temperature=policy.intake_temperature,
    )
    p_elapsed = round(time.time() - t0, 2)
    plan = ExecutionPlan.model_validate_json(raw)
    record_token_spend("intake", p_tok.total_tokens)

    ticket_id = uuid.uuid4().hex[:8]
    # Normalize test file path to tests/test_ticket_{ticket_id}.py so anti-gaming guard matches exact ticket ID
    normalized_subtasks: list[SubTaskSpec] = []
    for st in plan.subtasks:
        wf = [
            f"tests/test_ticket_{ticket_id}.py" if (w.startswith("tests/") or w.endswith("test_ticket.py")) else w
            for w in st.write_files
        ]
        if st.role == "test_author" and not wf:
            wf = [f"tests/test_ticket_{ticket_id}.py"]
        normalized_subtasks.append(st.model_copy(update={"write_files": wf}))

    planner_span = AgentSpan(
        span_id="planner",
        stage="intake",
        title=f"01a · Planner ({plan.complexity_tier} tier · {len(normalized_subtasks)} subtasks)",
        model=planner_model,
        status="completed",
        interaction_id=p_inter_id,
        started_at=t0,
        elapsed_s=p_elapsed,
        system_prompt=sys_prompt,
        context_preview=task_text[:6000],
        context_files=sorted(file_contents.keys()),
        raw_output=raw,
        tokens=p_tok,
        steps=p_steps,
    )

    # Step 2: Mandatory Context-Budget Gate & Bounded Decomposition
    gate: ContextGateResult = evaluate_and_gate_subtasks(
        subtasks=normalized_subtasks,
        file_contents=file_contents,
        safe_worker_tokens=policy.safe_worker_tokens,
    )
    gate_steps = [
        StepTrace(
            index=i,
            kind="gate",
            name=st.id,
            summary=(
                f"{st.id} [{st.role}] write={st.write_files} read={st.read_files} -> "
                f"{st.estimated_tokens:,} / {policy.safe_worker_tokens:,} safe tok"
            ),
            detail=st.instructions,
        )
        for i, st in enumerate(gate.subtasks, 1)
    ]
    if gate.status == "blocked" and gate.escalation_report:
        gate_steps.append(
            StepTrace(
                index=len(gate_steps) + 1,
                kind="gate",
                name="dispatch_blocked",
                summary="Escalated: exceeds safe worker context threshold",
                detail=gate.escalation_report,
                is_error=True,
            )
        )

    gate_span = AgentSpan(
        span_id="context_gate",
        stage="intake",
        title=f"01b · Context-Budget Gate ({'decomposed · ' if gate.decomposed else ''}{gate.status})",
        model=f"context-subagent (cap {policy.safe_worker_tokens:,} tok)",
        status="completed" if gate.status == "approved" else "failed",
        raw_output=gate.escalation_report or f"Approved {len(gate.subtasks)} scoped subtasks ({gate.total_estimated_tokens:,} est. tokens).",
        steps=gate_steps,
    )

    spans = [planner_span, gate_span]
    timeline = [
        TimelineEvent(
            state=TicketState.planned.value,
            message=f"Planner ({planner_model}) drafted {len(gate.subtasks)} scoped subtasks ({plan.complexity_tier} tier).",
            tokens=p_tok.total_tokens,
        )
    ]

    clarification = (
        plan.needs_clarification.strip()
        if plan.needs_clarification and plan.needs_clarification.strip()
        else None
    )

    static_prefix, prefix_hash = build_static_ticket_prefix(
        ast_index=ast_idx,
        ticket_id=ticket_id,
        title=plan.title.strip(),
        criteria=[c.strip() for c in plan.criteria],
        rules=policy.rules,
    )
    worker_label = (
        (policy.local_agent_cmd.split()[0] if policy.local_agent_cmd.strip() else "local-cli")
        if policy.worker_backend == "local_worktree_cli"
        else policy.builder_agent
    )
    proposal = build_budget_proposal(
        complexity_tier=plan.complexity_tier,
        subtasks=[s.model_dump() for s in gate.subtasks],
        prefix_hash=prefix_hash,
        prefix_tokens_est=max(1, len(static_prefix) // 4),
        worker_model=worker_label,
        review_model=policy.review_model if policy.enable_tier_review else None,
        checker_model=policy.checker_model,
        require_approval=policy.require_budget_approval,
    )
    bus = ComsBus(ticket_id)
    bus.write_json("00_proposal.json", proposal.model_dump())
    bus.write_json(
        "01_plan.json",
        {
            "ticket_id": ticket_id,
            "title": plan.title.strip(),
            "summary": plan.summary.strip(),
            "criteria": [c.strip() for c in plan.criteria],
            "complexity_tier": plan.complexity_tier,
            "ast_cache_hit": cache_hit,
            "head_sha": ast_idx.head_sha,
            "prefix_hash": prefix_hash,
            "parallel_waves": proposal.parallel_waves,
            "subtasks": [s.model_dump() for s in gate.subtasks],
        },
    )

    if gate.status != "approved":
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message="Context Gate blocked dispatch — task exceeds safe worker budget.",
            )
        )
        return Ticket(
            id=ticket_id,
            title=plan.title.strip(),
            summary=plan.summary.strip(),
            criteria=[c.strip() for c in plan.criteria],
            needs_clarification=clarification,
            complexity_tier=plan.complexity_tier,
            subtasks=[s.model_dump() for s in gate.subtasks],
            budget_proposal=proposal.model_dump(),
            prefix_hash=prefix_hash,
            plan_approved=False,
            failure_reason=gate.escalation_report,
            state=TicketState.planned,
            source=source,
            reply_to=reply_to,
            repo_url=effective_repo,
            auto_cook=auto_cook,
            sabotage_c3=sabotage_c3,
            tokens_used=p_tok.total_tokens,
            spans=spans,
            timeline=timeline,
        )

    # Step 3: Calibrated Pre-Work Decider (gemini-decision-1)
    dec_ok, _, dec_reason, dec_span = decide_plan_readiness(
        client=client,
        user_request=user_desc,
        sig_map=sig_map,
        plan=plan,
        gated_subtasks=gate.subtasks,
        threshold=policy.decider_threshold,
        decider_model=policy.checker_model,
    )
    spans.append(dec_span)
    total_tok = p_tok.total_tokens + dec_span.tokens.total_tokens

    plan_approved = dec_ok and not clarification
    if not dec_ok:
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message=dec_reason or "Pre-work Decider held back plan.",
            )
        )
    elif clarification:
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message=f"Paused before sandbox spawn — clarification needed: {clarification}",
            )
        )
    elif policy.require_budget_approval:
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message=f"Awaiting budget sign-off (${proposal.estimated_cost_usd:.4f} est · {len(proposal.parallel_waves)} DAG wave(s)). Choose Go or Go --auto.",
            )
        )
    else:
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message=f"Decider & Context Gate approved {len(gate.subtasks)} subtasks ({len(proposal.parallel_waves)} DAG wave(s)).",
            )
        )

    return Ticket(
        id=ticket_id,
        title=plan.title.strip(),
        summary=plan.summary.strip(),
        criteria=[c.strip() for c in plan.criteria],
        needs_clarification=clarification,
        complexity_tier=plan.complexity_tier,
        subtasks=[s.model_dump() for s in gate.subtasks],
        budget_proposal=proposal.model_dump(),
        prefix_hash=prefix_hash,
        plan_approved=plan_approved,
        failure_reason=dec_reason if not dec_ok else None,
        state=TicketState.planned,
        source=source,
        reply_to=reply_to,
        repo_url=effective_repo,
        auto_cook=auto_cook,
        sabotage_c3=sabotage_c3,
        tokens_used=total_tok,
        spans=spans,
        timeline=timeline,
    )
