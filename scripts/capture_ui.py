"""Capture real Cook Oredi? UI screenshots from a local uvicorn instance."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "devlog" / "video" / "captures"
OUT.mkdir(parents=True, exist_ok=True)
PORT = 18088
URL = f"http://127.0.0.1:{PORT}"


def wait_ready(url: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("Server did not become ready in time")


def main() -> None:
    env = os.environ.copy()
    env.setdefault("APP_PASSCODE", "demo-capture")
    server = subprocess.Popen(
        [str(ROOT / ".venv" / "bin" / "uvicorn"), "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        wait_ready(URL)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            # 1) Desktop 1440x900 crisp 2x captures
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            page.goto(URL, wait_until="domcontentloaded")
            page.wait_for_selector("#criteria-view .crit", timeout=8000)
            page.wait_for_timeout(600)

            # Shot 1: PASS + Factory Rules (default state)
            page.screenshot(path=str(OUT / "ui_pass_rules.png"))
            print("Saved ui_pass_rules.png")

            # Shot 2: PASS + Tech Log expanded
            page.click("#evidence-details summary")
            page.wait_for_timeout(350)
            page.screenshot(path=str(OUT / "ui_pass_techlog.png"))
            print("Saved ui_pass_techlog.png")
            page.click("#evidence-details summary")
            page.wait_for_timeout(200)

            # Shot 3: PASS + New Order tab (with Write order / Sabotage toggle open)
            page.click("#tab-order")
            page.wait_for_timeout(250)
            page.click("#view-order details summary")
            page.wait_for_timeout(350)
            page.screenshot(path=str(OUT / "ui_new_order.png"))
            print("Saved ui_new_order.png")

            # Shot 4: FAIL (Sabotage C3 refusal) + Factory Rules
            page.click("#tab-rules")
            page.click("#chip-fail")
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "ui_fail_sabotage.png"))
            print("Saved ui_fail_sabotage.png")

            # Shot 5: Mobile 390x844 PASS Eval Card
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.goto(URL, wait_until="domcontentloaded")
            mpage.wait_for_selector("#criteria-view .crit", timeout=8000)
            mpage.wait_for_timeout(500)
            mpage.screenshot(path=str(OUT / "ui_mobile_pass.png"))
            print("Saved ui_mobile_pass.png")

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    main()
