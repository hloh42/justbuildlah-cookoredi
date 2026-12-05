"""WO-8 TDD suite (Fix #1): Planner + Pre-Work Decider + Context-Budget Gate + Fresh-Context Sandbox Chaining."""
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
def clean_all(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_STATE_FILE", str(tmp_path / "wo8_state.json"))
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())
    yield
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())


def test_signature_map_auto_decomposition_and_depth_escalation(tmp_path):
    from app.context_gate import (
        SubTaskSpec,
        build_repo_signature_map,
        evaluate_and_gate_subtasks,
    )

    repo = tmp_path / "sig_repo"
    repo.mkdir()
    (repo / "mod_a.py").write_text(
        '"""Module A docstring."""\n\ndef calc_fee(cents: int) -> int:\n    return cents // 10\n\ndef _private():\n    return 0\n'
    )
    (repo / "mod_b.py").write_text("class Ledger:\n    def record(self, amt: int) -> None:\n        pass\n")

    sig_map, file_contents = build_repo_signature_map(str(repo))
    assert "def calc_fee(cents: int) -> int" in sig_map
    assert "class Ledger" in sig_map
    assert "_private" not in sig_map
    assert "mod_a.py" in file_contents and "mod_b.py" in file_contents

    # 1) Combined oversized subtask touching 2 files -> automatically decomposes by file within safe budget!
    big_code = "x = 1\n" * 4000  # ~24,000 chars (~10,900 code tokens per file)
    big_files = {"mod_a.py": big_code, "mod_b.py": big_code}
    oversized = [
        SubTaskSpec(
            id="st_combined",
            role="module_impl",
            title="Implement both modules",
            instructions="Update both mod_a and mod_b.",
            read_files=["mod_a.py", "mod_b.py"],
            write_files=["mod_a.py", "mod_b.py"],
            expected_output_tokens=6000,
        )
    ]
    # Single combined task (~10.9k + 10.9k + 6k + 2.5k = ~30.3k) exceeds 22k safe threshold,
    # whereas split per-file (~10.9k + 6k + 2.5k = ~19.4k each) fits <= 22k!
    gate_ok = evaluate_and_gate_subtasks(
        subtasks=oversized,
        file_contents=big_files,
        safe_worker_tokens=22000,
        max_depth=2,
    )
    assert gate_ok.status == "approved"
    assert gate_ok.decomposed is True
    assert len(gate_ok.subtasks) == 2
    assert gate_ok.subtasks[0].write_files == ["mod_a.py"]
    assert gate_ok.subtasks[1].write_files == ["mod_b.py"]
    assert all(st.estimated_tokens <= 22000 for st in gate_ok.subtasks)

    # 2) Irreducible single-file task exceeding threshold at max depth -> escalates cleanly BEFORE spawn!
    impossible = evaluate_and_gate_subtasks(
        subtasks=[
            SubTaskSpec(
                id="st_huge",
                role="module_impl",
                title="Rewrite huge monolith",
                instructions="Rewrite mod_a.",
                read_files=["mod_a.py"],
                write_files=["mod_a.py"],
                expected_output_tokens=8000,
            )
        ],
        file_contents={"mod_a.py": "y = 2\n" * 15000},
        safe_worker_tokens=20000,
        max_depth=2,
    )
    assert impossible.status == "blocked"
    assert "Subagent Dispatch Blocked" in (impossible.escalation_report or "")


def test_decider_blocks_weak_plan_before_spawning_any_sandbox(monkeypatch, tmp_path):
    repo = tmp_path / "decider_repo"
    repo.mkdir()
    (repo / "bill.py").write_text("def total(x: int) -> int: return x\n")

    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(repo))
    set_policy(
        ProductPolicy(
            repo_url=str(repo),
            use_planner_decider=True,
            decider_threshold=0.80,
        )
    )

    plan_json = json.dumps(
        {
            "title": "Vague change",
            "summary": "Do something to bill.",
            "criteria": ["Make it better", "Make it fast", "Handle stuff"],
            "needs_clarification": None,
            "complexity_tier": "quick",
            "subtasks": [
                {
                    "id": "st1_tests",
                    "role": "test_author",
                    "title": "Write tests",
                    "instructions": "Write tests.",
                    "read_files": ["bill.py"],
                    "write_files": ["tests/test_ticket.py"],
                    "expected_output_tokens": 3000,
                },
                {
                    "id": "st2_impl",
                    "role": "module_impl",
                    "title": "Implement bill",
                    "instructions": "Edit bill.py.",
                    "read_files": ["bill.py"],
                    "write_files": ["bill.py"],
                    "expected_output_tokens": 4000,
                },
            ],
        }
    )

    mock_client = MagicMock()
    # Planner succeeds, but Decider (gemini-decision-1) scores plan clarity at 0.18 -> MUST NOT spawn sandbox!
    mock_client.interactions.create.return_value = SimpleNamespace(
        id="inter_plan_1",
        status="completed",
        output_text=plan_json,
        usage=SimpleNamespace(total_input_tokens=300, total_output_tokens=220, total_tokens=520),
    )
    mock_client.decisions.create.return_value = SimpleNamespace(
        answers={
            "d1_clear_spec": SimpleNamespace(noul=0.18, confidence=0.90),
            "d2_criteria_covered": SimpleNamespace(noul=0.88, confidence=0.88),
            "d3_scoped_files": SimpleNamespace(noul=0.92, confidence=0.92),
        }
    )
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)

    res = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pw"},
        data={"text": "Make bill better somehow", "auto_cook": "true"},
    )
    assert res.status_code == 200
    body = res.json()
    # Paused in 'planned' before spending a single remote builder token!
    assert body["state"] == TicketState.planned.value
    assert body["plan_approved"] is False
    assert mock_client.interactions.create.call_count == 1  # ONLY planner ran, ZERO builder sandboxes!
    span_stages = [s["span_id"] for s in body["spans"]]
    assert "planner" in span_stages and "decider" in span_stages


def test_option_b_scoped_subtasks_reuse_sandbox_with_fresh_zero_history_context(monkeypatch, tmp_path):
    """Proves Option B Fix #1:
    Planner -> Context Gate -> Decider (PASS) ->
    Subtask 1 (test_author, provisions env_shared_1) ->
    Subtask 2 (module_impl, reuses env_shared_1 WITHOUT previous_interaction_id so context starts at 0!) ->
    Independent Verifier -> Checker -> PASSED.
    """
    repo = tmp_path / "optb_repo"
    repo.mkdir()
    (repo / "bill.py").write_text("def calc_gst(cents: int) -> int:\n    return round(cents * 0.09)\n")
    (repo / "unrelated_huge.py").write_text("UNRELATED_CONSTANT = 999\n")

    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(repo))
    set_policy(
        ProductPolicy(
            repo_url=str(repo),
            use_planner_decider=True,
            safe_worker_tokens=40000,
        )
    )

    plan_json = json.dumps(
        {
            "title": "Add exact cent splitter",
            "summary": "Split total cents across N people without losing remainder cents.",
            "criteria": [
                "Splits 100 cents across 3 people into [34, 33, 33].",
                "Raises ValueError when people count <= 0.",
                "Raises ValueError when cents < 0.",
            ],
            "needs_clarification": None,
            "complexity_tier": "standard",
            "subtasks": [
                {
                    "id": "st1_tests",
                    "role": "test_author",
                    "title": "Write failing unit tests",
                    "instructions": "Write pytest tests covering all 3 criteria.",
                    "read_files": ["bill.py"],
                    "write_files": ["tests/test_ticket.py"],
                    "expected_output_tokens": 3000,
                },
                {
                    "id": "st2_impl",
                    "role": "module_impl",
                    "title": "Implement split_cents in bill.py",
                    "instructions": "Implement split_cents(cents, n) in bill.py to pass the new tests.",
                    "read_files": ["bill.py"],
                    "write_files": ["bill.py"],
                    "expected_output_tokens": 4000,
                },
            ],
        }
    )

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        # 1) Planner
        SimpleNamespace(
            id="inter_plan",
            status="completed",
            output_text=plan_json,
            usage=SimpleNamespace(total_input_tokens=350, total_output_tokens=260, total_tokens=610),
        ),
        # 2) Subtask 1 (test_author) starts in fresh remote sandbox
        SimpleNamespace(id="inter_st1", environment_id="env_shared_1", status="in_progress"),
        # 3) Subtask 2 (module_impl) starts later on poll 1 in SAME env_shared_1 with NO previous_interaction_id!
        SimpleNamespace(id="inter_st2", environment_id="env_shared_1", status="in_progress"),
    ]
    mock_client.decisions.create.side_effect = [
        # 1) Pre-work Decider approves plan
        SimpleNamespace(
            answers={
                "d1_clear_spec": SimpleNamespace(noul=0.95, confidence=0.95),
                "d2_criteria_covered": SimpleNamespace(noul=0.93, confidence=0.93),
                "d3_scoped_files": SimpleNamespace(noul=0.96, confidence=0.96),
            }
        ),
        # 2) Post-work Independent Checker approves diff + pytest
        SimpleNamespace(
            answers={
                "c1": SimpleNamespace(noul=0.96, confidence=0.96),
                "c2": SimpleNamespace(noul=0.94, confidence=0.94),
                "c3": SimpleNamespace(noul=0.95, confidence=0.95),
            }
        ),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "4 passed in 0.02s"))

    # Create order -> Planner + Context Gate + Decider run -> Subtask 1 starts!
    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pw"},
        data={"text": "Split cents across N people without losing a cent", "auto_cook": "true"},
    )
    assert r_create.status_code == 200
    created = r_create.json()
    tid = created["id"]
    assert created["state"] == TicketState.building.value
    assert created["plan_approved"] is True
    assert created["subtask_index"] == 0
    assert len(created["subtasks"]) == 2

    # Verify Context Slicing on Subtask 1: bill.py was included, unrelated_huge.py was NOT!
    st1_call = mock_client.interactions.create.call_args_list[1].kwargs
    assert "calc_gst" in st1_call["input"]
    assert "UNRELATED_CONSTANT" not in st1_call["input"]
    assert st1_call["agent_config"]["max_total_tokens"] <= 40000

    # Poll 1: Subtask 1 (test_author) completes -> harness automatically dispatches Subtask 2 in SAME sandbox!
    final_diff = (
        "diff --git a/bill.py b/bill.py\n+def split_cents(c, n): ...\n"
        f"diff --git a/tests/test_ticket_{tid}.py b/tests/test_ticket_{tid}.py\n+def test_sc(): assert True\n"
    )
    mock_client.interactions.get.side_effect = [
        SimpleNamespace(
            id="inter_st1",
            environment_id="env_shared_1",
            status="completed",
            output_text='{"status": "red_confirmed", "test_file": "tests/test_ticket.py"}',
            usage=SimpleNamespace(total_input_tokens=2200, total_output_tokens=600, total_tokens=2800),
            steps=[],
        ),
        SimpleNamespace(
            id="inter_st2",
            environment_id="env_shared_1",
            status="completed",
            output_text=json.dumps(
                {
                    "summary": "Implemented split_cents",
                    "diff": final_diff,
                    "test_command": "pytest -q",
                    "test_exit_code": 0,
                    "test_output": "4 passed in 0.02s",
                    "red_then_green": True,
                }
            ),
            usage=SimpleNamespace(total_input_tokens=3100, total_output_tokens=800, total_tokens=3900),
            steps=[],
        ),
    ]

    r_p1 = client.get(f"/api/tickets/{tid}")
    p1 = r_p1.json()
    assert p1["state"] == TicketState.building.value
    assert p1["subtask_index"] == 1
    assert p1["interaction_id"] == "inter_st2"

    # CRITICAL ASSERTION: Subtask 2 reused env_shared_1 WITHOUT previous_interaction_id (fresh 0-token context!)
    st2_call = mock_client.interactions.create.call_args_list[2].kwargs
    assert st2_call["environment"] == "env_shared_1"
    assert "previous_interaction_id" not in st2_call
    assert "UNRELATED_CONSTANT" not in st2_call["input"]

    # Poll 2: Subtask 2 completes -> Verifier + Checker run -> PASSED!
    r_p2 = client.get(f"/api/tickets/{tid}")
    p2 = r_p2.json()
    assert p2["state"] == TicketState.passed.value
    span_ids = [s["span_id"] for s in p2["spans"]]
    assert {"planner", "context_gate", "decider", "subtask_1", "subtask_2", "verifier_1", "checker_1"}.issubset(
        set(span_ids)
    )
