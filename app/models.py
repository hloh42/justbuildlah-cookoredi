"""Pydantic domain models for Cook Oredi tickets."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class TicketState(str, Enum):
    draft = "draft"
    planned = "planned"
    building = "building"
    checking = "checking"
    passed = "passed"
    failed = "failed"
    waiting_for_pr_merge = "waiting_for_pr_merge"
    completed = "completed"
    rejected = "rejected"


class TicketDraft(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    summary: str = Field(..., min_length=1, max_length=500)
    criteria: list[str] = Field(..., min_length=3, max_length=3)
    needs_clarification: str | None = None


class TimelineEvent(BaseModel):
    at: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
    state: str
    message: str
    tokens: int | None = None


class CriterionScore(BaseModel):
    index: int
    criterion: str
    prob: float
    confidence: float | None = None
    passed: bool


class Ticket(BaseModel):
    id: str
    title: str
    summary: str
    criteria: list[str]
    needs_clarification: str | None = None
    state: TicketState = TicketState.planned
    source: Literal["web", "telegram"] = "web"
    reply_to: str = "web"
    repo_url: str = "https://github.com/hloh42/cook-oredi-demo-target"
    auto_cook: bool = True
    sabotage_c3: bool = False
    attempt: int = 0
    interaction_id: str | None = None
    environment_id: str | None = None
    started_at: float | None = None
    elapsed_s: float | None = None
    tokens_used: int = 0
    diff: str | None = None
    builder_summary: str | None = None
    test_command: str | None = None
    test_exit_code: int | None = None
    test_output: str | None = None
    red_then_green: bool | None = None
    scores: list[CriterionScore] = Field(default_factory=list)
    failure_reason: str | None = None
    pr_url: str | None = None
    pr_number: int | None = None
    pr_branch: str | None = None
    timeline: list[TimelineEvent] = Field(default_factory=list)
    recorded_demo: bool = False
