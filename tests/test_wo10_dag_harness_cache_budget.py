"""WO-10 TDD Suite (Unified DAG Harness + Static-Prefix KV Cache + AST Symbol Slicing + Budget Proposal Gate):
1. Worktree SHA-cached AST index slices target symbol ranges (lineno..end_lineno) & preserves byte-identical token-0 static prefix across subtasks & reviewer.
2. Phase 0 Complexity Triage + Upfront Budget Proposal pauses before worker dispatch (`go` step_gated vs `go --auto` lights_out) and persists `.factory/coms/` artifacts.
3. True Parallel DAG Fan-Out executes independent `depends_on`-free subtasks concurrently in isolated child worktrees, merges cleanly, and runs Stronger-Tier Review.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.models import TicketState
from app.policy import ProductPolicy, set_policy
from app.store import BUDGET_LEDGER, RUN_STARTS, TICKETS
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_STATE_FILE", str(tmp_path / "wo10_state.json"))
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


def _init_multi_module_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True)

    # Large Python file (>150 lines) with 1 small target function and 1 huge unrelated function
    big_body = "\n".join(f"    acc += {i} * cents  # unrelated reporting math line {i}" for i in range(1, 150))
    (path / "bill.py").write_text(
        '"""Core billing & reporting helpers."""\n'
        "from __future__ import annotations\n\n"
        "def base_total(cents: int) -> int:\n"
        "    return cents\n\n"
        "def huge_legacy_audit_report(cents: int) -> int:\n"
        "    acc = 0\n"
        f"{big_body}\n"
        "    return acc\n"
    )
    (path / "qr.py").write_text(
        '"""PayNow QR payload helpers."""\n'
        "def format_sgd(cents: int) -> str:\n"
        '    return f"{cents / 100:.2f}"\n'
    )
    (path / "tests").mkdir()
    (path / "tests" / "test_base.py").write_text(
        "from bill import base_total\nfrom qr import format_sgd\n"
        "def test_b():\n    assert base_total(100) == 100\n    assert format_sgd(150) == '1.50'\n"
    )
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def test_ast_symbol_slicing_and_static_prefix_kv_cache_invariance(tmp_path):
    from app.context_pack import build_node_context_pack, clear_ast_cache, get_or_build_ast_index

    clear_ast_cache()
    repo = _init_multi_module_repo(tmp_path / "ast_repo")
    idx1, hit1 = get_or_build_ast_index(str(repo))
    idx2, hit2 = get_or_build_ast_index(str(repo))
    assert hit1 is False
    assert hit2 is True  # Second lookup hits in-memory (repo, head_sha) AST cache without re-parsing!
    assert idx1.head_sha and idx1.head_sha == idx2.head_sha

    # Symbol-range slicing: target only `base_total` in bill.py -> omits 150-line body of `huge_legacy_audit_report`!
    full_len = len(idx1.files["bill.py"])
    sliced = idx1.slice_for_node(read_files=["bill.py"], target_symbols=["base_total"])
    assert "def base_total(cents: int) -> int:" in sliced
    assert "return cents" in sliced
    assert "def huge_legacy_audit_report(cents: int) -> int: ..." in sliced
    assert "unrelated reporting math line 90" not in sliced
    assert len(sliced) < full_len * 0.35

    # Static-Prefix-First KV-cache invariance across multiple subtasks & stronger-tier reviewer!
    pack_st1 = build_node_context_pack(
        ast_index=idx1,
        ticket_id="t100",
        title="Add GST & QR tag",
        criteria=["C1", "C2", "C3"],
        rules="Never lose a cent.",
        node_id="st_test",
        node_role="test_author",
        instructions="Write failing tests first.",
        read_files=["bill.py", "qr.py"],
        write_files=["tests/test_ticket_t100.py"],
        target_symbols=["base_total", "format_sgd"],
    )
    pack_st2 = build_node_context_pack(
        ast_index=idx1,
        ticket_id="t100",
        title="Add GST & QR tag",
        criteria=["C1", "C2", "C3"],
        rules="Never lose a cent.",
        node_id="st_bill",
        node_role="module_impl",
        instructions="Implement add_gst in bill.py.",
        read_files=["bill.py"],
        write_files=["bill.py"],
        target_symbols=["base_total"],
    )
    pack_rev = build_node_context_pack(
        ast_index=idx1,
        ticket_id="t100",
        title="Add GST & QR tag",
        criteria=["C1", "C2", "C3"],
        rules="Never lose a cent.",
        node_id="tier_review",
        node_role="review",
        instructions="Review unified diff for edge cases.",
        read_files=[],
        write_files=[],
        extra_dynamic_context="diff --git a/bill.py b/bill.py\n+def add_gst...",
    )

    assert pack_st1.prefix_hash == pack_st2.prefix_hash == pack_rev.prefix_hash
    assert len(pack_st1.static_prefix) > 150
    assert pack_st1.full_prompt.startswith(pack_st1.static_prefix)
    assert pack_st2.full_prompt.startswith(pack_st1.static_prefix)
    assert pack_rev.full_prompt.startswith(pack_st1.static_prefix)


def test_upfront_budget_proposal_gate_go_vs_go_auto_and_coms_bus(monkeypatch, tmp_path):
    origin = _init_multi_module_repo(tmp_path / "budget_origin")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-wo10")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://mock-llm.local/v1")
    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(origin))

    worker_script = tmp_path / "cli_worker.py"
    worker_script.write_text(
        "import os, pathlib, json\n"
        "tid = os.environ['FACTORY_TICKET_ID']\n"
        "p = pathlib.Path('bill.py')\n"
        "p.write_text(p.read_text() + '\\ndef double_cents(c: int) -> int:\\n    return c * 2\\n')\n"
        "tp = pathlib.Path(f'tests/test_ticket_{tid}.py')\n"
        "tp.parent.mkdir(exist_ok=True)\n"
        "tp.write_text('from bill import double_cents\\ndef test_dc(): assert double_cents(9) == 18\\n')\n"
        "print(json.dumps({'status': 'done', 'summary': 'Implemented double_cents', 'files_changed': ['bill.py', str(tp)], 'red_confirmed': True}))\n"
    )

    set_policy(
        ProductPolicy(
            repo_url=str(origin),
            llm_provider="openai_compatible",
            planner_model="deepseek-v4-flash",
            checker_model="deepseek-v4-pro",
            use_planner_decider=True,
            require_budget_approval=True,  # Phase 0 Budget Gate ON!
            auto_open_pr=False,  # Global auto_open_pr is OFF, so only `go --auto` (`lights_out`) triggers auto-PR!
            worker_backend="local_worktree_cli",
            local_agent_cmd=f"{Path('.venv/bin/python').resolve()} {worker_script}",
        )
    )

    pr_opened = {"called": False}

    def fake_open_pr(ticket, pat):
        pr_opened["called"] = True
        return ("https://github.com/example/pr/88", 88, f"cook/{ticket.id}")

    monkeypatch.setattr("app.harness.open_github_pr", fake_open_pr)
    monkeypatch.setenv("GITHUB_DEMO_PAT", "ghp_fake_test_only")

    call_n = {"n": 0}

    def fake_post(self, url, *args, **kwargs):
        call_n["n"] += 1
        n = call_n["n"]
        if n == 1:
            content = json.dumps(
                {
                    "title": "Add double_cents",
                    "summary": "Double cents.",
                    "criteria": ["double_cents(9) == 18", "Integer math", "Existing tests pass"],
                    "needs_clarification": None,
                    "complexity_tier": "quick",
                    "subtasks": [
                        {
                            "id": "st_only",
                            "role": "module_impl",
                            "title": "Implement double_cents",
                            "instructions": "Add double_cents and test.",
                            "read_files": ["bill.py"],
                            "write_files": ["bill.py", "tests/test_ticket.py"],
                            "target_symbols": ["base_total"],
                            "depends_on": [],
                            "expected_output_tokens": 2000,
                        }
                    ],
                }
            )
        elif n == 2:
            content = json.dumps({"scores": {"d1_clear_spec": 0.96, "d2_criteria_covered": 0.94, "d3_scoped_files": 0.97}})
        else:
            content = json.dumps({"scores": {"c1": 0.96, "c2": 0.95, "c3": 0.98}})
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "id": f"cmpl_{n}",
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 200, "completion_tokens": 80, "total_tokens": 280},
            },
        )

    monkeypatch.setattr("app.adapters.openai_compat.httpx.Client.post", fake_post)

    # 1) Create ticket with auto_cook=true -> MUST pause in `planned` awaiting budget sign-off!
    r_create = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Add double_cents", "auto_cook": "true"})
    assert r_create.status_code == 200
    created = r_create.json()
    tid = created["id"]
    assert created["state"] == TicketState.planned.value
    prop = created["budget_proposal"]
    assert prop is not None
    assert prop["approval_mode"] == "pending"
    assert prop["complexity_tier"] == "quick"
    assert prop["estimated_cost_usd"] > 0
    assert prop["prefix_hash"]

    # 2) Inspect `.factory/coms/` artifact bus via API!
    r_coms = client.get(f"/api/tickets/{tid}/coms")
    assert r_coms.status_code == 200
    coms_data = r_coms.json()
    assert "00_proposal.json" in coms_data["artifacts"]
    assert "01_plan.json" in coms_data["artifacts"]

    # 3) Approve with `go --auto` (`lights_out`) -> runs DAG and auto-opens PR at the end!
    r_go = client.post(
        f"/api/tickets/{tid}/approve-budget",
        headers={"X-Passcode": "pw"},
        json={"mode": "lights_out"},
    )
    assert r_go.status_code == 200

    done = {}
    for _ in range(25):
        done = client.get(f"/api/tickets/{tid}").json()
        if done["state"] != TicketState.building.value:
            break
        time.sleep(0.05)

    assert pr_opened["called"] is True
    assert done["state"] == TicketState.waiting_for_pr_merge.value
    assert done["pr_number"] == 88


def test_parallel_dag_wave_fanout_isolated_child_worktrees_and_stronger_tier_review(monkeypatch, tmp_path):
    """3-node DAG:
       Wave 1: st_test (writes tests/test_ticket_{tid}.py)
       Wave 2 (PARALLEL!): st_bill (writes bill.py) || st_qr (writes qr.py)
       Post-Wave Stronger-Tier Review (`deepseek-v4-pro` > `deepseek-v4-flash` worker) -> Pytest Red->Green -> Checker -> PASSED!
    """
    origin = _init_multi_module_repo(tmp_path / "dag_origin")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dag")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://mock-llm.local/v1")
    monkeypatch.setenv("APP_PASSCODE", "pw")
    monkeypatch.setenv("ALLOWED_REPOS", str(origin))

    # Worker script inspects FACTORY_NODE_ID & FACTORY_ALLOWED_FILES and sleeps 0.15s on Wave 2 nodes so both run concurrently!
    worker_script = tmp_path / "dag_cli_worker.py"
    worker_script.write_text(
        "import os, pathlib, json, time\n"
        "tid = os.environ['FACTORY_TICKET_ID']\n"
        "allowed = os.environ['FACTORY_ALLOWED_FILES'].split(',')\n"
        "target = allowed[0]\n"
        "if target.startswith('tests/'):\n"
        "    tp = pathlib.Path(f'tests/test_ticket_{tid}.py')\n"
        "    tp.parent.mkdir(exist_ok=True)\n"
        "    tp.write_text(\n"
        "        'from bill import add_gst\\nfrom qr import make_paynow_tag\\n'\n"
        "        'def test_both():\\n    assert add_gst(100) == 109\\n    assert make_paynow_tag(109) == \"PAYNOW:1.09\"\\n'\n"
        "    )\n"
        "    print(json.dumps({'status': 'red_confirmed', 'files_changed': [str(tp)], 'red_confirmed': True}))\n"
        "elif target == 'bill.py':\n"
        "    time.sleep(0.12)\n"
        "    p = pathlib.Path('bill.py')\n"
        "    p.write_text(p.read_text() + '\\ndef add_gst(cents: int) -> int:\\n    return round(cents * 1.09)\\n')\n"
        "    print(json.dumps({'status': 'module_done', 'files_changed': ['bill.py']}))\n"
        "elif target == 'qr.py':\n"
        "    time.sleep(0.12)\n"
        "    p = pathlib.Path('qr.py')\n"
        "    p.write_text(p.read_text() + '\\ndef make_paynow_tag(cents: int) -> str:\\n    return f\"PAYNOW:{format_sgd(cents)}\"\\n')\n"
        "    print(json.dumps({'status': 'done', 'summary': 'Parallel modules complete', 'files_changed': ['qr.py']}))\n"
    )

    set_policy(
        ProductPolicy(
            repo_url=str(origin),
            llm_provider="openai_compatible",
            planner_model="deepseek-v4-flash",
            review_model="deepseek-v4-pro",
            enable_tier_review=True,  # Stronger-Tier Review ON!
            checker_model="deepseek-v4-pro",
            use_planner_decider=True,
            worker_backend="local_worktree_cli",
            local_agent_cmd=f"{Path('.venv/bin/python').resolve()} {worker_script}",
        )
    )

    seen_models: list[str] = []
    call_n = {"n": 0}

    def fake_post(self, url, *args, **kwargs):
        call_n["n"] += 1
        n = call_n["n"]
        payload = kwargs.get("json") or {}
        seen_models.append(payload.get("model", ""))
        if n == 1:
            # Planner emits 3-subtask DAG where st_bill and st_qr BOTH depend ONLY on st_test -> parallel Wave 2!
            content = json.dumps(
                {
                    "title": "Add GST & PayNow Tag",
                    "summary": "Parallel bill.py and qr.py modules.",
                    "criteria": ["add_gst(100) == 109", "make_paynow_tag(109) == PAYNOW:1.09", "Existing tests pass"],
                    "needs_clarification": None,
                    "complexity_tier": "standard",
                    "subtasks": [
                        {
                            "id": "st_test",
                            "role": "test_author",
                            "title": "Write failing TDD suite",
                            "instructions": "Write test_both in tests/test_ticket.py.",
                            "read_files": ["bill.py", "qr.py"],
                            "write_files": ["tests/test_ticket.py"],
                            "target_symbols": ["base_total", "format_sgd"],
                            "depends_on": [],
                            "expected_output_tokens": 2000,
                        },
                        {
                            "id": "st_bill",
                            "role": "module_impl",
                            "title": "Implement add_gst in bill.py",
                            "instructions": "Add add_gst.",
                            "read_files": ["bill.py"],
                            "write_files": ["bill.py"],
                            "target_symbols": ["base_total"],
                            "depends_on": ["st_test"],
                            "expected_output_tokens": 2000,
                        },
                        {
                            "id": "st_qr",
                            "role": "module_impl",
                            "title": "Implement make_paynow_tag in qr.py",
                            "instructions": "Add make_paynow_tag.",
                            "read_files": ["qr.py"],
                            "write_files": ["qr.py"],
                            "target_symbols": ["format_sgd"],
                            "depends_on": ["st_test"],
                            "expected_output_tokens": 2000,
                        },
                    ],
                }
            )
        elif n == 2:
            # Pre-work Decider
            content = json.dumps({"scores": {"d1_clear_spec": 0.95, "d2_criteria_covered": 0.95, "d3_scoped_files": 0.96}})
        elif n == 3:
            # Stronger-Tier Code Reviewer (`review_model`)
            content = json.dumps(
                {
                    "approved": True,
                    "summary": "Both bill.py and qr.py cleanly satisfy criteria with exact integer rounding.",
                    "issues": [],
                }
            )
        else:
            # Post-work Calibrated Checker
            content = json.dumps({"scores": {"c1": 0.97, "c2": 0.96, "c3": 0.98}})

        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "id": f"dag_cmpl_{n}",
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 300, "completion_tokens": 90, "total_tokens": 390},
            },
        )

    monkeypatch.setattr("app.adapters.openai_compat.httpx.Client.post", fake_post)

    r_create = client.post("/api/tickets", headers={"X-Passcode": "pw"}, data={"text": "Add GST & PayNow Tag", "auto_cook": "true"})
    assert r_create.status_code == 200
    created = r_create.json()
    tid = created["id"]
    assert created["budget_proposal"]["parallel_waves"] == [["st_test"], ["st_bill", "st_qr"]]

    done = {}
    for _ in range(35):
        done = client.get(f"/api/tickets/{tid}").json()
        if done["state"] != TicketState.building.value:
            break
        time.sleep(0.05)

    assert done["state"] == TicketState.passed.value, f"Failed: {done.get('failure_reason')} / {done.get('test_output')}"
    assert "+def add_gst" in done["diff"]
    assert "+def make_paynow_tag" in done["diff"]
    assert "deepseek-v4-pro" in seen_models  # Stronger-tier review model was invoked!

    # Verify `.factory/coms/` recorded node results + review artifact!
    coms = client.get(f"/api/tickets/{tid}/coms").json()["artifacts"]
    assert "nodes/st_bill.result.json" in coms
    assert "nodes/st_qr.result.json" in coms
    assert "04_review.json" in coms
