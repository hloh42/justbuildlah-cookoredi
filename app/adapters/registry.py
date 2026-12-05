"""Adapter registry resolving vendor-neutral LLM, Judge, and Worker Runtime ports from ProductPolicy."""
from __future__ import annotations

from typing import Any

from app.adapters.gemini_adapter import (
    GeminiDecisionJudge,
    GeminiSandboxRuntime,
    GeminiStructuredLLM,
)
from app.adapters.local_cli_runtime import LocalWorktreeCliRuntime
from app.adapters.openai_compat import OpenAICompatibleJudge, OpenAICompatibleLLM
from app.policy import ProductPolicy
from app.ports import CalibratedJudgePort, StructuredLLMPort, WorkerRuntimePort


def resolve_llm(policy: ProductPolicy, genai_client: Any = None) -> StructuredLLMPort:
    if policy.llm_provider == "openai_compatible":
        return OpenAICompatibleLLM()
    return GeminiStructuredLLM(genai_client)


def resolve_judge(policy: ProductPolicy, genai_client: Any = None) -> CalibratedJudgePort:
    if policy.llm_provider == "openai_compatible":
        return OpenAICompatibleJudge()
    return GeminiDecisionJudge(genai_client)


def resolve_worker_runtime(policy: ProductPolicy, genai_client: Any = None) -> WorkerRuntimePort:
    if policy.worker_backend == "local_worktree_cli":
        return LocalWorktreeCliRuntime(policy.local_agent_cmd)
    return GeminiSandboxRuntime(genai_client, policy.builder_agent)
