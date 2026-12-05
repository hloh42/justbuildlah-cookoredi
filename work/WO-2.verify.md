# WO-2 verify (local @ commit 6754ff3, branch staging, prev 8165177)

| # | Criterion | Command | Result (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 1 | `app/prompts/ticket_writer.txt` matches PRODUCT-VISION.md; `app/intake.py` calls `gemini-4-hydrogen` via `client.interactions.create` with inline base64 audio (or text), real repo context, `response_format` JSON schema, Pydantic 3-criteria validation + 1 retry | `.venv/bin/pytest -q tests/test_wo2_intake.py` + code inspection (`app/prompts/ticket_writer.txt`, `app/intake.py`) | `4 passed, 1 warning in 0.52s`; prompt matches vision, inline base64 audio + `response_format` + `TicketDraft` (min/max 3) + 1 retry verified | PASS |
| 2 | `POST /api/tickets` enforces `X-Passcode` (401), rejects >5 MB audio / >1,000 char text (413), audio in memory only, stores `planned` ticket in `app/store.py` (`threading.Lock`), logs tokens on timeline, supports `GET` and `PATCH /api/tickets/{id}` | `.venv/bin/pytest -q tests/test_wo2_intake.py` + code inspection (`main.py`, `app/store.py`) | `4 passed, 1 warning in 0.52s`; 401/413/in-memory audio/`threading.Lock`/timeline tokens/`GET`/`PATCH` all verified | PASS |
| 3 | Exactly ONE real `gemini-4-hydrogen` call succeeds on SG Bill Splitter + PayNow QR + WhatsApp order, returning 3 testable criteria & real `total_tokens` logged in `work/WO-2.build.md` and `NOTES.md` | Evidence inspection (`work/WO-2.build.md`, `NOTES.md`, `devlog/log.jsonl`, `app/intake.py`; not re-run to save credits) | Logged real call: `id=333e3d01`, 3 concrete criteria citing `calculate_sg_total`/`crc16_ccitt`/`build_whatsapp_link`, `tokens_used=2580`, `elapsed_s=25.47` (`NOTES.md` records API shapes; `2580` tokens in `work/WO-2.build.md` & `devlog/log.jsonl`) | PASS |
| 4 | `[deployed]` On `cook-oredi-staging`, `POST /api/tickets` returns 401 without passcode and 200 with `state=="planned"`, `len(criteria)==3`, `tokens_used>0` | Deferred to `--deployed` pass after staging deploy | n.a. (local pass) | DEFERRED |
| 5 | Guardrails hold: zero secrets, allowed models only, all WO-0 and WO-1 tests still pass | `.venv/bin/pytest -q` + `git grep` secret/model scans + `git diff 8165177..6754ff3 -- tests/` | `15 passed, 1 warning in 0.64s`; secret grep empty; `.env` untracked; forbidden models/APIs grep empty; earlier tests untouched | PASS |

Notes:
- Working tree at check time had only `M devlog/log.jsonl` (1 post-commit hook line for `6754ff3`) and untracked `1stDraft.svg` (unrelated user file).
- Scope & vision audit: no DB/accounts/WO-3/WO-4 creep (`#approve-btn` disabled for WO-3); Singlish + plain-English microcopy and plain-word errors preserved in `static/index.html`.

Guardrails: secrets ✓ · models ✓ · passcode ✓ · rate limit n.a. (WO-3) · vision/scope ✓
Verdict: PASS (local)


---

# WO-2 verify (deployed https://cook-oredi-staging-432615502002.asia-southeast1.run.app rev cook-oredi-staging-00003-766 @ commit 6754ff3)

| # | Criterion | Command | Result (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 4a | `POST $STAGING_URL/api/tickets` returns 401 without `X-Passcode` | `curl -X POST "$STAGING_URL/api/tickets" -F "text=test no passcode"` | `HTTP 401`, `{"detail":"Who you? Need passcode."}` | PASS |
| 4b | `POST $STAGING_URL/api/tickets` with valid `X-Passcode` + sample SG PayNow bill splitter text returns 200 with `state == "planned"`, `len(criteria) == 3`, `tokens_used > 0` | `curl -X POST "$STAGING_URL/api/tickets" -H "X-Passcode: <from .env>" -F "text=Add a split_and_paynow function to demo_lib.bill_splitter with 10% service charge, 9% GST, PayNow CRC16 payload, and wa.me links"` | `HTTP 200`, `id=a42ab8df`, `state="planned"`, `criteria_count=3` (referencing `calculate_sg_total`, `crc16_ccitt`, `build_whatsapp_link`), `tokens_used=2633` | PASS |
| 4c | `GET $STAGING_URL/api/tickets/{id}` returns the same ticket | `curl "$STAGING_URL/api/tickets/a42ab8df"` | `HTTP 200`, `GET_MATCHES_POST=True` (id, state, title, criteria, tokens_used identical) | PASS |
| 5 | Local suite & guardrails still green at `6754ff3` | `.venv/bin/pytest -q` + secret/model greps + `git diff 8165177 -- tests/test_wo0* tests/test_wo1*` | `15 passed, 1 warning in 0.62s`; secrets empty; `.env` untracked; forbidden models/APIs empty; earlier tests untouched | PASS |

Notes:
- Repo working tree during deployed check had `M devlog/log.jsonl` and untracked `1stDraft.svg`, `work/WO-2.deploy.md`, `work/WO-2.verify.md` (no code/test modifications).
- Passcode was read from `.env` in shell without printing.

Guardrails: secrets ✓ · models ✓ · passcode ✓ · rate limit n.a. (WO-3) · vision/scope ✓
Verdict: PASS (deployed)
