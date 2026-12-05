"""Independent verifier: local git apply + pytest replay + gemini-decision-1 calibrated grading."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.models import CriterionScore

CHECKER_MODEL = "gemini-decision-1"
PASS_THRESHOLD = 0.80
PROMPTS_DIR = Path(__file__).parent / "prompts"
MAX_DIFF_CHARS = 18000
MAX_TEST_OUT_CHARS = 6000


def load_checker_prompt() -> str:
    return (PROMPTS_DIR / "checker.txt").read_text(encoding="utf-8").strip()


def verify_diff_locally(repo_url: str, diff_text: str) -> tuple[int, str]:
    """Clone repo into a temp dir, apply diff with git apply, and run pytest ourselves."""
    if not diff_text or not diff_text.strip():
        return 1, "Empty diff — nothing to apply."

    with tempfile.TemporaryDirectory(prefix="cookoredi_verify_") as tmp:
        repo_dir = Path(tmp) / "repo"
        clone = subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, str(repo_dir)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if clone.returncode != 0:
            return 1, f"git clone failed: {clone.stderr.strip()[:500]}"

        patch_file = Path(tmp) / "change.patch"
        patch_file.write_text(diff_text if diff_text.endswith("\n") else diff_text + "\n", encoding="utf-8")

        applied = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", str(patch_file)],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if applied.returncode != 0:
            return 1, f"git apply failed: {applied.stderr.strip()[:500]}"

        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": tmp,
            "PYTHONPATH": str(repo_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=str(repo_dir),
            env=safe_env,
            capture_output=True,
            text=True,
            timeout=45,
        )
        combined = (res.stdout + "\n" + res.stderr).strip()
        return res.returncode, combined[:MAX_TEST_OUT_CHARS]


def grade_criteria(
    client: Any,
    criteria: list[str],
    diff_text: str,
    test_output: str,
    pass_threshold: float = PASS_THRESHOLD,
    rules: str = "",
) -> list[CriterionScore]:
    """Grade all criteria in one pass with gemini-decision-1 (never passes builder summary)."""
    base_instruction = load_checker_prompt()
    if rules:
        base_instruction += f"\nProduct rules that must not be violated: {rules}"
    trimmed_diff = diff_text[:MAX_DIFF_CHARS]
    trimmed_out = test_output[:MAX_TEST_OUT_CHARS]
    evidence = (
        f"=== CODE DIFF ===\n{trimmed_diff}\n\n"
        f"=== INDEPENDENT PYTEST OUTPUT ===\n{trimmed_out}"
    )

    questions = {
        f"c{i}": {
            "type": "noul",
            "instructions": f"{base_instruction}\n\nAcceptance criterion {i}: {c}",
        }
        for i, c in enumerate(criteria, 1)
    }

    response = client.decisions.create(
        model=CHECKER_MODEL,
        input=evidence,
        questions=questions,
    )

    scores: list[CriterionScore] = []
    for i, c in enumerate(criteria, 1):
        ans = response.answers[f"c{i}"]
        prob = float(ans.noul)
        conf = float(ans.confidence) if getattr(ans, "confidence", None) is not None else None
        scores.append(
            CriterionScore(
                index=i,
                criterion=c,
                prob=round(prob, 4),
                confidence=round(conf, 4) if conf is not None else None,
                passed=prob >= pass_threshold,
            )
        )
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
