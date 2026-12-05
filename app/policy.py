"""Product Owner & Operator policy governing all models, prompts, context, and pipeline gates."""
from __future__ import annotations

import os
import threading
from typing import Literal

from pydantic import BaseModel, Field, field_validator

DEFAULT_ALLOWED_REPO = "https://github.com/hloh42/cook-oredi-demo-target"

AVAILABLE_MODELS = {
    "text_models": [
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
    "builder_agents": [
        "antigravity-preview-09-2026",
    ],
    "checker_models": [
        "gemini-decision-1",
    ],
}

ALLOWED_TEST_RUNNERS = ("pytest",)


def allowed_repos() -> set[str]:
    raw = os.environ.get("ALLOWED_REPOS", DEFAULT_ALLOWED_REPO)
    return {r.strip().rstrip("/") for r in raw.split(",") if r.strip()}


class ProductPolicy(BaseModel):
    product_focus: str = Field(
        default="Singapore group bill splitter with customized PayNow QR payloads and WhatsApp links. Never lose a cent to rounding.",
        max_length=600,
    )
    rules: str = Field(
        default="Keep behavior simple and mobile-friendly. Never weaken existing tests. Return clear errors for invalid inputs.",
        max_length=600,
    )
    pass_threshold: float = Field(default=0.80, ge=0.50, le=0.98)
    max_retries: int = Field(default=1, ge=0, le=3)
    repo_url: str = Field(default=DEFAULT_ALLOWED_REPO, max_length=200)

    # Platform-Agnostic Provider & Runtime Selection (ADR-001)
    llm_provider: Literal["gemini", "openai_compatible"] = Field(default="gemini")
    worker_backend: Literal["gemini_sandbox", "local_worktree_cli"] = Field(default="gemini_sandbox")
    local_agent_cmd: str = Field(default="", max_length=400)

    # Planner + Decider + Context-Budget Gate + Budget Proposal + Tier Review (Fix #1 – Fix #3)
    use_planner_decider: bool = Field(default=False)
    require_budget_approval: bool = Field(default=False)
    planner_model: str = Field(default="gemini-3.8-flash", max_length=80)
    decider_threshold: float = Field(default=0.75, ge=0.50, le=0.98)
    safe_worker_tokens: int = Field(default=45000, ge=5000, le=200000)
    enable_tier_review: bool = Field(default=False)
    review_model: str = Field(default="gemini-4-neon", max_length=80)

    # Per-role model & token customization
    intake_model: str = Field(default="gemini-4-hydrogen", max_length=80)
    intake_temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    intake_thinking_level: Literal["minimal", "low", "medium", "high"] | None = Field(default=None)
    builder_agent: str = Field(default="antigravity-preview-09-2026", max_length=80)
    max_builder_tokens: int = Field(default=120000, ge=5000, le=300000)
    holdout_model: str = Field(default="gemini-4-hydrogen", max_length=80)
    checker_model: str = Field(default="gemini-decision-1", max_length=80)

    # Per-role custom system prompt overrides (keys: ticket_writer, managed_builder, holdout_qa, checker)
    prompt_overrides: dict[str, str] = Field(default_factory=dict)

    # Context composer customization
    selected_context_files: list[str] = Field(default_factory=list)
    custom_context: str = Field(default="", max_length=8000)
    max_context_chars: int = Field(default=10000, ge=1000, le=40000)

    # Verification pipeline & autonomy customization
    enable_static_gates: bool = Field(default=True)
    enable_red_green_check: bool = Field(default=True)
    holdout_checks: bool = Field(default=False)
    pytest_args: str = Field(default="-q", max_length=120)
    queue_when_busy: bool = Field(default=False)
    auto_open_pr: bool = Field(default=False)
    max_budget_usd: float = Field(default=50.0, ge=0.001, le=500.0)

    @field_validator("repo_url")
    @classmethod
    def validate_repo_allowlist(cls, v: str) -> str:
        clean = v.strip().rstrip("/")
        if clean not in allowed_repos():
            raise ValueError(f"Repository '{clean}' is not in ALLOWED_REPOS.")
        return clean

    @field_validator("pytest_args")
    @classmethod
    def validate_pytest_args(cls, v: str) -> str:
        clean = v.strip()
        # Disallow shell metacharacters since args are passed as list tokens to python -m pytest
        if any(ch in clean for ch in (";", "&", "|", "`", "$", "\n", "\r")):
            raise ValueError("Unsafe characters in pytest_args.")
        return clean or "-q"


_POLICY_LOCK = threading.Lock()
_CURRENT_POLICY = ProductPolicy()


def get_policy() -> ProductPolicy:
    with _POLICY_LOCK:
        return _CURRENT_POLICY.model_copy(deep=True)


def set_policy(new_policy: ProductPolicy, persist: bool = True) -> ProductPolicy:
    global _CURRENT_POLICY
    with _POLICY_LOCK:
        _CURRENT_POLICY = new_policy.model_copy(deep=True)
        copied = _CURRENT_POLICY.model_copy(deep=True)
    if persist:
        from app.store import flush_state_to_disk

        flush_state_to_disk()
    return copied
