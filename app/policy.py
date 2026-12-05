"""Product Owner policy that governs every autonomous agent loop without owner intervention."""
from __future__ import annotations

import threading
from pydantic import BaseModel, Field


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
    repo_url: str = Field(default="https://github.com/hloh42/cook-oredi-demo-target", max_length=200)


_POLICY_LOCK = threading.Lock()
_CURRENT_POLICY = ProductPolicy()


def get_policy() -> ProductPolicy:
    with _POLICY_LOCK:
        return _CURRENT_POLICY.model_copy()


def set_policy(new_policy: ProductPolicy) -> ProductPolicy:
    global _CURRENT_POLICY
    with _POLICY_LOCK:
        _CURRENT_POLICY = new_policy.model_copy()
        return _CURRENT_POLICY.model_copy()
