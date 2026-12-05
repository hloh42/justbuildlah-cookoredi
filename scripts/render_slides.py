"""Render crisp 1920x1080 editorial slides for Cook Oredi? demo video via Playwright."""
from __future__ import annotations

import base64
import html
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
CAPTURES = ROOT / "devlog" / "video" / "captures"
SLIDES = ROOT / "devlog" / "video" / "slides"
SLIDES.mkdir(parents=True, exist_ok=True)


def img_data_uri(name: str) -> str:
    data = (CAPTURES / name).read_bytes()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


BASE_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');
:root {
  --bg: #f9fafb;
  --surface: #ffffff;
  --subtle: #f1f5f9;
  --border: rgba(15, 23, 42, 0.09);
  --border-strong: rgba(15, 23, 42, 0.16);
  --ink: #0f172a;
  --muted: #64748b;
  --accent: #b45309;
  --accent-soft: #fef3c7;
  --pass: #059669;
  --pass-soft: #ecfdf5;
  --fail: #dc2626;
  --fail-soft: #fef2f2;
  --shadow: 0 28px 60px -20px rgba(15, 23, 42, 0.14);
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  width: 1920px;
  height: 1080px;
  overflow: hidden;
  background: var(--bg);
  color: var(--ink);
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  -webkit-font-smoothing: antialiased;
}
.canvas {
  width: 1920px;
  height: 1080px;
  padding: 56px 84px 60px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background:
    radial-gradient(900px 500px at 90% -10%, rgba(180, 83, 9, 0.06), transparent 60%),
    radial-gradient(800px 500px at -5% 105%, rgba(5, 150, 105, 0.05), transparent 60%),
    var(--bg);
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 20px;
  border-bottom: 1px solid var(--border);
}
.brand {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.025em;
}
.brand-dot {
  width: 12px;
  height: 12px;
  border-radius: 999px;
  background: var(--accent);
}
.brand-sub {
  font-weight: 500;
  color: var(--muted);
  font-size: 19px;
}
.step-pill {
  font-family: "JetBrains Mono", monospace;
  font-size: 16px;
  font-weight: 500;
  color: var(--muted);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 8px 18px;
}
.kicker {
  font-family: "JetBrains Mono", monospace;
  font-size: 17px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.12em;
  color: var(--accent);
  margin-bottom: 14px;
}
.kicker.pass { color: var(--pass); }
.kicker.fail { color: var(--fail); }
h1 {
  font-size: 68px;
  font-weight: 800;
  letter-spacing: -0.04em;
  line-height: 1.06;
  color: var(--ink);
}
h2 {
  font-size: 50px;
  font-weight: 800;
  letter-spacing: -0.035em;
  line-height: 1.1;
  color: var(--ink);
}
.lead {
  font-size: 27px;
  line-height: 1.48;
  color: var(--muted);
  margin-top: 20px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 28px;
  box-shadow: var(--shadow);
}
.pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 32px;
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 999px;
  padding: 12px 22px;
  font-size: 19px;
  font-weight: 600;
  color: var(--ink);
}
.pill .dot {
  width: 9px;
  height: 9px;
  border-radius: 999px;
  background: var(--pass);
}
.pill.amber .dot { background: var(--accent); }
.pill.fail .dot { background: var(--fail); }
.browser {
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 24px;
  overflow: hidden;
  box-shadow: var(--shadow);
}
.browser-bar {
  height: 40px;
  background: #f1f5f9;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  padding: 0 18px;
  gap: 8px;
}
.browser-dot {
  width: 11px;
  height: 11px;
  border-radius: 999px;
  background: #cbd5e1;
}
.browser-url {
  margin-left: 14px;
  font-family: "JetBrains Mono", monospace;
  font-size: 14px;
  color: var(--muted);
}
.browser img {
  display: block;
  width: 100%;
  height: auto;
}
.phone {
  width: 396px;
  padding: 14px;
  border-radius: 46px;
  background: #0f172a;
  box-shadow: 0 36px 70px -20px rgba(15, 23, 42, 0.35);
}
.phone img {
  width: 100%;
  display: block;
  border-radius: 34px;
}
.footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 18px;
  border-top: 1px solid var(--border);
  font-size: 17px;
  color: var(--muted);
}
.mono { font-family: "JetBrains Mono", monospace; }
"""


def wrap_slide(step: str, section_name: str, body_html: str, footer_right: str = "JustBuildLah · Google Cloud Run · Dec 5, 2026") -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>{BASE_CSS}</style>
</head>
<body>
  <div class="canvas">
    <div class="topbar">
      <div class="brand">
        <span class="brand-dot"></span>
        <span>Cook Oredi?</span>
        <span class="brand-sub">· Dark Software Factory</span>
      </div>
      <div class="step-pill">{html.escape(step)} · {html.escape(section_name)}</div>
    </div>
    <div style="flex:1; display:flex; align-items:center;">
      {body_html}
    </div>
    <div class="footer">
      <span>Shout your order. It only comes out when it's cooked oredi.</span>
      <span class="mono">{html.escape(footer_right)}</span>
    </div>
  </div>
</body>
</html>"""


def build_slides() -> dict[str, str]:
    ui_pass = img_data_uri("ui_pass_rules.png")
    ui_tech = img_data_uri("ui_pass_techlog.png")
    ui_order = img_data_uri("ui_new_order.png")
    ui_fail = img_data_uri("ui_fail_sabotage.png")
    ui_mobile = img_data_uri("ui_mobile_pass.png")

    slides: dict[str, str] = {}

    # 01_hook
    slides["01_hook"] = wrap_slide(
        "01 / 08",
        "THE PROMISE",
        f"""
        <div style="display:grid; grid-template-columns: 1.25fr 0.75fr; gap: 64px; align-items:center; width:100%;">
          <div>
            <div class="kicker">Lights-Out Dark Software Factory</div>
            <h1 style="font-size: 86px;">Cook Oredi?</h1>
            <p class="lead" style="font-size: 31px; color: #334155; max-width: 780px;">
              Shout a feature request in a voice note away from your desk.
              The factory builds, independently tests, grades with calibrated probabilities,
              and only pings you to ship when it's proven cooked.
            </p>
            <div class="pill-row">
              <div class="pill amber"><span class="dot"></span>Voice Note → 3 Criteria</div>
              <div class="pill"><span class="dot"></span>Remote TDD Sandbox</div>
              <div class="pill"><span class="dot"></span>Independent P(yes) Gate</div>
            </div>
          </div>
          <div style="display:flex; justify-content:center;">
            <div class="phone">
              <img src="{ui_mobile}" alt="Cook Oredi mobile eval card" />
            </div>
          </div>
        </div>
        """,
    )

    # 02_problem
    slides["02_problem"] = wrap_slide(
        "02 / 08",
        "THE HARD PROBLEM",
        """
        <div style="width:100%;">
          <div class="kicker">Beyond Vibe Coding</div>
          <h2>You can't read a diff on a phone — and agents can't mark their own homework.</h2>
          <div style="display:grid; grid-template-columns: 1fr 1fr; gap: 36px; margin-top: 44px;">
            <div class="card" style="padding: 40px; border-color: rgba(220,38,38,0.22); background: #fffafa;">
              <div class="kicker fail" style="margin-bottom: 18px;">Status Quo · Vibe Coding</div>
              <div style="display:flex; flex-direction:column; gap: 22px; font-size: 24px; color: #334155;">
                <div><strong style="color:#dc2626;">✕</strong> Blind trust or wait until you're back at a desk</div>
                <div><strong style="color:#dc2626;">✕</strong> Builder self-reports "tests passed" — easy to game</div>
                <div><strong style="color:#dc2626;">✕</strong> Uncalibrated "looks good to me" with zero proof</div>
                <div><strong style="color:#dc2626;">✕</strong> Broken code leaks straight into your branch</div>
              </div>
            </div>
            <div class="card" style="padding: 40px; border-color: rgba(5,150,105,0.28); background: #f8fffb;">
              <div class="kicker pass" style="margin-bottom: 18px;">Cook Oredi? · Evidence in 5 Seconds</div>
              <div style="display:flex; flex-direction:column; gap: 22px; font-size: 24px; color: #0f172a;">
                <div><strong style="color:#059669;">✓</strong> 3 testable acceptance criteria <em>before</em> code exists</div>
                <div><strong style="color:#059669;">✓</strong> Independent <span class="mono" style="font-size:21px;">git apply &amp;&amp; pytest</span> replay in Python</div>
                <div><strong style="color:#059669;">✓</strong> Separate model scores calibrated <span class="mono" style="font-size:21px;">P(yes)</span> per criterion</div>
                <div><strong style="color:#059669;">✓</strong> Hard PASS rule in code — human owns the 1-tap ship</div>
              </div>
            </div>
          </div>
        </div>
        """,
    )

    # 03_rules_order
    slides["03_rules_order"] = wrap_slide(
        "03 / 08",
        "FACTORY RULES & VOICE ORDER",
        f"""
        <div style="display:grid; grid-template-columns: 1.38fr 0.62fr; gap: 44px; align-items:center; width:100%;">
          <div class="browser">
            <div class="browser-bar">
              <span class="browser-dot"></span><span class="browser-dot"></span><span class="browser-dot"></span>
              <span class="browser-url">cook-oredi-432615502002.asia-southeast1.run.app</span>
            </div>
            <img src="{ui_order}" alt="Cook Oredi New Order UI" />
          </div>
          <div style="display:flex; flex-direction:column; gap: 22px;">
            <div>
              <div class="kicker">Govern Once, Run Hands-Off</div>
              <h2 style="font-size: 40px;">Factory Rules + Voice Order</h2>
            </div>
            <div class="card" style="padding: 24px 26px;">
              <div style="font-size:20px; font-weight:700; margin-bottom:6px;">1. Factory Rules (Set Once)</div>
              <div style="font-size:18px; color:var(--muted);">North Star focus, Must-Follow rules, Pass Bar (80%), and Auto-Retries govern all 3 agents autonomously.</div>
            </div>
            <div class="card" style="padding: 24px 26px;">
              <div style="font-size:20px; font-weight:700; margin-bottom:6px;">2. Shout Your Order</div>
              <div style="font-size:18px; color:var(--muted);">Hold-to-talk audio, upload a voice note, or click <strong>Sample order</strong> (SG PayNow dinner bill splitter).</div>
            </div>
            <div class="card" style="padding: 24px 26px;">
              <div style="font-size:20px; font-weight:700; margin-bottom:6px;">3. Auto-Cook Pipeline</div>
              <div style="font-size:18px; color:var(--muted);">Immediately dispatches into an isolated remote sandbox — rate-limited to 1 concurrent run (HTTP 429 guard).</div>
            </div>
          </div>
        </div>
        """,
    )

    # 04_eval_pass
    slides["04_eval_pass"] = wrap_slide(
        "04 / 08",
        "5-SECOND EVAL CARD (PASS)",
        f"""
        <div style="display:grid; grid-template-columns: 1.32fr 0.68fr; gap: 40px; align-items:center; width:100%;">
          <div class="browser">
            <div class="browser-bar">
              <span class="browser-dot"></span><span class="browser-dot"></span><span class="browser-dot"></span>
              <span class="browser-url">cook-oredi · Independent Eval · PASS</span>
            </div>
            <img src="{ui_pass}" alt="Cook Oredi PASS Eval Card" />
          </div>
          <div style="display:flex; flex-direction:column; gap: 20px;">
            <div>
              <div class="kicker pass">Cook Oredi — Ready to Ship</div>
              <h2 style="font-size: 38px;">Calibrated Proof + 1-Tap Tapau!</h2>
            </div>
            <div class="card" style="padding: 22px 24px; border-color: rgba(5,150,105,0.3); background: var(--pass-soft);">
              <div class="mono" style="font-size:22px; font-weight:700; color:var(--pass);">96% · 94% · 93%</div>
              <div style="font-size:17px; color:#065f46; margin-top:6px;">All 3 criteria clear the 80% Pass Bar + <span class="mono">11 passed in 0.03s</span>.</div>
            </div>
            <div class="browser" style="border-radius:18px;">
              <img src="{ui_tech}" alt="Tech log with diff and pytest" style="object-fit:cover; object-position: 0% 82%; height: 295px;" />
            </div>
            <div style="font-size:18px; color:var(--muted);">
              Inspect <span class="mono" style="color:var(--ink);">pytest</span>, unified diff &amp; state timeline — or tap <strong>Tapau!</strong> to open a GitHub PR or download <span class="mono">.patch</span>.
            </div>
          </div>
        </div>
        """,
    )

    # 05_sabotage_fail
    slides["05_sabotage_fail"] = wrap_slide(
        "05 / 08",
        "WOW MOMENT · SABOTAGE C3 REFUSAL",
        f"""
        <div style="display:grid; grid-template-columns: 1.34fr 0.66fr; gap: 40px; align-items:center; width:100%;">
          <div class="browser" style="border-color: rgba(220,38,38,0.28);">
            <div class="browser-bar">
              <span class="browser-dot"></span><span class="browser-dot"></span><span class="browser-dot"></span>
              <span class="browser-url">cook-oredi · Checker Test · Sabotage Criterion 3</span>
            </div>
            <img src="{ui_fail}" alt="Cook Oredi FAIL Sabotage C3" />
          </div>
          <div style="display:flex; flex-direction:column; gap: 20px;">
            <div>
              <div class="kicker fail">Caught Red-Handed</div>
              <h2 style="font-size: 38px;">Tests Passed. Auntie Still Refused It.</h2>
            </div>
            <div class="card" style="padding: 24px 26px; border-color: rgba(220,38,38,0.32); background: var(--fail-soft);">
              <div style="font-size:19px; font-weight:700; color:var(--fail);">Alamak, not cooked yet.</div>
              <div style="font-size:18px; color:#7f1d1d; margin-top:8px;">
                Builder skipped WhatsApp links (Criterion 3) while <strong>10 unit tests still passed</strong>.
              </div>
              <div class="mono" style="font-size:18px; font-weight:600; color:var(--fail); margin-top:12px;">
                Live smoke: 92% · 82% · 1% (1.88 s)<br/>
                Recorded demo card: 95% · 91% · 11%
              </div>
            </div>
            <div class="card" style="padding: 22px 26px;">
              <div style="font-size:19px; font-weight:700; margin-bottom:6px;">Zero Silent Regressions</div>
              <div style="font-size:17px; color:var(--muted);">
                <strong>Nothing leaves the kitchen.</strong> No Apply button is offered. On normal runs, the factory feeds the failed criterion back and <strong>auto-retries in the same remote sandbox</strong>.
              </div>
            </div>
          </div>
        </div>
        """,
    )

    # 06_architecture
    slides["06_architecture"] = wrap_slide(
        "06 / 08",
        "ARCHITECTURE & 3 GEMINI ROLES",
        """
        <div style="width:100%;">
          <div class="kicker">Three Specialized Gemini Roles · Strict Separation</div>
          <h2>Builder Never Marks Its Own Homework</h2>
          <div style="display:grid; grid-template-columns: repeat(4, 1fr); gap: 24px; margin-top: 40px;">
            <div class="card" style="padding: 30px; display:flex; flex-direction:column; gap:14px;">
              <div class="mono" style="font-size:15px; font-weight:600; color:var(--accent);">01 · TICKET WRITER</div>
              <div style="font-size:24px; font-weight:800;">gemini-4-hydrogen</div>
              <div style="font-size:18px; color:var(--muted); line-height:1.5;">
                Interactions API · inline audio + Factory Rules → structured JSON with 3 plain-English behavioral criteria.
              </div>
              <div class="mono" style="margin-top:auto; font-size:14px; color:#475569; background:var(--subtle); padding:8px 12px; border-radius:10px;">app/prompts/ticket_writer.txt</div>
            </div>
            <div class="card" style="padding: 30px; display:flex; flex-direction:column; gap:14px;">
              <div class="mono" style="font-size:15px; font-weight:600; color:#2563eb;">02 · MANAGED BUILDER</div>
              <div style="font-size:24px; font-weight:800;">antigravity-preview-09-2026</div>
              <div style="font-size:18px; color:var(--muted); line-height:1.5;">
                Remote Linux sandbox mounting target repo via <span class="mono">environment.sources</span>. Writes pytest first (red → green), capped at 50k tokens.
              </div>
              <div class="mono" style="margin-top:auto; font-size:14px; color:#475569; background:var(--subtle); padding:8px 12px; border-radius:10px;">app/prompts/managed_builder.txt</div>
            </div>
            <div class="card" style="padding: 30px; display:flex; flex-direction:column; gap:14px;">
              <div class="mono" style="font-size:15px; font-weight:600; color:#0f172a;">03 · PYTHON REPLAY</div>
              <div style="font-size:24px; font-weight:800;">Anti-Gaming Harness</div>
              <div style="font-size:18px; color:var(--muted); line-height:1.5;">
                Rejects edits to existing tests. Clones repo to <span class="mono">/tmp</span>, runs <span class="mono">git apply &amp;&amp; pytest -q</span> with secrets stripped from env.
              </div>
              <div class="mono" style="margin-top:auto; font-size:14px; color:#475569; background:var(--subtle); padding:8px 12px; border-radius:10px;">app/checker.py + harness.py</div>
            </div>
            <div class="card" style="padding: 30px; display:flex; flex-direction:column; gap:14px; border-color: rgba(5,150,105,0.35); background:#f8fffb;">
              <div class="mono" style="font-size:15px; font-weight:600; color:var(--pass);">04 · INDEPENDENT CHECKER</div>
              <div style="font-size:24px; font-weight:800;">gemini-decision-1</div>
              <div style="font-size:18px; color:#065f46; line-height:1.5;">
                Decisions API (<span class="mono">noul</span>, 0 output tokens). Grades <span class="mono">{criteria, diff, real_pytest}</span> — <strong>never sees builder's summary</strong>.
              </div>
              <div class="mono" style="margin-top:auto; font-size:14px; color:#065f46; background:var(--pass-soft); padding:8px 12px; border-radius:10px;">Hard PASS rule in Python</div>
            </div>
          </div>
          <div class="card" style="margin-top: 28px; padding: 22px 32px; display:flex; align-items:center; justify-content:space-between; background:#0f172a; color:#f8fafc;">
            <div style="font-size:20px; font-weight:600;">Built end-to-end today with Antigravity using the same loop:</div>
            <div class="mono" style="font-size:18px; color:#fbbf24;">Plan → TDD Build → Isolated Verifier → Staging → Prod</div>
          </div>
        </div>
        """,
    )

    # 07_numbers
    slides["07_numbers"] = wrap_slide(
        "07 / 08",
        "VERIFIED NUMBERS",
        """
        <div style="width:100%;">
          <div class="kicker pass">Evidence or It Didn't Happen · Real Measured Outputs</div>
          <h2>Verified End-to-End on Cloud Run Today</h2>
          <div style="display:grid; grid-template-columns: repeat(4, 1fr); gap: 26px; margin-top: 44px;">
            <div class="card" style="padding: 34px 30px;">
              <div class="mono" style="font-size:15px; color:var(--muted);">WO-2 · TICKET WRITER</div>
              <div style="font-size:56px; font-weight:800; letter-spacing:-0.04em; margin-top:14px; color:var(--ink);">25.47 s</div>
              <div class="mono" style="font-size:19px; color:var(--accent); font-weight:600; margin-top:6px;">2,580 tokens</div>
              <div style="font-size:17px; color:var(--muted); margin-top:18px; line-height:1.45;">
                <span class="mono">gemini-4-hydrogen</span> audio/text intake → 3 concrete testable criteria.
              </div>
            </div>
            <div class="card" style="padding: 34px 30px;">
              <div class="mono" style="font-size:15px; color:var(--muted);">WO-0 · MANAGED BUILDER</div>
              <div style="font-size:56px; font-weight:800; letter-spacing:-0.04em; margin-top:14px; color:var(--ink);">81.8 s</div>
              <div class="mono" style="font-size:19px; color:#2563eb; font-weight:600; margin-top:6px;">96,009 tokens</div>
              <div style="font-size:17px; color:var(--muted); margin-top:18px; line-height:1.45;">
                <span class="mono">antigravity-preview-09-2026</span> built <span class="mono">slugify</span> + 7 green tests; remote sandbox explicitly deleted.
              </div>
            </div>
            <div class="card" style="padding: 34px 30px; border-color: rgba(5,150,105,0.35); background:#f8fffb;">
              <div class="mono" style="font-size:15px; color:var(--pass);">WO-4 · INDEPENDENT CHECKER</div>
              <div style="font-size:56px; font-weight:800; letter-spacing:-0.04em; margin-top:14px; color:var(--pass);">1.88 s</div>
              <div class="mono" style="font-size:19px; color:var(--pass); font-weight:600; margin-top:6px;">0 output tokens</div>
              <div style="font-size:17px; color:#065f46; margin-top:18px; line-height:1.45;">
                <span class="mono">gemini-decision-1</span>:<br/>
                PASS <strong>93% · 89% · 94%</strong><br/>
                Sabotage <strong>92% · 82% · 1%</strong>
              </div>
            </div>
            <div class="card" style="padding: 34px 30px;">
              <div class="mono" style="font-size:15px; color:var(--muted);">GUARDRAILS &amp; SECURITY</div>
              <div style="font-size:56px; font-weight:800; letter-spacing:-0.04em; margin-top:14px; color:var(--ink);">22 / 22</div>
              <div class="mono" style="font-size:19px; color:var(--ink); font-weight:600; margin-top:6px;">pytest passing</div>
              <div style="font-size:17px; color:var(--muted); margin-top:18px; line-height:1.45;">
                Secret-stripped pytest env, <span class="mono">ALLOWED_REPOS</span> allowlist, passcode guard &amp; 429 concurrency lock.
              </div>
            </div>
          </div>
          <div style="margin-top:34px; font-size:19px; color:var(--muted);">
            Every command, token count, and verification table is recorded verbatim in <span class="mono" style="color:var(--ink);">work/WO-0..4.*.md</span> and <span class="mono" style="color:var(--ink);">NOTES.md</span>.
          </div>
        </div>
        """,
    )

    # 08_outro
    slides["08_outro"] = wrap_slide(
        "08 / 08",
        "TRY IT LIVE",
        """
        <div style="width:100%; text-align:center; display:flex; flex-direction:column; align-items:center;">
          <div class="kicker pass">Live on Google Cloud Run · Open Source Apache-2.0</div>
          <h1 style="font-size: 82px;">No vibe coding.<br/>Just build lah.</h1>
          <div style="display:grid; grid-template-columns: 1fr 1fr; gap: 28px; margin-top: 46px; width: 100%; max-width: 1580px; text-align:left;">
            <div class="card" style="padding: 32px 36px;">
              <div class="mono" style="font-size:15px; color:var(--muted); text-transform:uppercase;">Live Cloud Run URL</div>
              <div class="mono" style="font-size:19px; font-weight:600; color:var(--ink); margin-top:10px; white-space:nowrap;">
                https://cook-oredi-432615502002.asia-southeast1.run.app
              </div>
            </div>
            <div class="card" style="padding: 32px 36px;">
              <div class="mono" style="font-size:15px; color:var(--muted); text-transform:uppercase;">Public GitHub Repository (Apache-2.0)</div>
              <div class="mono" style="font-size:19px; font-weight:600; color:var(--ink); margin-top:10px; white-space:nowrap;">
                https://github.com/hloh42/justbuildlah-cookoredi
              </div>
            </div>
          </div>
          <div class="pill-row" style="justify-content:center; margin-top: 34px;">
            <div class="pill"><span class="dot"></span>Judges: Recorded PASS &amp; FAIL runs open immediately — no passcode needed</div>
            <div class="pill amber"><span class="dot"></span>Target Repo: hloh42/cook-oredi-demo-target</div>
          </div>
        </div>
        """,
    )

    return slides


def main() -> None:
    slides = build_slides()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = ctx.new_page()
        for sid, doc in slides.items():
            html_path = SLIDES / f"{sid}.html"
            png_path = SLIDES / f"{sid}.png"
            html_path.write_text(doc, encoding="utf-8")
            page.goto(f"file://{html_path}", wait_until="domcontentloaded")
            page.wait_for_timeout(250)
            page.screenshot(path=str(png_path))
            print(f"Rendered {png_path.name}")
        browser.close()


if __name__ == "__main__":
    main()
