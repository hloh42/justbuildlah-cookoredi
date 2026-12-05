# WO-1 verify (local @ `3cab9f9` on `staging`, prev `345dd6b`)

| # | Criterion | Command | Result (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 1 | `GET /healthz` returns HTTP 200 with `{"ok": true}` | `.venv/bin/pytest -q tests/test_wo1_skeleton.py` & `curl -fsS http://127.0.0.1:18080/healthz` (local uvicorn; port 8080 was busy on host) | `3 passed, 1 warning in 0.27s`; `{"ok":true}` | PASS |
| 2 | `GET /` returns HTTP 200 HTML with "Cook Oredi?", Singlish + plain-English microcopy ("Order lah", "Hold to talk"), mobile viewport meta tag, and passcode input | `.venv/bin/pytest -q tests/test_wo1_skeleton.py` & `curl -fsS http://127.0.0.1:18080/ \| grep -E 'Cook Oredi\?\|Order lah\|Hold to talk\|viewport\|passcode-input'` | `3 passed`; all 5 markers present (`<meta name="viewport"...>`, `Cook Oredi? 🍳`, `Order lah 🎙`, `Hold to talk`, `<input id="passcode-input" type="password"...>`) | PASS |
| 3 | Passcode dependency rejects missing/wrong `X-Passcode` with HTTP 401 (`"Who you? Need passcode."`) and accepts matching `APP_PASSCODE` using `hmac.compare_digest` | `.venv/bin/pytest -q tests/test_wo1_skeleton.py`, code inspection of `main.py:21-24`, & `curl -s -w " HTTP %{http_code}\n" -X POST http://127.0.0.1:18080/api/passcode-check` | `3 passed`; `hmac.compare_digest(x_passcode, expected)` confirmed; `{"detail":"Who you? Need passcode."} HTTP 401` | PASS |
| 4 | `Dockerfile` (`python:3.12-slim` + `git` + `uvicorn`) and `.gcloudignore` (excluding `.env`, `.git`, `.venv`, `devlog/clips`, `devlog/video`, `__pycache__`) exist and are valid | Read `Dockerfile` & `.gcloudignore` | `Dockerfile`: `FROM python:3.12-slim`, installs `git`, `CMD exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}`. `.gcloudignore`: excludes `.env`, `.git`, `.venv`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `devlog/clips/`, `devlog/video/`, `1stDraft.svg` | PASS |
| 5 | `[deployed]` Staging Cloud Run checks (`/healthz`, `/`, `/api/passcode-check` 401) | Deferred to `--deployed` pass after staging deploy | PENDING (`--deployed`) | PENDING |
| 6 | Guardrails: zero secrets in repo, allowed models only, all WO-0 tests still pass (`pytest -q`) | `git ls-files .env`; `git grep -nE 'AIza[0-9A-Za-z_-]{35}\|AQ\.[0-9A-Za-z_-]{40,}'`; disallowed model/SDK grep; `.venv/bin/pytest -q` | `.env` untracked; `SECRETS_CLEAN`; `MODELS_CLEAN`; `10 passed, 1 warning in 0.49s` | PASS |

## Checks Summary

- **Git state:** branch `staging`, HEAD `3cab9f9`. Working tree has `M devlog/log.jsonl` (post-commit hook entry for `3cab9f9`) and untracked user file `1stDraft.svg` (ignored per rules).
- **Tests not weakened:** `git diff 345dd6b..3cab9f9 -- tests/` only adds `tests/test_wo1_skeleton.py` (+38 lines, 0 deletions); all 7 WO-0 tests remain intact and passing.
- **Vision & scope audit:** FastAPI + single-file dark mobile HTML (`static/index.html`) with inline CSS/JS, Singlish + plain-English microcopy, plain-word errors, text fallback, and no out-of-scope features (no DB, accounts, or WO-2/3/4 API calls). Note: `static/index.html` includes an inert `auto-cook-toggle` UI shell mentioning "auto-retry once on FAIL" — keep in mind `PRODUCT-VISION.md` specifies human approval before building and no retries beyond what the loop allows when wiring WO-3/WO-4.

Guardrails: secrets ✓ · models ✓ · passcode ✓ · rate limit n.a. · vision/scope ✓
Verdict: PASS (local; Criterion 5 pending `--deployed` verification)


---

# WO-1 verify (deployed `https://cook-oredi-staging-432615502002.asia-southeast1.run.app` rev `cook-oredi-staging-00002-xlv` @ `ad8db0e`, prev `345dd6b`)

| # | Criterion | Command | Result (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 5a | `[deployed]` `GET $STAGING_URL/health` returns HTTP 200 with `{"ok": true}` | `curl -sS -w "\nHTTP %{http_code}\n" https://cook-oredi-staging-432615502002.asia-southeast1.run.app/health` | `{"ok":true}` / `HTTP 200` | PASS |
| 5b | `[deployed]` `GET $STAGING_URL/` returns HTTP 200 containing `"Cook Oredi?"` and `"Order lah"` | `curl -sS -w "\nHTTP_CODE:%{http_code}" https://cook-oredi-staging-432615502002.asia-southeast1.run.app/` + grep markers | `HTTP_CODE:200`; contains `Cook Oredi? 🍳`, `Order lah 🎙`, `Hold to talk`, `<meta name="viewport"...>`, `passcode-input` | PASS |
| 5c | `[deployed]` `POST $STAGING_URL/api/passcode-check` without `X-Passcode` returns HTTP 401 | `curl -sS -w "\nHTTP %{http_code}\n" -X POST https://cook-oredi-staging-432615502002.asia-southeast1.run.app/api/passcode-check` | `{"detail":"Who you? Need passcode."}` / `HTTP 401` | PASS |
| 6 | Local regression & guardrails on deployed commit `ad8db0e` | `.venv/bin/pytest -q`; `git diff 345dd6b..ad8db0e --stat -- tests/`; secret & model greps | `11 passed, 1 warning in 0.53s`; `tests/test_wo1_skeleton.py (+44, 0 deletions)`; `.env` untracked; `SECRETS_CLEAN`; `MODELS_CLEAN` | PASS |

## Deployed Audit Notes

- **Git state:** `HEAD` at `ad8db0e`; working tree has only `M devlog/log.jsonl` (post-commit hook) plus untracked `1stDraft.svg` (ignored per rules), `work/WO-1.deploy.md`, and `work/WO-1.verify.md`.
- **Delta `3cab9f9..ad8db0e`:** adds `@app.get("/health")` alias in `main.py` (Cloud Run GFE reserves `/healthz`), `test_health_returns_ok` in `tests/test_wo1_skeleton.py`, and documents the gotcha in `NOTES.md` and `work/WO-1.md`. No scope creep.

Guardrails: secrets ✓ · models ✓ · passcode ✓ · rate limit n.a. · vision/scope ✓
Verdict: PASS
