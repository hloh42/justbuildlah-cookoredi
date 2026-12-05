"""WO-0 one-shot local spike: run 1 managed-agent call adding slugify to cook-oredi-demo-target."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.builder import (
    delete_environment_best_effort,
    diff_touches_existing_tests,
    extract_evidence_json,
    make_genai_client,
    poll_builder_run,
    start_builder_run,
)

REPO_URL = "https://github.com/hloh42/cook-oredi-demo-target"
TICKET_ID = "wo0"
TITLE = "Add slugify helper to demo_lib.text"
CRITERIA = [
    "demo_lib.text.slugify('Hello, World!') returns 'hello-world'.",
    "demo_lib.text.slugify collapses consecutive whitespace and punctuation into a single hyphen.",
    "demo_lib.text.slugify strips leading and trailing hyphens and returns '' for empty or punctuation-only input.",
]


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    client = make_genai_client()

    t0 = time.monotonic()
    started = start_builder_run(
        client=client,
        ticket_id=TICKET_ID,
        title=TITLE,
        criteria=CRITERIA,
        repo_url=REPO_URL,
        max_total_tokens=50000,
    )
    print(f"Started interaction={started['interaction_id']} env={started['environment_id']} status={started['status']}", flush=True)

    env_id = started["environment_id"]
    polled = started
    while polled["status"] in ("queued", "in_progress"):
        time.sleep(5)
        polled = poll_builder_run(client, started["interaction_id"])
        env_id = polled.get("environment_id") or env_id
        elapsed = round(time.monotonic() - t0, 1)
        print(f"  [{elapsed}s] status={polled['status']} tokens={polled['total_tokens']}", flush=True)

    elapsed = round(time.monotonic() - t0, 1)
    deleted = delete_environment_best_effort(client, env_id)
    print(f"Final status={polled['status']} elapsed={elapsed}s tokens={polled['total_tokens']} env_deleted={deleted}", flush=True)

    if polled["status"] != "completed":
        print(f"FAIL: {polled['failure_reason']}\nRaw: {polled['output_text'][:500]}", file=sys.stderr)
        return 1

    ev = extract_evidence_json(polled["output_text"])
    touched_old = diff_touches_existing_tests(ev.diff, TICKET_ID)

    summary = {
        "interaction_id": started["interaction_id"],
        "environment_id": env_id,
        "env_deleted": deleted,
        "elapsed_s": elapsed,
        "total_tokens": polled["total_tokens"],
        "test_exit_code": ev.test_exit_code,
        "red_then_green": ev.red_then_green,
        "touched_existing_tests": touched_old,
        "diff_lines": len(ev.diff.splitlines()),
        "summary": ev.summary,
        "test_command": ev.test_command,
        "test_output": ev.test_output,
    }
    print(json.dumps(summary, indent=2))

    if ev.test_exit_code != 0 or not ev.red_then_green or touched_old or not ev.diff.strip():
        print("FAIL: evidence checks failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
