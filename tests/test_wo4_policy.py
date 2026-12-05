"""Unit tests for Product Owner policy governing all 3 agents autonomously."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.policy import ProductPolicy, set_policy
from app.store import RUN_STARTS, TICKETS
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_state():
    TICKETS.clear()
    RUN_STARTS.clear()
    set_policy(ProductPolicy())
    yield
    TICKETS.clear()
    RUN_STARTS.clear()
    set_policy(ProductPolicy())


def test_get_and_update_policy_enforces_passcode(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "secret")

    r_get = client.get("/api/policy")
    assert r_get.status_code == 200
    assert r_get.json()["pass_threshold"] == 0.80

    # PUT without passcode -> 401
    r_401 = client.put("/api/policy", json={"pass_threshold": 0.90})
    assert r_401.status_code == 401

    # PUT with passcode updates policy for all future loops
    r_ok = client.put(
        "/api/policy",
        headers={"X-Passcode": "secret"},
        json={
            "product_focus": "SG Hawker group ordering",
            "rules": "Never allow negative prices.",
            "pass_threshold": 0.90,
            "max_retries": 2,
            "repo_url": "https://github.com/hloh42/cook-oredi-demo-target",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["pass_threshold"] == 0.90
    assert r_ok.json()["max_retries"] == 2
    assert "SG Hawker" in r_ok.json()["product_focus"]


def test_policy_governs_intake_builder_and_checker_threshold(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "secret")
    set_policy(
        ProductPolicy(
            product_focus="Zero-cent-loss SG PayNow splitter",
            rules="Always reject negative totals.",
            pass_threshold=0.90,
            max_retries=0,
        )
    )

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        SimpleNamespace(
            id="tw1",
            status="completed",
            output_text=(
                '{"title": "Split bill", "summary": "Splits bill.", '
                '"criteria": ["C1", "C2", "C3"], "needs_clarification": null}'
            ),
            usage=SimpleNamespace(total_tokens=200),
        ),
        SimpleNamespace(id="b1", environment_id="env1", status="in_progress"),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "ctx")
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "ok"))

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "secret"},
        data={"text": "Split bill", "auto_cook": "true"},
    )
    assert r_create.status_code == 200
    tid = r_create.json()["id"]

    # Policy focus & rules were injected into BOTH Ticket Writer and Builder
    tw_input = str(mock_client.interactions.create.call_args_list[0].kwargs["input"])
    builder_input = str(mock_client.interactions.create.call_args_list[1].kwargs["input"])
    assert "Zero-cent-loss SG PayNow splitter" in tw_input
    assert "Always reject negative totals." in builder_input

    # Builder completes; checker returns 0.85 (would pass default 0.80, MUST FAIL custom 0.90!)
    import json

    mock_client.interactions.get.return_value = SimpleNamespace(
        id="b1",
        environment_id="env1",
        status="completed",
        output_text=json.dumps(
            {
                "summary": "Done",
                "diff": f"diff --git a/demo_lib/x.py b/demo_lib/x.py\n+x=1\ndiff --git a/tests/test_ticket_{tid}.py b/tests/test_ticket_{tid}.py\n+def test_x(): pass\n",
                "test_command": "pytest -q",
                "test_exit_code": 0,
                "test_output": "1 passed",
                "red_then_green": True,
            }
        ),
        usage=SimpleNamespace(total_tokens=5000),
    )
    mock_client.decisions.create.return_value = SimpleNamespace(
        answers={
            "c1": SimpleNamespace(noul=0.95, confidence=0.95),
            "c2": SimpleNamespace(noul=0.92, confidence=0.92),
            "c3": SimpleNamespace(noul=0.85, confidence=0.85),
        }
    )

    r_poll = client.get(f"/api/tickets/{tid}")
    assert r_poll.json()["state"] == "failed"
    assert "Criterion 3 only 85%" in r_poll.json()["failure_reason"]


def test_policy_rejects_non_allowlisted_repo(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "secret")
    r_bad = client.put(
        "/api/policy",
        headers={"X-Passcode": "secret"},
        json={"repo_url": "https://github.com/evil/other-repo"},
    )
    assert r_bad.status_code == 422


def test_verify_diff_locally_strips_secrets_from_pytest_env(monkeypatch):
    import subprocess
    from app.checker import verify_diff_locally

    monkeypatch.setenv("GEMINI_API_KEY", "SUPER_SECRET_KEY")
    monkeypatch.setenv("APP_PASSCODE", "SUPER_SECRET_PASS")
    captured_envs = []

    def fake_run(cmd, **kwargs):
        if "-m" in cmd and "pytest" in cmd:
            captured_envs.append(kwargs.get("env", {}))
            return subprocess.CompletedProcess(cmd, 0, stdout="1 passed", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("app.checker.subprocess.run", fake_run)
    code, _ = verify_diff_locally("https://github.com/hloh42/cook-oredi-demo-target", "diff --git a/x b/x\n")
    assert code == 0
    assert len(captured_envs) == 1
    assert "GEMINI_API_KEY" not in captured_envs[0]
    assert "APP_PASSCODE" not in captured_envs[0]
    assert "GITHUB_DEMO_PAT" not in captured_envs[0]
