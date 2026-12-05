# Architecture & Guiding Decisions

## ADR-001: Platform-Agnostic Hexagonal Dark Factory (Key Guiding Decision)

**Status:** Active (Mandatory across all future milestones)

### Context
Coupling orchestration logic to a single model vendor's proprietary SDK (`google-genai`), managed sandbox (`antigravity`), or fragile `diff-in-JSON` text outputs creates vendor lock-in, doubles output token burn, and causes brittle JSON-escaping failures.

### Decision

1. **Vendor-Neutral Core (`app/ports.py`, `app/worktree.py`, `app/context_gate.py`, `app/harness.py`):**
   - Core orchestration, context-budget gating, subtask decomposition, worktree isolation, and PASS-rule enforcement MUST NOT depend on any single cloud/LLM provider.
   - All model and execution interactions cross explicit Ports (`StructuredLLMPort`, `CalibratedJudgePort`, `WorkerRuntimePort`).

2. **Isolated Git Worktree + Tiny Receipts (Zero `diff-in-JSON`):**
   - Every ticket owns an isolated git worktree under `workspaces/{ticket_id}/` on branch `factory/ticket-{ticket_id}`.
   - Workers NEVER serialize code patches inside JSON strings. Workers mutate files in their workspace and return a compact `WorkerReceipt` (`status`, `files_changed`, `summary`, `red_confirmed`).
   - The active `WorkerRuntimePort` adapter materializes changed files into `workspaces/{ticket_id}/` (either directly on disk for local CLI/worktree agents, or via binary file sync such as `environments.files.download` for remote sandboxes).
   - **Host Git (`GitWorktreeManager`), never an LLM**, enforces `write_files` path boundaries and computes `git diff HEAD` deterministically with 0 output tokens.

3. **Interchangeable Provider & Runtime Adapters (`app/adapters/`):**
   - **LLM / Judge Providers:** `gemini` (`google-genai` Interactions + Decisions API) and `openai_compatible` (pure `httpx` against any `/v1/chat/completions` endpoint: DeepSeek, OpenAI, OpenRouter, Ollama, vLLM).
   - **Worker Runtimes:** `gemini_sandbox` (remote Linux VM + file sync) and `local_worktree_cli` (runs any CLI agent or command such as `pi`, `claude`, `codex`, `aider`, or custom scripts directly inside the isolated local git worktree).

---

## ADR-002: Unified DAG Wave Harness, `.factory/coms/` Artifact Bus & Static-Prefix KV Caching

**Status:** Active

### Decision

1. **SHA-Cached AST Index & Symbol-Range Slicing (`app/context_pack.py`):**
   - `get_or_build_ast_index()` caches parsed Python `SymbolSpan` line ranges (`lineno..end_lineno`) keyed by `(repo_url, head_sha)` so repeated node dispatches on the same commit never re-fetch or re-parse.
   - `slice_for_node()` injects full source bodies ONLY for requested `target_symbols` (plus module imports/constants) while collapsing unrelated large functions/classes to 1-line stubs (`def fn(...) -> ...: ... # [AST body omitted]`).

2. **Static-Prefix-First `NodeContextPack` (Cross-Node KV-Cache Reuse):**
   - Every node prompt begins at token 0 with a byte-for-byte identical `static_prefix` (`[Harness Contract] + [AST Signature Map @ SHA] + [Ticket Spec & Criteria]`), followed by `<!-- KV_CACHE_BREAKPOINT:{prefix_hash} -->` and the node's dynamic instructions/slice.
   - This guarantees automatic prefix KV-cache hits across `subtask_1`, parallel `subtask_k` workers, and `tier_review` across Gemini, DeepSeek, OpenAI, and Anthropic.

3. **Topological Wave DAG + Isolated Child Worktrees + `.factory/coms/` Bus (`app/coms.py`, `app/dag_runner.py`):**
   - `compute_parallel_waves()` schedules `depends_on`-free subtasks with disjoint `write_files` into concurrent execution waves.
   - Parallel local workers run inside isolated child worktrees (`workspaces/{ticket_id}__nodes/{node_id}`) with spawn-baseline SHA snapshots so parallel processes never contend on `.git/index.lock` and only validated `write_files` deltas merge back into `workspaces/{ticket_id}/`.
   - Every stage persists immutable handoff JSON (`00_proposal.json`, `01_plan.json`, `nodes/{id}.spec.json`, `nodes/{id}.result.json`, `04_review.json`) on the disk-backed `ComsBus`.

4. **Phase 0 Upfront Budget Sign-Off (`go` vs `go --auto`) & Stronger-Tier Review:**
   - When `require_budget_approval` is enabled, tickets pause in `planned` with a `BudgetProposal` card before spawning workers: `step_gated` (`Go`) pauses at `passed` for human PR review; `lights_out` (`Go --auto`) executes end-to-end through auto-PR.
   - When `enable_tier_review` is enabled, `review_model` (1 tier stronger than worker) audits the merged DAG diff before the final calibrated rubric check.
