"""WO-7 TDD suite: Glass-Box Mission Control telemetry (context, models, tool calls, tokens) & customization."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.models import TicketState
from app.policy import ProductPolicy, set_policy
from app.store import BUDGET_LEDGER, RUN_STARTS, TICKETS
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_all(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_STATE_FILE", str(tmp_path / "mc_state.json"))
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())
    yield
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())


def test_prompts_defaults_and_context_preview_endpoints(monkeypatch, tmp_path):
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    (repo / "alpha.py").write_text("def alpha(): return 1\n")
    (repo / "beta.py").write_text("def beta(): return 2\n")
    monkeypatch.setenv("ALLOWED_REPOS", f"https://github.com/hloh42/cook-oredi-demo-target,{repo}")

    # 1) Default prompts & available models catalog endpoint
    r_defs = client.get("/api/prompts/defaults")
    assert r_defs.status_code == 200
    defs = r_defs.json()
    assert "ticket_writer" in defs["prompts"]
    assert "managed_builder" in defs["prompts"]
    assert "holdout_qa" in defs["prompts"]
    assert "checker" in defs["prompts"]
    assert "gemini-4-neon" in defs["models"]["text_models"]

    # 2) Context file listing + filtered context preview
    set_policy(
        ProductPolicy(
            repo_url=str(repo),
            selected_context_files=["beta.py"],
            custom_context="Always use integer cents.",
        )
    )
    r_ctx = client.get(f"/api/context/files?repo_url={repo}")
    assert r_ctx.status_code == 200
    cbody = r_ctx.json()
    paths = [f["path"] for f in cbody["files"]]
    assert "alpha.py" in paths and "beta.py" in paths
    # Because selected_context_files=['beta.py'], preview includes beta.py + custom_context, NOT alpha.py!
    assert "beta.py" in cbody["assembled_preview"]
    assert "Always use integer cents." in cbody["assembled_preview"]
    assert "def alpha" not in cbody["assembled_preview"]


def test_glass_box_spans_capture_context_models_tool_calls_and_granular_tokens(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "pw")

    # Customize models, token cap, prompt override, and custom context!
    set_policy(
        ProductPolicy(
            intake_model="gemini-4-neon",
            max_builder_tokens=77000,
            custom_context="CUSTOM_ARCH_NOTE: use Decimal rounding.",
            prompt_overrides={"ticket_writer": "CUSTOM_TW_SYSTEM_PROMPT"},
        )
    )

    intake_interaction = SimpleNamespace(
        id="inter_intake_1",
        status="completed",
        output_text=json.dumps(
            {
                "title": "Add GST rounding",
                "summary": "Round GST accurately.",
                "criteria": ["C1", "C2", "C3"],
                "needs_clarification": None,
            }
        ),
        usage=SimpleNamespace(
            total_input_tokens=420,
            total_output_tokens=110,
            total_thought_tokens=70,
            total_cached_tokens=0,
            total_tool_use_tokens=0,
            total_tokens=600,
        ),
        steps=[
            SimpleNamespace(type="thought", summary="Analyzing user request and custom context."),
        ],
    )

    builder_start = SimpleNamespace(id="inter_build_1", environment_id="env_box_9", status="in_progress")

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [intake_interaction, builder_start]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr(
        "app.intake.load_repo_context_bundle",
        lambda repo_url, selected_files=None, max_chars=10000: ("### demo_lib/bill.py\ndef calc(): pass", ["demo_lib/bill.py"]),
    )
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "5 passed in 0.02s"))

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pw"},
        data={"text": "Add GST rounding", "auto_cook": "true"},
    )
    assert r_create.status_code == 200
    created = r_create.json()
    tid = created["id"]

    # Verify custom intake model & prompt override & custom builder token cap were actually used!
    tw_call = mock_client.interactions.create.call_args_list[0].kwargs
    assert tw_call["model"] == "gemini-4-neon"
    assert tw_call["system_instruction"] == "CUSTOM_TW_SYSTEM_PROMPT"
    b_call = mock_client.interactions.create.call_args_list[1].kwargs
    assert b_call["agent_config"]["max_total_tokens"] == 77000

    # Verify Intake span already recorded exact context, model, thought step, and granular tokens!
    spans_by_stage = {s["stage"]: s for s in created["spans"]}
    assert "intake" in spans_by_stage
    in_span = spans_by_stage["intake"]
    assert in_span["model"] == "gemini-4-neon"
    assert in_span["system_prompt"] == "CUSTOM_TW_SYSTEM_PROMPT"
    assert "CUSTOM_ARCH_NOTE" in in_span["context_preview"]
    assert "demo_lib/bill.py" in in_span["context_files"]
    assert in_span["tokens"]["input_tokens"] == 420
    assert in_span["tokens"]["thought_tokens"] == 70
    assert in_span["tokens"]["total_tokens"] == 600
    assert any(st["kind"] == "thought" for st in in_span["steps"])

    # Now builder completes with rich tool call steps (bash + write_file + result)!
    diff_txt = (
        "diff --git a/demo_lib/bill.py b/demo_lib/bill.py\n+x=1\n"
        f"diff --git a/tests/test_ticket_{tid}.py b/tests/test_ticket_{tid}.py\n+def test_x(): assert True\n"
    )
    mock_client.interactions.get.return_value = SimpleNamespace(
        id="inter_build_1",
        environment_id="env_box_9",
        status="completed",
        output_text=json.dumps(
            {
                "summary": "Implemented GST",
                "diff": diff_txt,
                "test_command": "pytest -q",
                "test_exit_code": 0,
                "test_output": "5 passed",
                "red_then_green": True,
            }
        ),
        usage=SimpleNamespace(
            total_input_tokens=15000,
            total_output_tokens=2200,
            total_thought_tokens=3800,
            total_cached_tokens=10000,
            total_tool_use_tokens=1400,
            total_tokens=32400,
        ),
        steps=[
            SimpleNamespace(type="thought", summary="Writing failing pytest test first."),
            SimpleNamespace(type="function_call", id="fc1", name="bash", arguments={"command": "pytest -q"}),
            SimpleNamespace(type="function_result", call_id="fc1", name="bash", result="1 failed", is_error=True),
            SimpleNamespace(type="function_call", id="fc2", name="write_file", arguments={"path": "demo_lib/bill.py"}),
            SimpleNamespace(type="function_result", call_id="fc2", name="write_file", result="ok", is_error=False),
        ],
    )
    mock_client.decisions.create.return_value = SimpleNamespace(
        answers={f"c{i}": SimpleNamespace(noul=0.93, confidence=0.93) for i in (1, 2, 3)}
    )

    r_poll = client.get(f"/api/tickets/{tid}")
    assert r_poll.status_code == 200
    done = r_poll.json()
    assert done["state"] == TicketState.passed.value

    spans = {s["stage"]: s for s in done["spans"]}
    assert {"intake", "builder", "verifier", "checker"}.issubset(spans.keys())

    b_span = spans["builder"]
    assert b_span["model"] == "antigravity-preview-09-2026"
    assert b_span["environment_id"] == "env_box_9"
    assert b_span["tokens"]["tool_use_tokens"] == 1400
    assert b_span["tokens"]["total_tokens"] == 32400
    tool_names = [st["name"] for st in b_span["steps"] if st["kind"] == "tool_call"]
    assert "bash" in tool_names and "write_file" in tool_names

    c_span = spans["checker"]
    assert c_span["model"] == "gemini-decision-1"
    assert "CODE DIFF" in c_span["context_preview"]


def test_paired_steps_unwrap_textcontent_and_live_reverify_endpoint(tmp_path):
    from app.telemetry import extract_steps_from_interaction
    from app.models import Ticket
    from app.store import save_ticket
    import subprocess

    # 1) ThoughtStep.summary as list[TextContent] + paired call_id
    fake_it = SimpleNamespace(
        steps=[
            SimpleNamespace(type="thought", summary=[SimpleNamespace(text="**Plan**\nCheck repo first.")]),
            SimpleNamespace(type="function_call", id="c99", name="write_to_file", arguments={"TargetFile": "/workspace/repo/a.py"}),
            SimpleNamespace(type="function_result", call_id="c99", name="write_to_file", result="Created file", is_error=False),
        ]
    )
    traces = extract_steps_from_interaction(fake_it)
    assert len(traces) == 2  # paired into 1 thought + 1 tool row (not 3!)
    assert "TextContent" not in traces[0].summary
    assert "a.py" in traces[1].summary and "Created file" in traces[1].summary

    # 2) Live zero-token /api/tickets/{id}/verify endpoint runs real git apply + pytest -vv
    repo = tmp_path / "verify_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=repo, check=True)
    (repo / "calc.py").write_text("def double(x): return x * 2\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text("from calc import double\ndef test_d(): assert double(3) == 6\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    diff = (
        "diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/calc.py\n@@ -1 +1,2 @@\n"
        " def double(x): return x * 2\n+def triple(x): return x * 3\n"
        "diff --git a/tests/test_t99.py b/tests/test_t99.py\nnew file mode 100644\n--- /dev/null\n+++ b/tests/test_t99.py\n"
        "@@ -0,0 +1,2 @@\n+from calc import triple\n+def test_triple(): assert triple(4) == 12\n"
    )
    save_ticket(
        Ticket(
            id="t99",
            title="Add triple",
            summary="Triple int",
            criteria=["C1", "C2", "C3"],
            state=TicketState.passed,
            repo_url=str(repo),
            diff=diff,
        )
    )
    rv = client.post("/api/tickets/t99/verify")
    assert rv.status_code == 200
    vbody = rv.json()
    assert vbody["ok"] is True
    assert "test_triple" in vbody["output"]

