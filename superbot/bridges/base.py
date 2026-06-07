"""Bridge models for invoking external framework capabilities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..capabilities import CapabilityCard


@dataclass(slots=True)
class CapabilityCall:
    card: CapabilityCard
    arguments: dict[str, Any] = field(default_factory=dict)
    session: dict[str, Any] = field(default_factory=dict)
    delivery_mode: str | None = None


@dataclass(slots=True)
class BridgeResult:
    framework: str
    payload: dict[str, Any]
    delivery_mode: str
    expects_result: bool = True
