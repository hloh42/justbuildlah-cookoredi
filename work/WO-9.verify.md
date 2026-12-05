# WO-9 Verification Evidence — Fix #2 (Isolated Git Worktrees & Zero-JSON-Diff) + ADR-001 (Platform Agnosticism)

Date: 2026-12-05

## 1. Automated Suite (`pytest -vv`)

Command:
```bash
.venv/bin/pytest -vv
```

Output summary:
```text
tests/test_wo9_platform_agnostic_worktree.py::test_git_worktree_computes_diff_without_json_and_blocks_unauthorized_writes PASSED [ 95%]
tests/test_wo9_platform_agnostic_worktree.py::test_remote_sandbox_pulls_binary_files_from_receipt_with_zero_diff_in_json PASSED [ 97%]
tests/test_wo9_platform_agnostic_worktree.py::test_platform_agnostic_end_to_end_without_gemini_sdk PASSED [100%]
======================== 40 passed, 1 warning in 4.92s =========================
```

## 2. Verified Criteria

1. **Zero `diff-in-JSON` token waste (`WorkerReceipt` + `GitWorktreeManager`):**
   - Workers emit only `{"status", "summary", "files_changed", "red_confirmed"}`.
   - `GeminiSandboxRuntime.pull_files` downloads raw file bytes via `client.environments.files.download` into `workspaces/{ticket_id}/`, and `GitWorktreeManager.compute_diff` generates the canonical patch via `git add -N . && git --no-pager diff HEAD`.
2. **Strict per-subtask file scope enforcement (`ScopeViolationError`):**
   - Attempting to modify or sync `auth.py` when `allowed_write_files=["bill.py"]` raises `ScopeViolationError` and leaves `auth.py` untouched on disk.
3. **ADR-001 Platform Agnosticism (zero vendor lock-in):**
   - `test_platform_agnostic_end_to_end_without_gemini_sdk` deletes `GEMINI_API_KEY` from the environment and drives the full Planner -> Decider -> Isolated Git Worktree Local CLI Agent -> Independent Red->Green Pytest -> Checker lifecycle to `TicketState.passed`.
