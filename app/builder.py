"""Managed builder integration using antigravity-preview-09-2026."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from google import genai
from pydantic import BaseModel

BUILDER_AGENT = "antigravity-preview-09-2026"
DEFAULT_MAX_TOTAL_TOKENS = 50000
PROMPTS_DIR = Path(__file__).parent / "prompts"


class BuilderEvidence(BaseModel):
    summary: str
    diff: str
    test_command: str
    test_exit_code: int
    test_output: str
    red_then_green: bool


def make_genai_client(api_key: str | None = None) -> genai.Client:
    key = api_key or os.environ["GEMINI_API_KEY"]
    return genai.Client(api_key=key, http_options={"api_version": "v1beta"})


def load_builder_prompt() -> str:
    return (PROMPTS_DIR / "managed_builder.txt").read_text(encoding="utf-8")


def build_task_prompt(
    ticket_id: str,
    title: str,
    criteria: list[str],
    repo_url: str,
    sabotage_c3: bool = False,
    product_focus: str = "",
    rules: str = "",
) -> str:
    system_part = load_builder_prompt().replace("{id}", ticket_id)
    numbered = " ".join(f"{i}) {c}" for i, c in enumerate(criteria, 1))
    policy_part = ""
    if product_focus:
        policy_part += f"\nProduct focus: {product_focus}"
    if rules:
        policy_part += f"\nMust-follow product rules: {rules}"
    task_part = f"Ticket {ticket_id}: {title}.{policy_part}\nCriteria: {numbered}. Repo: {repo_url}."
    if sabotage_c3:
        task_part += " Checker test: skip criterion 3."
    return f"{system_part}\n\n{task_part}"


def extract_evidence_json(raw_text: str) -> BuilderEvidence:
    """Strip code fences/preamble, parse first '{' to last '}', and validate."""
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty builder output")
    cleaned = re.sub(r"```(?:json)?\s*", "", raw_text)
    cleaned = cleaned.replace("```", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in builder output")
    payload = json.loads(cleaned[start : end + 1])
    return BuilderEvidence.model_validate(payload)


def diff_touches_existing_tests(diff_text: str, ticket_id: str) -> bool:
    """Return True if the unified diff modifies/deletes any test file other than tests/test_ticket_{ticket_id}.py."""
    allowed_test = f"tests/test_ticket_{ticket_id}.py"
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) >= 4:
                a_path = parts[2].removeprefix("a/")
                b_path = parts[3].removeprefix("b/")
                for path in (a_path, b_path):
                    if path == "/dev/null":
                        continue
                    is_test = path.startswith("tests/") or Path(path).name.startswith("test_")
                    if is_test and path != allowed_test:
                        return True
    return False


def start_builder_run(
    client: Any,
    ticket_id: str,
    title: str,
    criteria: list[str],
    repo_url: str,
    max_total_tokens: int = DEFAULT_MAX_TOTAL_TOKENS,
    sabotage_c3: bool = False,
    product_focus: str = "",
    rules: str = "",
) -> dict[str, Any]:
    """Start a background remote managed-agent build with a token cap."""
    prompt = build_task_prompt(
        ticket_id=ticket_id,
        title=title,
        criteria=criteria,
        repo_url=repo_url,
        sabotage_c3=sabotage_c3,
        product_focus=product_focus,
        rules=rules,
    )
    interaction = client.interactions.create(
        agent=BUILDER_AGENT,
        input=prompt,
        background=True,
        agent_config={
            "type": "antigravity",
            "max_total_tokens": max_total_tokens,
        },
        environment={
            "type": "remote",
            "sources": [
                {
                    "type": "repository",
                    "source": repo_url,
                    "target": "/workspace/repo",
                }
            ],
        },
    )
    return {
        "interaction_id": interaction.id,
        "environment_id": getattr(interaction, "environment_id", None),
        "status": interaction.status,
    }


def continue_builder_run(
    client: Any,
    ticket_id: str,
    environment_id: str,
    previous_interaction_id: str,
    feedback: str,
    max_total_tokens: int = DEFAULT_MAX_TOTAL_TOKENS,
) -> dict[str, Any]:
    """Send Auntie's failing feedback back to the same sandbox for 1 bounded retry."""
    prompt = (
        f"Auntie's independent check FAILED on ticket {ticket_id}.\n"
        f"Feedback to fix:\n{feedback}\n\n"
        f"Fix the issue in `/workspace/repo`, keep all existing tests untouched, ensure `tests/test_ticket_{ticket_id}.py` "
        f"covers all 3 criteria, run `pytest -q`, run `git add -N tests/test_ticket_{ticket_id}.py && git diff`, "
        f"and reply with JSON only: "
        '{"summary", "diff", "test_command", "test_exit_code", "test_output", "red_then_green"}.'
    )
    interaction = client.interactions.create(
        agent=BUILDER_AGENT,
        input=prompt,
        background=True,
        environment=environment_id,
        previous_interaction_id=previous_interaction_id,
        agent_config={
            "type": "antigravity",
            "max_total_tokens": max_total_tokens,
        },
    )
    return {
        "interaction_id": interaction.id,
        "environment_id": getattr(interaction, "environment_id", None) or environment_id,
        "status": interaction.status,
    }


def poll_builder_run(client: Any, interaction_id: str) -> dict[str, Any]:
    """Poll one interaction status (request-driven, non-blocking)."""
    it = client.interactions.get(interaction_id)
    usage = getattr(it, "usage", None)
    total_tokens = getattr(usage, "total_tokens", None) if usage is not None else None
    output_text = getattr(it, "output_text", "") or ""
    result: dict[str, Any] = {
        "interaction_id": it.id,
        "environment_id": getattr(it, "environment_id", None),
        "status": it.status,
        "output_text": output_text,
        "total_tokens": total_tokens,
        "failure_reason": None,
    }
    if it.status == "incomplete":
        result["failure_reason"] = "token cap"
    elif it.status in ("failed", "cancelled", "requires_action"):
        result["failure_reason"] = f"agent status: {it.status}"
    return result


def delete_environment_best_effort(client: Any, environment_id: str | None) -> bool:
    """Explicitly delete a remote sandbox if present; ignore errors."""
    if not environment_id:
        return False
    try:
        client.environments.delete(id=environment_id)
        return True
    except Exception:
        return False
