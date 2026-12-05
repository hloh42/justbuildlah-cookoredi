"""Context-Budget Gate, AST Repo Signature Map, and Bounded Subtask Decomposer (context-subagent pattern)."""
from __future__ import annotations

import ast
import os
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

OVERHEAD_PER_SPAWN = 2500
DEFAULT_SAFE_WORKER_TOKENS = 45000
MAX_RECURSION_DEPTH = 2
MAX_SUBTASKS_PER_TICKET = 6
SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".go", ".rs")


class SubTaskSpec(BaseModel):
    id: str
    role: Literal["test_author", "module_impl"] = "module_impl"
    title: str
    instructions: str
    read_files: list[str] = Field(default_factory=list)
    write_files: list[str] = Field(default_factory=list)
    target_symbols: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    expected_output_tokens: int = 4000
    estimated_tokens: int = 0
    depth: int = 0


class ContextGateResult(BaseModel):
    status: Literal["approved", "blocked"]
    decomposed: bool = False
    subtasks: list[SubTaskSpec] = Field(default_factory=list)
    total_estimated_tokens: int = 0
    safe_worker_tokens: int = DEFAULT_SAFE_WORKER_TOKENS
    escalation_report: str | None = None


def _is_source_path(rel_path: str) -> bool:
    name = Path(rel_path).name
    if any(seg in rel_path.split("/") for seg in ("tests", ".git", "__pycache__", "node_modules", ".venv", "dist")):
        return False
    if name.startswith("test_") or name.endswith("_test.py"):
        return False
    return rel_path.endswith(SOURCE_EXTS) or name in ("pyproject.toml", "README.md")


def extract_python_signatures(rel_path: str, source: str) -> str:
    """Extract module docstring + public def/class signatures via AST (~10x smaller than raw code)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        lines = [ln for ln in source.splitlines() if ln.lstrip().startswith(("def ", "class "))][:15]
        return f"- {rel_path} ({len(source)} B)\n" + "\n".join(f"    {ln.strip()}" for ln in lines)

    out = [f"- {rel_path} ({len(source)} B)"]
    doc = ast.get_docstring(tree)
    if doc:
        out.append(f'    """{doc.splitlines()[0][:100]}"""')

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("_"):
                continue
            prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
            sig = f"{prefix}{node.name}({ast.unparse(node.args)})"
            if node.returns is not None:
                sig += f" -> {ast.unparse(node.returns)}"
            out.append(f"    {sig}")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            out.append(f"    class {node.name}:")
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name.startswith("_") and item.name != "__init__":
                        continue
                    msig = f"def {item.name}({ast.unparse(item.args)})"
                    if item.returns is not None:
                        msig += f" -> {ast.unparse(item.returns)}"
                    out.append(f"        {msig}")
    return "\n".join(out)


def build_repo_signature_map(repo_url: str) -> tuple[str, dict[str, str]]:
    """Return (compact_signature_map, {rel_path: full_text}) for local or GitHub repos."""
    files_map: dict[str, str] = {}
    local_path = Path(repo_url)

    if not repo_url.startswith(("http://", "https://")) and local_path.is_dir():
        for p in sorted(local_path.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(local_path))
            if not _is_source_path(rel):
                continue
            try:
                files_map[rel] = p.read_text(encoding="utf-8")
            except Exception:
                continue
    else:
        owner_repo = repo_url.rstrip("/").removeprefix("https://github.com/").removesuffix(".git")
        headers = {"Accept": "application/vnd.github+json"}
        pat = os.environ.get("GITHUB_DEMO_PAT", "").strip()
        if pat:
            headers["Authorization"] = f"Bearer {pat}"
        try:
            with httpx.Client(timeout=4.0) as http:
                tree_res = http.get(
                    f"https://api.github.com/repos/{owner_repo}/git/trees/HEAD?recursive=1",
                    headers=headers,
                )
                candidates: list[str] = []
                if tree_res.status_code == 200:
                    for entry in tree_res.json().get("tree", []):
                        path = entry.get("path", "")
                        if entry.get("type") == "blob" and entry.get("size", 0) < 60000 and _is_source_path(path):
                            candidates.append(path)
                    candidates = candidates[:12]
                else:
                    candidates = ["demo_lib/bill_splitter.py", "demo_lib/text.py"]

                for rel in candidates:
                    r = http.get(f"https://raw.githubusercontent.com/{owner_repo}/main/{rel}")
                    if r.status_code == 200 and r.text:
                        files_map[rel] = r.text
        except Exception:
            pass

    if not files_map:
        fallback = (
            "- demo_lib/bill_splitter.py\n"
            "    def calculate_sg_total(subtotal_cents: int, service_charge: bool = True, gst: bool = True) -> int\n"
            "    def crc16_ccitt(payload: str) -> str\n"
            "    def build_whatsapp_link(phone: str, message: str) -> str\n"
            "- demo_lib/text.py\n"
            "    def truncate(text: str, max_length: int) -> str\n"
            "    def word_count(text: str) -> int"
        )
        return fallback, {}

    sig_blocks: list[str] = []
    for rel, content in files_map.items():
        if rel.endswith(".py"):
            sig_blocks.append(extract_python_signatures(rel, content))
        else:
            preview = " / ".join(ln.strip() for ln in content.splitlines()[:4] if ln.strip())
            sig_blocks.append(f"- {rel} ({len(content)} B): {preview[:120]}")

    return "\n".join(sig_blocks), files_map


def estimate_subtask_tokens(subtask: SubTaskSpec, file_contents: dict[str, str]) -> int:
    """Conservative pre-spawn token estimate: prose/3.5 + sliced_code/2.2 + output_bound + overhead."""
    prose_chars = len(subtask.title) + len(subtask.instructions) + 600
    code_chars = sum(len(file_contents.get(f, "")) for f in subtask.read_files)
    prose_tok = int(prose_chars / 3.5)
    code_tok = int(code_chars / 2.2)
    return prose_tok + code_tok + int(subtask.expected_output_tokens) + OVERHEAD_PER_SPAWN


def slice_files_for_subtask(subtask: SubTaskSpec, file_contents: dict[str, str], max_chars: int = 30000) -> str:
    """Return ONLY the sliced file contents assigned to this subtask (never unrelated repo files)."""
    chunks: list[str] = []
    used = 0
    for rel in subtask.read_files:
        raw = file_contents.get(rel)
        if not raw:
            continue
        block = f"### {rel}\n```python\n{raw.strip()}\n```"
        if used + len(block) > max_chars:
            remain = max(500, max_chars - used)
            block = f"### {rel} (truncated)\n```python\n{raw[:remain].strip()}\n```"
            chunks.append(block)
            break
        chunks.append(block)
        used += len(block)
    return "\n\n".join(chunks)


def _decompose_once(st: SubTaskSpec, file_contents: dict[str, str]) -> list[SubTaskSpec] | None:
    next_depth = st.depth + 1
    # Strategy 1: Split by write_files (1 isolated worker per target file, with sliced read_files)
    if len(st.write_files) > 1:
        split_tasks: list[SubTaskSpec] = []
        per_out = max(2500, int(st.expected_output_tokens * 0.65))
        for idx, wf in enumerate(st.write_files, 1):
            sliced_reads = [ wf ] if wf in file_contents else []
            for rf in st.read_files:
                if rf == wf and rf not in sliced_reads:
                    sliced_reads.append(rf)
            if not sliced_reads and st.read_files:
                sliced_reads = [st.read_files[min(idx - 1, len(st.read_files) - 1)]]
            split_tasks.append(
                SubTaskSpec(
                    id=f"{st.id}_p{idx}",
                    role="test_author" if wf.startswith("tests/") else st.role,
                    title=f"{st.title} ({wf})",
                    instructions=f"{st.instructions} Focus strictly on updating `{wf}`.",
                    read_files=sliced_reads,
                    write_files=[wf],
                    expected_output_tokens=per_out,
                    depth=next_depth,
                )
            )
        return split_tasks

    # Strategy 2: Reduce non-essential read_files to only target write_files if extra context caused overflow
    essential_reads = [rf for rf in st.read_files if rf in st.write_files]
    if essential_reads and len(essential_reads) < len(st.read_files):
        trimmed = st.model_copy(
            update={
                "read_files": essential_reads,
                "depth": next_depth,
            }
        )
        return [trimmed]

    return None


def evaluate_and_gate_subtasks(
    subtasks: list[SubTaskSpec],
    file_contents: dict[str, str],
    safe_worker_tokens: int = DEFAULT_SAFE_WORKER_TOKENS,
    max_depth: int = MAX_RECURSION_DEPTH,
) -> ContextGateResult:
    """Mandatory pre-spawn Context Gate: estimate, decompose within bounded depth, or escalate."""
    queue = [s.model_copy(deep=True) for s in subtasks]
    approved: list[SubTaskSpec] = []
    decomposed_any = False

    while queue:
        cur = queue.pop(0)
        est = estimate_subtask_tokens(cur, file_contents)
        cur.estimated_tokens = est

        if est <= safe_worker_tokens:
            approved.append(cur)
            continue

        if cur.depth < max_depth:
            children = _decompose_once(cur, file_contents)
            if children:
                decomposed_any = True
                queue = children + queue
                continue

        # Escalation (Phase 3 of context-subagent): stop immediately before spawning!
        report = (
            f"## ⚠️ Subagent Dispatch Blocked\n\n"
            f"**Task**: {cur.title} (`{cur.id}`)\n"
            f"**Reason**: exceeds context budget ({est:,} est. tokens > {safe_worker_tokens:,} safe threshold)\n"
            f"**Target files**: {', '.join(cur.write_files) or 'unspecified'}\n"
            f"**Depth**: {cur.depth}/{max_depth}\n"
            f"**Recommendation**: split target module into smaller files or raise `safe_worker_tokens` in Customize Factory."
        )
        return ContextGateResult(
            status="blocked",
            decomposed=decomposed_any,
            subtasks=approved,
            total_estimated_tokens=sum(s.estimated_tokens for s in approved) + est,
            safe_worker_tokens=safe_worker_tokens,
            escalation_report=report,
        )

    if len(approved) > MAX_SUBTASKS_PER_TICKET:
        return ContextGateResult(
            status="blocked",
            decomposed=decomposed_any,
            subtasks=approved[:MAX_SUBTASKS_PER_TICKET],
            total_estimated_tokens=sum(s.estimated_tokens for s in approved),
            safe_worker_tokens=safe_worker_tokens,
            escalation_report=(
                f"## ⚠️ Subagent Dispatch Blocked\n\n"
                f"**Reason**: decomposed plan requires {len(approved)} subtasks (max {MAX_SUBTASKS_PER_TICKET}).\n"
                f"**Recommendation**: narrow ticket scope into two separate orders."
            ),
        )

    return ContextGateResult(
        status="approved",
        decomposed=decomposed_any,
        subtasks=approved,
        total_estimated_tokens=sum(s.estimated_tokens for s in approved),
        safe_worker_tokens=safe_worker_tokens,
    )
