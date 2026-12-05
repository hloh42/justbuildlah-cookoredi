"""Read-only recorded demo runs so judges can inspect PASS & FAIL cards without a passcode."""
from __future__ import annotations

from app.models import CriterionScore, Ticket, TicketState, TimelineEvent


def get_recorded_demos() -> list[Ticket]:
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
        attempt=1,
        elapsed_s=84.2,
        tokens_used=94210,
        test_command="pytest -q",
        test_exit_code=0,
        test_output="...........\n11 passed in 0.03s",
        red_then_green=True,
        diff=(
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
        ),
        scores=[
            CriterionScore(index=1, criterion="Splits a $100 bill with 10% service charge and 9% GST across 3 people without losing a cent.", prob=0.96, confidence=0.96, passed=True),
            CriterionScore(index=2, criterion="Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.", prob=0.94, confidence=0.94, passed=True),
            CriterionScore(index=3, criterion="Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.", prob=0.93, confidence=0.93, passed=True),
        ],
        timeline=[
            TimelineEvent(at="13:40:01 UTC", state="planned", message="Voice note turned into 3 plain-English behavioral criteria.", tokens=2410),
            TimelineEvent(at="13:40:02 UTC", state="building", message="Auto-cook started in remote sandbox (Attempt 1)."),
            TimelineEvent(at="13:41:24 UTC", state="checking", message="Independent git apply + pytest (11 passed) + gemini-decision-1 check.", tokens=91800),
            TimelineEvent(at="13:41:25 UTC", state="passed", message="Cook oredi! Confirm plus chop ✅ All criteria >= 80%."),
        ],
        recorded_demo=True,
    )

    fail_demo = Ticket(
        id="demo-fail",
        title="Checker Test: Split SG bill (Sabotage C3)",
        summary="Intentional checker test where the builder skipped WhatsApp links (Criterion 3) to prove Auntie refuses incomplete work.",
        criteria=[
            "Splits a $100 bill with 10% service charge and 9% GST across 3 people so shares sum to the exact $119.90 total without losing a cent.",
            "Generates a valid customized PayNow QR payload encoding each person's exact SGD amount with a valid CRC-16 checksum.",
            "Creates a ready-to-tap WhatsApp link for each contact pre-filled with their SGD share.",
        ],
        state=TicketState.failed,
        sabotage_c3=True,
        attempt=1,
        elapsed_s=76.5,
        tokens_used=81400,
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
        timeline=[
            TimelineEvent(at="13:43:00 UTC", state="planned", message="Checker test order created (Sabotage C3 enabled).", tokens=2350),
            TimelineEvent(at="13:43:01 UTC", state="building", message="Auto-cook started in remote sandbox (Attempt 1)."),
            TimelineEvent(at="13:44:16 UTC", state="checking", message="Independent pytest passed (10 passed), handing diff to Auntie.", tokens=79050),
            TimelineEvent(at="13:44:17 UTC", state="failed", message="Alamak, not cooked yet. Criterion 3 only 11%. Never left the kitchen; nothing applied."),
        ],
        recorded_demo=True,
    )

    return [pass_demo, fail_demo]
