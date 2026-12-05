# WO-1: Skeleton Live   timebox 12:15–12:40

Goal: Ship a minimal, mobile-friendly FastAPI + single-HTML-page skeleton of **Cook Oredi?** to `cook-oredi-staging` (and promote to `cook-oredi` prod at Gate 2), proving `/healthz`, the mobile UI, static serving, and `X-Passcode` enforcement work locally and on Cloud Run.

Criteria:
 1. [local] `GET /healthz` returns HTTP 200 with `{"ok": true}`. → proof: `.venv/bin/pytest -q tests/test_wo1_skeleton.py` and `curl -fsS http://127.0.0.1:8080/healthz`
 2. [local] `GET /` returns HTTP 200 HTML containing "Cook Oredi?", Singlish + plain-English microcopy ("Order lah", "Hold to talk"), mobile viewport meta tag, and passcode input. → proof: `.venv/bin/pytest -q tests/test_wo1_skeleton.py` and `curl -fsS http://127.0.0.1:8080/`
 3. [local] Passcode dependency rejects missing or wrong `X-Passcode` with HTTP 401 (`"Who you? Need passcode."`) and accepts the matching `APP_PASSCODE` using `hmac.compare_digest`. → proof: `.venv/bin/pytest -q tests/test_wo1_skeleton.py`
 4. [local] `Dockerfile` (python:3.12-slim + git + uvicorn) and `.gcloudignore` (excluding `.env`, `.git`, `.venv`, `devlog/clips`, `devlog/video`, `__pycache__`) exist and are valid. → proof: file checks in verifier
 5. [deployed] On `cook-oredi-staging`, `GET $STAGING_URL/health` returns `{"ok": true}` (GFE reserves `/healthz` on Cloud Run), `GET $STAGING_URL/` returns 200 with "Cook Oredi?", and `POST $STAGING_URL/api/passcode-check` returns 401 without `X-Passcode`. → proof: `curl` commands against `$STAGING_URL`
 6. [local] Guardrails hold: zero secrets in repo, allowed models only, all WO-0 tests still pass (`pytest -q`). → proof: `.venv/bin/pytest -q` + secret/model greps

Files:
- `main.py` (FastAPI app, `/healthz`, `/`, `/static`, `/api/passcode-check`, `require_passcode` dependency)
- `static/index.html` (dark mobile-first card layout with Cook Oredi branding, Singlish + plain English microcopy, hold-to-talk / upload / sample order / Sabotage C3 / passcode UI shell)
- `tests/test_wo1_skeleton.py` (TDD tests using `fastapi.testclient.TestClient`)
- `Dockerfile`
- `.gcloudignore`
- `requirements.txt` (add `fastapi`, `uvicorn[standard]`, `httpx`, `python-multipart`)

Read first:
- EXPERTISE §E5 (Web app), §E6 (Cloud Run deploy), §E7 (GitHub/secrets), §E12 (Security)
- PRODUCT-VISION.md (Microcopy table & Ease of use)

Cut line:
- Keep `static/index.html` cleanly styled inline (single file, zero build step) so deploy stays <3 min.

Out of scope:
- Gemini audio/text intake (WO-2)
- Live managed-builder trigger & polling (WO-3)
- Decisions API checker & GitHub PR accept (WO-4)
