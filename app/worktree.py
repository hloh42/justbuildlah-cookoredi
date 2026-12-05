"""Platform-agnostic isolated Git worktree manager & deterministic diff computer (ADR-001)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class ScopeViolationError(ValueError):
    """Raised when a worker writes or mutates files outside its approved write_files scope."""


def _default_workspaces_root() -> Path:
    raw = os.environ.get("WORKSPACES_ROOT", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent.parent / "workspaces"


class GitWorktreeManager:
    """Manages isolated per-ticket git worktrees and computes deterministic diffs without LLM JSON."""

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = (root_dir or _default_workspaces_root()).resolve()

    def worktree_path(self, ticket_id: str) -> Path:
        safe_id = "".join(ch for ch in ticket_id if ch.isalnum() or ch in ("-", "_"))
        return (self.root_dir / safe_id).resolve()

    def prepare_worktree(self, ticket_id: str, repo_url: str) -> Path:
        wt = self.worktree_path(ticket_id)
        if (wt / ".git").exists():
            return wt
        if wt.exists():
            shutil.rmtree(wt, ignore_errors=True)
        wt.parent.mkdir(parents=True, exist_ok=True)

        subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, str(wt)],
            check=True,
            capture_output=True,
            text=True,
            timeout=35,
        )
        subprocess.run(["git", "config", "user.name", "Dark Factory"], cwd=str(wt), check=True)
        subprocess.run(["git", "config", "user.email", "factory@localhost"], cwd=str(wt), check=True)
        subprocess.run(
            ["git", "checkout", "-b", f"factory/ticket-{ticket_id}"],
            cwd=str(wt),
            check=True,
            capture_output=True,
        )
        return wt

    @staticmethod
    def _normalize_rel(path_str: str) -> str:
        clean = path_str.strip().lstrip("/").removeprefix("workspace/repo/").removeprefix("repo/")
        return Path(clean).as_posix()

    def _validate_scope(self, wt: Path, rel_paths: list[str], allowed_write_files: list[str]) -> list[str]:
        allowed_norm = {self._normalize_rel(a) for a in allowed_write_files if a.strip()}
        validated: list[str] = []
        for raw_p in rel_paths:
            norm = self._normalize_rel(raw_p)
            if norm.startswith(".factory_"):
                continue
            resolved = (wt / norm).resolve()
            if not str(resolved).startswith(str(wt) + os.sep):
                raise ScopeViolationError(f"Path traversal blocked: '{raw_p}'")
            if allowed_norm and norm not in allowed_norm:
                raise ScopeViolationError(
                    f"Scope violation: worker modified '{norm}', allowed write_files={sorted(allowed_norm)}"
                )
            validated.append(norm)
        return validated

    def apply_synced_files(
        self,
        ticket_id: str,
        files: dict[str, bytes],
        allowed_write_files: list[str] | None = None,
    ) -> list[str]:
        """Validate all paths against allowed_write_files first, then write atomically into worktree."""
        wt = self.worktree_path(ticket_id)
        if not wt.exists():
            raise FileNotFoundError(f"Worktree for ticket '{ticket_id}' does not exist.")

        norm_map = {self._normalize_rel(k): v for k, v in files.items()}
        self._validate_scope(wt, list(norm_map.keys()), list(allowed_write_files or []))

        written: list[str] = []
        for norm_rel, content in norm_map.items():
            dest = wt / norm_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            written.append(norm_rel)
        return written

    def audit_worktree_changes(self, ticket_id: str, allowed_write_files: list[str] | None = None) -> list[str]:
        """Inspect actual dirty/untracked files in worktree (for local CLI agents) and enforce write_files scope."""
        wt = self.worktree_path(ticket_id)
        if not wt.exists():
            return []
        # Remove transient prompt helper files before auditing/diffing
        for helper in wt.glob(".factory_*"):
            helper.unlink(missing_ok=True)

        status = subprocess.run(
            ["git", "status", "--porcelain", "-uall"],
            cwd=str(wt),
            check=True,
            capture_output=True,
            text=True,
        )
        changed: list[str] = []
        for ln in status.stdout.splitlines():
            if len(ln) > 3:
                rel = ln[3:].strip().strip('"')
                if " -> " in rel:
                    rel = rel.split(" -> ", 1)[1]
                changed.append(rel)

        if allowed_write_files:
            self._validate_scope(wt, changed, allowed_write_files)
        return changed

    def compute_diff(self, ticket_id: str) -> str:
        """Compute deterministic unified git diff against HEAD with 0 LLM output tokens."""
        wt = self.worktree_path(ticket_id)
        if not wt.exists():
            return ""
        for helper in wt.glob(".factory_*"):
            helper.unlink(missing_ok=True)
        subprocess.run(
            ["git", "add", "-N", "."],
            cwd=str(wt),
            check=True,
            capture_output=True,
        )
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        res = subprocess.run(
            ["git", "--no-pager", "diff", "HEAD"],
            cwd=str(wt),
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return res.stdout

    def cleanup(self, ticket_id: str) -> None:
        wt = self.worktree_path(ticket_id)
        if wt.exists():
            shutil.rmtree(wt, ignore_errors=True)
        nodes_root = (self.root_dir / f"{wt.name}__nodes").resolve()
        if nodes_root.exists():
            shutil.rmtree(nodes_root, ignore_errors=True)

    def child_worktree_path(self, ticket_id: str, node_id: str) -> Path:
        wt = self.worktree_path(ticket_id)
        safe_node = "".join(ch for ch in node_id if ch.isalnum() or ch in ("-", "_"))
        return (self.root_dir / f"{wt.name}__nodes" / safe_node).resolve()

    @staticmethod
    def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
        import hashlib

        snap: dict[str, str] = {}
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if rel.startswith(".git/") or rel == ".git" or rel.startswith(".factory_"):
                continue
            snap[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        return snap

    def prepare_child_worktree(self, ticket_id: str, node_id: str, repo_url: str) -> Path:
        """Create an isolated per-node working copy from the current parent ticket worktree so parallel
        wave workers never race on `.git/index.lock` or overwrite each other's uncommitted files."""
        import json

        parent_wt = self.prepare_worktree(ticket_id, repo_url)
        child_wt = self.child_worktree_path(ticket_id, node_id)
        if child_wt.exists():
            shutil.rmtree(child_wt, ignore_errors=True)
        child_wt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(parent_wt, child_wt)
        baseline = self._snapshot_tree_hashes(parent_wt)
        (child_wt / ".factory_baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
        return child_wt

    def merge_child_worktree(
        self,
        ticket_id: str,
        node_id: str,
        allowed_write_files: list[str] | None = None,
    ) -> list[str]:
        """Compute exact file delta written by THIS node relative to its spawn baseline, enforce
        `allowed_write_files`, merge authorized files into parent worktree, and delete child worktree."""
        import json

        parent_wt = self.worktree_path(ticket_id)
        child_wt = self.child_worktree_path(ticket_id, node_id)
        if not child_wt.exists():
            return []

        baseline_file = child_wt / ".factory_baseline.json"
        baseline: dict[str, str] = {}
        if baseline_file.exists():
            try:
                baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
            except Exception:
                baseline = {}

        for helper in child_wt.glob(".factory_*"):
            helper.unlink(missing_ok=True)

        after = self._snapshot_tree_hashes(child_wt)
        changed = [rel for rel, digest in after.items() if baseline.get(rel) != digest]

        try:
            if allowed_write_files:
                self._validate_scope(child_wt, changed, allowed_write_files)
            merged: list[str] = []
            for raw_rel in changed:
                norm = self._normalize_rel(raw_rel)
                src = child_wt / norm
                dst = parent_wt / norm
                if src.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(src.read_bytes())
                    merged.append(norm)
            return merged
        finally:
            shutil.rmtree(child_wt, ignore_errors=True)
