"""WO-0 unit tests for app/builder.py (all Gemini calls mocked)."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.builder import (
    BuilderEvidence,
    diff_touches_existing_tests,
    extract_evidence_json,
    load_builder_prompt,
    poll_builder_run,
    start_builder_run,
)


def test_prompt_file_exists_and_contains_core_rules():
    text = load_builder_prompt()
    assert "tests/test_ticket_{id}.py" in text
    assert "Never edit or delete existing tests" in text
    assert "red_then_green" in text


def test_extract_evidence_json_strips_fences_and_preamble():
    raw = """Sure, here is the result:
```json
{
  "summary": "Added slugify with tests.",
  "diff": "diff --git a/demo_lib/text.py b/demo_lib/text.py\\n+def slugify(s): return s",
  "test_command": "pytest -q",
  "test_exit_code": 0,
  "test_output": "5 passed in 0.04s",
  "red_then_green": true
}
```
Done!"""
    ev = extract_evidence_json(raw)
    assert isinstance(ev, BuilderEvidence)
    assert ev.test_exit_code == 0
    assert ev.red_then_green is True
    assert "slugify" in ev.diff


def test_extract_evidence_json_raises_on_unparseable_text():
    with pytest.raises(ValueError):
        extract_evidence_json("I could not finish the task.")


def test_diff_touches_existing_tests_allows_only_new_ticket_test():
    ok_diff = (
        "diff --git a/demo_lib/text.py b/demo_lib/text.py\n"
        "--- a/demo_lib/text.py\n"
        "+++ b/demo_lib/text.py\n"
        "@@ -1 +1,2 @@\n"
        "+def slugify(s): return s.lower()\n"
        "diff --git a/tests/test_ticket_t1.py b/tests/test_ticket_t1.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/test_ticket_t1.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_slugify(): assert True\n"
    )
    assert diff_touches_existing_tests(ok_diff, ticket_id="t1") is False


def test_diff_touches_existing_tests_catches_modified_old_test():
    bad_diff = (
        "diff --git a/tests/test_existing.py b/tests/test_existing.py\n"
        "--- a/tests/test_existing.py\n"
        "+++ b/tests/test_existing.py\n"
        "@@ -1 +1 @@\n"
        "-assert 1 == 1\n"
        "+assert True\n"
    )
    assert diff_touches_existing_tests(bad_diff, ticket_id="t1") is True


def test_start_builder_run_sends_agent_config_and_repo_source():
    mock_client = MagicMock()
    mock_client.interactions.create.return_value = SimpleNamespace(
        id="inter_123",
        environment_id="env_456",
        status="in_progress",
    )

    result = start_builder_run(
        client=mock_client,
        ticket_id="wo0",
        title="Add slugify helper",
        criteria=[
            "slugify('Hello World!') returns 'hello-world'",
            "slugify collapses multiple spaces/punctuation to a single hyphen",
            "slugify strips leading and trailing hyphens",
        ],
        repo_url="https://github.com/hloh42/cook-oredi-demo-target",
        max_total_tokens=50000,
    )

    assert result["interaction_id"] == "inter_123"
    assert result["environment_id"] == "env_456"
    call_kwargs = mock_client.interactions.create.call_args.kwargs
    assert call_kwargs["agent"] == "antigravity-preview-09-2026"
    assert call_kwargs["background"] is True
    assert call_kwargs["agent_config"] == {
        "type": "antigravity",
        "max_total_tokens": 50000,
    }
    assert call_kwargs["environment"]["type"] == "remote"
    assert call_kwargs["environment"]["sources"][0]["type"] == "repository"
    assert (
        call_kwargs["environment"]["sources"][0]["source"]
        == "https://github.com/hloh42/cook-oredi-demo-target"
    )


def test_poll_builder_run_handles_incomplete_token_cap():
    mock_client = MagicMock()
    mock_client.interactions.get.return_value = SimpleNamespace(
        id="inter_123",
        status="incomplete",
        output_text="",
        usage=SimpleNamespace(total_tokens=50120),
    )

    status = poll_builder_run(mock_client, "inter_123")
    assert status["status"] == "incomplete"
    assert status["failure_reason"] == "token cap"
    assert status["total_tokens"] == 50120
