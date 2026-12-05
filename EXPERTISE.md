# Expertise: what an agent must know to build Cook Oredi today

Each role's workflow says which sections to load. Items marked **VERIFY** come from the Gemini skill but have not been run here yet. Confirm them in the named doc page (through the gemini docs MCP: `gemini_search_docs` / `gemini_get_doc`) before relying on them, and record what you found in `NOTES.md`.

## E1. Gemini client (all Gemini code)

```python
import os
from google import genai
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options={"api_version": "v1beta"})
```
- SDK `google-genai>=3.5.0`. Use the Interactions API (`client.interactions.create/get`). Never use `generate_content`, `google-generativeai`, or the models `gemini-2.x`/`1.5`.
- v1beta is needed for managed agents and `client.decisions`. Using one v1beta client everywhere is fine.
- Every response has `.id`, `.status` and `.output_text`. Log `.usage` (and `usage.total_tokens`) on every call, and keep it on the ticket's timeline.
- Interactions are stored by default (needed for `background=True`). Don't set `store=False` on agent calls.
- `tools`, `system_instruction` and `generation_config` apply to one interaction only, so re-send them on every turn.
- Errors: on 429 or 5xx, retry 3 times with backoff (1 s, 4 s, 10 s), then surface the error on the card. Never loop forever.

## E2. Audio in, structured ticket out (ticket-writer)

- Docs: `docs/audio.md`, `docs/file-input-methods.md`, `docs/structured-output.md`.
- **VERIFY:** the exact input shape for inline audio. The skill's data model says content blocks are `{"type": "audio", "data": <base64>, "mime_type": "audio/webm"}` next to `{"type": "text", "text": ...}`.
- **VERIFY:** the structured-output parameter name on `interactions.create` (the skill mentions `response_format`). Use a JSON schema for `{title, summary, criteria[3], needs_clarification?}`, and validate it with pydantic. If it's invalid, retry once, then show the error.
- Browser recordings come as `audio/webm;codecs=opus` (Chrome, Android) or `audio/mp4` (iOS Safari). Send the blob's real mime type; don't hard-code it.
- Keep voice notes under 60 s and refuse larger uploads with 413.

## E3. Managed builder (the Antigravity agent)

Docs: `docs/managed-agents-quickstart.md`, `docs/antigravity-agent.md`, `docs/agent-environment.md`, `docs/background-execution.md`.

```python
it = client.interactions.create(agent="antigravity-preview-09-2026", input=task_text,
                                environment="remote", background=True)
while it.status in ("queued", "in_progress"):
    time.sleep(5); it = client.interactions.get(it.id)
# final statuses: completed | failed | cancelled | incomplete | requires_action
```
- The sandbox is a Google-hosted Linux box with bash/python/node, files, web access and Google Search. Files persist across interactions in the same environment (`it.environment_id`).
- Default model `gemini-4-hydrogen`. Keep it; don't switch to carbon. The model is fixed when a custom agent is created.
- **Token cap:** `max_total_tokens` (the docs' sample uses 50000). **VERIFY** where it goes (top level or `agent_config`). When it's hit, status becomes `incomplete`; show that as FAIL with the reason "token cap".
- Inputs are text and image only, so the builder gets the criteria as text.
- **VERIFY:** whether the sandbox can `git clone` a public GitHub repo (network allowlist; see agent-environment). If not, pass the repo files inline in the task, or use the environment `sources` option. Decide this in WO-0.
- Runs take minutes. Never block a web request on one: start it, store `it.id`, and let the page poll.
- The output must be JSON only. Parse it robustly: strip code fences and take the first `{` to the last `}`. If it doesn't parse, FAIL with the raw text kept as evidence.
- Pricing is pay-as-you-go: model tokens plus tool use. The docs give no numbers, so log tokens per run and check billing at lunch.

## E4. Checker (the Decisions API)

Docs: `docs/decisions-api.md`, `docs/models/gemini-decision-1.md`.

```python
r = client.decisions.create(model="gemini-decision-1", input=evidence_text,
    questions={f"c{i}": {"type": "noul", "instructions": f"Is this criterion fully met: {c}? ..."} for i, c in enumerate(criteria, 1)})
p = r.answers["c1"].noul          # probability of yes, 0..1
conf = r.answers["c1"].confidence
```
- Up to 1,000 questions over one shared input, in one pass, with 0 output tokens, so it's cheap.
- **VERIFY:** how input text is passed when it's long (a diff plus test output). If the diff is huge, keep only the changed hunks plus the test summary.
- The PASS rule lives in Python, never in a prompt: `exit_code == 0 and all(p >= 0.80)`.

## E5. Web app (FastAPI and one HTML page)

- `main.py`: FastAPI. Use `StaticFiles` for `/static`, with `/` serving `index.html`.
- Endpoints: `GET /healthz`, `POST /api/tickets`, `GET /api/tickets/{id}`, `POST /api/tickets/{id}/run|accept|reject`.
- The google-genai calls are blocking, so call them in `asyncio.to_thread(...)` or a background thread. Never block the event loop for minutes.
- **State:** `TICKETS: dict[str, Ticket]` behind a `threading.Lock`. This is only safe with Cloud Run `--max-instances 1`.
- **Passcode:** a FastAPI dependency comparing the `X-Passcode` header with `os.environ["APP_PASSCODE"]` using `hmac.compare_digest`. It returns 401.
- **Rate limit:** a `deque` of run start times; refuse with 429 when more than 10 runs started in 3600 s or one is running.
- **Page:**
  - a hold-to-talk button (`pointerdown` → `MediaRecorder.start()`, `pointerup` → `stop()`);
  - a text fallback;
  - the passcode kept in `localStorage`;
  - poll `GET /api/tickets/{id}` every 3 s while the status is building or checking;
  - a dark card layout, large type and thumb-sized buttons, with all text readable on a phone.
- Tests use `pytest` with `fastapi.testclient.TestClient`. Mock `client.interactions` and `client.decisions`, so tests never spend credits.

## E6. Cloud Run deploy

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}
```
```sh
printf %s "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
printf %s "<passcode>"      | gcloud secrets create app-passcode   --data-file=-
PN=$(gcloud projects describe "$(gcloud config get-value project)" --format='value(projectNumber)')
for s in gemini-api-key app-passcode; do gcloud secrets add-iam-policy-binding $s \
  --member="serviceAccount:${PN}-compute@developer.gserviceaccount.com" --role=roles/secretmanager.secretAccessor; done
gcloud run deploy cook-oredi --source . --region asia-southeast1 --allow-unauthenticated \
  --max-instances 1 --min-instances 1 --no-cpu-throttling --timeout 900 \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest,APP_PASSCODE=app-passcode:latest --quiet
```
- **CPU gotcha:** by default Cloud Run gives CPU only while a request is open, so a background thread polling the agent after the response is sent gets starved. Use `--no-cpu-throttling` (CPU always on for the single warm instance), **and** do request-driven polling too: each `GET /api/tickets/{id}` calls `interactions.get` when the ticket is building or checking.
- **Redeploys wipe memory:** a new revision starts with no tickets. Never deploy during a recording or judging, and freeze at 14:45.
- `--source .` builds with Cloud Build. The first deploy creates an Artifact Registry repo; `--quiet` accepts that. A deploy takes about 2–4 min.
- Add a `.gcloudignore` excluding `.env`, `devlog/clips`, `devlog/video`, `.git` and `__pycache__`.
- Logs: `gcloud run services logs read cook-oredi --region asia-southeast1 --limit 50`.
- Rollback: `gcloud run revisions list --service cook-oredi --region asia-southeast1`, then `gcloud run services update-traffic cook-oredi --region asia-southeast1 --to-revisions <previous>=100`.

## E7. GitHub and publishing

- Demo target: `gh repo create cook-oredi-demo-target --public --source . --push`, run from its folder.
- Main repo: `hloh42/justbuildlah-cookoredi`, remote `origin`, branch `main`. It is **already public**: every push is published at once.
- **Secret scan on every push:** `.git/hooks/pre-push` runs it automatically on each pushed commit and blocks the push on a hit (it prints file and line, never the secret). By hand: `git grep -nE 'AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,}'` and `git log -p | grep -nE 'AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,}'` (Gemini keys come in two formats: `AIza…` and the newer `AQ.…`) must both be empty. `.env` must never appear in `git log --all -- .env`.
- Licence: an Apache-2.0 `LICENSE` file at the root.

## E8. Evidence and the build log (every role)

- Evidence files live in `work/`: `WO-n.md` (the work order), `WO-n.build.md`, `WO-n.verify.md`, `WO-n.deploy.md`. Each holds commands actually run, with their real output (trimmed). No claims without output.
- devlog (already installed as `devlog`):
  - `devlog d "…"` for a decision;
  - `devlog problem "…"` and `devlog fix "…"`;
  - `devlog metric "…"`;
  - `devlog shot --window <label>` after a visible change;
  - `devlog rec start <label>` / `devlog rec stop` for runs.
  - Commits are logged automatically.

## E10. Intake doors (one contract, many doors)

- One function, `intake(audio_bytes, mime, source, reply_to) -> Ticket`, called by every door. Store `source` (`web` or `telegram`) and `reply_to` (a web ticket id, or a Telegram `chat_id`) on the ticket. A `notify(ticket)` function sends each state change back through the ticket's own door.
- **Web door:**
  - Hold-to-talk sends `multipart/form-data` with the blob and its real mime type.
  - An `<input type="file" accept="audio/*">` covers voice memos from any app.
  - Both go to `POST /api/tickets`.
- **Telegram door (WO-2b, Bot API over HTTPS, no extra library needed; `httpx` is enough):**
  - The token from BotFather goes into Secret Manager as `telegram-bot-token`. Make a random `telegram-webhook-secret`.
  - Register: `POST https://api.telegram.org/bot<TOKEN>/setWebhook` with `url=<RUN_URL>/telegram/webhook` and `secret_token=<secret>`.
  - The webhook must reject a request whose `X-Telegram-Bot-Api-Secret-Token` header doesn't match, with 401. It returns 200 quickly and does the Gemini work in the background.
  - Voice: `message.voice.file_id` → `getFile` → download `https://api.telegram.org/file/bot<TOKEN>/<file_path>`. Its mime type is `audio/ogg`. `message.audio` is a music file, and `message.text` gives a text ticket.
  - Gates: reply with `sendMessage` + `reply_markup={"inline_keyboard": [[{"text": "Approve", "callback_data": "ap:<id>"}]]}`. `callback_data` is at most 64 bytes. Handle `callback_query`, call `answerCallbackQuery`, then update the message with `editMessageText`.
  - Only the owner's chat may spend credits. Set an `OWNER_CHAT_ID` env var; any other chat gets a polite refusal.

## E11. Sandboxes (managed-agent environments)

- **One fresh sandbox per ticket** (`environment="remote"` on the first build call). This keeps tickets isolated and evidence clean. Store `environment_id` on the ticket.
- **Send back to the kitchen (stretch):** after a FAIL, one retry may reuse the same sandbox, with the checker's failing criteria as feedback (`previous_interaction_id` plus the same environment). That saves cloning time. **VERIFY** the exact parameters in `docs/agent-environment.md`.
- **Parallel sandboxes:** controlled by the `MAX_PARALLEL` env var. Default 1; at most 2 today. Each one costs tokens.
- **VERIFY in `docs/agent-environment.md`:** how long a sandbox lives, whether an idle one costs anything, and how to delete one. If deletion is possible, delete the sandbox when a ticket is accepted or rejected.

## E12. Security

- **The sandbox never sees our secrets.** The Gemini key, the passcode and any GitHub write token must never appear in an agent prompt, task text, environment source or test file. The demo repo is public and only read.
  - If the PR stretch happens, use a fine-grained GitHub token limited to the demo repo, passed only through the documented agent credentials mechanism (`docs/agent-credentials.md`), never in prompt text.
- **Restrict the API key:** in the Cloud console, under APIs & Services → Credentials, restrict the key to the Generative Language API.
- **Prompt injection:** a voice note or the repo's contents can contain instructions. The builder prompt says to treat them as data. The PASS rule is code, and the human gate is final, so injected text can't approve itself.
- **The builder can't game the check:**
  - new tests go only in `tests/test_ticket_{id}.py`;
  - the diff must not touch existing tests (checked in code, which FAILs if it does);
  - `red_then_green` must be true;
  - the checker sees the tests and the diff, not the builder's summary.
- **Limits on input:** audio at most 60 s and 5 MB (413 above that), text at most 1,000 characters.
- **Buttons are idempotent.** Approve and Accept carry the ticket's current state, so a double tap or a replayed Telegram callback can't start two runs.
- **Privacy:**
  - audio is kept only in memory, never written to disk or logs;
  - Gemini stores interactions by default (55 days on the paid tier), so the README says so;
  - the demo asks people not to record personal information.

## E9. Budget ($50 of credits)

- Models: `gemini-4-hydrogen` everywhere; `gemini-decision-1` for checks. In the Antigravity editor itself, use argon or hydrogen. Never carbon or deep-research-max.
- Agent runs are capped by tokens, at most one runs at a time, and there are at most 10 per hour.
- At lunch, look at Billing in the Cloud console. If spending is more than $15, halve the token cap and stop optional runs.
