"""Vendor-neutral hexagonal ports & data contracts for the Dark Factory (ADR-001)."""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from app.models import CriterionScore, StepTrace, TokenBreakdown


class WorkerReceipt(BaseModel):
    """Compact ~80-token receipt emitted by workers instead of fragile diff-in-JSON."""

    status: Literal["done", "red_confirmed", "module_done", "failed"] = "done"
    summary: str = ""
    files_changed: list[str] = Field(default_factory=list)
    red_confirmed: bool | None = None
    # Legacy optional field retained only for backwards compatibility with older mocked unit tests
    diff: str | None = None


def parse_worker_receipt(raw_text: str, fallback_files: list[str] | None = None) -> WorkerReceipt:
    """Parse a compact JSON WorkerReceipt (or gracefully synthesize one if worker output was plain text)."""
    if not raw_text or not raw_text.strip():
        return WorkerReceipt(status="done", files_changed=list(fallback_files or []))
    cleaned = re.sub(r"```(?:json)?\s*", "", raw_text).replace("```", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(cleaned[start : end + 1])
            files = data.get("files_changed") or data.get("files")
            if not files and data.get("test_file"):
                files = [data["test_file"]]
            if not files:
                files = list(fallback_files or [])
            raw_status = str(data.get("status", "done"))
            if raw_status not in ("done", "red_confirmed", "module_done", "failed"):
                raw_status = "done"
            return WorkerReceipt(
                status=raw_status,  # type: ignore[arg-type]
                summary=str(data.get("summary", "")),
                files_changed=[str(f).lstrip("/") for f in files],
                red_confirmed=data.get("red_confirmed", data.get("red_then_green")),
                diff=data.get("diff"),
            )
        except Exception:
            pass
    return WorkerReceipt(
        status="done",
        summary=cleaned[:200],
        files_changed=list(fallback_files or []),
    )


class RuntimeDispatchResult(BaseModel):
    run_id: str
    workspace_id: str | None = None
    status: str = "running"
    model_or_cmd: str = ""
    system_prompt: str = ""
    full_prompt: str = ""


class RuntimePollResult(BaseModel):
    run_id: str
    workspace_id: str | None = None
    status: Literal["queued", "in_progress", "completed", "failed", "incomplete", "cancelled"]
    output_text: str = ""
    failure_reason: str | None = None
    tokens: TokenBreakdown = Field(default_factory=TokenBreakdown)
    steps: list[StepTrace] = Field(default_factory=list)


class StructuredLLMPort(Protocol):
    """Vendor-neutral structured JSON generation port (Gemini, OpenAI/DeepSeek, Anthropic, Ollama)."""

    def generate_structured(
        self,
        *,
        model: str,
        system_prompt: str,
        user_text: str,
        json_schema: dict[str, Any],
        audio_bytes: bytes | None = None,
        audio_mime: str | None = None,
        temperature: float = 0.2,
    ) -> tuple[str, TokenBreakdown, list[StepTrace], str | None]:
        """Return (raw_json_str, token_breakdown, steps, interaction_id)."""
        ...


class CalibratedJudgePort(Protocol):
    """Vendor-neutral calibrated binary rubric evaluator returning P(yes) in [0.0, 1.0]."""

    def score_questions(
        self,
        *,
        model: str,
        evidence: str,
        questions: list[tuple[str, str, str]],
        pass_threshold: float,
    ) -> tuple[list[CriterionScore], TokenBreakdown]:
        """questions: list of (key, display_label, full_instruction)."""
        ...


class WorkerRuntimePort(Protocol):
    """Vendor-neutral coding worker execution port (Remote VM sandbox, Local CLI agent, Docker, etc.)."""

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
        ...

    def poll(self, run_id: str) -> RuntimePollResult:
        ...

    def pull_files(self, workspace_id: str | None, rel_paths: list[str]) -> dict[str, bytes]:
        """Fetch raw file bytes from remote sandbox (no-op if worker already wrote directly to local worktree)."""
        ...

    def cleanup(self, run_id: str | None, workspace_id: str | None) -> None:
        ...
