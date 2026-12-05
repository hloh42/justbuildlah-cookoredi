"""Render a high-contrast 1280x720 video thumbnail for Cook Oredi?."""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
VID_DIR = ROOT / "devlog" / "video"
CAPTURES = VID_DIR / "captures"
OUT_HTML = VID_DIR / "thumbnail.html"
OUT_PNG = VID_DIR / "thumbnail.png"
OUT_JPG = VID_DIR / "thumbnail.jpg"


def img_data_uri(name: str) -> str:
    data = (CAPTURES / name).read_bytes()
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def main() -> None:
    mobile_uri = img_data_uri("ui_mobile_pass.png")
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@500;700;800;900&family=JetBrains+Mono:wght@600;700&display=swap');
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: 1280px;
  height: 720px;
  overflow: hidden;
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: #0b1120;
  color: #f8fafc;
  -webkit-font-smoothing: antialiased;
}}
.canvas {{
  position: relative;
  width: 1280px;
  height: 720px;
  padding: 58px 68px;
  display: grid;
  grid-template-columns: 1.28fr 0.72fr;
  align-items: center;
  gap: 36px;
  background:
    radial-gradient(640px 460px at 82% 20%, rgba(16, 185, 129, 0.24), transparent 62%),
    radial-gradient(620px 460px at 14% 92%, rgba(245, 158, 11, 0.22), transparent 60%),
    linear-gradient(135deg, #0b1120 0%, #111827 55%, #0f172a 100%);
}}
.grid-bg {{
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(255,255,255,0.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px);
  background-size: 48px 48px;
  pointer-events: none;
}}
.left {{
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  gap: 22px;
}}
.badge {{
  display: inline-flex;
  align-items: center;
  gap: 10px;
  width: fit-content;
  font-family: "JetBrains Mono", monospace;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.14);
  border: 1px solid rgba(251, 191, 36, 0.38);
  padding: 9px 18px;
  border-radius: 999px;
}}
.badge-dot {{
  width: 9px;
  height: 9px;
  border-radius: 999px;
  background: #fbbf24;
}}
h1 {{
  font-size: 106px;
  font-weight: 900;
  letter-spacing: -0.045em;
  line-height: 0.96;
  color: #ffffff;
}}
.sub {{
  font-size: 32px;
  font-weight: 600;
  line-height: 1.28;
  color: #cbd5e1;
  max-width: 680px;
}}
.sub strong {{
  color: #ffffff;
}}
.chips {{
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 8px;
}}
.chip {{
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-family: "JetBrains Mono", monospace;
  font-size: 18px;
  font-weight: 700;
  padding: 13px 20px;
  border-radius: 16px;
}}
.chip.pass {{
  background: rgba(16, 185, 129, 0.16);
  border: 1.5px solid rgba(52, 211, 153, 0.55);
  color: #6ee7b7;
}}
.chip.fail {{
  background: rgba(239, 68, 68, 0.16);
  border: 1.5px solid rgba(248, 113, 113, 0.55);
  color: #fca5a5;
}}
.models {{
  margin-top: 6px;
  font-family: "JetBrains Mono", monospace;
  font-size: 15px;
  color: #94a3b8;
  letter-spacing: 0.02em;
}}
.right {{
  position: relative;
  z-index: 2;
  display: flex;
  justify-content: center;
  align-items: center;
}}
.phone {{
  width: 286px;
  padding: 10px;
  border-radius: 38px;
  background: #020617;
  border: 2px solid rgba(255, 255, 255, 0.16);
  transform: rotate(-2deg);
  box-shadow:
    0 40px 80px -15px rgba(0, 0, 0, 0.65),
    0 0 0 1px rgba(255, 255, 255, 0.06);
}}
.phone img {{
  display: block;
  width: 100%;
  border-radius: 28px;
}}
.float-pill {{
  position: absolute;
  bottom: 28px;
  left: -24px;
  background: #059669;
  color: #ffffff;
  font-family: "JetBrains Mono", monospace;
  font-size: 15px;
  font-weight: 700;
  padding: 10px 18px;
  border-radius: 999px;
  box-shadow: 0 16px 32px rgba(5, 150, 105, 0.45);
  border: 1.5px solid rgba(255, 255, 255, 0.25);
}}
</style>
</head>
<body>
  <div class="canvas">
    <div class="grid-bg"></div>
    <div class="left">
      <div class="badge"><span class="badge-dot"></span>Dark Software Factory · Gemini + Cloud Run</div>
      <h1>Cook Oredi?</h1>
      <div class="sub"><strong>Voice note → Proven PR.</strong><br/>No vibe coding. Independent calibrated verification.</div>
      <div class="chips">
        <div class="chip pass">PASS · 96% 94% 93%</div>
        <div class="chip fail">SABOTAGE CAUGHT · 1%</div>
      </div>
      <div class="models">gemini-4-hydrogen · antigravity-preview-09-2026 · gemini-decision-1</div>
    </div>
    <div class="right">
      <div class="phone">
        <img src="{mobile_uri}" alt="Cook Oredi mobile card" />
      </div>
      <div class="float-pill">1.88 s Independent Check</div>
    </div>
  </div>
</body>
</html>"""
    OUT_HTML.write_text(html_doc, encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        page = ctx.new_page()
        page.goto(f"file://{OUT_HTML}", wait_until="domcontentloaded")
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT_PNG))
        browser.close()

    # Also export a crisp JPEG (< 2MB guaranteed for YouTube upload)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(OUT_PNG), "-q:v", "2", str(OUT_JPG)],
        check=True,
    )
    print(f"PNG: {OUT_PNG} ({OUT_PNG.stat().st_size // 1024} KB)")
    print(f"JPG: {OUT_JPG} ({OUT_JPG.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
