"""WO-9 TDD suite (Fix #2 + ADR-001):
1. Isolated GitWorktreeManager computes deterministic git diff from real files (0 LLM diff-in-JSON tokens) & blocks out-of-scope file writes.
2. GeminiSandboxRuntime pulls raw file bytes via environments.files.download from a receipt-only subtask (no 'diff' key in LLM output!).
3. Full platform-agnostic execution with GEMINI_API_KEY unset using LocalWorktreeCliRuntime + OpenAICompatibleJudge/Planner.
"""
from __future__ import annotations

import json
import subprocess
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
def clean_state(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_STATE_FILE", str(tmp_path / "wo9_state.json"))
    monkeypatch.setenv("WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())
    yield
    TICKETS.clear()
    RUN_STARTS.clear()
    BUDGET_LEDGER.clear()
    set_policy(ProductPolicy())


def _init_git_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True)
    (path / "bill.py").write_text("def base_total(cents: int) -> int:\n    return cents\n")
    (path / "auth.py").write_text("SECRET_SALT = 'keep_untouched'\n")
    (path / "tests").mkdir()
    (path / "tests" / "test_base.py").write_text("from bill import base_total\ndef test_b(): assert base_total(5) == 5\n")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def test_git_worktree_computes_diff_without_json_and_blocks_unauthorized_writes(tmp_path):
    from app.worktree import GitWorktreeManager, ScopeViolationError

    origin = _init_git_repo(tmp_path / "origin")
    mgr = GitWorktreeManager(root_dir=tmp_path / "wt_root")
    wt = mgr.prepare_worktree("t_wt1", str(origin))
    assert wt.exists() and (wt / "bill.py").exists()

    # 1) Writing to an unauthorized file ('auth.py' when only ['bill.py'] is allowed) MUST raise ScopeViolationError!
    with pytest.raises(ScopeViolationError):
        mgr.apply_synced_files(
            "t_wt1",
            files={"auth.py": b"SECRET_SALT = 'hacked'\n"},
            allowed_write_files=["bill.py"],
        )
    # Confirm auth.py in worktree was NOT modified
    assert "keep_untouched" in (wt / "auth.py").read_text()

    # 2) Writing to allowed files computes deterministic git diff HEAD via real git (0 LLM JSON diff!)
    mgr.apply_synced_files(
        "t_wt1",
        files={
            "bill.py": b"def base_total(cents: int) -> int:\n    return cents\n\ndef add_gst(cents: int) -> int:\n    return round(cents * 1.09)\n",
            "tests/test_ticket_t_wt1.py": b"from bill import add_gst\ndef test_gst(): assert add_gst(100) == 109\n",
        },
        allowed_write_files=["bill.py", "tests/test_ticket_t_wt1.py"],
    )
    diff = mgr.compute_diff("t_wt1")
    assert "diff --git a/bill.py b/bill.py" in diff
    assert "+def add_gst" in diff
    assert "tests/test_ticket_t_wt1.py" in diff
    mgr.cleanup("t_wt1")
    assert not wt.exists()


def test_remote_sandbox_pulls_binary_files_from_receipt_with_zero_diff_in_json(monkeypatch, tmp_path):
    """Fix #2 on Option B: Builder emits ONLY a tiny receipt {'status': 'done', 'files_changed': [...]} with NO diff string.
    Adapter downloads raw bytes via client.environments.files.download into local GitWorktree and Python computes git diff!"""
    origin = _init_git_repo(tmp_path / "remote_origin")
    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(origin))
    set_policy(
        ProductPolicy(
            repo_url=str(origin),
            use_planner_decider=True,
            worker_backend="gemini_sandbox",
        )
    )

    plan_json = json.dumps(
        {
            "title": "Add GST helper",
            "summary": "Compute 9% GST.",
            "criteria": ["add_gst(100) returns 109", "add_gst(0) returns 0", "Existing tests pass"],
            "needs_clarification": None,
            "complexity_tier": "quick",
            "subtasks": [
                {
                    "id": "st1_all",
                    "role": "module_impl",
                    "title": "Add test and add_gst",
                    "instructions": "Write test and add_gst in bill.py.",
                    "read_files": ["bill.py"],
                    "write_files": ["tests/test_ticket.py", "bill.py"],
                    "expected_output_tokens": 3000,
                }
            ],
        }
    )

    mock_client = MagicMock()
    mock_client.interactions.create.side_effect = [
        SimpleNamespace(id="ip1", status="completed", output_text=plan_json, usage=SimpleNamespace(total_tokens=400)),
        SimpleNamespace(id="ib1", environment_id="env_dl_1", status="in_progress"),
    ]
    mock_client.decisions.create.side_effect = [
        SimpleNamespace(
            answers={
                "d1_clear_spec": SimpleNamespace(noul=0.95, confidence=0.95),
                "d2_criteria_covered": SimpleNamespace(noul=0.94, confidence=0.94),
                "d3_scoped_files": SimpleNamespace(noul=0.96, confidence=0.96),
            }
        ),
        SimpleNamespace(
            answers={
                "c1": SimpleNamespace(noul=0.96, confidence=0.96),
                "c2": SimpleNamespace(noul=0.95, confidence=0.95),
                "c3": SimpleNamespace(noul=0.97, confidence=0.97),
            }
        ),
    ]
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)

    r_create = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Add GST helper", "auto_cook": "true"})
    assert r_create.status_code == 200
    tid = r_create.json()["id"]

    # Remote builder returns TINY RECEIPT ONLY — NO 'diff' field in JSON at all!
    tiny_receipt = json.dumps(
        {
            "status": "done",
            "summary": "Added add_gst and unit tests",
            "files_changed": ["bill.py", f"tests/test_ticket_{tid}.py"],
            "red_confirmed": True,
        }
    )
    mock_client.interactions.get.return_value = SimpleNamespace(
        id="ib1",
        environment_id="env_dl_1",
        status="completed",
        output_text=tiny_receipt,
        usage=SimpleNamespace(total_input_tokens=1800, total_output_tokens=45, total_tokens=1845),
        steps=[],
    )

    # Mock client.environments.files.download returning the real file bytes from /workspace/repo!
    def fake_download(*, path: str, environment: str | None = None, environment_id: str | None = None, **kwargs) -> bytes:
        if path.endswith("bill.py"):
            return (
                b"def base_total(cents: int) -> int:\n    return cents\n\n"
                b"def add_gst(cents: int) -> int:\n    return round(cents * 1.09)\n"
            )
        if path.endswith(f"test_ticket_{tid}.py"):
            return b"from bill import add_gst\ndef test_gst():\n    assert add_gst(100) == 109\n    assert add_gst(0) == 0\n"
        raise FileNotFoundError(path)

    mock_client.environments.files.download.side_effect = fake_download

    r_poll = client.get(f"/api/tickets/{tid}")
    done = r_poll.json()
    assert done["state"] == TicketState.passed.value
    assert mock_client.environments.files.download.called
    assert "+def add_gst" in done["diff"]
    assert f"tests/test_ticket_{tid}.py" in done["diff"]


def test_platform_agnostic_end_to_end_without_gemini_sdk(monkeypatch, tmp_path):
    """ADR-001 Proof: Run full ticket lifecycle with GEMINI_API_KEY deleted,
    using OpenAICompatible provider + LocalWorktreeCliRuntime executing directly in isolated git worktree!"""
    origin = _init_git_repo(tmp_path / "agnostic_origin")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-agnostic")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://mock-llm.local/v1")
    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(origin))

    # Local worker script: writes real code & real failing-then-passing test directly in cwd (the isolated git worktree!)
    worker_script = tmp_path / "fake_cli_agent.py"
    worker_script.write_text(
        "import os, pathlib, json\n"
        "tid = os.environ['FACTORY_TICKET_ID']\n"
        "p = pathlib.Path('bill.py')\n"
        "p.write_text(p.read_text() + '\\ndef triple_cents(c: int) -> int:\\n    return c * 3\\n')\n"
        "tp = pathlib.Path(f'tests/test_ticket_{tid}.py')\n"
        "tp.parent.mkdir(exist_ok=True)\n"
        "tp.write_text('from bill import triple_cents\\ndef test_tc(): assert triple_cents(7) == 21\\n')\n"
        "print(json.dumps({'status': 'done', 'summary': 'Built via local CLI', 'files_changed': ['bill.py', str(tp)], 'red_confirmed': True}))\n"
    )

    set_policy(
        ProductPolicy(
            repo_url=str(origin),
            llm_provider="openai_compatible",
            planner_model="deepseek-v4-flash",
            intake_model="deepseek-v4-flash",
            checker_model="deepseek-v4-pro",
            use_planner_decider=True,
            worker_backend="local_worktree_cli",
            local_agent_cmd=f"{Path('.venv/bin/python').resolve()} {worker_script}",
        )
    )

    # Mock OpenAI-compatible /chat/completions HTTP calls (Planner, Decider, Checker)
    call_counter = {"n": 0}

    def fake_openai_post(self, url, *args, **kwargs):
        call_counter["n"] += 1
        n = call_counter["n"]
        if n == 1:
            # Planner JSON
            content = json.dumps(
                {
                    "title": "Add triple_cents",
                    "summary": "Multiply cents by 3.",
                    "criteria": ["triple_cents(7) == 21", "Pure integer math", "Base tests green"],
                    "needs_clarification": None,
                    "complexity_tier": "quick",
                    "subtasks": [
                        {
                            "id": "st1_cli",
                            "role": "module_impl",
                            "title": "Implement triple_cents via CLI agent",
                            "instructions": "Add triple_cents and test.",
                            "read_files": ["bill.py"],
                            "write_files": ["bill.py", "tests/test_ticket.py"],
                            "expected_output_tokens": 2000,
                        }
                    ],
                }
            )
        elif n == 2:
            # Pre-work Decider rubric JSON
            content = json.dumps({"scores": {"d1_clear_spec": 0.95, "d2_criteria_covered": 0.92, "d3_scoped_files": 0.96}})
        else:
            # Post-work Checker rubric JSON
            content = json.dumps({"scores": {"c1": 0.97, "c2": 0.95, "c3": 0.98}})

        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "id": f"chatcmpl_{n}",
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 250, "completion_tokens": 90, "total_tokens": 340},
            },
        )

    monkeypatch.setattr("app.adapters.openai_compat.httpx.Client.post", fake_openai_post)

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "pw"},
        data={"text": "Add triple_cents helper", "auto_cook": "true"},
    )
    assert r_create.status_code == 200
    tid = r_create.json()["id"]

    # Poll until async local CLI subprocess finishes in isolated worktree -> real git diff + real Red->Green pytest + OpenAI-compat checker -> PASSED!
    import time

    done = {}
    for _ in range(20):
        r_done = client.get(f"/api/tickets/{tid}")
        done = r_done.json()
        if done["state"] != TicketState.building.value:
            break
        time.sleep(0.05)
    assert done["state"] == TicketState.passed.value, f"Unexpected failure: {done.get('failure_reason')} / {done.get('test_output')}"
    assert "+def triple_cents" in done["diff"]
    assert all(s["passed"] for s in done["scores"])
