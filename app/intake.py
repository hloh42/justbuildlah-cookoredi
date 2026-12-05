"""Voice/audio/text intake using gemini-4-hydrogen with structured JSON output."""
from __future__ import annotations

import base64
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx

from app.models import Ticket, TicketDraft, TicketState, TimelineEvent
from app.policy import get_policy

TICKET_WRITER_MODEL = "gemini-4-hydrogen"
DEFAULT_REPO_URL = "https://github.com/hloh42/cook-oredi-demo-target"
PROMPTS_DIR = Path(__file__).parent / "prompts"

_REPO_CTX_CACHE: dict[str, tuple[float, str]] = {}
_REPO_CTX_TTL_S = 300.0

FALLBACK_REPO_CONTEXT = (
    "Modules in hloh42/cook-oredi-demo-target:\n"
    "- demo_lib/bill_splitter.py: calculate_sg_total(subtotal_cents, service_charge=True, gst=True), "
    "crc16_ccitt(payload), build_whatsapp_link(phone, message)\n"
    "- demo_lib/text.py: truncate(text, max_length), word_count(text)"
)


def load_ticket_writer_prompt() -> str:
    return (PROMPTS_DIR / "ticket_writer.txt").read_text(encoding="utf-8")


def load_repo_context(repo_url: str = DEFAULT_REPO_URL) -> str:
    """Fetch real Python source from demo_lib/*.py on GitHub (cached 5 min) so criteria use real names."""
    now = time.monotonic()
    cached = _REPO_CTX_CACHE.get(repo_url)
    if cached and (now - cached[0]) < _REPO_CTX_TTL_S:
        return cached[1]

    try:
        owner_repo = repo_url.rstrip("/").removeprefix("https://github.com/")
        parts: list[str] = []
        with httpx.Client(timeout=4.0) as http:
            for rel in ("demo_lib/bill_splitter.py", "demo_lib/text.py"):
                r = http.get(f"https://raw.githubusercontent.com/{owner_repo}/main/{rel}")
                if r.status_code == 200:
                    parts.append(f"### {rel}\n```python\n{r.text.strip()}\n```")
        ctx = "\n\n".join(parts) if parts else FALLBACK_REPO_CONTEXT
    except Exception:
        ctx = FALLBACK_REPO_CONTEXT

    _REPO_CTX_CACHE[repo_url] = (now, ctx)
    return ctx


def _call_with_retry(fn):
    delays = (1, 4, 10)
    last_err: Exception | None = None
    for attempt in range(len(delays) + 1):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            msg = str(exc)
            retryable = any(code in msg for code in ("429", "500", "502", "503", "504"))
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
    repo_url: str = DEFAULT_REPO_URL,
    repo_context: str | None = None,
    auto_cook: bool = True,
    sabotage_c3: bool = False,
) -> Ticket:
    """Turn audio or text into a structured Ticket with exactly 3 testable criteria."""
    if not audio_bytes and not (text and text.strip()):
        raise ValueError("Provide either an audio recording or text order.")

    policy = get_policy()
    effective_repo = repo_url if repo_url != DEFAULT_REPO_URL else policy.repo_url
    ctx = repo_context if repo_context is not None else load_repo_context(effective_repo)
    system_prompt = load_ticket_writer_prompt()
    policy_block = f"Product focus: {policy.product_focus}\nProduct rules: {policy.rules}"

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
            f"Spoken request attached (audio).\n{policy_block}\nRepository: {effective_repo}\n"
            f"Existing code context:\n{ctx}"
        )
        if text and text.strip():
            task_text += f"\nAdditional note from speaker: {text.strip()}"
        blocks.append({"type": "text", "text": task_text})
    else:
        blocks.append(
            {
                "type": "text",
                "text": (
                    f"Written request from builder: {text.strip()}\n"
                    f"{policy_block}\nRepository: {effective_repo}\nExisting code context:\n{ctx}"
                ),
            }
        )

    response_format = {
        "type": "text",
        "mime_type": "application/json",
        "schema": TicketDraft.model_json_schema(),
    }

    draft: TicketDraft | None = None
    total_tokens = 0
    last_parse_err: Exception | None = None

    for _ in range(2):  # validate with pydantic; retry once if invalid
        interaction = _call_with_retry(
            lambda: client.interactions.create(
                model=TICKET_WRITER_MODEL,
                system_instruction=system_prompt,
                input=blocks,
                response_format=response_format,
            )
        )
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

    ticket_id = uuid.uuid4().hex[:8]
    return Ticket(
        id=ticket_id,
        title=draft.title.strip(),
        summary=draft.summary.strip(),
        criteria=[c.strip() for c in draft.criteria],
        needs_clarification=draft.needs_clarification,
        state=TicketState.planned,
        source=source,
        reply_to=reply_to,
        repo_url=repo_url,
        auto_cook=auto_cook,
        sabotage_c3=sabotage_c3,
        tokens_used=total_tokens,
        timeline=[
            TimelineEvent(
                state=TicketState.planned.value,
                message="Uncle repeated your order into 3 testable criteria.",
                tokens=total_tokens,
            )
        ],
    )
