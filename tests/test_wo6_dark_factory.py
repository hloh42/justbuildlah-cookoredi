"""WO-6 TDD suite: Lights-Out Dark Factory capabilities.

Covers:
1. Effective policy.repo_url propagation + dynamic GitHub tree repo context + pause on needs_clarification
2. FIFO order queueing (when policy.queue_when_busy=True) + background worker tick advancing & dequeuing without browser polling
3. Per-ticket transition lock preventing duplicate concurrent checker/retry execution + stale-run timeout reaper
4. Durable state persistence across store reload + GET /api/tickets & GET /api/factory/status + budget cap enforcement
5. Anti-gaming static gates + independent Red-then-Green patch split check + hidden Holdout QA test generation
6. Policy-driven lights-out auto-PR on PASS + out-of-band webhook notification
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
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
def reset_factory_state(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_STATE_FILE", str(tmp_path / "factory_state.json"))
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())
    yield
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())


def _intake_resp(title="Add currency formatter", clarification=None, tokens=300):
    return SimpleNamespace(
        id="tw_1",
        status="completed",
        output_text=json.dumps(
            {
                "title": title,
                "summary": "Format cents as SGD string.",
                "criteria": [
                    "Formats 12345 cents as S$123.45.",
                    "Formats 0 cents as S$0.00.",
                    "Raises ValueError for negative cents.",
                ],
                "needs_clarification": clarification,
            }
        ),
        usage=SimpleNamespace(total_tokens=tokens),
    )


def _builder_completed(inter_id: str, env_id: str, ticket_id: str, tokens: int = 12000):
    diff = (
        "diff --git a/demo_lib/bill_splitter.py b/demo_lib/bill_splitter.py\n"
        "--- a/demo_lib/bill_splitter.py\n"
        "+++ b/demo_lib/bill_splitter.py\n"
        "@@ -1,2 +1,7 @@\n"
        "+def format_sgd(cents: int) -> str:\n"
        "+    if cents < 0:\n"
        "+        raise ValueError('negative')\n"
        "+    return f'S${cents / 100:.2f}'\n"
        f"diff --git a/tests/test_ticket_{ticket_id}.py b/tests/test_ticket_{ticket_id}.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/tests/test_ticket_{ticket_id}.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+from demo_lib.bill_splitter import format_sgd\n"
        "+def test_format_sgd():\n"
        "+    assert format_sgd(12345) == 'S$123.45'\n"
    )
    return SimpleNamespace(
        id=inter_id,
        environment_id=env_id,
        status="completed",
        output_text=json.dumps(
            {
                "summary": "Added format_sgd",
                "diff": diff,
                "test_command": "pytest -q",
                "test_exit_code": 0,
                "test_output": "8 passed",
                "red_then_green": True,
            }
        ),
        usage=SimpleNamespace(total_tokens=tokens),
    )


def _decisions_resp(probs: list[float]):
    return SimpleNamespace(
        answers={f"c{i}": SimpleNamespace(noul=p, confidence=0.95) for i, p in enumerate(probs, 1)}
    )


def test_effective_repo_propagates_and_needs_clarification_pauses_auto_cook(monkeypatch):
    custom_repo = "https://github.com/hloh42/second-allowed-repo"
    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv(
        "ALLOWED_REPOS",
        f"https://github.com/hloh42/cook-oredi-demo-target,{custom_repo}",
    )
    set_policy(ProductPolicy(repo_url=custom_repo))

    mock_client = MagicMock()
    mock_client.interactions.create.return_value = _intake_resp(
        clarification="Should negative amounts raise ValueError or format with a minus sign?"
    )
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda url: f"tree for {url}")

    res = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pw"},
        data={"text": "Format money", "auto_cook": "true"},
    )
    assert res.status_code == 200
    body = res.json()
    # Bug fix 1: policy.repo_url is preserved on the created Ticket
    assert body["repo_url"] == custom_repo
    # Bug fix 2: needs_clarification pauses auto_cook in 'planned' without starting builder
    assert body["state"] == TicketState.planned.value
    assert "negative amounts" in body["needs_clarification"]
    assert mock_client.interactions.create.call_count == 1  # builder was NOT called


def test_dynamic_repo_tree_discovery(monkeypatch):
    from app.intake import _REPO_CTX_CACHE, load_repo_context

    _REPO_CTX_CACHE.clear()

    def fake_get(self, url, *args, **kwargs):
        if "/git/trees/" in url:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "tree": [
                        {"path": "pkg/core.py", "type": "blob", "size": 120},
                        {"path": "tests/test_core.py", "type": "blob", "size": 90},
                    ]
                },
            )
        if url.endswith("/pkg/core.py"):
            return SimpleNamespace(status_code=200, text="def compute_tax(x): return x\n")
        return SimpleNamespace(status_code=404, text="")

    monkeypatch.setattr("app.intake.httpx.Client.get", fake_get)
    ctx = load_repo_context("https://github.com/hloh42/any-python-repo")
    assert "pkg/core.py" in ctx
    assert "compute_tax" in ctx


def test_fifo_queue_and_background_worker_walk_away_execution(monkeypatch):
    from app.harness import run_factory_tick

    monkeypatch.setenv("APP_PASSCODE", "pw")
    set_policy(ProductPolicy(queue_when_busy=True, auto_open_pr=True))
    monkeypatch.setenv("GITHUB_DEMO_PAT", "fake-pat")

    notifications: list[dict] = []
    monkeypatch.setattr("app.harness.notify_ticket_event", lambda ticket, event: notifications.append({"id": ticket.id, "state": ticket.state.value, "event": event}))

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _intake_resp("Order 1"),
        SimpleNamespace(id="b_order1", environment_id="env_1", status="in_progress"),
        _intake_resp("Order 2"),
        # b_order2 starts later inside run_factory_tick when Order 1 finishes!
        SimpleNamespace(id="b_order2", environment_id="env_2", status="in_progress"),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _u: "ctx")
    monkeypatch.setattr("app.harness.verify_diff_locally", lambda repo_url, diff: (0, "9 passed"))
    monkeypatch.setattr(
        "app.harness.open_github_pr",
        lambda ticket, pat: (f"https://github.com/hloh42/cook-oredi-demo-target/pull/11", 11, f"ticket-{ticket.id}"),
    )
    monkeypatch.setattr("app.harness.check_pr_merged", lambda repo_url, pr_num, pat: False)

    # Submit Order 1 -> immediately building
    r1 = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Order 1", "auto_cook": "true"})
    assert r1.status_code == 200
    t1_id = r1.json()["id"]
    assert r1.json()["state"] == TicketState.building.value

    # Submit Order 2 while Order 1 is building -> QUEUED instead of 429!
    r2 = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Order 2", "auto_cook": "true"})
    assert r2.status_code == 200
    t2_id = r2.json()["id"]
    assert r2.json()["state"] == TicketState.queued.value

    # Walk away (ZERO GET /api/tickets/{id} calls!): server background tick runs
    mock_client.interactions.get.side_effect = [
        _builder_completed("b_order1", "env_1", t1_id),
    ]
    mock_client.decisions.create.return_value = _decisions_resp([0.95, 0.93, 0.91])

    run_factory_tick(mock_client)

    # Order 1 autonomously verified, passed, auto-opened PR #11, AND notified!
    # Order 2 autonomously dequeued from FIFO and is now building!
    list_res = client.get("/api/tickets")
    assert list_res.status_code == 200
    by_id = {t["id"]: t for t in list_res.json()}
    assert by_id[t1_id]["state"] == TicketState.waiting_for_pr_merge.value
    assert by_id[t1_id]["pr_number"] == 11
    assert by_id[t2_id]["state"] == TicketState.building.value
    assert by_id[t2_id]["interaction_id"] == "b_order2"
    assert any(n["id"] == t1_id for n in notifications)


def test_stale_run_reaper_times_out_stuck_sandbox(monkeypatch):
    from app.harness import run_factory_tick
    from app.models import Ticket
    from app.store import get_ticket, save_ticket

    monkeypatch.setenv("MAX_BUILD_WALL_SECONDS", "5")
    stuck = Ticket(
        id="stuck01",
        title="Hung build",
        summary="Hung",
        criteria=["C1", "C2", "C3"],
        state=TicketState.building,
        interaction_id="inter_stuck",
        environment_id="env_stuck",
        started_at=time.time() - 30.0,
    )
    save_ticket(stuck)
    mock_client = MagicMock()

    run_factory_tick(mock_client)

    updated = get_ticket("stuck01")
    assert updated is not None
    assert updated.state == TicketState.failed
    assert "timed out" in (updated.failure_reason or "").lower()
    mock_client.environments.delete.assert_called_once_with(id="env_stuck")


def test_independent_red_then_green_catches_tautological_test(tmp_path):
    """Real git repo test: if new test already passes on HEAD before impl hunk is applied, checker refuses!"""
    from app.checker import verify_diff_locally

    origin = tmp_path / "origin_repo"
    origin.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=origin, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=origin, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=origin, check=True)
    (origin / "mod.py").write_text("def add(a, b):\n    return a + b\n")
    (origin / "tests").mkdir()
    (origin / "tests" / "test_base.py").write_text("from mod import add\ndef test_add(): assert add(1, 2) == 3\n")
    subprocess.run(["git", "add", "-A"], cwd=origin, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=origin, check=True, capture_output=True)

    # 1) Tautological test (assert True) passes even BEFORE mod.py change -> MUST FAIL red-then-green!
    bad_diff = (
        "diff --git a/mod.py b/mod.py\n"
        "--- a/mod.py\n"
        "+++ b/mod.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def add(a, b):\n"
        "     return a + b\n"
        "+\n"
        "+def sub(a, b):\n"
        "+    return a - b\n"
        "diff --git a/tests/test_ticket_t1.py b/tests/test_ticket_t1.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/test_ticket_t1.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_fake():\n"
        "+    assert True\n"
    )
    code_bad, out_bad = verify_diff_locally(str(origin), bad_diff)
    assert code_bad != 0
    assert "red-then-green" in out_bad.lower() or "passed before" in out_bad.lower()

    # 2) Genuine TDD test (imports sub & asserts sub(5, 2) == 3) FAILS on HEAD, then PASSES with impl!
    good_diff = (
        "diff --git a/mod.py b/mod.py\n"
        "--- a/mod.py\n"
        "+++ b/mod.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def add(a, b):\n"
        "     return a + b\n"
        "+\n"
        "+def sub(a, b):\n"
        "+    return a - b\n"
        "diff --git a/tests/test_ticket_t1.py b/tests/test_ticket_t1.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/test_ticket_t1.py\n"
        "@@ -0,0 +1,3 @@\n"
        "+from mod import sub\n"
        "+def test_real_sub():\n"
        "+    assert sub(5, 2) == 3\n"
    )
    code_good, out_good = verify_diff_locally(str(origin), good_diff)
    assert code_good == 0
    assert "passed" in out_good


def test_hidden_holdout_qa_agent_catches_bug_builder_missed(monkeypatch, tmp_path):
    """Separate Holdout QA agent writes hidden pytest that builder never saw; failing holdout fails check."""
    origin = tmp_path / "holdout_repo"
    origin.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=origin, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=origin, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=origin, check=True)
    (origin / "demo_lib").mkdir()
    (origin / "demo_lib" / "__init__.py").write_text("")
    (origin / "demo_lib" / "bill_splitter.py").write_text("def placeholder(): return 0\n")
    subprocess.run(["git", "add", "-A"], cwd=origin, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=origin, check=True, capture_output=True)

    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(origin))
    set_policy(ProductPolicy(repo_url=str(origin), holdout_checks=True, max_retries=0))

    # Builder writes format_sgd that FORGETS negative check, and builder's own test only checks positive!
    buggy_diff = (
        "diff --git a/demo_lib/bill_splitter.py b/demo_lib/bill_splitter.py\n"
        "--- a/demo_lib/bill_splitter.py\n"
        "+++ b/demo_lib/bill_splitter.py\n"
        "@@ -1 +1,3 @@\n"
        " def placeholder(): return 0\n"
        "+def format_sgd(cents: int) -> str:\n"
        "+    return f'S${cents / 100:.2f}'\n"
    )

    holdout_json = json.dumps(
        {
            "test_code": (
                "import pytest\n"
                "from demo_lib.bill_splitter import format_sgd\n"
                "def test_holdout_negative_raises():\n"
                "    with pytest.raises(ValueError):\n"
                "        format_sgd(-10)\n"
            )
        }
    )

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        _intake_resp("Format SGD"),
        SimpleNamespace(id="b1", environment_id="env1", status="in_progress"),
        # 3rd interactions.create call is the Holdout QA Agent (gemini-4-hydrogen)!
        SimpleNamespace(id="hq1", status="completed", output_text=holdout_json, usage=SimpleNamespace(total_tokens=500)),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _u: "ctx")

    r_create = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Format SGD", "auto_cook": "true"})
    tid = r_create.json()["id"]
    full_diff = (
        buggy_diff
        + f"diff --git a/tests/test_ticket_{tid}.py b/tests/test_ticket_{tid}.py\n"
        + "new file mode 100644\n--- /dev/null\n"
        + f"+++ b/tests/test_ticket_{tid}.py\n@@ -0,0 +1,3 @@\n"
        + "+from demo_lib.bill_splitter import format_sgd\n"
        + "+def test_pos(): assert format_sgd(100) == 'S$1.00'\n"
    )
    mock_client.interactions.get.return_value = SimpleNamespace(
        id="b1",
        environment_id="env1",
        status="completed",
        output_text=json.dumps(
            {
                "summary": "Done",
                "diff": full_diff,
                "test_command": "pytest -q",
                "test_exit_code": 0,
                "test_output": "1 passed",
                "red_then_green": True,
            }
        ),
        usage=SimpleNamespace(total_tokens=9000),
    )
    mock_client.decisions.create.return_value = _decisions_resp([0.95, 0.95, 0.95])

    r_poll = client.get(f"/api/tickets/{tid}")
    assert r_poll.json()["state"] == TicketState.failed.value
    assert "holdout" in (r_poll.json()["failure_reason"] or "").lower() or "pytest failed" in (r_poll.json()["failure_reason"] or "").lower()


def test_durable_state_reload_and_budget_cap(monkeypatch, tmp_path):
    from app.store import load_persisted_state

    state_file = tmp_path / "persisted.json"
    monkeypatch.setenv("FACTORY_STATE_FILE", str(state_file))
    monkeypatch.setenv("APP_PASSCODE", "pw")

    # Set tiny budget of $0.001 -> record spend above it -> next order gets 429 budget cap!
    set_policy(ProductPolicy(max_budget_usd=0.01))
    from app.store import record_token_spend

    record_token_spend("builder", 500_000)  # exceeds $0.01

    status_res = client.get("/api/factory/status")
    assert status_res.status_code == 200
    assert status_res.json()["estimated_spend_usd"] > 0.01

    mock_client = MagicMock()
    mock_client.interactions.create.return_value = _intake_resp("Over budget order")
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _u: "ctx")

    r_blocked = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Test", "auto_cook": "true"})
    assert r_blocked.status_code == 429
    assert "budget" in r_blocked.json()["detail"].lower()

    # Clear RAM & reload from disk -> ticket & ledger survive!
    saved_count = len(TICKETS)
    assert saved_count == 1
    TICKETS.clear()
    BUDGET_LEDGER.clear()
    load_persisted_state()
    assert len(TICKETS) == 1
    assert client.get("/api/factory/status").json()["estimated_spend_usd"] > 0.01
