# WO-2: Voice to Ticket   timebox 13:05–13:30

Goal: Turn a spoken voice note (hold-to-talk or uploaded audio) or text/sample order into a structured ticket with **exactly 3 testable acceptance criteria** via `gemini-4-hydrogen` (enriched with real `cook-oredi-demo-target` code context), enforce passcode and size limits, and display the ticket card + tokens on the web page.

Criteria:
 1. [local] `app/prompts/ticket_writer.txt` matches PRODUCT-VISION.md, and `app/intake.py` calls `gemini-4-hydrogen` via `client.interactions.create` with inline base64 audio (or text), real repo context, and `response_format` JSON schema, validating exactly 3 criteria with Pydantic (retrying once on invalid JSON). → proof: `.venv/bin/pytest -q tests/test_wo2_intake.py` (mocked Gemini)
 2. [local] `POST /api/tickets` enforces `X-Passcode` (401), rejects audio > 5 MB or text > 1,000 chars (413), keeps audio in memory only, stores the ticket in `app/store.py` (`threading.Lock`) with state `planned`, logs token usage on the timeline, and supports `GET /api/tickets/{id}` and `PATCH /api/tickets/{id}` ("Change order"). → proof: `.venv/bin/pytest -q tests/test_wo2_intake.py`
 3. [local] Exactly ONE real `gemini-4-hydrogen` call succeeds on a real order for `cook-oredi-demo-target` (SG Bill Splitter + PayNow QR + WhatsApp links), returning 3 testable criteria and real `total_tokens` logged in `work/WO-2.build.md` and `NOTES.md`. → proof: one-shot smoke call output in `work/WO-2.build.md`
 4. [deployed] On `cook-oredi-staging`, `POST $STAGING_URL/api/tickets` returns 401 without `X-Passcode`, and with valid `X-Passcode` + sample text returns 200 with `state == "planned"`, `len(criteria) == 3`, and `tokens_used > 0`. → proof: `curl` commands against `$STAGING_URL`
 5. [local] Guardrails hold: zero secrets, allowed models only, all WO-0 and WO-1 tests still pass (`pytest -q`). → proof: `.venv/bin/pytest -q` + secret/model greps

Files:
- `app/models.py` (Ticket, TicketState enum including `failed`, `waiting_for_pr_merge`, `completed`, TicketDraft, TimelineEvent, CriterionScore)
- `app/store.py` (in-memory `TICKETS` dict behind `threading.Lock` + rate-limit helper ready for WO-3)
- `app/prompts/ticket_writer.txt`
- `app/intake.py` (`load_repo_context`, `intake(audio_bytes, mime, text, source, reply_to)`)
- `main.py` (add `POST /api/tickets`, `GET /api/tickets/{id}`, `PATCH /api/tickets/{id}`)
- `static/index.html` (wire hold-to-talk MediaRecorder, audio upload, "Try a sample order" SG PayNow bill splitter, text submit, ticket card with "Uncle repeat your order:" + editable criteria + tokens)
- `tests/test_wo2_intake.py`
- `NOTES.md` (record verified `response_format` and inline audio shape)

Read first:
- EXPERTISE §E1, §E2, §E5, §E10, §E12
- Gemini Docs MCP: `file-input-methods.md`, `audio.md`, `file-search.md` (`response_format`)

Cut line:
- If browser `MediaRecorder` codec edge cases arise on iOS, audio file upload + text + "Try a sample order" still satisfy the intake contract.

Out of scope:
- Triggering `antigravity-preview-09-2026` builder & polling (WO-3)
- `gemini-decision-1` checker & GitHub PR accept (WO-4)
