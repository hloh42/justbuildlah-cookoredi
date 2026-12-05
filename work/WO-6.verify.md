# WO-6 verify — Lights-Out Dark Factory Upgrade

| # | Criterion | Command | Real Output (trimmed) | PASS/FAIL |
|---|---|---|---|---|
| 1 | `policy.repo_url` propagates to created tickets, `load_repo_context` dynamically indexes repo trees via GitHub Trees API, and `needs_clarification` pauses `auto_cook` in `planned` | `.venv/bin/pytest -q tests/test_wo6_dark_factory.py -k "effective_repo or dynamic_repo"` | `2 passed` (`body["repo_url"] == custom_repo`, `state == "planned"`, `pkg/core.py` indexed dynamically) | PASS |
| 2 | Autonomous server-side worker (`run_factory_tick` + FastAPI `lifespan`) advances builds without browser polling, enforces per-ticket lock, reaps timed-out runs, and dequeues FIFO `queued` orders | `.venv/bin/pytest -q tests/test_wo6_dark_factory.py -k "fifo_queue or stale_run"` + live `uvicorn` smoke | `2 passed` + `LIVE_STATUS_1: {"worker_ticks": 3, ...}` | PASS |
| 3 | Independent Red-then-Green patch split refuses tautological tests (`assert True` passing before impl diff), static gates block leaked secrets & `pytest.skip`/`xfail`, and separate `gemini-4-hydrogen` Holdout QA suite catches missed requirements | `.venv/bin/pytest -q tests/test_wo6_dark_factory.py -k "red_then_green or holdout"` | `2 passed` (`code_bad != 0` on tautological test; `code_good == 0` on genuine TDD; failing hidden holdout fails ticket) | PASS |
| 4 | Atomic disk persistence (`FACTORY_STATE_FILE`) survives `uvicorn` process restarts; `GET /api/factory/status` + cumulative USD budget ledger blocks runs above `max_budget_usd` | `.venv/bin/pytest -q tests/test_wo6_dark_factory.py -k "durable_state"` + live `uvicorn` kill/restart smoke | `1 passed` + `RELOADED_POLICY: {"pass_threshold": 0.85, "queue_when_busy": true, "holdout_checks": true, "auto_open_pr": true, "max_budget_usd": 42.0}` | PASS |
| 5 | Policy-driven `auto_open_pr` opens GitHub PR automatically on PASS + `app/notify.py` dispatches out-of-band webhook/Telegram alerts | `.venv/bin/pytest -q tests/test_wo6_dark_factory.py -k "fifo_queue"` | `by_id[t1_id]["state"] == "waiting_for_pr_merge"`, `pr_number == 11`, webhook notification recorded | PASS |
| 6 | Full regression suite (WO-0..WO-6) green with zero weakened tests; secret & forbidden-model greps clean | `.venv/bin/pytest -q` + secret/model greps | `31 passed, 1 warning in 1.78s` · `SECRET_GREP_EXIT:1` · `MODEL_GREP_EXIT:1` | PASS |

Guardrails: secrets ✓ · models ✓ · passcode ✓ · rate/budget limits ✓ · existing tests untouched ✓
Verdict: PASS
