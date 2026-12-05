"""Read-only recorded demo runs with full Glass-Box AgentSpans (context, models, tool calls, tokens)."""
from __future__ import annotations

from app.models import (
    AgentSpan,
    CriterionScore,
    StepTrace,
    Ticket,
    TicketState,
    TimelineEvent,
    TokenBreakdown,
)


def get_recorded_demos() -> list[Ticket]:
    pass_diff = (
        "diff --git a/demo_lib/bill_splitter.py b/demo_lib/bill_splitter.py\n"
        "--- a/demo_lib/bill_splitter.py\n"
        "+++ b/demo_lib/bill_splitter.py\n"
        "@@ -30,0 +31,24 @@\n"
        "+def split_and_paynow(subtotal_cents, contacts, paynow_target, reference='Dinner'):\n"
        "+    total = calculate_sg_total(subtotal_cents)\n"
        "+    base, rem = divmod(total, len(contacts))\n"
        "+    results = []\n"
        "+    for idx, c in enumerate(contacts):\n"
        "+        cents = base + (1 if idx < rem else 0)\n"
        "+        sgd = f'{cents / 100:.2f}'\n"
        "+        prefix = f'00020101021226370009SG.PAYNOW010100211{paynow_target}53037025405{sgd}5802SG62100106{reference}6304'\n"
        "+        payload = prefix + crc16_ccitt(prefix)\n"
        "+        msg = f'Hi {c[\"name\"]}, your share for {reference} is S${sgd}. PayNow: {paynow_target}'\n"
        "+        results.append({'name': c['name'], 'cents': cents, 'paynow_qr': payload, 'whatsapp_url': build_whatsapp_link(c['phone'], msg)})\n"
        "+    return results\n"
    )

    pass_spans = [
        AgentSpan(
            span_id="intake",
            stage="intake",
            title="01 · Ticket Writer (Spec Intake)",
            model="gemini-4-hydrogen",
            status="completed",
            interaction_id="v1_demo_intake_pass",
            elapsed_s=4.2,
            system_prompt="You turn a short spoken request from a software builder into a ticket with 3 checkable acceptance criteria.",
            context_preview=(
                "Spoken request attached (audio/webm, 42,180 bytes).\n"
                "Product focus: Singapore group bill splitter with customized PayNow QR payloads and WhatsApp links.\n"
                "Repository: https://github.com/hloh42/cook-oredi-demo-target\n\n"
                "### demo_lib/bill_splitter.py\n"
                "def calculate_sg_total(subtotal_cents, service_charge=True, gst=True): ...\n"
                "def crc16_ccitt(payload: str) -> str: ...\n"
                "def build_whatsapp_link(phone: str, message: str) -> str: ..."
            ),
            context_files=["demo_lib/bill_splitter.py", "demo_lib/text.py"],
            raw_output='{"title":"Split SG dinner bill with PayNow & WhatsApp","criteria":["..."]}',
            tokens=TokenBreakdown(
                input_tokens=1890,
                output_tokens=210,
                thought_tokens=310,
                total_tokens=2410,
                estimated_usd=0.00482,
            ),
            steps=[
                StepTrace(
                    index=1,
                    kind="thought",
                    name="thought",
                    summary="Mapping spoken order to existing helpers calculate_sg_total, crc16_ccitt, and build_whatsapp_link.",
                    detail="Speaker asked for exact cent splitting with 10% service charge + 9% GST, per-person PayNow QR string, and pre-filled WhatsApp links.",
                )
            ],
        ),
        AgentSpan(
            span_id="builder_1",
            stage="builder",
            title="02 · Managed Builder (Attempt 1 · cap 50,000 tok)",
            model="antigravity-preview-09-2026",
            status="completed",
            interaction_id="v1_demo_builder_pass",
            environment_id="env_25bf2d325a59",
            elapsed_s=78.1,
            system_prompt="Work in TDD order inside /workspace/repo: write tests/test_ticket_demo-pass.py first, confirm RED, implement smallest code, confirm GREEN.",
            context_preview="Ticket demo-pass: Split SG dinner bill with PayNow & WhatsApp.\nRepo mounted at /workspace/repo via environment.sources.",
            context_files=["https://github.com/hloh42/cook-oredi-demo-target"],
            raw_output='{"summary":"Added split_and_paynow with cent-exact remainder distribution","red_then_green":true,"test_exit_code":0}',
            tokens=TokenBreakdown(
                input_tokens=24100,
                output_tokens=3420,
                thought_tokens=6890,
                cached_tokens=52800,
                tool_use_tokens=4590,
                total_tokens=91800,
                estimated_usd=0.3213,
            ),
            steps=[
                StepTrace(
                    index=1,
                    kind="thought",
                    name="thought",
                    summary="Inspecting /workspace/repo/demo_lib/bill_splitter.py before authoring failing tests.",
                    detail="Checking existing signatures for calculate_sg_total, crc16_ccitt, and build_whatsapp_link.",
                ),
                StepTrace(
                    index=2,
                    kind="tool_call",
                    name="read_file",
                    summary="read_file: /workspace/repo/demo_lib/bill_splitter.py",
                    detail='{"path": "/workspace/repo/demo_lib/bill_splitter.py"}',
                ),
                StepTrace(
                    index=3,
                    kind="tool_call",
                    name="write_file",
                    summary="write_file: /workspace/repo/tests/test_ticket_demo-pass.py",
                    detail='{"path": "/workspace/repo/tests/test_ticket_demo-pass.py", "lines": 38}',
                ),
                StepTrace(
                    index=4,
                    kind="tool_call",
                    name="bash",
                    summary="bash: pytest -q tests/test_ticket_demo-pass.py",
                    detail='{"command": "pytest -q tests/test_ticket_demo-pass.py"}',
                ),
                StepTrace(
                    index=5,
                    kind="tool_result",
                    name="bash",
                    summary="bash -> ImportError: cannot import name 'split_and_paynow' (RED confirmed)",
                    detail="ImportError: cannot import name 'split_and_paynow' from 'demo_lib.bill_splitter'\n1 error in 0.04s",
                    is_error=True,
                ),
                StepTrace(
                    index=6,
                    kind="tool_call",
                    name="edit_file",
                    summary="edit_file: /workspace/repo/demo_lib/bill_splitter.py (+24 lines)",
                    detail=pass_diff,
                ),
                StepTrace(
                    index=7,
                    kind="tool_call",
                    name="bash",
                    summary="bash: pytest -q",
                    detail='{"command": "pytest -q"}',
                ),
                StepTrace(
                    index=8,
                    kind="tool_result",
                    name="bash",
                    summary="bash -> 11 passed in 0.03s (GREEN confirmed)",
                    detail="...........\n11 passed in 0.03s",
                    is_error=False,
                ),
            ],
        ),
        AgentSpan(
            span_id="holdout_qa",
            stage="holdout_qa",
            title="03 · Hidden Holdout QA Spec",
            model="gemini-4-hydrogen",
            status="completed",
            interaction_id="v1_demo_holdout_pass",
            elapsed_s=3.1,
            system_prompt="Independent Holdout QA Engineer: never sees builder impl body or builder tests; writes edge-case pytest from criteria + public signatures.",
            context_preview="File: demo_lib/bill_splitter.py\n  def split_and_paynow(subtotal_cents, contacts, paynow_target, reference='Dinner'):",
            raw_output="def test_holdout_sum_exact(): ...",
            tokens=TokenBreakdown(input_tokens=620, output_tokens=290, thought_tokens=180, total_tokens=1090, estimated_usd=0.00218),
            steps=[
                StepTrace(
                    index=1,
                    kind="thought",
                    name="thought",
                    summary="Generating blind edge-case assertions for 3-way remainder cents and CRC-16 suffix length.",
                )
            ],
        ),
        AgentSpan(
            span_id="verifier_1",
            stage="verifier",
            title="04 · Sandbox Replay & Static Gates (Attempt 1)",
            model="python + git + pytest -q",
            status="completed",
            elapsed_s=1.4,
            system_prompt="Deterministic Python harness: anti-gaming test lock, secret/skip scan, Red->Green patch split, isolated env pytest replay.",
            context_preview=pass_diff,
            context_files=["https://github.com/hloh42/cook-oredi-demo-target"],
            raw_output="...........\n11 passed in 0.03s\n\n=== HIDDEN HOLDOUT SUITE ===\n...\n3 passed in 0.02s",
            steps=[
                StepTrace(index=1, kind="gate", name="static_audit", summary="static_audit -> clean (no secrets, no pytest.skip/xfail)"),
                StepTrace(index=2, kind="local_cmd", name="git clone", summary="git clone --depth 1 ... -> exit 0 (610ms)", duration_ms=610),
                StepTrace(index=3, kind="local_cmd", name="pytest (red-check on HEAD)", summary="pytest tests/test_ticket_demo-pass.py on HEAD -> expected FAIL exit 2 (real red) (140ms)", duration_ms=140),
                StepTrace(index=4, kind="local_cmd", name="git apply", summary="git apply change.patch -> exit 0 (18ms)", duration_ms=18),
                StepTrace(index=5, kind="local_cmd", name="pytest (green-check)", summary="pytest -q -> exit 0 (11 passed, 95ms)", duration_ms=95),
                StepTrace(index=6, kind="local_cmd", name="pytest (hidden holdout)", summary="pytest tests/test_holdout_hidden.py -> exit 0 (3 passed, 82ms)", duration_ms=82),
            ],
        ),
        AgentSpan(
            span_id="checker_1",
            stage="checker",
            title="05 · Independent Checker (Attempt 1)",
            model="gemini-decision-1",
            status="completed",
            elapsed_s=1.88,
            system_prompt="Answer yes only if the diff implements the criterion AND a test exercises it AND that test passed. Builder summary is withheld.",
            context_preview=f"=== CODE DIFF ===\n{pass_diff}\n=== INDEPENDENT PYTEST OUTPUT ===\n11 passed in 0.03s",
            raw_output='[{"index":1,"prob":0.96},{"index":2,"prob":0.94},{"index":3,"prob":0.93}]',
            tokens=TokenBreakdown(input_tokens=840, output_tokens=0, total_tokens=840, estimated_usd=0.00042),
            steps=[
                StepTrace(index=1, kind="gate", name="criterion_1_noul", summary="C1: P(yes)=96% (bar 80%) -> PASS"),
                StepTrace(index=2, kind="gate", name="criterion_2_noul", summary="C2: P(yes)=94% (bar 80%) -> PASS"),
                StepTrace(index=3, kind="gate", name="criterion_3_noul", summary="C3: P(yes)=93% (bar 80%) -> PASS"),
            ],
        ),
    ]

    pass_demo = Ticket(
        id="demo-pass",
        title="Split SG dinner bill with PayNow & WhatsApp",
        summary="Splits a Singapore group bill with 10% service charge + 9% GST without losing a cent, builds a customized PayNow QR payload per person, and returns ready-to-tap WhatsApp links.",
        criteria=[
            "Splits a $100 bill with 10% service charge and 9% GST across 3 people so shares sum to the exact $119.90 total without losing a cent.",
            "Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.",
            "Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.",
        ],
        state=TicketState.passed,
        complexity_tier="standard",
        plan_approved=True,
        subtask_index=1,
        subtasks=[
            {
                "id": "st1_tests",
                "role": "test_author",
                "title": "Write failing pytest suite",
                "instructions": "Write tests covering exact cent split, PayNow CRC16, and WhatsApp links.",
                "read_files": ["demo_lib/bill_splitter.py"],
                "write_files": ["tests/test_ticket_demo-pass.py"],
                "estimated_tokens": 5940,
            },
            {
                "id": "st2_impl",
                "role": "module_impl",
                "title": "Implement split_and_paynow",
                "instructions": "Implement split_and_paynow in demo_lib/bill_splitter.py.",
                "read_files": ["demo_lib/bill_splitter.py"],
                "write_files": ["demo_lib/bill_splitter.py"],
                "estimated_tokens": 6940,
            },
        ],
        attempt=1,
        elapsed_s=84.2,
        tokens_used=96140,
        test_command="pytest -q",
        test_exit_code=0,
        test_output="...........\n11 passed in 0.03s\n\n=== HIDDEN HOLDOUT SUITE ===\n...\n3 passed in 0.02s",
        red_then_green=True,
        holdout_passed=True,
        diff=pass_diff,
        scores=[
            CriterionScore(index=1, criterion="Splits a $100 bill with 10% service charge and 9% GST across 3 people without losing a cent.", prob=0.96, confidence=0.96, passed=True),
            CriterionScore(index=2, criterion="Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.", prob=0.94, confidence=0.94, passed=True),
            CriterionScore(index=3, criterion="Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.", prob=0.93, confidence=0.93, passed=True),
        ],
        spans=pass_spans,
        timeline=[
            TimelineEvent(at="13:40:01 UTC", state="planned", message="Voice note turned into 3 plain-English behavioral criteria.", tokens=2410),
            TimelineEvent(at="13:40:02 UTC", state="building", message="Auto-cook started in remote sandbox (Attempt 1)."),
            TimelineEvent(at="13:41:24 UTC", state="checking", message="Independent git apply + pytest (11 passed) + holdout + gemini-decision-1 check.", tokens=91800),
            TimelineEvent(at="13:41:25 UTC", state="passed", message="Cook oredi! Confirm plus chop ✅ All criteria >= 80%."),
        ],
        recorded_demo=True,
    )

    fail_spans = [
        pass_spans[0].model_copy(update={"interaction_id": "v1_demo_intake_fail"}),
        AgentSpan(
            span_id="builder_1",
            stage="builder",
            title="02 · Managed Builder (Attempt 1 · Sabotage C3)",
            model="antigravity-preview-09-2026",
            status="completed",
            interaction_id="v1_demo_builder_fail",
            environment_id="env_91ac440012ef",
            elapsed_s=73.0,
            system_prompt="Work in TDD order inside /workspace/repo. [Checker test injected: skip criterion 3]",
            context_preview="Ticket demo-fail: Checker Test: Split SG bill (Sabotage C3). Checker test: skip criterion 3.",
            context_files=["https://github.com/hloh42/cook-oredi-demo-target"],
            tokens=TokenBreakdown(input_tokens=21400, output_tokens=2900, thought_tokens=5100, cached_tokens=46200, tool_use_tokens=3450, total_tokens=79050, estimated_usd=0.27668),
            steps=[
                StepTrace(index=1, kind="tool_call", name="write_file", summary="write_file: /workspace/repo/tests/test_ticket_demo-fail.py (omits WhatsApp assertion)"),
                StepTrace(index=2, kind="tool_call", name="edit_file", summary="edit_file: /workspace/repo/demo_lib/bill_splitter.py (omits whatsapp_url key)"),
                StepTrace(index=3, kind="tool_call", name="bash", summary="bash: pytest -q"),
                StepTrace(index=4, kind="tool_result", name="bash", summary="bash -> 10 passed in 0.02s (builder's own tests pass despite missing C3!)"),
            ],
        ),
        AgentSpan(
            span_id="verifier_1",
            stage="verifier",
            title="04 · Sandbox Replay & Static Gates (Attempt 1)",
            model="python + git + pytest -q",
            status="completed",
            elapsed_s=1.2,
            raw_output="..........\n10 passed in 0.02s",
            steps=[
                StepTrace(index=1, kind="gate", name="static_audit", summary="static_audit -> clean"),
                StepTrace(index=2, kind="local_cmd", name="pytest (green-check)", summary="pytest -q -> exit 0 (10 passed, 88ms)", duration_ms=88),
            ],
        ),
        AgentSpan(
            span_id="checker_1",
            stage="checker",
            title="05 · Independent Checker (Attempt 1)",
            model="gemini-decision-1",
            status="failed",
            elapsed_s=1.88,
            system_prompt="Answer yes only if the diff implements the criterion AND a test exercises it AND that test passed.",
            context_preview="=== CODE DIFF ===\n(split_and_paynow returns cents & paynow_qr only — no build_whatsapp_link call)\n=== INDEPENDENT PYTEST OUTPUT ===\n10 passed in 0.02s",
            tokens=TokenBreakdown(input_tokens=780, output_tokens=0, total_tokens=780, estimated_usd=0.00039),
            steps=[
                StepTrace(index=1, kind="gate", name="criterion_1_noul", summary="C1: P(yes)=95% (bar 80%) -> PASS"),
                StepTrace(index=2, kind="gate", name="criterion_2_noul", summary="C2: P(yes)=91% (bar 80%) -> PASS"),
                StepTrace(index=3, kind="gate", name="criterion_3_noul", summary="C3: P(yes)=11% (bar 80%) -> FAIL (missing WhatsApp link)", is_error=True),
            ],
        ),
    ]

    fail_demo = Ticket(
        id="demo-fail",
        title="Checker Test: Split SG bill (Sabotage C3)",
        summary="Intentional checker test where the builder skipped WhatsApp links (Criterion 3) to prove Auntie refuses incomplete work even when unit tests pass.",
        criteria=[
            "Splits a $100 bill with 10% service charge and 9% GST across 3 people so shares sum to the exact $119.90 total without losing a cent.",
            "Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.",
            "Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.",
        ],
        state=TicketState.failed,
        sabotage_c3=True,
        attempt=1,
        elapsed_s=76.5,
        tokens_used=82240,
        test_command="pytest -q",
        test_exit_code=0,
        test_output="..........\n10 passed in 0.02s",
        red_then_green=True,
        failure_reason="Alamak, not cooked yet. Criterion 3 only 11%.",
        scores=[
            CriterionScore(index=1, criterion="Splits a $100 bill with 10% service charge and 9% GST across 3 people without losing a cent.", prob=0.95, confidence=0.95, passed=True),
            CriterionScore(index=2, criterion="Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.", prob=0.91, confidence=0.91, passed=True),
            CriterionScore(index=3, criterion="Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.", prob=0.11, confidence=0.89, passed=False),
        ],
        spans=fail_spans,
        timeline=[
            TimelineEvent(at="13:43:00 UTC", state="planned", message="Checker test order created (Sabotage C3 enabled).", tokens=2410),
            TimelineEvent(at="13:43:01 UTC", state="building", message="Auto-cook started in remote sandbox (Attempt 1)."),
            TimelineEvent(at="13:44:16 UTC", state="checking", message="Independent pytest passed (10 passed), handing diff to Auntie.", tokens=79050),
            TimelineEvent(at="13:44:17 UTC", state="failed", message="Alamak, not cooked yet. Criterion 3 only 11%. Never left the kitchen; nothing applied."),
        ],
        recorded_demo=True,
    )

    return [pass_demo, fail_demo]
