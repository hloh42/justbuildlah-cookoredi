"""Extract clean, paired step traces (thoughts + paired tool call/results) and token breakdowns."""
from __future__ import annotations

import json
import re
from typing import Any

from app.models import AgentSpan, StepTrace, Ticket, TokenBreakdown

ROLE_USD_PER_1M = {
    "intake": 2.00,
    "builder": 3.50,
    "holdout": 2.00,
    "checker": 0.50,
}


def _safe_int(val: Any) -> int:
    try:
        return int(val) if val is not None else 0
    except Exception:
        return 0


def _stringify(val: Any, limit: int = 4000) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val[:limit]
    try:
        return json.dumps(val, indent=2, default=str)[:limit]
    except Exception:
        return str(val)[:limit]


def _unwrap_thought_text(summary_field: Any) -> str:
    """Unwrap ThoughtStep.summary whether it is a str or list[TextContent]."""
    if summary_field is None:
        return ""
    if isinstance(summary_field, str):
        return summary_field.strip()
    if isinstance(summary_field, (list, tuple)):
        parts: list[str] = []
        for item in summary_field:
            txt = getattr(item, "text", None)
            if isinstance(txt, str):
                parts.append(txt)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "\n".join(parts).strip()
    txt = getattr(summary_field, "text", None)
    return str(txt if txt is not None else summary_field).strip()


def _clean_thought_headline(text: str) -> str:
    if not text:
        return ""
    first = text.splitlines()[0].strip()
    first = re.sub(r"^\*\*|\*\*$", "", first).strip()
    if len(first) < 8 and len(text.splitlines()) > 1:
        second = text.splitlines()[1].strip()
        if second:
            first = f"{first} — {second}" if first else second
    return first[:130]


def extract_token_breakdown(usage: Any, role: str = "builder") -> TokenBreakdown:
    if usage is None:
        return TokenBreakdown()
    inp = _safe_int(getattr(usage, "total_input_tokens", None))
    out = _safe_int(getattr(usage, "total_output_tokens", None))
    thought = _safe_int(getattr(usage, "total_thought_tokens", None))
    cached = _safe_int(getattr(usage, "total_cached_tokens", None))
    tool_tok = _safe_int(getattr(usage, "total_tool_use_tokens", None))
    total = _safe_int(getattr(usage, "total_tokens", None))
    if total == 0:
        total = inp + out + thought + cached + tool_tok
    rate = ROLE_USD_PER_1M.get(role, 3.00)
    # Cached tokens are ~10x cheaper than uncached tokens
    uncached = max(0, total - cached)
    usd = round((uncached / 1_000_000.0) * rate + (cached / 1_000_000.0) * (rate * 0.1), 5)
    return TokenBreakdown(
        input_tokens=inp,
        output_tokens=out,
        thought_tokens=thought,
        cached_tokens=cached,
        tool_use_tokens=tool_tok,
        total_tokens=total,
        estimated_usd=usd,
    )


def _summarize_args(name: str, args: Any) -> str:
    if isinstance(args, dict):
        for key in (
            "command",
            "cmd",
            "code",
            "TargetFile",
            "AbsolutePath",
            "DirectoryPath",
            "path",
            "file_path",
            "filepath",
            "query",
            "url",
        ):
            if key in args and args[key]:
                val = str(args[key]).strip().replace("\n", " ")
                val = val.removeprefix("/workspace/repo/")
                return val[:110]
        if "Description" in args and args["Description"]:
            return str(args["Description"]).strip()[:110]
        compact = ", ".join(f"{k}={repr(v)[:32]}" for k, v in list(args.items())[:2])
        return compact
    raw = str(args or "").strip().replace("\n", " ")
    return raw[:110]


def _short_result_badge(res: Any, is_err: bool) -> str:
    if res is None:
        return "error" if is_err else "ok"
    s = _stringify(res, 300).strip()
    if not s:
        return "error" if is_err else "ok"
    first = s.splitlines()[0].strip().replace("file:///workspace/repo/", "")
    return first[:70]


def extract_steps_from_interaction(interaction: Any) -> list[StepTrace]:
    """Extract clean, human-scannable steps by pairing each call_id with its result."""
    raw_steps = getattr(interaction, "steps", None)
    if not isinstance(raw_steps, (list, tuple)):
        return []

    # First pass: index results by call_id so each tool_call + tool_result renders as ONE clean row
    results_by_call_id: dict[str, tuple[Any, bool]] = {}
    for st in raw_steps:
        stype = str(getattr(st, "type", "") or "")
        if stype in ("function_result", "mcp_server_tool_result", "code_execution_result"):
            cid = str(getattr(st, "call_id", "") or "")
            if cid:
                results_by_call_id[cid] = (
                    getattr(st, "result", None),
                    bool(getattr(st, "is_error", False)),
                )

    traces: list[StepTrace] = []
    idx = 1
    for st in raw_steps:
        stype = str(getattr(st, "type", "") or "")
        if stype == "thought":
            full_txt = _unwrap_thought_text(getattr(st, "summary", None))
            if not full_txt:
                continue
            traces.append(
                StepTrace(
                    index=idx,
                    kind="thought",
                    name="thinking",
                    summary=_clean_thought_headline(full_txt),
                    detail=full_txt[:4000],
                )
            )
            idx += 1
        elif stype in ("function_call", "mcp_server_tool_call"):
            name = str(getattr(st, "name", "tool") or "tool")
            srv = getattr(st, "server_name", None)
            full_name = f"{srv}.{name}" if srv else name
            args = getattr(st, "arguments", None)
            cid = str(getattr(st, "id", "") or "")
            arg_sum = _summarize_args(full_name, args)

            if cid and cid in results_by_call_id:
                res_val, is_err = results_by_call_id[cid]
                res_short = _short_result_badge(res_val, is_err)
                summary = f"{arg_sum}  →  {res_short}" if arg_sum else f"→ {res_short}"
                detail = f"=== INPUT ===\n{_stringify(args)}\n\n=== OUTPUT ===\n{_stringify(res_val)}"
            else:
                is_err = False
                summary = arg_sum or full_name
                detail = _stringify(args)

            traces.append(
                StepTrace(
                    index=idx,
                    kind="tool_call",
                    name=full_name,
                    summary=summary[:180],
                    detail=detail[:4000],
                    is_error=is_err,
                )
            )
            idx += 1
        elif stype == "code_execution_call":
            args = getattr(st, "arguments", None)
            cid = str(getattr(st, "id", "") or "")
            arg_sum = _summarize_args("bash", args)
            if cid and cid in results_by_call_id:
                res_val, is_err = results_by_call_id[cid]
                res_short = _short_result_badge(res_val, is_err)
                summary = f"{arg_sum}  →  {res_short}"
                detail = f"$ {arg_sum}\n\n{_stringify(res_val)}"
            else:
                is_err = False
                summary = arg_sum
                detail = _stringify(args)
            traces.append(
                StepTrace(
                    index=idx,
                    kind="code_exec",
                    name="bash",
                    summary=summary[:180],
                    detail=detail[:4000],
                    is_error=is_err,
                )
            )
            idx += 1
        elif stype in ("function_result", "mcp_server_tool_result", "code_execution_result"):
            # Already paired onto its originating call row above unless orphan
            cid = str(getattr(st, "call_id", "") or "")
            if cid:
                continue
            name = str(getattr(st, "name", "result") or "result")
            res_val = getattr(st, "result", None)
            is_err = bool(getattr(st, "is_error", False))
            traces.append(
                StepTrace(
                    index=idx,
                    kind="tool_result",
                    name=name,
                    summary=_short_result_badge(res_val, is_err),
                    detail=_stringify(res_val),
                    is_error=is_err,
                )
            )
            idx += 1
        elif stype == "google_search_call":
            args = getattr(st, "arguments", None)
            traces.append(
                StepTrace(
                    index=idx,
                    kind="tool_call",
                    name="google_search",
                    summary=_summarize_args("google_search", args),
                    detail=_stringify(args),
                )
            )
            idx += 1
        elif stype == "model_output":
            err = getattr(st, "error", None)
            if err:
                traces.append(
                    StepTrace(
                        index=idx,
                        kind="model_output",
                        name="model_error",
                        summary=f"Model error: {str(err)[:120]}",
                        detail=_stringify(err),
                        is_error=True,
                    )
                )
                idx += 1
    return traces


def upsert_span(ticket: Ticket, span: AgentSpan) -> None:
    for i, existing in enumerate(ticket.spans):
        if existing.span_id == span.span_id:
            ticket.spans[i] = span
            return
    ticket.spans.append(span)
