"""Deterministic GitHub PR creation & merge status checks (only runs on human Accept)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import httpx

from app.models import Ticket
from app.policy import allowed_repos


def _owner_repo(repo_url: str) -> str:
    return repo_url.rstrip("/").removeprefix("https://github.com/").removesuffix(".git")


def open_github_pr(ticket: Ticket, pat: str) -> tuple[str, int, str]:
    """Apply ticket.diff to a fresh clone, push branch ticket-{id}, and open a GitHub PR."""
    if ticket.repo_url.rstrip("/") not in allowed_repos():
        raise ValueError(f"Refusing PR to non-allowlisted repo: {ticket.repo_url}")
    if not ticket.diff or not ticket.diff.strip():
        raise ValueError("Ticket has no diff to apply.")

    owner_repo = _owner_repo(ticket.repo_url)
    branch = f"ticket-{ticket.id}"
    auth_url = f"https://x-access-token:{pat}@github.com/{owner_repo}.git"

    with tempfile.TemporaryDirectory(prefix="cookoredi_pr_") as tmp:
        repo_dir = Path(tmp) / "repo"
        subprocess.run(
            ["git", "clone", "--depth", "1", auth_url, str(repo_dir)],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        subprocess.run(["git", "config", "user.name", "Cook Oredi Bot"], cwd=str(repo_dir), check=True)
        subprocess.run(["git", "config", "user.email", "cook-oredi@users.noreply.github.com"], cwd=str(repo_dir), check=True)
        subprocess.run(["git", "checkout", "-b", branch], cwd=str(repo_dir), check=True)

        patch_file = Path(tmp) / "change.patch"
        patch_file.write_text(
            ticket.diff if ticket.diff.endswith("\n") else ticket.diff + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["git", "apply", "--whitespace=nowarn", str(patch_file)],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        subprocess.run(["git", "add", "-A"], cwd=str(repo_dir), check=True)
        subprocess.run(
            ["git", "commit", "-m", f"Cook Oredi #{ticket.id}: {ticket.title}"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "push", "-u", "origin", branch, "--force"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )

    score_lines = "\n".join(
        f"- Criterion {s.index}: **{int(round(s.prob * 100))}%** — {s.criterion}"
        for s in ticket.scores
    )
    pr_body = (
        f"## Cook Oredi? Verified Change (`#{ticket.id}`)\n\n"
        f"{ticket.summary}\n\n"
        f"### Independent Checker (`gemini-decision-1`)\n{score_lines}\n\n"
        f"### Independent Pytest\n```\n{(ticket.test_output or '')[:1500]}\n```\n"
    )

    with httpx.Client(timeout=15.0) as http:
        res = http.post(
            f"https://api.github.com/repos/{owner_repo}/pulls",
            headers={
                "Authorization": f"Bearer {pat}",
                "Accept": "application/vnd.github+json",
            },
            json={
                "title": f"[Cook Oredi #{ticket.id}] {ticket.title}",
                "head": branch,
                "base": "main",
                "body": pr_body,
            },
        )
        res.raise_for_status()
        data = res.json()
        return data["html_url"], int(data["number"]), branch


def check_pr_merged(repo_url: str, pr_number: int, pat: str | None = None) -> bool:
    """Return True if the GitHub PR has been merged."""
    owner_repo = _owner_repo(repo_url)
    headers = {"Accept": "application/vnd.github+json"}
    if pat:
        headers["Authorization"] = f"Bearer {pat}"
    try:
        with httpx.Client(timeout=8.0) as http:
            res = http.get(
                f"https://api.github.com/repos/{owner_repo}/pulls/{pr_number}",
                headers=headers,
            )
            if res.status_code == 200:
                return bool(res.json().get("merged"))
    except Exception:
        pass
    return False
