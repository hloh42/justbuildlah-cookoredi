# WO-0: Managed-Agent Spike   timebox 11:45–12:05

Goal: Prove end-to-end (locally) that one `antigravity-preview-09-2026` managed-agent call can build `slugify` with tests against `cook-oredi-demo-target` and return valid JSON evidence with `test_exit_code == 0`, recording elapsed time, token usage, and sandbox behavior (git clone vs. sources/inline). **Gate:** if this fails, switch to the Voice Recall fallback or cut-line builder.

Criteria:
 1. [local] Public demo target repo `hloh42/cook-oredi-demo-target` exists on GitHub with a minimal Python library and at least 2 passing existing pytest tests. → proof: `gh repo view hloh42/cook-oredi-demo-target --json name,visibility,url` returns `PUBLIC` and local `pytest -q` in a fresh clone exits 0.
 2. [local] `app/prompts/managed_builder.txt` exists and matches PRODUCT-VISION.md, and `app/builder.py` (or spike runner `scripts/wo0_spike.py` calling `app/builder.py`) implements robust JSON parsing, `agent_config={"type": "antigravity", "max_total_tokens": ...}`, and diff anti-gaming checks. → proof: `pytest -q tests/test_wo0_builder.py` (all Gemini calls mocked; tests written red-first) exits 0.
 3. [local] Exactly ONE real `antigravity-preview-09-2026` (`environment="remote"`, `background=True`, token-capped) spike call runs against `cook-oredi-demo-target` asking for `slugify` (with 3 criteria) and returns parseable JSON with `test_exit_code == 0`, `red_then_green == true`, a non-empty `diff` that does not modify existing tests, and recorded `elapsed_s` and `total_tokens`. → proof: `python scripts/wo0_spike.py` exits 0 and writes real output JSON + metrics into `work/WO-0.build.md`.
 4. [local] All VERIFY items from EXPERTISE §E3 (`max_total_tokens` location, `git clone` vs. `sources` network behavior, sandbox lifecycle/deletion) are confirmed against Gemini Docs MCP and the real spike, and recorded in `NOTES.md`. → proof: `NOTES.md` exists with concrete findings for all 3 items.
 5. [local] Guardrails hold: no secrets in git, no `gemini-4-carbon` / `generate_content` / legacy SDKs, `.env` untracked. → proof: `git grep -nE 'AIza[0-9A-Za-z_-]{35}'` and `git grep -nE 'gemini-4-carbon|generate_content|google-generativeai'` both return empty.

Files:
- `app/__init__.py`
- `app/prompts/managed_builder.txt`
- `app/builder.py` (evidence parser, diff guard, managed-agent start/poll helper)
- `scripts/wo0_spike.py` (one-shot local spike runner)
- `tests/test_wo0_builder.py` (mocked unit tests: JSON parsing, fence stripping, token-cap incomplete handling, existing-test-edit detection)
- `requirements.txt` (initial deps: `google-genai>=3.5.0`, `pydantic`, `pytest`, `python-dotenv`)
- `NOTES.md` (verified doc findings + WO-0 spike timing/tokens/network findings)
- External repo: `hloh42/cook-oredi-demo-target` (created in sibling temp folder and pushed public)

Read first:
- EXPERTISE §E1, §E3, §E7, §E8, §E11, §E12
- Gemini Docs MCP:
  - `gemini-api-guides/antigravity-agent.md` (budget controls / `max_total_tokens`)
  - `gemini-api-guides/agent-environment.md` (`environment="remote"`, `git clone` / `sources`, sandbox TTL & deletion)
  - `gemini-api-guides/background-execution.md` (polling statuses & `usage`)

Cut line:
- If `git clone` is blocked inside the remote sandbox, pass the repo files inline or via environment `sources` (documented in `NOTES.md`).
- If `antigravity-preview-09-2026` fails or exceeds 6 minutes / budget gate, trigger the PRODUCT-VISION cut line (`gemini-4-hydrogen` with code execution on a single file) or switch to the Voice Recall fallback.

Out of scope:
- FastAPI web server, HTML UI, Cloud Run deploy (starts in WO-1)
- Voice/audio intake (`gemini-4-hydrogen` — WO-2)
- Decisions API checker (`gemini-decision-1` — WO-4)
- GitHub PR creation on Accept (WO-4)
