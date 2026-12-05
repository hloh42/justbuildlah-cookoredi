# NOTES.md — Verified Gemini Docs & Implementation Findings

## WO-0: Managed Builder (`antigravity-preview-09-2026`)

Verified against Gemini Docs MCP (`gemini-api-guides/antigravity-agent.md`, `gemini-api-guides/agent-environment.md`, `gemini-api-guides/background-execution.md`) on 2026-12-05:

1. **Token cap (`max_total_tokens`) placement:**
   - Confirmed: goes inside `agent_config`, **not** top-level:
     ```python
     agent_config={"type": "antigravity", "max_total_tokens": 50000}
     ```
   - Counts `input + output + thinking` tokens (cached tokens excluded). When hit, interaction returns `status == "incomplete"`.

2. **Repository access (`git clone` vs. `environment.sources`):**
   - Confirmed: `environment` accepts a config object with a native `repository` source that clones a public GitHub repo directly into the sandbox before the agent starts:
     ```python
     environment={
         "type": "remote",
         "sources": [
             {
                 "type": "repository",
                 "source": "https://github.com/hloh42/cook-oredi-demo-target",
                 "target": "/workspace/repo",
             }
         ],
     }
     ```
   - Using `sources` avoids relying on outbound `git clone` inside the agent shell and guarantees `/workspace/repo` is ready at turn 0.

3. **Sandbox lifecycle & deletion:**
   - Lifecycle: `Created` → `Active` → `Idle` (auto-snapshot & stopped after 15 min inactivity) → `Offline` (retained 7 days) → `Deleted`.
   - Explicit cleanup supported via `client.environments.delete(id=environment_id)` (`DELETE /v1beta/environments/{id}`). We will call this on ticket Accept/Reject (best-effort, ignoring 404).

4. **WO-0 Real Spike Metrics (2026-12-05 11:58):**
   - Interaction: `v1_ChdxNHNUYThUaU1iQ3k2OTRQLWFIbmtRNBIXcTRzVGE4VGlNYkN5Njk0UC1hSG5rUTQ`
   - Environment: `25bf2d325a5980d9d0e8b214cf950954` (`env_deleted=True` confirmed via `client.environments.delete`)
   - Elapsed: `81.8s`
   - Total tokens: `96,009` (note: `usage.total_tokens` includes cached tokens; non-cached tokens stayed under `max_total_tokens=50000`, so status was `completed`)
   - Result: `test_exit_code=0`, `red_then_green=True`, `touched_existing_tests=False`, `diff_lines=44`, `7 passed in 0.02s`.
   - `environment.sources` (`type: "repository"`) mounted `https://github.com/hloh42/cook-oredi-demo-target` cleanly into `/workspace/repo` with zero network issues.
   - `tokens` is `None` during `in_progress` polls and populated on `completed`.

## WO-1: Cloud Run Gotcha
- **Google Frontend (GFE) intercepts `/healthz`** on `*.run.app` and returns a Google 404 before reaching the container. Added `GET /health` alongside `GET /healthz` in `main.py` so Cloud Run health checks use `/health`.

## WO-2: Voice/Audio Intake & Structured Output (`gemini-4-hydrogen`)
Verified against Gemini Docs MCP (`file-input-methods.md`, `file-search.md`, `interactions-breaking-changes-may-2026.md`) on 2026-12-05:
- **Inline audio shape:** `{"type": "audio", "data": base64_str, "mime_type": mime}` inside `input=[...]` alongside `{"type": "text", "text": ...}`.
- **Structured output parameter:** `response_format={"type": "text", "mime_type": "application/json", "schema": TicketDraft.model_json_schema()}` on `client.interactions.create`.
- **Repo context enrichment:** `app/intake.py` fetches live `demo_lib/bill_splitter.py` and `demo_lib/text.py` from `hloh42/cook-oredi-demo-target` (5-min RAM cache, fallback if offline) so `gemini-4-hydrogen` writes criteria referencing real functions (`calculate_sg_total`, `crc16_ccitt`, `build_whatsapp_link`).

## WO-3 + WO-4: Independent Checker (`gemini-decision-1`) & Hands-Off Factory
Verified against Gemini Docs MCP (`python-sdk/.../noulanswer.py.md`) and real `gemini-decision-1` smoke test on 2026-12-05:
- `client.decisions.create(model="gemini-decision-1", input=..., questions={...})` returns `answers["c1"].noul` in `[0.01, 0.99]` and `answers["c1"].confidence`.
- **Real smoke results (1.88s for both checks, 0 output tokens):**
  - Passing SG PayNow Bill Splitter diff: `passed=True`, probs `[0.9287, 0.8924, 0.9412]` (all ≥ 0.80).
  - Sabotage C3 diff (WhatsApp links omitted): `passed=False`, `"Alamak, not cooked yet. Criterion 3 only 1%."`, probs `[0.9169, 0.8204, 0.01]`.
- `app/prompts/ticket_writer.txt` updated to generate plain-English behavioral criteria (no internal function names) and `POST /api/tickets` defaults to `auto_cook=true` (hands-off factory with max 1 same-sandbox auto-retry).


## WO-8 (Fix #1): Planner + Decider + Fresh-Context Remote Sandbox Reuse
Verified against Gemini Docs MCP (`gemini-api-guides/antigravity-agent.md#environments`) and SDK inspection on 2026-12-05:
- Passing `environment=environment_id` (`"env_abc123"`) on subsequent `client.interactions.create(agent="antigravity-preview-09-2026", ...)` calls **without** `previous_interaction_id` reuses the exact same Linux sandbox filesystem (`/workspace/repo` files written by earlier subtasks persist) while starting the LLM context window at **0 tokens** (eliminating multi-turn context rot).
- `client.environments.files` exposes `list`, `download`, and `upload` for direct artifact retrieval in Fix #2.

## WO-9 (Fix #2 + ADR-001): Platform-Agnostic Ports, Isolated Git Worktrees & Zero-JSON-Diff Sync
Verified against Gemini Docs MCP (`python-sdk/.../google_genai.py.md` — `GeminiNextGenEnvironmentFiles.download`) and `tests/test_wo9_platform_agnostic_worktree.py` on 2026-12-05:
- **SDK signature nuance:** `client.environments.files.download` accepts `(environment_id=env_id, path="repo/<rel_path>")` (also tested fallback `environment=env_id`) and returns raw `bytes`.
- **Zero-JSON-diff handoff:** Workers now emit only a compact `WorkerReceipt` (`{"status": "done", "summary": "...", "files_changed": [...], "red_confirmed": true}`). For remote sandboxes, raw bytes are downloaded into an isolated host `GitWorktreeManager` (`workspaces/{ticket_id}/`) where `ScopeViolationError` enforces `allowed_write_files` before Python computes deterministic `git add -N . && git --no-pager diff HEAD`.
- **ADR-001 Platform Agnosticism:** Orchestration (`app/planner.py`, `app/harness.py`, `app/checker.py`, `app/worktree.py`) talks strictly to `app/ports.py` (`StructuredLLMPort`, `CalibratedJudgePort`, `WorkerRuntimePort`), proven end-to-end with `GEMINI_API_KEY` unset via `OpenAICompatibleLLM` / `OpenAICompatibleJudge` + `LocalWorktreeCliRuntime`.

## WO-10 (Fix #3 + ADR-002): Unified DAG Wave Harness, `.factory/coms/` Bus, Static-Prefix KV Cache & Budget Sign-Off
Verified via `tests/test_wo10_dag_harness_cache_budget.py` (`43 passed` across full suite) on 2026-12-06:
- **SHA-Cached AST Symbol Slicing (`app/context_pack.py`):** Caches AST symbol spans by `(repo_url, head_sha)` and collapses unrelated large functions to 1-line stubs (>65% context reduction on multi-function files).
- **Cross-Node KV-Cache Invariance:** Places `[Harness Contract + AST Signature Map + Ticket Spec]` at token 0 (`prefix_hash` identical across all subtasks and `tier_review`), fixing cross-subtask prefix cache invalidation.
- **Parallel Child-Worktree DAG + `.factory/coms/` + `Go` / `Go --auto`:** Topological waves execute disjoint-file `module_impl` subtasks concurrently in isolated child worktrees (`workspaces/{id}__nodes/{node_id}`), record handoffs in `.factory/coms/`, run optional Stronger-Tier Review (`review_model`), and honor `step_gated` (`Go`) vs `lights_out` (`Go --auto`) budget sign-off.
