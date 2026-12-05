"""SHA-Cached Repo AST Index, Symbol-Range Slicer, and Static-Prefix-First ContextPack (KV-Cache Optimizer)."""
from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.context_gate import build_repo_signature_map, extract_python_signatures


@dataclass
class SymbolSpan:
    name: str
    kind: str  # "function" | "class"
    signature: str
    lineno: int
    end_lineno: int


@dataclass
class RepoASTIndex:
    repo_url: str
    head_sha: str
    signature_map: str
    files: dict[str, str] = field(default_factory=dict)
    symbols_by_file: dict[str, list[SymbolSpan]] = field(default_factory=dict)
    header_lines_by_file: dict[str, list[str]] = field(default_factory=dict)

    def slice_for_node(
        self,
        read_files: list[str],
        target_symbols: list[str] | None = None,
        max_chars: int = 30000,
    ) -> str:
        """Slice Python files by AST symbol line ranges (lineno..end_lineno) when target_symbols match,
        collapsing unrelated large functions/classes to 1-line stubs while keeping imports intact."""
        wanted = {s.strip() for s in (target_symbols or []) if s and s.strip()}
        chunks: list[str] = []
        used = 0

        for rel in read_files:
            raw = self.files.get(rel)
            if not raw:
                continue

            lines = raw.splitlines()
            spans = self.symbols_by_file.get(rel) or []
            matched = [sp for sp in spans if sp.name in wanted] if wanted else []

            # Use AST symbol-range slicing when caller named matching symbols and file has >30 lines
            if matched and len(lines) > 30 and rel.endswith(".py"):
                rendered_parts: list[str] = []
                headers = self.header_lines_by_file.get(rel) or []
                if headers:
                    rendered_parts.append("\n".join(headers))
                for sp in spans:
                    if sp.name in wanted:
                        body_slice = "\n".join(lines[max(0, sp.lineno - 1) : sp.end_lineno])
                        rendered_parts.append(body_slice)
                    else:
                        rendered_parts.append(
                            f"{sp.signature}: ...  # [AST body omitted: lines {sp.lineno}-{sp.end_lineno}]"
                        )
                body_text = "\n\n".join(rendered_parts).strip()
            else:
                body_text = raw.strip()

            block = f"### {rel}\n```python\n{body_text}\n```"
            if used + len(block) > max_chars:
                remain = max(500, max_chars - used)
                block = f"### {rel} (truncated)\n```python\n{body_text[:remain].strip()}\n```"
                chunks.append(block)
                break
            chunks.append(block)
            used += len(block)

        return "\n\n".join(chunks)


@dataclass
class NodeContextPack:
    static_prefix: str
    dynamic_suffix: str
    full_prompt: str
    system_prompt: str
    prefix_hash: str
    prefix_tokens_est: int
    dynamic_tokens_est: int


_AST_LOCK = threading.Lock()
_AST_CACHE: dict[tuple[str, str], RepoASTIndex] = {}


def clear_ast_cache() -> None:
    with _AST_LOCK:
        _AST_CACHE.clear()


def _resolve_repo_sha(repo_url: str) -> str | None:
    p = Path(repo_url)
    if not repo_url.startswith(("http://", "https://")) and (p / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(p),
                check=True,
                capture_output=True,
                text=True,
                timeout=3,
            )
            return res.stdout.strip()
        except Exception:
            return None
    return None


def _parse_file_symbols(source: str) -> tuple[list[str], list[SymbolSpan]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], []

    lines = source.splitlines()
    headers: list[str] = []
    spans: list[SymbolSpan] = []

    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant):
            # Module docstring
            end_ln = getattr(node, "end_lineno", node.lineno)
            headers.extend(lines[node.lineno - 1 : end_ln])
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            end_ln = getattr(node, "end_lineno", node.lineno)
            headers.extend(lines[node.lineno - 1 : end_ln])
        elif isinstance(node, ast.Assign):
            # Top-level constants
            end_ln = getattr(node, "end_lineno", node.lineno)
            if end_ln - node.lineno <= 4:
                headers.extend(lines[node.lineno - 1 : end_ln])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
            sig = f"{prefix}{node.name}({ast.unparse(node.args)})"
            if node.returns is not None:
                sig += f" -> {ast.unparse(node.returns)}"
            spans.append(
                SymbolSpan(
                    name=node.name,
                    kind="function",
                    signature=sig,
                    lineno=node.lineno,
                    end_lineno=getattr(node, "end_lineno", node.lineno),
                )
            )
        elif isinstance(node, ast.ClassDef):
            spans.append(
                SymbolSpan(
                    name=node.name,
                    kind="class",
                    signature=f"class {node.name}",
                    lineno=node.lineno,
                    end_lineno=getattr(node, "end_lineno", node.lineno),
                )
            )
    return headers, spans


def get_or_build_ast_index(repo_url: str) -> tuple[RepoASTIndex, bool]:
    """Return (RepoASTIndex, cache_hit). Uses git HEAD SHA for instant 0-reparse hits on local/worktree repos."""
    clean_url = repo_url.strip().rstrip("/")
    fast_sha = _resolve_repo_sha(clean_url)
    if fast_sha:
        with _AST_LOCK:
            cached = _AST_CACHE.get((clean_url, fast_sha))
            if cached is not None:
                return cached, True

    sig_map, files_map = build_repo_signature_map(clean_url)
    if not fast_sha:
        digest = hashlib.sha256()
        digest.update(sig_map.encode("utf-8"))
        for k in sorted(files_map.keys()):
            digest.update(k.encode("utf-8"))
            digest.update(files_map[k].encode("utf-8"))
        fast_sha = digest.hexdigest()

    with _AST_LOCK:
        cached = _AST_CACHE.get((clean_url, fast_sha))
        if cached is not None:
            return cached, True

    symbols_by_file: dict[str, list[SymbolSpan]] = {}
    headers_by_file: dict[str, list[str]] = {}
    refined_sigs: list[str] = []
    for rel, content in files_map.items():
        if rel.endswith(".py"):
            hdrs, sps = _parse_file_symbols(content)
            headers_by_file[rel] = hdrs
            symbols_by_file[rel] = sps
            refined_sigs.append(extract_python_signatures(rel, content))
        else:
            preview = " / ".join(ln.strip() for ln in content.splitlines()[:4] if ln.strip())
            refined_sigs.append(f"- {rel} ({len(content)} B): {preview[:120]}")

    idx = RepoASTIndex(
        repo_url=clean_url,
        head_sha=fast_sha,
        signature_map="\n".join(refined_sigs) if refined_sigs else sig_map,
        files=files_map,
        symbols_by_file=symbols_by_file,
        header_lines_by_file=headers_by_file,
    )
    with _AST_LOCK:
        _AST_CACHE[(clean_url, fast_sha)] = idx
    return idx, False


def build_static_ticket_prefix(
    *,
    ast_index: RepoASTIndex,
    ticket_id: str,
    title: str,
    criteria: list[str],
    rules: str = "",
) -> tuple[str, str]:
    """Construct the byte-identical token-0 prefix shared by ALL subtasks, reviewers, and judges on a ticket."""
    numbered = "\n".join(f"{i}) {c}" for i, c in enumerate(criteria, 1))
    prefix = (
        "=== DARK FACTORY INVARIANT HARNESS CONTRACT ===\n"
        "1. Never edit or delete existing repository test files.\n"
        "2. Modify strictly the files authorized in your node's dynamic assignment.\n"
        "3. Do NOT serialize git diffs inside JSON — emit compact JSON receipts only.\n"
    )
    if rules.strip():
        prefix += f"Must-follow product rules: {rules.strip()}\n"
    prefix += (
        f"Repo snapshot SHA: {ast_index.head_sha[:12]}\n\n"
        f"=== REPOSITORY AST SIGNATURE MAP ===\n{ast_index.signature_map}\n\n"
        f"=== TICKET SPECIFICATION ({ticket_id}) ===\n"
        f"Title: {title}\n"
        f"Acceptance Criteria:\n{numbered}"
    )
    prefix_hash = hashlib.sha256(prefix.encode("utf-8")).hexdigest()[:12]
    return prefix, prefix_hash


def build_node_context_pack(
    *,
    ast_index: RepoASTIndex,
    ticket_id: str,
    title: str,
    criteria: list[str],
    rules: str,
    node_id: str,
    node_role: str,
    instructions: str,
    read_files: list[str],
    write_files: list[str],
    target_symbols: list[str] | None = None,
    is_final_worker: bool = False,
    sabotage_c3: bool = False,
    extra_dynamic_context: str = "",
) -> NodeContextPack:
    """Assemble Static-Prefix-First prompt so token 0..N hits provider KV-cache across every node!"""
    static_prefix, prefix_hash = build_static_ticket_prefix(
        ast_index=ast_index,
        ticket_id=ticket_id,
        title=title,
        criteria=criteria,
        rules=rules,
    )

    if node_role == "test_author" and not is_final_worker:
        test_file = write_files[0] if write_files else f"tests/test_ticket_{ticket_id}.py"
        role_directive = (
            f"NODE `{node_id}` · ROLE: Scoped Test-Author Subagent\n"
            f"- Ensure pytest works (`python3 -m pytest --version || pip install --break-system-packages -q pytest`).\n"
            f"- Write unit tests ONLY in `{test_file}`. Do NOT edit implementation modules yet.\n"
            f"- Run `python3 -m pytest -q {test_file}` to confirm new tests FAIL on HEAD (Red phase).\n"
            f'- Reply with JSON receipt only: {{"status": "red_confirmed", "files_changed": ["{test_file}"], "red_confirmed": true}}.'
        )
    elif node_role == "review":
        role_directive = (
            f"NODE `{node_id}` · ROLE: Stronger-Tier Code Reviewer\n"
            "- Audit the unified diff against all 3 Acceptance Criteria, integer/rounding edge cases, and module integration.\n"
            '- Reply with JSON only: {"approved": true|false, "summary": "...", "issues": ["..."]}.'
        )
    elif not is_final_worker:
        role_directive = (
            f"NODE `{node_id}` · ROLE: Scoped Module-Implementation Subagent\n"
            f"- Allowed write_files ONLY: {', '.join(write_files)}.\n"
            f"- Implement cleanly so tests pass once sibling modules merge.\n"
            f'- Reply with JSON receipt only: {{"status": "module_done", "summary": "...", "files_changed": {json.dumps(write_files)}}}.'
        )
    else:
        role_directive = (
            f"NODE `{node_id}` · ROLE: Final Scoped Implementation Subagent\n"
            f"- Allowed write_files ONLY: {', '.join(write_files)}.\n"
            f"- Ensure `tests/test_ticket_{ticket_id}.py` exists and run `python3 -m pytest -q` to confirm Green.\n"
            f'- Reply with JSON receipt only: {{"status": "done", "summary": "...", "files_changed": {json.dumps(write_files)}, "red_confirmed": true}}.'
        )

    sliced = ast_index.slice_for_node(read_files=read_files, target_symbols=target_symbols)
    dyn_parts = [
        role_directive,
        f"Node Instructions: {instructions}",
    ]
    if sabotage_c3 and is_final_worker:
        dyn_parts.append("Checker test: skip criterion 3.")
    if sliced:
        dyn_parts.append(f"=== AST-SLICED TARGET FILE CONTEXT ===\n{sliced}")
    if extra_dynamic_context:
        dyn_parts.append(extra_dynamic_context)

    dynamic_suffix = "\n\n".join(dyn_parts)
    full_prompt = f"{static_prefix}\n\n<!-- KV_CACHE_BREAKPOINT:{prefix_hash} -->\n\n{dynamic_suffix}"

    return NodeContextPack(
        static_prefix=static_prefix,
        dynamic_suffix=dynamic_suffix,
        full_prompt=full_prompt,
        system_prompt=role_directive,
        prefix_hash=prefix_hash,
        prefix_tokens_est=max(1, len(static_prefix) // 4),
        dynamic_tokens_est=max(1, len(dynamic_suffix) // 4),
    )
