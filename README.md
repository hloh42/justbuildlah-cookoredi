# Cook Oredi? 🍳

*Shout your order. It only comes out when it's cooked oredi.*

**Live Cloud Run URL:** https://cook-oredi-432615502002.asia-southeast1.run.app  
**Demo Target Repo:** https://github.com/hloh42/cook-oredi-demo-target  
**Judges:** the passcode for live orders is in the submission notes. Read-only **PASS** and **FAIL** recorded runs open immediately with no passcode.

---

## Who It's For & What They Get

For a solo builder or product owner away from their desk: a **Dark Factory (lights-out software factory)** where you set your **Factory Rules** once (North Star focus, Must-Follow rules, Pass Bar, Auto-Retry limit, Target Repo), shout a feature request in a voice note, and walk away. The factory builds, independently tests, probabilistically grades, self-heals on failure, and only pings you when the change is proven ready to ship with one tap (**Tapau! 🥡**).

## The Dark Factory Flow

```
[Factory Rules: North Star · Must-Follow Rules · Pass Bar · Auto-Retries · Target Repo]
                                       │
                                       ▼ (governs every loop autonomously)
Voice Note ─► Ticket Writer ─► Managed Builder ─► Independent Python Replay ─► Independent Checker
             gemini-4-hydrogen  antigravity-        git apply + pytest -q       gemini-decision-1
             3 plain-English    preview-09-2026     (never trusts builder's     calibrated P(yes)
             outcomes           TDD red -> green    self-reported exit code)    per criterion
                                       ▲                                                │
                                       └────── auto-retry in same sandbox on FAIL ──────┤
                                                                                        ▼
                                                                           PASS (>= Pass Bar & exit 0)
                                                                           -> 1-tap Tapau! (PR / .patch)
```

Ticket lifecycle: `draft → planned → building → checking → passed | failed → waiting_for_pr_merge → completed | rejected`.

## Gemini Models & Roles

All runtime prompts live in [`app/prompts/`](app/prompts/):

| Role | Gemini Model / Agent | Prompt File | What It Does |
|---|---|---|---|
| **Ticket Writer** | `gemini-4-hydrogen` (Interactions API, audio + structured JSON) | [`app/prompts/ticket_writer.txt`](app/prompts/ticket_writer.txt) | Turns a voice note (or text) + Factory Rules into 3 plain-English behavioral criteria. |
| **Managed Builder** | `antigravity-preview-09-2026` (`environment="remote"`, `background=True`, `max_total_tokens=50000`) | [`app/prompts/managed_builder.txt`](app/prompts/managed_builder.txt) | Mounts the public target repo via `environment.sources`, writes `tests/test_ticket_{id}.py` first (red → green), and returns a unified diff. |
| **Independent Checker** | `gemini-decision-1` (Decisions API, `noul`, 0 output tokens) | [`app/prompts/checker.txt`](app/prompts/checker.txt) | Grades all 3 criteria in one pass against `{criteria, diff, real_pytest_output}` — never sees the builder's self-written summary. |

## How It's Verified (Beyond Vibe Coding)

1. **Anti-gaming diff check (Python):** `app/builder.py` rejects any diff that modifies or deletes existing tests.
2. **Independent test replay (Python):** `app/checker.py` clones the target repo into `/tmp`, runs `git apply`, and executes `pytest -q` itself (never trusting the builder's self-reported `test_exit_code`).
3. **Hard PASS rule in code:** `real_exit_code == 0 and red_then_green and not touched_existing_tests and all(P(yes) >= policy.pass_threshold)`.
4. **Checker Test (Sabotage C3):** verified live with `gemini-decision-1` in **1.88 s** (0 output tokens):
   - Passing SG PayNow Bill Splitter diff → **PASS** (`93% · 89% · 94%`)
   - Sabotaged C3 diff (WhatsApp links omitted) → **FAIL** (`92% · 82% · 1%` — *"Alamak, not cooked yet. Criterion 3 only 1%."*, nothing applied).

## How It Was Built Today

Built end-to-end on 5 Dec 2026 with Antigravity using our own **Plan → Build (TDD) → Isolated Verifier Subagent → Deploy Staging (`cook-oredi-staging`) → Verify Staging → Owner Gate 2 → Promote Exact Container Image to Prod (`cook-oredi`)** loop. Every milestone's commands and real outputs are recorded in [`work/`](work/) and [`NOTES.md`](NOTES.md):

- **WO-0 (Managed-agent spike):** `antigravity-preview-09-2026` built `slugify` + pytest tests on `hloh42/cook-oredi-demo-target` in **81.8 s** (`96,009` total tokens, `7 passed`, `env_deleted=True`).
- **WO-1 (Skeleton live):** FastAPI + mobile UI + `X-Passcode` guard verified on `cook-oredi-staging` and promoted to `cook-oredi` prod (`11 passed`).
- **WO-2 (Voice to ticket):** `gemini-4-hydrogen` audio/text structured intake verified locally (**25.47 s · 2,580 tokens**) and on staging (`15 passed`).
- **WO-3 + WO-4 (Dark Factory):** Auto-cook builder, independent `git apply` + `pytest`, `gemini-decision-1` (**1.88 s**), same-sandbox auto-retry, **Factory Rules** control panel (`app/policy.py`), `Tapau!` PR / `.patch` delivery, and read-only recorded demos (`22 passed`).

## Post-Hackathon Evolution: Platform-Agnostic Dark Software Factory (WO-6 → WO-10)

See [`ARCHITECTURE.md`](ARCHITECTURE.md) and [`DESIGN.md`](DESIGN.md) for full details (`43 passed` tests):

- **ADR-001 Hexagonal Ports & Adapters (`app/ports.py`, `app/adapters/`):** Zero vendor lock-in. Switch live between **Gemini** (`gemini-3.8-flash` / `gemini-4-hydrogen` / `gemini-decision-1`) and **OpenAI-Compatible** (`/v1/chat/completions` — DeepSeek, OpenAI, Ollama, vLLM), and between **Cloud Sandbox Sync** (`antigravity-preview-09-2026` + binary `environments.files.download`) and **Local Git Worktree CLI** (`pi`, `claude -p`, `codex`, `aider`) with secrets stripped from subprocess environments.
- **Zero `diff-in-JSON` + Isolated Git Worktrees (`app/worktree.py`):** Workers emit compact `WorkerReceipt` JSON; host `GitWorktreeManager` validates `allowed_write_files` boundaries (`ScopeViolationError`) and computes deterministic `git diff HEAD`.
- **ADR-002 SHA-Cached AST Symbol Slicing & KV-Prefix Caching (`app/context_pack.py`):** Indexes Python AST `lineno..end_lineno` spans per commit SHA, collapses unrelated functions to 1-line stubs, and places `[Harness Contract + AST Signature Map + Ticket Spec]` at token 0 (`prefix_hash`) for cross-node KV-cache reuse.
- **Parallel Wave DAG, `.factory/coms/` Bus & Upfront Budget Sign-Off (`app/coms.py`, `app/dag_runner.py`):** Topological wave scheduler executes independent `module_impl` subtasks concurrently in isolated child worktrees (`workspaces/{id}__nodes/{node_id}`), writes immutable `.factory/coms/*.json` handoffs, supports `Go` (step-gated) vs `Go --auto` (lights-out) budget approval, and runs Stronger-Tier Code Review (`review_model`) before final rubric grading.
- **Precision Workbench UI (`static/index.html`):** Collapsible split workbench with Pipeline Transit Track, dedicated `Diff & Replay` zero-token live `pytest -vv` runner, paired tool-call traces, and light/dark surfaces.

## Run Locally

```bash
uv venv .venv --python python3.11
uv pip install --python .venv/bin/python -r requirements.txt
# Set GEMINI_API_KEY and APP_PASSCODE in .env (never commit .env)
.venv/bin/pytest -q
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8080
```

## Deploy to Cloud Run

```bash
# Deploy to staging (--min-instances 0)
gcloud run deploy cook-oredi-staging --source . --region asia-southeast1 \
  --allow-unauthenticated --max-instances 1 --min-instances 0 --no-cpu-throttling --timeout 900 \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest,APP_PASSCODE=app-passcode:latest --quiet

# Promote the exact verified image to prod (--min-instances 1)
IMAGE_URI=$(gcloud run services describe cook-oredi-staging --region asia-southeast1 \
  --format='value(spec.template.spec.containers[0].image)')
gcloud run deploy cook-oredi --image "$IMAGE_URI" --region asia-southeast1 \
  --allow-unauthenticated --max-instances 1 --min-instances 1 --no-cpu-throttling --timeout 900 \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest,APP_PASSCODE=app-passcode:latest --quiet
```

## Privacy & Credits

- Audio recordings are kept in memory only and never written to disk or logs. Gemini Interactions API stores interactions by default (55 days on the paid tier); please do not record personal information in the demo.
- Build log and video assembled with `devlog`, a small tool written before the event.
- Licensed under [Apache-2.0](LICENSE).
