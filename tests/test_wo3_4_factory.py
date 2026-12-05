"""WO-3 + WO-4 unit tests for hands-off builder, independent checker, auto-retry, PR/patch, and demos."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.models import TicketState
from app.store import RUN_STARTS, TICKETS
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_store():
    TICKETS.clear()
    RUN_STARTS.clear()
    yield
    TICKETS.clear()
    RUN_STARTS.clear()


def _mock_intake_interaction():
    return SimpleNamespace(
        id="inter_tw",
        status="completed",
        output_text=(
            '{"title": "Split SG dinner bill with PayNow", '
            '"summary": "Split bill with tax, PayNow QR payload, and WhatsApp links.", '
            '"criteria": ['
            '"Splits a $100 bill with 10% service charge and 9% GST across 3 people without losing a cent.", '
            '"Generates a valid PayNow QR payload for each person with their exact SGD amount.", '
            '"Creates a ready-to-tap WhatsApp link for each contact showing their share."'
            '], '
            '"needs_clarification": null}'
        ),
        usage=SimpleNamespace(total_tokens=400),
    )


def _mock_builder_start(inter_id="inter_b1", env_id="env_1"):
    return SimpleNamespace(id=inter_id, environment_id=env_id, status="in_progress")


def _mock_builder_completed(inter_id="inter_b1", env_id="env_1", ticket_id="t1", diff=None, red_then_green=True):
    sample_diff = diff or (
        "diff --git a/demo_lib/bill_splitter.py b/demo_lib/bill_splitter.py\n"
        "--- a/demo_lib/bill_splitter.py\n"
        "+++ b/demo_lib/bill_splitter.py\n"
        "@@ -1 +1,2 @@\n"
        "+def split_and_paynow(): pass\n"
        f"diff --git a/tests/test_ticket_{ticket_id}.py b/tests/test_ticket_{ticket_id}.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/tests/test_ticket_{ticket_id}.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_split(): assert True\n"
    )
    import json

    payload = json.dumps(
        {
            "summary": "Implemented split_and_paynow with tests.",
            "diff": sample_diff,
            "test_command": "pytest -q",
            "test_exit_code": 0,
            "test_output": "11 passed in 0.03s",
            "red_then_green": red_then_green,
        }
    )
    return SimpleNamespace(
        id=inter_id,
        environment_id=env_id,
        status="completed",
        output_text=payload,
        usage=SimpleNamespace(total_tokens=25000),
    )


def _mock_decisions(probs: list[float]):
    answers = {
        f"c{i}": SimpleNamespace(noul=p, confidence=max(p, 1.0 - p))
        for i, p in enumerate(probs, 1)
    }
    return SimpleNamespace(answers=answers)


def test_auto_cook_starts_immediately_and_blocks_concurrent_429(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "pass1")
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _mock_intake_interaction(),
        _mock_builder_start("b1", "env1"),
        _mock_intake_interaction(),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "ctx")

    r1 = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pass1"},
        data={"text": "Split dinner bill with PayNow", "auto_cook": "true"},
    )
    assert r1.status_code == 200
    t1 = r1.json()
    assert t1["state"] == TicketState.building.value
    assert t1["attempt"] == 1
    assert t1["interaction_id"] == "b1"

    # Second concurrent run gets 429
    r2 = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pass1"},
        data={"text": "Another order", "auto_cook": "true"},
    )
    assert r2.status_code == 429
    assert "Wah, kitchen full" in r2.json()["detail"]


def test_pass_flow_with_independent_pytest_and_pr_merge(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "pass1")
    monkeypatch.setenv("GITHUB_DEMO_PAT", "fake-pat-for-test")
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _mock_intake_interaction(),
        _mock_builder_start("b1", "env1"),
    ]
    mock_client.interactions.get.return_value = _mock_builder_completed("b1", "env1")
    mock_client.decisions.create.return_value = _mock_decisions([0.95, 0.92, 0.89])
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "ctx")
    monkeypatch.setattr(
        "app.harness.verify_diff_locally",
        lambda repo_url, diff: (0, "11 passed in 0.04s"),
    )
    monkeypatch.setattr(
        "app.harness.open_github_pr",
        lambda ticket, pat: ("https://github.com/hloh42/cook-oredi-demo-target/pull/7", 7, f"ticket-{ticket.id}"),
    )
    monkeypatch.setattr("app.harness.check_pr_merged", lambda repo_url, pr_num, pat: True)

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pass1"},
        data={"text": "Split dinner bill with PayNow", "auto_cook": "true"},
    )
    tid = r_create.json()["id"]
    mock_client.interactions.get.return_value = _mock_builder_completed("b1", "env1", ticket_id=tid)

    # Poll advances building -> checking -> passed
    r_poll = client.get(f"/api/tickets/{tid}")
    assert r_poll.status_code == 200
    t = r_poll.json()
    assert t["state"] == TicketState.passed.value
    assert len(t["scores"]) == 3
    assert all(s["passed"] for s in t["scores"])
    # Ensure checker did NOT receive builder_summary
    dec_input = mock_client.decisions.create.call_args.kwargs["input"]
    assert "Implemented split_and_paynow with tests." not in dec_input

    # Accept opens PR -> waiting_for_pr_merge
    r_acc = client.post(f"/api/tickets/{tid}/accept", headers={"X-Passcode": "pass1"})
    assert r_acc.status_code == 200
    assert r_acc.json()["state"] == TicketState.waiting_for_pr_merge.value
    assert r_acc.json()["pr_url"].endswith("/pull/7")

    # Next poll detects PR merged -> completed
    r_done = client.get(f"/api/tickets/{tid}")
    assert r_done.status_code == 200
    assert r_done.json()["state"] == TicketState.completed.value


def test_auto_retry_on_attempt1_fail_then_pass(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "pass1")
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _mock_intake_interaction(),
        _mock_builder_start("b1", "env1"),
        _mock_builder_start("b2", "env1"),  # auto-retry in same sandbox!
    ]
    mock_client.interactions.get.side_effect = [
        _mock_builder_completed("b1", "env1"),
        _mock_builder_completed("b2", "env1"),
    ]
    mock_client.decisions.create.side_effect = [
        _mock_decisions([0.94, 0.91, 0.22]),  # Attempt 1 fails C3
        _mock_decisions([0.96, 0.93, 0.90]),  # Attempt 2 passes all!
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "ctx")
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "11 passed"))

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pass1"},
        data={"text": "Split bill", "auto_cook": "true", "sabotage_c3": "false"},
    )
    tid = r_create.json()["id"]
    mock_client.interactions.get.side_effect = [
        _mock_builder_completed("b1", "env1", ticket_id=tid),
        _mock_builder_completed("b2", "env1", ticket_id=tid),
    ]

    # Poll 1: Attempt 1 fails C3 -> automatically triggers Attempt 2 in same sandbox
    r_p1 = client.get(f"/api/tickets/{tid}")
    assert r_p1.json()["state"] == TicketState.building.value
    assert r_p1.json()["attempt"] == 2
    assert r_p1.json()["interaction_id"] == "b2"
    retry_kwargs = mock_client.interactions.create.call_args_list[2].kwargs
    assert retry_kwargs["environment"] == "env1"
    assert retry_kwargs["previous_interaction_id"] == "b1"

    # Poll 2: Attempt 2 passes!
    r_p2 = client.get(f"/api/tickets/{tid}")
    assert r_p2.json()["state"] == TicketState.passed.value


def test_sabotage_c3_fails_immediately_without_retry(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "pass1")
    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _mock_intake_interaction(),
        _mock_builder_start("b1", "env1"),
    ]
    mock_client.interactions.get.return_value = _mock_builder_completed("b1", "env1")
    mock_client.decisions.create.return_value = _mock_decisions([0.94, 0.90, 0.12])
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "ctx")
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "10 passed"))

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pass1"},
        data={"text": "Split bill", "auto_cook": "true", "sabotage_c3": "true"},
    )
    tid = r_create.json()["id"]
    mock_client.interactions.get.return_value = _mock_builder_completed("b1", "env1", ticket_id=tid)

    r_poll = client.get(f"/api/tickets/{tid}")
    t = r_poll.json()
    assert t["state"] == TicketState.failed.value
    assert "Criterion 3" in (t["failure_reason"] or "")
    assert mock_client.environments.delete.called


def test_recorded_demos_accessible_without_passcode():
    r = client.get("/api/demos")
    assert r.status_code == 200
    demos = r.json()
    assert len(demos) == 2
    states = {d["state"] for d in demos}
    assert TicketState.completed.value in states or TicketState.passed.value in states
    assert TicketState.failed.value in states
    assert all(d["recorded_demo"] is True for d in demos)
