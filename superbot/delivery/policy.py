"""Delivery-mode policy resolution."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
from typing import Any

from ..capabilities import CapabilityCard


SUPERBOT_SEND = "superbot_send"
FRAMEWORK_DIRECT_SEND = "framework_direct_send"
INHERIT_DELIVERY_MODE = "inherit"
DELIVERY_OVERRIDE_KEY_FORMATS = (
    "global",
    "user:<id>",
    "group:<id>",
    "capability:<capability_id>",
    "plugin:<framework>:<plugin>",
    "framework:<framework>",
)


@dataclass(slots=True)
class DeliveryContext:
    framework: str = ""
    plugin: str = ""
    capability_id: str = ""
    group_id: str | None = None
    user_id: str | None = None


@dataclass(slots=True)
class DeliveryPolicyResolver:
    """Resolve delivery mode with global/framework/capability/session overrides."""

    default_mode: str = SUPERBOT_SEND
    overrides: dict[str, str] = field(default_factory=dict)
    _lock: Any = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def resolve(self, card: CapabilityCard, context: DeliveryContext | None = None) -> str:
        context = context or DeliveryContext(
            framework=card.framework,
            plugin=str(card.metadata.get("plugin_name", "")),
            capability_id=card.capability_id,
        )
        with self._lock:
            default_mode = self.default_mode
            overrides = dict(self.overrides)
        keys = [
            f"user:{context.user_id}" if context.user_id else "",
            f"group:{context.group_id}" if context.group_id else "",
            f"capability:{card.capability_id}",
            f"plugin:{context.framework}:{context.plugin}" if context.plugin else "",
            f"framework:{context.framework}",
            "global",
        ]
        for key in keys:
            if key and key in overrides:
                return overrides[key]
        if card.delivery_mode and card.delivery_mode != INHERIT_DELIVERY_MODE:
            return card.delivery_mode
        return default_mode


def is_valid_delivery_override_key(key: str) -> bool:
    if key == "global":
        return True
    if not key or key != key.strip() or ":" not in key:
        return False
    prefix, value = key.split(":", 1)
    if prefix in {"user", "group", "capability", "framework"}:
        return bool(value)
    if prefix == "plugin":
        parts = value.split(":")
        return len(parts) == 2 and all(parts)
    return False


def require_delivery_override_key(key: str, *, field: str = "delivery.override") -> str:
    if not is_valid_delivery_override_key(key):
        allowed = ", ".join(DELIVERY_OVERRIDE_KEY_FORMATS)
        raise ValueError(f"{field} must be one of: {allowed}")
    return key
