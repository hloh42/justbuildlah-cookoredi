"""Pure-httpx OpenAI-compatible LLM & Judge adapter (DeepSeek V4, OpenAI, OpenRouter, Ollama, vLLM)."""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from app.models import CriterionScore, StepTrace, TokenBreakdown


def _openai_cfg() -> tuple[str, str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    return base, key


def _strip_json(raw: str) -> str:
    cleaned = re.sub(r"```(?:json)?\s*", "", raw).replace("```", "").strip()
    s, e = cleaned.find("{"), cleaned.rfind("}")
    return cleaned[s : e + 1] if (s != -1 and e > s) else cleaned


class OpenAICompatibleLLM:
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
        base, key = _openai_cfg()
        schema_hint = f"\n\nYou MUST reply with valid JSON matching this JSON Schema:\n{json.dumps(json_schema)}"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        body = {
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt + schema_hint},
                {"role": "user", "content": user_text},
            ],
        }
        with httpx.Client(timeout=45.0) as http:
            res = http.post(f"{base}/chat/completions", headers=headers, json=body)
            res.raise_for_status()
            data = res.json()

        raw = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        tot_tok = int(usage.get("total_tokens", in_tok + out_tok))
        tok = TokenBreakdown(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            estimated_usd=round((tot_tok / 1_000_000.0) * 1.50, 5),
        )
        return _strip_json(raw), tok, [], data.get("id")


class OpenAICompatibleJudge:
    """Platform-agnostic calibrated rubric scorer returning probabilities in [0.01, 0.99] via JSON mode."""

    def score_questions(
        self,
        *,
        model: str,
        evidence: str,
        questions: list[tuple[str, str, str]],
        pass_threshold: float,
    ) -> tuple[list[CriterionScore], TokenBreakdown]:
        base, key = _openai_cfg()
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        q_block = "\n".join(f'- "{qkey}": {instr}' for qkey, _, instr in questions)
        sys_msg = (
            "You are an independent calibrated software verifier. "
            "Evaluate each rubric key strictly against the code diff and test output. "
            "Return JSON only in the exact shape: {\"scores\": {\"<key>\": <float probability 0.01..0.99>}}."
        )
        user_msg = f"{evidence}\n\n=== RUBRIC QUESTIONS ===\n{q_block}"

        body = {
            "model": model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
        }
        with httpx.Client(timeout=45.0) as http:
            res = http.post(f"{base}/chat/completions", headers=headers, json=body)
            res.raise_for_status()
            data = res.json()

        parsed = json.loads(_strip_json(data["choices"][0]["message"]["content"]))
        score_map = parsed.get("scores", parsed)

        scores: list[CriterionScore] = []
        for idx, (qkey, label, _) in enumerate(questions, 1):
            prob = max(0.01, min(0.99, float(score_map.get(qkey, 0.01))))
            scores.append(
                CriterionScore(
                    index=idx,
                    criterion=label,
                    prob=round(prob, 4),
                    confidence=round(max(prob, 1.0 - prob), 4),
                    passed=prob >= pass_threshold,
                )
            )

        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        tot_tok = int(usage.get("total_tokens", in_tok + out_tok))
        tok = TokenBreakdown(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            estimated_usd=round((tot_tok / 1_000_000.0) * 1.50, 5),
        )
        return scores, tok
