# WO-2 build

Red:
```
ERROR tests/test_wo2_intake.py
ModuleNotFoundError: No module named 'app.intake'
1 error in 0.34s
```

Green:
```
.venv/bin/pytest -q
...............                                                          [100%]
15 passed, 1 warning in 0.62s
```

Smoke (1 real `gemini-4-hydrogen` call on SG Bill Splitter + PayNow QR + WhatsApp):
```json
{
  "id": "333e3d01",
  "title": "Add split_and_paynow for SG bills and PayNow",
  "summary": "Implement split_and_paynow in demo_lib.bill_splitter to split a Singapore bill with 10% service charge and 9% GST across contacts without losing cents to rounding, generating an EMVCo PayNow QR payload and a wa.me link for each person.",
  "criteria": [
    "Calling demo_lib.bill_splitter.split_and_paynow with a 10000-cent subtotal across 3 contacts uses calculate_sg_total to compute 11990 total cents and splits it so the sum of all per-person cent amounts equals exactly 11990.",
    "Each per-person result from demo_lib.bill_splitter.split_and_paynow contains an EMVCo PayNow QR payload string encoding that person's exact SGD amount (such as 39.97 or 39.96) and ending with the 4-character checksum returned by crc16_ccitt over the payload prefix.",
    "Each per-person result from demo_lib.bill_splitter.split_and_paynow contains a https://wa.me/ link generated via build_whatsapp_link for the corresponding contact's phone number."
  ],
  "tokens_used": 2580,
  "elapsed_s": 25.47
}
```

Gemini: `gemini-4-hydrogen` · `completed` · `2580` tokens · `25.47s`

Diff:
- Added `app/models.py`, `app/store.py`, `app/intake.py`, `app/prompts/ticket_writer.txt`, `tests/test_wo2_intake.py`, `work/WO-2.md`, `work/WO-2.build.md`
- Updated `main.py`, `static/index.html`, `NOTES.md`

Not done / unsure:
- Staging deploy & deployed verification happen next after local Verifier Subagent PASS.
