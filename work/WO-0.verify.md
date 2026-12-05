# WO-0 verify (local · commit d0840ee on staging · prev 8441ba6)

## Pre-checks
- **Git state:** `d0840ee` on `staging`. `git status --short` shows only `M devlog/log.jsonl` (post-commit hook entry for `d0840ee`) and `?? 1stDraft.svg` (unrelated untracked user asset); zero uncommitted code/test/config changes.
- **Fresh test run:** `.venv/bin/pytest -q` → `7 passed in 0.31s` (exit 0).
- **Tests not weakened:** `git diff 8441ba6..d0840ee -- tests/` adds `tests/test_wo0_builder.py` (+129 lines, 0 removals).

## Criteria
| # | Criterion | Command | Result (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 1 | Public demo target repo `hloh42/cook-oredi-demo-target` exists on GitHub with a minimal Python library and >= 2 passing existing pytest tests | `gh repo view hloh42/cook-oredi-demo-target --json name,visibility,url` + fresh clone `pytest -q` | `visibility: "PUBLIC"`, `url: "https://github.com/hloh42/cook-oredi-demo-target"`; fresh clone `.venv/bin/pytest -q` → `4 passed in 0.01s` | PASS |
| 2 | `app/prompts/managed_builder.txt` matches PRODUCT-VISION.md; `app/builder.py` implements robust JSON parsing, `agent_config={"type": "antigravity", "max_total_tokens": ...}`, and diff anti-gaming checks | Code/prompt inspection + `.venv/bin/pytest -q` | Prompt matches `PRODUCT-VISION.md` managed-builder role; `extract_evidence_json`, `start_builder_run`, `diff_touches_existing_tests`, `poll_builder_run` verified; `7 passed in 0.31s` (all Gemini calls mocked) | PASS |
| 3 | Exactly ONE real `antigravity-preview-09-2026` (`environment="remote"`, `background=True`, token-capped) spike call runs against `cook-oredi-demo-target` for `slugify` (3 criteria), returning valid JSON with `test_exit_code == 0`, `red_then_green == true`, non-empty diff not touching existing tests, and recorded `elapsed_s` & `total_tokens` | Static audit of `scripts/wo0_spike.py` + evidence audit of `work/WO-0.build.md` & `NOTES.md` (not re-run to avoid double-spending credits) | Script enforces `antigravity-preview-09-2026`, `max_total_tokens=50000`, `environment.sources`, `extract_evidence_json`, and `diff_touches_existing_tests`. Logged interaction `v1_ChdxNHNUYThUaU1iQ3k2OTRQLWFIbmtRNBIXcTRzVGE4VGlNYkN5Njk0UC1hSG5rUTQ`: `test_exit_code=0`, `red_then_green=true`, `touched_existing_tests=false`, `diff_lines=44`, `7 passed in 0.02s`, `elapsed_s=81.8`, `total_tokens=96009`, `env_deleted=true` | PASS |
| 4 | All VERIFY items from EXPERTISE §E3 (`max_total_tokens` location, `git clone` vs `sources`, sandbox lifecycle/deletion) confirmed against Gemini Docs MCP & real spike, recorded in `NOTES.md` | Inspected `NOTES.md` | All 3 items documented with concrete syntax & spike results: `agent_config.max_total_tokens`, `environment.sources` (`type: "repository"`), and `Created→Active→Idle→Offline→Deleted` + `client.environments.delete` (`env_deleted=True`) | PASS |
| 5 | Guardrails hold: no secrets in git, no `gemini-4-carbon` / `generate_content` / legacy SDKs, `.env` untracked | `git grep -nE 'AIza[0-9A-Za-z_-]{35}\|AQ\.[0-9A-Za-z_-]{40,}'`, `git log -p \| grep ...`, `git ls-files .env`, `git log --all -- .env`, `git grep -nE 'gemini-4-carbon\|deep-research-max\|generate_content\|google-generativeai' -- app/ scripts/ tests/ requirements.txt` | All secret scans, `.env` tracking/history checks, and forbidden model/SDK checks in code & requirements returned empty (only prohibition rules appear in docs) | PASS |

## Product Vision & Scope Audit
- `git diff 8441ba6..d0840ee --stat` (16 files) stays strictly within WO-0 scope: no FastAPI app, HTML UI, Cloud Run deploy, audio intake, Decisions API checker, database, accounts, or PR creation.
- Runtime prompt resides at `app/prompts/managed_builder.txt` and matches the `managed-builder` role in `PRODUCT-VISION.md`.

Guardrails: secrets ✓ · models ✓ · passcode n.a. · rate limit n.a. · vision/scope ✓
Verdict: PASS
