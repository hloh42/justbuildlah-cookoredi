"""Vendor-neutral Local Worktree CLI Agent Runtime (runs pi, claude, codex, aider, or custom scripts)."""
from __future__ import annotations

import os
import shlex
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.models import StepTrace, TokenBreakdown
from app.ports import RuntimeDispatchResult, RuntimePollResult

_LOCAL_RUNS_LOCK = threading.Lock()
_LOCAL_RUNS: dict[str, dict[str, Any]] = {}

STRIPPED_SECRET_KEYS = {"GEMINI_API_KEY", "APP_PASSCODE", "GITHUB_DEMO_PAT"}


class LocalWorktreeCliRuntime:
    """Executes any external CLI coding agent directly inside an isolated git worktree."""

    def __init__(self, command_template: str) -> None:
        self.command_template = command_template.strip()

    def dispatch(
        self,
        *,
        ticket_id: str,
        repo_url: str,
        worktree_path: str | None,
        prompt: str,
        system_prompt: str,
        workspace_id: str | None,
        max_tokens: int,
        allowed_write_files: list[str],
    ) -> RuntimeDispatchResult:
        if not worktree_path:
            raise ValueError("LocalWorktreeCliRuntime requires an initialized worktree_path.")
        if not self.command_template:
            raise ValueError("local_agent_cmd is empty — configure a CLI agent command in Customize Factory.")

        wt = Path(worktree_path)
        run_id = f"local_{uuid.uuid4().hex[:10]}"
        prompt_file = wt / ".factory_task.md"
        prompt_file.write_text(prompt, encoding="utf-8")

        safe_env = {k: v for k, v in os.environ.items() if k not in STRIPPED_SECRET_KEYS}
        safe_env["FACTORY_TICKET_ID"] = ticket_id
        safe_env["FACTORY_PROMPT_FILE"] = str(prompt_file)
        safe_env["FACTORY_ALLOWED_FILES"] = ",".join(allowed_write_files)
        safe_env["FACTORY_MAX_TOKENS"] = str(max_tokens)

        argv = shlex.split(self.command_template)
        proc = subprocess.Popen(
            argv,
            cwd=str(wt),
            env=safe_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        t0 = time.time()

        def _waiter() -> None:
            out, err = proc.communicate(input=prompt)
            dur_ms = int((time.time() - t0) * 1000)
            prompt_file.unlink(missing_ok=True)
            with _LOCAL_RUNS_LOCK:
                rec = _LOCAL_RUNS.get(run_id)
                if rec is not None:
                    rec["done"] = True
                    rec["returncode"] = proc.returncode
                    rec["stdout"] = out or ""
                    rec["stderr"] = err or ""
                    rec["duration_ms"] = dur_ms

        waiter_thread = threading.Thread(target=_waiter, daemon=True)
        with _LOCAL_RUNS_LOCK:
            _LOCAL_RUNS[run_id] = {
                "proc": proc,
                "thread": waiter_thread,
                "worktree_path": str(wt),
                "cmd": self.command_template,
                "done": False,
                "returncode": None,
                "stdout": "",
                "stderr": "",
                "duration_ms": 0,
            }
        waiter_thread.start()

        return RuntimeDispatchResult(
            run_id=run_id,
            workspace_id=str(wt),
            status="in_progress",
            model_or_cmd=self.command_template,
            system_prompt=system_prompt,
            full_prompt=prompt,
        )

    def poll(self, run_id: str) -> RuntimePollResult:
        with _LOCAL_RUNS_LOCK:
            rec = _LOCAL_RUNS.get(run_id)
            if rec is None:
                return RuntimePollResult(run_id=run_id, status="failed", failure_reason="unknown local run_id")
            done = bool(rec["done"])
            waiter_thread: threading.Thread | None = rec.get("thread")

        if not done and waiter_thread is not None:
            waiter_thread.join(timeout=0.15)

        with _LOCAL_RUNS_LOCK:
            rec = _LOCAL_RUNS.get(run_id)
            if rec is None:
                return RuntimePollResult(run_id=run_id, status="failed", failure_reason="unknown local run_id")
            done = bool(rec["done"])
            rc = rec["returncode"]
            out = str(rec["stdout"])
            err = str(rec["stderr"])
            cmd = str(rec["cmd"])
            dur_ms = int(rec["duration_ms"])
            ws = str(rec["worktree_path"])

        if not done:
            return RuntimePollResult(run_id=run_id, workspace_id=ws, status="in_progress")

        ok = rc == 0
        combined = (out + ("\n" + err if err else "")).strip()
        step = StepTrace(
            index=1,
            kind="local_cmd",
            name="cli_agent",
            summary=f"{cmd} -> exit {rc} ({dur_ms}ms)",
            detail=combined[:3500],
            is_error=not ok,
            duration_ms=dur_ms,
        )
        return RuntimePollResult(
            run_id=run_id,
            workspace_id=ws,
            status="completed" if ok else "failed",
            output_text=out.strip() or combined,
            failure_reason=None if ok else f"CLI exited {rc}: {err[:200]}",
            tokens=TokenBreakdown(),
            steps=[step],
        )

    def pull_files(self, workspace_id: str | None, rel_paths: list[str]) -> dict[str, bytes]:
        # Local CLI wrote directly into the isolated git worktree on disk!
        return {}

    def cleanup(self, run_id: str | None, workspace_id: str | None) -> None:
        if run_id:
            with _LOCAL_RUNS_LOCK:
                rec = _LOCAL_RUNS.get(run_id)
            if rec and not rec["done"]:
                try:
                    rec["proc"].terminate()
                except Exception:
                    pass
