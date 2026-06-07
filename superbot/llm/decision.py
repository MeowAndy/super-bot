"""Structured dispatch decisions produced by the trigger/selection layer."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class LLMDispatchDecision:
    should_call: bool
    intent: str = ""
    target_capability: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    risk_level: str = "low"
    confirmation_required: bool = False
    reason: str = ""


@dataclass(slots=True)
class PendingConfirmation:
    session_id: str
    decision: LLMDispatchDecision
    prompt: str
    reference_message_id: str | None = None
    created_at: float = field(default_factory=time.monotonic)
