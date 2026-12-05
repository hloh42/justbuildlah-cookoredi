"""Gemini Interactions / Decisions / Remote Sandbox adapter implementing ADR-001 ports."""
from __future__ import annotations

import base64
from typing import Any

from app.models import CriterionScore, StepTrace, TokenBreakdown
from app.ports import RuntimeDispatchResult, RuntimePollResult
from app.telemetry import extract_steps_from_interaction, extract_token_breakdown


class GeminiStructuredLLM:
    def __init__(self, client: Any) -> None:
        self.client = client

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
        blocks: list[dict[str, Any]] = []
        if audio_bytes:
            blocks.append(
                {
                    "type": "audio",
                    "data": base64.b64encode(audio_bytes).decode("utf-8"),
                    "mime_type": (audio_mime or "audio/webm").strip(),
                }
            )
        blocks.append({"type": "text", "text": user_text})
        kwargs: dict[str, Any] = {
            "model": model,
            "system_instruction": system_prompt,
            "input": blocks,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": json_schema,
            },
        }
        if temperature != 0.2:
            kwargs["generation_config"] = {"temperature": temperature}
        it = self.client.interactions.create(**kwargs)
        raw = getattr(it, "output_text", "") or ""
        tok = extract_token_breakdown(getattr(it, "usage", None), role="intake")
        steps = extract_steps_from_interaction(it)
        return raw, tok, steps, getattr(it, "id", None)


class GeminiDecisionJudge:
    def __init__(self, client: Any) -> None:
        self.client = client

    def score_questions(
        self,
        *,
        model: str,
        evidence: str,
        questions: list[tuple[str, str, str]],
        pass_threshold: float,
    ) -> tuple[list[CriterionScore], TokenBreakdown]:
        q_dict = {qkey: {"type": "noul", "instructions": instr} for qkey, _, instr in questions}
        resp = self.client.decisions.create(
            model=model,
            input=evidence,
            questions=q_dict,
        )
        scores: list[CriterionScore] = []
        for idx, (qkey, label, _) in enumerate(questions, 1):
            ans = resp.answers[qkey]
            prob = float(ans.noul)
            conf = float(ans.confidence) if getattr(ans, "confidence", None) is not None else None
            scores.append(
                CriterionScore(
                    index=idx,
                    criterion=label,
                    prob=round(prob, 4),
                    confidence=round(conf, 4) if conf is not None else None,
                    passed=prob >= pass_threshold,
                )
            )
        est_in = max(1, len(evidence) // 4 + sum(len(instr) // 4 for _, _, instr in questions))
        tok = TokenBreakdown(
            input_tokens=est_in,
            output_tokens=0,
            total_tokens=est_in,
            estimated_usd=round((est_in / 1_000_000.0) * 0.50, 5),
        )
        return scores, tok


class GeminiSandboxRuntime:
    """Runs subtasks in antigravity remote sandboxes and pulls real files via environments.files.download."""

    def __init__(self, client: Any, agent_name: str = "antigravity-preview-09-2026") -> None:
        self.client = client
        self.agent_name = agent_name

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
        env_param: Any = (
            workspace_id
            if workspace_id
            else {
                "type": "remote",
                "sources": [
                    {
                        "type": "repository",
                        "source": repo_url,
                        "target": "/workspace/repo",
                    }
                ],
            }
        )
        it = self.client.interactions.create(
            agent=self.agent_name,
            input=prompt,
            background=True,
            environment=env_param,
            agent_config={"type": "antigravity", "max_total_tokens": max_tokens},
        )
        return RuntimeDispatchResult(
            run_id=it.id,
            workspace_id=getattr(it, "environment_id", None) or workspace_id,
            status=str(it.status),
            model_or_cmd=self.agent_name,
            system_prompt=system_prompt,
            full_prompt=prompt,
        )

    def poll(self, run_id: str) -> RuntimePollResult:
        it = self.client.interactions.get(run_id)
        status_str = str(it.status)
        fail_reason = None
        if status_str == "incomplete":
            fail_reason = "token cap"
        elif status_str in ("failed", "cancelled", "requires_action"):
            fail_reason = f"agent status: {status_str}"
        norm_status = status_str if status_str in ("queued", "in_progress", "completed", "failed", "incomplete", "cancelled") else "failed"
        return RuntimePollResult(
            run_id=it.id,
            workspace_id=getattr(it, "environment_id", None),
            status=norm_status,  # type: ignore[arg-type]
            output_text=getattr(it, "output_text", "") or "",
            failure_reason=fail_reason,
            tokens=extract_token_breakdown(getattr(it, "usage", None), role="builder"),
            steps=extract_steps_from_interaction(it),
        )

    def pull_files(self, workspace_id: str | None, rel_paths: list[str]) -> dict[str, bytes]:
        if not workspace_id or not rel_paths:
            return {}
        files_api = getattr(getattr(self.client, "environments", None), "files", None)
        if files_api is None:
            return {}
        downloaded: dict[str, bytes] = {}
        for rel in rel_paths:
            clean = rel.strip().lstrip("/").removeprefix("workspace/repo/").removeprefix("repo/")
            for candidate in (f"repo/{clean}", f"workspace/repo/{clean}", clean):
                try:
                    raw = files_api.download(environment_id=workspace_id, path=candidate)
                    if isinstance(raw, (bytes, bytearray)):
                        downloaded[clean] = bytes(raw)
                        break
                except Exception:
                    continue
        return downloaded

    def cleanup(self, run_id: str | None, workspace_id: str | None) -> None:
        if run_id:
            try:
                self.client.interactions.cancel(run_id)
            except Exception:
                pass
        if workspace_id:
            try:
                self.client.environments.delete(id=workspace_id)
            except Exception:
                pass
