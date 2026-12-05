# Cook Oredi: house rules for every agent

Working title; rename freely. These rules apply to every role. Read in this order:

1. **This file:** rules that never change.
2. **`PRODUCT-VISION.md`:** what we're building and why, the runtime agents and their prompts, the milestones (WO-0 to WO-5) with timeboxes, and the cut lines.
3. **`EXPERTISE.md`:** the technical knowledge, with code patterns for the Gemini APIs, FastAPI, Cloud Run, GitHub, evidence and budget. Each role loads only the sections it lists.
4. **Your role's workflow** in `.agents/workflows/`:

| Role | File | Responsibility |
|---|---|---|
| Ship loop | `ship.md` (`/ship WO-n`) | Runs one WO through plan → owner gate → build → verify → deploy → verify deployed → owner gate → document |
| Planner | `plan.md` | Writes the testable work order. Never writes code. |
| Builder | `build.md` | Tests first (red), the smallest change (green), proof. Never weakens tests. |
| Verifier | `verify.md` | Checks each criterion independently, from a clean state. Never fixes anything. |
| Deployer | `deploy.md` | Cloud Run deploy, smoke check, rollback |
| Documenter | `document.md` | Build log, README, video, submission. Uses only real numbers. |

Each workflow ends with its **task prompt**, the line that's appended for each WO. The workflow body is that role's system prompt.

## Event rules (JustBuildLah, Google, 5 Dec 2026)

- All code is written today. It must use Gemini and be deployed on Cloud Run.
- Submit by 16:00: a public GitHub repo with an Apache-2.0 licence, the live Cloud Run URL, and a video of 3 minutes or less.
- Never commit secrets: API keys, tokens, `.env`. Use only code and assets we have rights to.
- The repo (`hloh42/justbuildlah-cookoredi`) is **public**, so every push is a publish. A pre-push hook scans every pushed commit for keys, tokens and `.env`. If it blocks, take the secret out of the commits and tell the owner. **Never use `--no-verify`** and never edit `.git/hooks/`.
- The judges score: Gemini use; a hard problem and how it was verified; the core task working end to end on the deployed URL; a wow moment.

## Rules that never bend

- **Models:**
  - `gemini-4-hydrogen` for text and audio;
  - `antigravity-preview-09-2026` (managed agent) for building;
  - `gemini-decision-1` for checking.
  - Never `gemini-4-carbon`, `deep-research-max`, `gemini-2.x`/`1.5`, `generate_content` or the old SDKs. The budget is $50.
- **Docs before code:** fetch the doc pages through the gemini docs MCP before writing any Gemini call. Docs beat this file; record the difference in `NOTES.md`.
- **Evidence or it didn't happen:** every PASS has a command and its real output in `work/`.
- **Guardrails** (details in EXPERTISE §E5):
  - spending endpoints need the passcode;
  - one agent run at a time, at most 10 per hour;
  - every agent run has a token cap;
  - the PASS rule lives in code.
- **Small and live:** keep the stack to Python, FastAPI and one HTML page; keep state in memory (max 1 instance). Deploy after every WO.
- **Owner gates:** ask the owner only at the ship loop's two gates, or when a human action is needed (billing, keys, GitHub permissions, clicking a window). Say exactly what to click or run.
- **Timeboxes are real.** At 80 % of a timebox, propose the cut line. 15:30 is a hard stop.
