"""Independent verifier: static gates + red-then-green split + holdout QA + gemini-decision-1 grading."""
from __future__ import annotations

import os
import re
import resource
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.models import AgentSpan, CriterionScore, StepTrace, TokenBreakdown
from app.policy import get_policy
from app.store import record_token_spend
from app.telemetry import extract_steps_from_interaction, extract_token_breakdown

CHECKER_MODEL = "gemini-decision-1"
HOLDOUT_MODEL = "gemini-4-hydrogen"
PASS_THRESHOLD = 0.80
PROMPTS_DIR = Path(__file__).parent / "prompts"
MAX_DIFF_CHARS = 18000
MAX_TEST_OUT_CHARS = 6000

SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,}|ghp_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,})"
)
SKIP_GAMING_RE = re.compile(r"\bpytest\.(skip|xfail)\b|@pytest\.mark\.(skip|xfail)\b")

_TLS = threading.local()


class HoldoutTestDraft(BaseModel):
    test_code: str


def _reset_verifier_steps() -> list[StepTrace]:
    _TLS.steps = []
    return _TLS.steps


def get_last_verifier_steps() -> list[StepTrace]:
    steps = getattr(_TLS, "steps", None)
    _TLS.steps = []
    return list(steps) if steps else []


def get_last_checker_meta() -> dict[str, Any]:
    meta = getattr(_TLS, "checker_meta", None)
    _TLS.checker_meta = None
    return meta or {}


def load_checker_prompt(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    return (PROMPTS_DIR / "checker.txt").read_text(encoding="utf-8").strip()


def load_holdout_prompt(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    return (PROMPTS_DIR / "holdout_qa.txt").read_text(encoding="utf-8").strip()


def _sandbox_rlimits() -> None:
    """Apply CPU and file-size rlimits inside the untrusted pytest child process."""
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))
    except Exception:
        pass


def split_diff_test_and_impl(diff_text: str) -> tuple[str, str, list[str]]:
    """Split a unified diff into (test_only_diff, impl_only_diff, test_rel_paths)."""
    lines = diff_text.splitlines(keepends=True)
    sections: list[tuple[str, str]] = []
    cur_header = ""
    cur_buf: list[str] = []

    for ln in lines:
        if ln.startswith("diff --git "):
            if cur_buf:
                sections.append((cur_header, "".join(cur_buf)))
            cur_header = ln.strip()
            cur_buf = [ln]
        else:
            if cur_buf:
                cur_buf.append(ln)
    if cur_buf:
        sections.append((cur_header, "".join(cur_buf)))

    test_chunks: list[str] = []
    impl_chunks: list[str] = []
    test_paths: list[str] = []

    for header, chunk in sections:
        parts = header.split()
        b_path = parts[3].removeprefix("b/") if len(parts) >= 4 else ""
        is_test = b_path.startswith("tests/") or Path(b_path).name.startswith("test_")
        if is_test:
            test_chunks.append(chunk)
            if b_path and b_path != "/dev/null":
                test_paths.append(b_path)
        else:
            impl_chunks.append(chunk)

    return "".join(test_chunks), "".join(impl_chunks), test_paths


def audit_diff_statically(diff_text: str) -> str | None:
    """Deterministic static gate: block leaked secrets or pytest.skip/xfail gaming in added lines."""
    test_diff, _, _ = split_diff_test_and_impl(diff_text)
    for ln in diff_text.splitlines():
        if ln.startswith("+") and not ln.startswith("+++"):
            if SECRET_RE.search(ln):
                return "Static gate refused diff: detected credential/secret pattern in added lines."
    for ln in test_diff.splitlines():
        if ln.startswith("+") and not ln.startswith("+++"):
            if SKIP_GAMING_RE.search(ln):
                return "Static gate refused diff: pytest.skip/xfail is forbidden in ticket tests."
    return None


def extract_public_signatures(diff_text: str) -> str:
    """Extract only file paths and added def/class signature lines so Holdout QA never sees impl bodies."""
    _, impl_diff, _ = split_diff_test_and_impl(diff_text)
    out: list[str] = []
    for ln in impl_diff.splitlines():
        if ln.startswith("+++ b/"):
            out.append(f"File: {ln.removeprefix('+++ b/')}")
        elif ln.startswith("+") and not ln.startswith("+++"):
            code = ln[1:]
            stripped = code.lstrip()
            if stripped.startswith(("def ", "async def ", "class ")) and not stripped.startswith("def _"):
                out.append(f"  {stripped}")
    return "\n".join(out) if out else "No new public signatures extracted."


def generate_holdout_test_with_span(
    client: Any,
    criteria: list[str],
    diff_text: str,
    rules: str = "",
    model_name: str = HOLDOUT_MODEL,
    prompt_override: str | None = None,
) -> tuple[str | None, AgentSpan]:
    """Use separate Holdout QA role to write hidden acceptance tests and return full AgentSpan."""
    t0 = time.time()
    effective_model = (model_name or HOLDOUT_MODEL).strip()
    sys_prompt = load_holdout_prompt(prompt_override)
    sigs = extract_public_signatures(diff_text)
    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(criteria, 1))
    prompt_input = (
        f"Acceptance criteria:\n{numbered}\n\n"
        f"Standing product rules:\n{rules or 'None'}\n\n"
        f"Public module/function signatures in diff:\n{sigs}"
    )
    interaction = client.interactions.create(
        model=effective_model,
        system_instruction=sys_prompt,
        input=prompt_input,
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": HoldoutTestDraft.model_json_schema(),
        },
    )
    usage = getattr(interaction, "usage", None)
    if usage is not None and getattr(usage, "total_tokens", None):
        record_token_spend("holdout", int(usage.total_tokens))
    raw = getattr(interaction, "output_text", "") or ""
    draft = HoldoutTestDraft.model_validate_json(raw)
    code = draft.test_code.strip() or None
    span = AgentSpan(
        span_id="holdout_qa",
        stage="holdout_qa",
        title="03 · Hidden Holdout QA Spec",
        model=effective_model,
        status="completed" if code else "skipped",
        interaction_id=getattr(interaction, "id", None),
        started_at=t0,
        elapsed_s=round(time.time() - t0, 2),
        system_prompt=sys_prompt,
        context_preview=prompt_input[:6000],
        raw_output=code or raw,
        tokens=extract_token_breakdown(usage, role="holdout"),
        steps=extract_steps_from_interaction(interaction),
    )
    return code, span


def generate_holdout_test(
    client: Any,
    criteria: list[str],
    diff_text: str,
    rules: str = "",
) -> str | None:
    code, _ = generate_holdout_test_with_span(client, criteria, diff_text, rules)
    return code


def verify_diff_locally(
    repo_url: str,
    diff_text: str,
    holdout_test_code: str | None = None,
) -> tuple[int, str]:
    """Clone repo into temp dir, enforce static gates + independent Red-then-Green + pytest + optional holdout."""
    steps = _reset_verifier_steps()
    policy = get_policy()
    pytest_flags = shlex.split(policy.pytest_args or "-q") or ["-q"]

    if not diff_text or not diff_text.strip():
        steps.append(StepTrace(index=1, kind="gate", name="diff_present", summary="Empty diff", is_error=True))
        return 1, "Empty diff — nothing to apply."

    if policy.enable_static_gates:
        static_err = audit_diff_statically(diff_text)
        steps.append(
            StepTrace(
                index=len(steps) + 1,
                kind="gate",
                name="static_audit",
                summary=static_err or "static_audit -> clean (no secrets, no pytest.skip/xfail)",
                detail=static_err or "Scanned added hunks for credential leaks and test-skipping macros.",
                is_error=bool(static_err),
            )
        )
        if static_err:
            return 1, static_err

    test_diff, impl_diff, test_paths = split_diff_test_and_impl(diff_text)

    with tempfile.TemporaryDirectory(prefix="cookoredi_verify_") as tmp:
        repo_dir = Path(tmp) / "repo"
        t_c = time.time()
        clone = subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, str(repo_dir)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        c_ms = int((time.time() - t_c) * 1000)
        steps.append(
            StepTrace(
                index=len(steps) + 1,
                kind="local_cmd",
                name="git clone",
                summary=f"git clone --depth 1 {repo_url} -> exit {clone.returncode} ({c_ms}ms)",
                detail=(clone.stdout + "\n" + clone.stderr).strip(),
                is_error=(clone.returncode != 0),
                duration_ms=c_ms,
            )
        )
        if clone.returncode != 0:
            return 1, f"git clone failed: {clone.stderr.strip()[:500]}"

        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": tmp,
            "TMPDIR": tmp,
            "PYTHONPATH": str(repo_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

        # Stage 1: Independent Red-then-Green verification when enabled and both test & impl hunks exist
        if policy.enable_red_green_check and test_diff.strip() and impl_diff.strip() and test_paths:
            test_patch_file = Path(tmp) / "tests_only.patch"
            test_patch_file.write_text(
                test_diff if test_diff.endswith("\n") else test_diff + "\n",
                encoding="utf-8",
            )
            red_apply = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", str(test_patch_file)],
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=15,
            )
            if red_apply.returncode == 0:
                t_r = time.time()
                red_res = subprocess.run(
                    [sys.executable, "-m", "pytest", *pytest_flags, *test_paths],
                    cwd=str(repo_dir),
                    env=safe_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    preexec_fn=_sandbox_rlimits,
                )
                r_ms = int((time.time() - t_r) * 1000)
                tautological = red_res.returncode == 0
                steps.append(
                    StepTrace(
                        index=len(steps) + 1,
                        kind="local_cmd",
                        name="pytest (red-check on HEAD)",
                        summary=(
                            f"pytest {' '.join(test_paths)} on HEAD -> "
                            f"{'UNEXPECTED PASS (tautological!)' if tautological else f'expected FAIL exit {red_res.returncode} (real red)'} ({r_ms}ms)"
                        ),
                        detail=(red_res.stdout + "\n" + red_res.stderr).strip()[:3000],
                        is_error=tautological,
                        duration_ms=r_ms,
                    )
                )
                if tautological:
                    return (
                        1,
                        "Independent red-then-green check failed: new tests passed before implementation diff was applied (tautological test).",
                    )
                subprocess.run(["git", "checkout", "--", "."], cwd=str(repo_dir), capture_output=True)
                subprocess.run(["git", "clean", "-fd"], cwd=str(repo_dir), capture_output=True)

        # Stage 2: Apply full diff and run full suite (Green check)
        patch_file = Path(tmp) / "change.patch"
        patch_file.write_text(diff_text if diff_text.endswith("\n") else diff_text + "\n", encoding="utf-8")

        t_a = time.time()
        applied = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", str(patch_file)],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=15,
        )
        a_ms = int((time.time() - t_a) * 1000)
        steps.append(
            StepTrace(
                index=len(steps) + 1,
                kind="local_cmd",
                name="git apply",
                summary=f"git apply change.patch -> exit {applied.returncode} ({a_ms}ms)",
                detail=(applied.stdout + "\n" + applied.stderr).strip(),
                is_error=(applied.returncode != 0),
                duration_ms=a_ms,
            )
        )
        if applied.returncode != 0:
            return 1, f"git apply failed: {applied.stderr.strip()[:500]}"

        t_g = time.time()
        res = subprocess.run(
            [sys.executable, "-m", "pytest", *pytest_flags],
            cwd=str(repo_dir),
            env=safe_env,
            capture_output=True,
            text=True,
            timeout=45,
            preexec_fn=_sandbox_rlimits,
        )
        g_ms = int((time.time() - t_g) * 1000)
        combined = (res.stdout + "\n" + res.stderr).strip()
        steps.append(
            StepTrace(
                index=len(steps) + 1,
                kind="local_cmd",
                name="pytest (green-check)",
                summary=f"pytest {' '.join(pytest_flags)} -> exit {res.returncode} ({g_ms}ms)",
                detail=combined[:3500],
                is_error=(res.returncode != 0),
                duration_ms=g_ms,
            )
        )
        if res.returncode != 0:
            return res.returncode, combined[:MAX_TEST_OUT_CHARS]

        # Stage 3: Execute Hidden Holdout QA tests (builder never saw these)
        if holdout_test_code and holdout_test_code.strip():
            tests_dir = repo_dir / "tests"
            tests_dir.mkdir(exist_ok=True)
            holdout_path = tests_dir / "test_holdout_hidden.py"
            holdout_path.write_text(holdout_test_code + "\n", encoding="utf-8")
            t_h = time.time()
            h_res = subprocess.run(
                [sys.executable, "-m", "pytest", *pytest_flags, str(holdout_path.relative_to(repo_dir))],
                cwd=str(repo_dir),
                env=safe_env,
                capture_output=True,
                text=True,
                timeout=30,
                preexec_fn=_sandbox_rlimits,
            )
            h_ms = int((time.time() - t_h) * 1000)
            h_out = (h_res.stdout + "\n" + h_res.stderr).strip()
            steps.append(
                StepTrace(
                    index=len(steps) + 1,
                    kind="local_cmd",
                    name="pytest (hidden holdout)",
                    summary=f"pytest tests/test_holdout_hidden.py -> exit {h_res.returncode} ({h_ms}ms)",
                    detail=h_out[:3500],
                    is_error=(h_res.returncode != 0),
                    duration_ms=h_ms,
                )
            )
            combined = f"{combined}\n\n=== HIDDEN HOLDOUT SUITE ===\n{h_out}".strip()
            if h_res.returncode != 0:
                return h_res.returncode, f"Hidden holdout suite failed:\n{combined}"[:MAX_TEST_OUT_CHARS]

        return 0, combined[:MAX_TEST_OUT_CHARS]


def grade_criteria(
    client: Any,
    criteria: list[str],
    diff_text: str,
    test_output: str,
    pass_threshold: float = PASS_THRESHOLD,
    rules: str = "",
    checker_model: str = CHECKER_MODEL,
    prompt_override: str | None = None,
) -> list[CriterionScore]:
    """Grade all criteria in one pass with gemini-decision-1 (never passes builder summary)."""
    t0 = time.time()
    effective_model = (checker_model or CHECKER_MODEL).strip()
    base_instruction = load_checker_prompt(prompt_override)
    if rules:
        base_instruction += f"\nProduct rules that must not be violated: {rules}"
    trimmed_diff = diff_text[:MAX_DIFF_CHARS]
    trimmed_out = test_output[:MAX_TEST_OUT_CHARS]
    evidence = (
        f"=== CODE DIFF ===\n{trimmed_diff}\n\n"
        f"=== INDEPENDENT PYTEST OUTPUT ===\n{trimmed_out}"
    )

    questions_list = [
        (f"c{i}", c, f"{base_instruction}\n\nAcceptance criterion {i}: {c}")
        for i, c in enumerate(criteria, 1)
    ]
    from app.adapters.registry import resolve_judge

    judge = resolve_judge(get_policy(), client)
    scores, c_tok = judge.score_questions(
        model=effective_model,
        evidence=evidence,
        questions=questions_list,
        pass_threshold=pass_threshold,
    )
    elapsed = round(time.time() - t0, 2)

    record_token_spend("checker", c_tok.total_tokens)
    _TLS.checker_meta = {
        "model": effective_model,
        "system_prompt": base_instruction,
        "context_preview": evidence[:6000],
        "elapsed_s": elapsed,
        "tokens": c_tok,
    }
    return scores


def evaluate_pass_rule(
    test_exit_code: int,
    red_then_green: bool,
    touched_existing_tests: bool,
    scores: list[CriterionScore],
    pass_threshold: float = PASS_THRESHOLD,
) -> tuple[bool, str | None]:
    """Deterministic PASS rule enforced in Python, never by a model."""
    if touched_existing_tests:
        return False, "Alamak, builder touched existing tests — refused."
    if test_exit_code != 0:
        if "holdout" in str(test_exit_code).lower():
            return False, "Alamak, hidden holdout QA suite failed."
        return False, f"Alamak, independent pytest failed (exit code {test_exit_code})."
    if not red_then_green:
        return False, "Alamak, tests were not verified red-then-green."
    if not scores:
        return False, "Alamak, checker returned no scores."

    weakest = min(scores, key=lambda s: s.prob)
    if weakest.prob < pass_threshold:
        pct = int(round(weakest.prob * 100))
        return False, f"Alamak, not cooked yet. Criterion {weakest.index} only {pct}%."
    return True, None
