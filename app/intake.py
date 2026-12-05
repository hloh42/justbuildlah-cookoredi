"""Voice/audio/text intake with customizable model, prompt, repo file selection & rich telemetry span."""
from __future__ import annotations

import base64
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx

from app.models import AgentSpan, Ticket, TicketDraft, TicketState, TimelineEvent
from app.policy import get_policy
from app.store import record_token_spend
from app.telemetry import extract_steps_from_interaction, extract_token_breakdown

TICKET_WRITER_MODEL = "gemini-4-hydrogen"
DEFAULT_REPO_URL = "https://github.com/hloh42/cook-oredi-demo-target"
PROMPTS_DIR = Path(__file__).parent / "prompts"

_REPO_CTX_CACHE: dict[str, tuple[float, str]] = {}
_REPO_CTX_TTL_S = 300.0
MAX_CONTEXT_CHARS = 10000
SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".go", ".rs")

FALLBACK_REPO_CONTEXT = (
    "Modules in hloh42/cook-oredi-demo-target:\n"
    "- demo_lib/bill_splitter.py: calculate_sg_total(subtotal_cents, service_charge=True, gst=True), "
    "crc16_ccitt(payload), build_whatsapp_link(phone, message)\n"
    "- demo_lib/text.py: truncate(text, max_length), word_count(text)"
)


def load_ticket_writer_prompt(override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    return (PROMPTS_DIR / "ticket_writer.txt").read_text(encoding="utf-8")


def _is_candidate_source_path(rel_path: str) -> bool:
    name = Path(rel_path).name
    if any(seg in rel_path.split("/") for seg in ("tests", ".git", "__pycache__", "node_modules", ".venv", "dist")):
        return False
    if name.startswith("test_") or name.endswith("_test.py"):
        return False
    if name in ("pyproject.toml", "package.json", "README.md"):
        return True
    return rel_path.endswith(SOURCE_EXTS)


def list_repo_candidate_files(repo_url: str = DEFAULT_REPO_URL) -> list[dict[str, Any]]:
    """List candidate source files (with byte sizes) for the Context Composer file selector."""
    local_path = Path(repo_url)
    if not repo_url.startswith(("http://", "https://")) and local_path.is_dir():
        files: list[dict[str, Any]] = []
        for p in sorted(local_path.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(local_path))
            if _is_candidate_source_path(rel):
                files.append({"path": rel, "size": p.stat().st_size})
        return files

    try:
        owner_repo = repo_url.rstrip("/").removeprefix("https://github.com/").removesuffix(".git")
        headers = {"Accept": "application/vnd.github+json"}
        pat = os.environ.get("GITHUB_DEMO_PAT", "").strip()
        if pat:
            headers["Authorization"] = f"Bearer {pat}"
        with httpx.Client(timeout=4.0) as http:
            tree_res = http.get(f"https://api.github.com/repos/{owner_repo}/git/trees/HEAD?recursive=1", headers=headers)
            if tree_res.status_code == 200:
                items = [
                    {"path": e["path"], "size": int(e.get("size", 0))}
                    for e in tree_res.json().get("tree", [])
                    if e.get("type") == "blob" and e.get("size", 0) < 40000 and _is_candidate_source_path(e.get("path", ""))
                ]
                items.sort(key=lambda x: (0 if x["path"].endswith(SOURCE_EXTS) else 1, x["path"].count("/"), x["path"]))
                return items
    except Exception:
        pass
    return [
        {"path": "demo_lib/bill_splitter.py", "size": 980},
        {"path": "demo_lib/text.py", "size": 420},
    ]


def load_repo_context(repo_url: str = DEFAULT_REPO_URL) -> str:
    """Dynamically index source files from any GitHub repo (or local git path), cached 5 min."""
    now = time.monotonic()
    cached = _REPO_CTX_CACHE.get(repo_url)
    if cached and (now - cached[0]) < _REPO_CTX_TTL_S:
        return cached[1]

    local_path = Path(repo_url)
    if not repo_url.startswith(("http://", "https://")) and local_path.is_dir():
        parts: list[str] = []
        total = 0
        for p in sorted(local_path.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(local_path))
            if not _is_candidate_source_path(rel):
                continue
            try:
                txt = p.read_text(encoding="utf-8")[:2500].strip()
            except Exception:
                continue
            chunk = f"### {rel}\n```\n{txt}\n```"
            if total + len(chunk) > MAX_CONTEXT_CHARS:
                break
            parts.append(chunk)
            total += len(chunk)
        ctx = "\n\n".join(parts) if parts else f"Local repository: {repo_url}"
        _REPO_CTX_CACHE[repo_url] = (now, ctx)
        return ctx

    ctx = FALLBACK_REPO_CONTEXT
    try:
        owner_repo = repo_url.rstrip("/").removeprefix("https://github.com/").removesuffix(".git")
        headers = {"Accept": "application/vnd.github+json"}
        pat = os.environ.get("GITHUB_DEMO_PAT", "").strip()
        if pat:
            headers["Authorization"] = f"Bearer {pat}"

        parts = []
        total = 0
        with httpx.Client(timeout=4.0) as http:
            tree_res = http.get(f"https://api.github.com/repos/{owner_repo}/git/trees/HEAD?recursive=1", headers=headers)
            candidate_paths: list[str] = []
            if tree_res.status_code == 200:
                for entry in tree_res.json().get("tree", []):
                    path = entry.get("path", "")
                    if entry.get("type") == "blob" and entry.get("size", 0) < 25000 and _is_candidate_source_path(path):
                        candidate_paths.append(path)
                candidate_paths.sort(key=lambda p: (0 if p.endswith(SOURCE_EXTS) else 1, p.count("/"), p))
                candidate_paths = candidate_paths[:6]
            else:
                candidate_paths = ["demo_lib/bill_splitter.py", "demo_lib/text.py"]

            for rel in candidate_paths:
                r = http.get(f"https://raw.githubusercontent.com/{owner_repo}/main/{rel}")
                if r.status_code == 200 and r.text.strip():
                    chunk = f"### {rel}\n```\n{r.text.strip()[:2500]}\n```"
                    if total + len(chunk) > MAX_CONTEXT_CHARS:
                        break
                    parts.append(chunk)
                    total += len(chunk)
        if parts:
            ctx = "\n\n".join(parts)
    except Exception:
        ctx = FALLBACK_REPO_CONTEXT

    _REPO_CTX_CACHE[repo_url] = (now, ctx)
    return ctx


def load_repo_context_bundle(
    repo_url: str = DEFAULT_REPO_URL,
    selected_files: list[str] | None = None,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> tuple[str, list[str]]:
    """Return (assembled_repo_context, included_file_paths), honoring explicit file selection when set."""
    if not selected_files:
        ctx = load_repo_context(repo_url)[:max_chars]
        found = re.findall(r"^###\s+(.+)$", ctx, flags=re.MULTILINE)
        return ctx, found

    clean_sel = [f.strip().lstrip("/") for f in selected_files if f.strip()]
    local_path = Path(repo_url)
    parts: list[str] = []
    included: list[str] = []
    total = 0

    if not repo_url.startswith(("http://", "https://")) and local_path.is_dir():
        for rel in clean_sel:
            target = (local_path / rel).resolve()
            if not str(target).startswith(str(local_path.resolve())) or not target.is_file():
                continue
            txt = target.read_text(encoding="utf-8")[:4000].strip()
            chunk = f"### {rel}\n```\n{txt}\n```"
            if total + len(chunk) > max_chars:
                break
            parts.append(chunk)
            included.append(rel)
            total += len(chunk)
        return ("\n\n".join(parts) if parts else f"Local repository: {repo_url}"), included

    owner_repo = repo_url.rstrip("/").removeprefix("https://github.com/").removesuffix(".git")
    try:
        with httpx.Client(timeout=4.0) as http:
            for rel in clean_sel[:12]:
                r = http.get(f"https://raw.githubusercontent.com/{owner_repo}/main/{rel}")
                if r.status_code == 200 and r.text.strip():
                    chunk = f"### {rel}\n```\n{r.text.strip()[:4000]}\n```"
                    if total + len(chunk) > max_chars:
                        break
                    parts.append(chunk)
                    included.append(rel)
                    total += len(chunk)
    except Exception:
        pass
    if parts:
        return "\n\n".join(parts), included
    return FALLBACK_REPO_CONTEXT[:max_chars], []


def _call_with_retry(fn):
    delays = (1,)
    last_err: Exception | None = None
    for attempt in range(len(delays) + 1):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            msg = str(exc)
            retryable = any(code in msg for code in ("429", "502", "503"))
            if not retryable or attempt >= len(delays):
                raise
            time.sleep(delays[attempt])
    raise last_err  # pragma: no cover


def intake(
    client: Any,
    audio_bytes: bytes | None,
    mime: str | None,
    text: str | None = None,
    source: Literal["web", "telegram"] = "web",
    reply_to: str = "web",
    repo_url: str | None = None,
    repo_context: str | None = None,
    auto_cook: bool = True,
    sabotage_c3: bool = False,
) -> Ticket:
    """Turn audio or text into a structured Ticket with full intake AgentSpan telemetry."""
    if not audio_bytes and not (text and text.strip()):
        raise ValueError("Provide either an audio recording or text order.")

    t0 = time.time()
    policy = get_policy()
    effective_repo = (repo_url.strip() if repo_url else "") or policy.repo_url or DEFAULT_REPO_URL
    model_name = (policy.intake_model or TICKET_WRITER_MODEL).strip()

    if repo_context is not None:
        ctx = repo_context
        ctx_files: list[str] = []
    else:
        ctx, ctx_files = load_repo_context_bundle(
            effective_repo,
            selected_files=policy.selected_context_files or None,
            max_chars=policy.max_context_chars,
        )

    system_prompt = load_ticket_writer_prompt(policy.prompt_overrides.get("ticket_writer"))
    policy_block = f"Product focus: {policy.product_focus}\nProduct rules: {policy.rules}"
    if policy.custom_context and policy.custom_context.strip():
        policy_block += f"\nCustom operator context:\n{policy.custom_context.strip()}"

    blocks: list[dict[str, Any]] = []
    if audio_bytes:
        clean_mime = (mime or "audio/webm").strip()
        blocks.append(
            {
                "type": "audio",
                "data": base64.b64encode(audio_bytes).decode("utf-8"),
                "mime_type": clean_mime,
            }
        )
        task_text = (
            f"Spoken request attached (audio, {len(audio_bytes)} bytes, {clean_mime}).\n"
            f"{policy_block}\nRepository: {effective_repo}\nExisting code context:\n{ctx}"
        )
        if text and text.strip():
            task_text += f"\nAdditional note from speaker: {text.strip()}"
        blocks.append({"type": "text", "text": task_text})
    else:
        task_text = (
            f"Written request from builder: {text.strip()}\n"
            f"{policy_block}\nRepository: {effective_repo}\nExisting code context:\n{ctx}"
        )
        blocks.append({"type": "text", "text": task_text})

    response_format = {
        "type": "text",
        "mime_type": "application/json",
        "schema": TicketDraft.model_json_schema(),
    }

    gen_cfg: dict[str, Any] = {}
    if policy.intake_temperature != 0.2:
        gen_cfg["temperature"] = policy.intake_temperature
    if policy.intake_thinking_level:
        gen_cfg["thinking_level"] = policy.intake_thinking_level

    draft: TicketDraft | None = None
    last_interaction: Any = None
    total_tokens = 0
    last_parse_err: Exception | None = None

    for _ in range(2):
        call_kwargs: dict[str, Any] = {
            "model": model_name,
            "system_instruction": system_prompt,
            "input": blocks,
            "response_format": response_format,
        }
        if gen_cfg:
            call_kwargs["generation_config"] = gen_cfg

        interaction = _call_with_retry(lambda: client.interactions.create(**call_kwargs))
        last_interaction = interaction
        usage = getattr(interaction, "usage", None)
        if usage is not None and getattr(usage, "total_tokens", None):
            total_tokens += int(usage.total_tokens)
        raw = getattr(interaction, "output_text", "") or ""
        try:
            draft = TicketDraft.model_validate_json(raw)
            if any(not c.strip() for c in draft.criteria):
                raise ValueError("Empty criterion returned")
            break
        except Exception as exc:
            last_parse_err = exc

    if draft is None:
        raise ValueError(f"Ticket writer returned invalid JSON after retry: {last_parse_err}")

    record_token_spend("intake", total_tokens)
    elapsed = round(time.time() - t0, 2)
    ticket_id = uuid.uuid4().hex[:8]
    clarification = (
        draft.needs_clarification.strip()
        if draft.needs_clarification and draft.needs_clarification.strip()
        else None
    )

    tok_breakdown = extract_token_breakdown(getattr(last_interaction, "usage", None), role="intake")
    if tok_breakdown.total_tokens == 0 and total_tokens > 0:
        tok_breakdown.total_tokens = total_tokens

    intake_span = AgentSpan(
        span_id="intake",
        stage="intake",
        title="01 · Ticket Writer (Spec Intake)",
        model=model_name,
        status="completed",
        interaction_id=getattr(last_interaction, "id", None),
        started_at=t0,
        elapsed_s=elapsed,
        system_prompt=system_prompt,
        context_preview=task_text[:6000],
        context_files=ctx_files,
        raw_output=getattr(last_interaction, "output_text", "") or "",
        tokens=tok_breakdown,
        steps=extract_steps_from_interaction(last_interaction),
    )

    timeline = [
        TimelineEvent(
            state=TicketState.planned.value,
            message=f"Ticket Writer ({model_name}) produced 3 testable criteria.",
            tokens=total_tokens,
        )
    ]
    if clarification:
        timeline.append(
            TimelineEvent(
                state=TicketState.planned.value,
                message=f"Paused before cooking — clarification needed: {clarification}",
            )
        )

    return Ticket(
        id=ticket_id,
        title=draft.title.strip(),
        summary=draft.summary.strip(),
        criteria=[c.strip() for c in draft.criteria],
        needs_clarification=clarification,
        state=TicketState.planned,
        source=source,
        reply_to=reply_to,
        repo_url=effective_repo,
        auto_cook=auto_cook,
        sabotage_c3=sabotage_c3,
        tokens_used=total_tokens,
        spans=[intake_span],
        timeline=timeline,
    )
