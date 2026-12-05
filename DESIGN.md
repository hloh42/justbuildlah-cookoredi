# DESIGN.md — Dark Factory Workbench System

## Surface Mode & Scene
- **Mode:** `Operate` (precision autonomous engineering workbench).
- **Physical Scene:** Late-evening engineering workstation; deep carbon-slate canvas (`#0c0e12`) paired with a warm-graphite navigation/composer rail (`#11141b`) and an optional daylight paper-slate mode (`data-theme="light"`).

## Typography
- **UI Sans:** `Geist` (`-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` fallback) — carries headings, controls, criteria, and navigation.
- **Technical Mono:** `Geist Mono` (`tabular-nums`) — reserved strictly for code diffs, file paths, SHAs, token metrics, and timestamps.
- **Fixed Role Scale:**
  - Run Title (`h1`): `1.1875rem` (`600`, `-0.022em`, `text-wrap: balance`)
  - Section Heading (`h2`): `0.9rem` (`600`, `-0.01em`, zero eyebrow kickers, `28px` top rhythm / `12px` bottom)
  - Body / Criteria: `0.875rem` (`400`, `1.55` leading, `max-width: 72ch`, `text-wrap: pretty`)
  - Tabular Data & Code: `0.77rem–0.8125rem` (`font-variant-numeric: tabular-nums`)

## Color Tokens
- **Surfaces (Dark Default):** `--bg-canvas: #0c0e12`, `--bg-rail: #11141b`, `--bg-elevated: #171b24`, `--bg-code: #080a0e`.
- **Ink:** `--ink: #eef2f6`, `--ink-secondary: #9aa5b4` (slate-tinted, ≥5.2:1 contrast), `--ink-muted: #687385`.
- **Dividers:** 1px hairlines (`--line: rgba(226, 232, 240, 0.08)`), never nested card borders.
- **Accent & Semantic States:** Restrained amber-copper (`--accent: #d97706`, `--accent-bright: #f59e0b`) reserved for the single primary action, active tab underline, and running indicator; `--ok: #34d399`, `--err: #f87171`, `--info: #60a5fa` always paired with text or stroke icons.

## Topology & Signature Move
- **Collapsible Split Workbench:** Persistent `308px` left rail (Composer + Run Queue) beside a full-height Inspector (`Overview`, `Diff & Replay`, `Agent Trace`, `Ledger & Coms`), with a 1-click sidebar toggle for full-width single-pane focus and structural stacking below `880px`.
- **Signature Move:** Horizontal **Pipeline Transit Track** (`Plan & Gate ── DAG Build ── Holdout QA ── Replay & Review ── Rubric Check`) connecting geometric station nodes along a continuous `1px` track that deep-links directly into the `Agent Trace` view.
