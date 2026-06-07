"""Capability cards learned from external bot framework plugins."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..utils.serialization import json_safe


DEFAULT_DELIVERY_MODE = "inherit"
DEFAULT_CONFIRMATION_POLICY = "auto"
VALID_DELIVERY_MODES = frozenset({"superbot_send", "framework_direct_send"})
VALID_CAPABILITY_DELIVERY_MODES = frozenset((*VALID_DELIVERY_MODES, DEFAULT_DELIVERY_MODE))
VALID_CONFIRMATION_POLICIES = frozenset({"auto", "always", "never"})
VALID_RISK_LEVELS = frozenset({"low", "medium", "high", "critical"})
VALID_CAPABILITY_PERMISSION_FIELDS = frozenset({"required"})
VALID_CAPABILITY_PERMISSION_REQUIREMENTS = frozenset({"owner"})
CAPABILITY_FIELDS = frozenset(
    {
        "capability_id",
        "framework",
        "adapter",
        "source_paths",
        "commands",
        "natural_language_triggers",
        "arguments_schema",
        "confirmation_policy",
        "delivery_mode",
        "enabled",
        "unavailable_reason",
        "risk_level",
        "permissions",
        "version_fingerprint",
        "metadata",
    }
)


@dataclass(slots=True)
class CapabilityCard:
    """Structured capability metadata used by dispatch and control surfaces."""

    capability_id: str
    framework: str
    adapter: str
    source_paths: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    natural_language_triggers: list[str] = field(default_factory=list)
    arguments_schema: dict[str, Any] = field(default_factory=dict)
    confirmation_policy: str = DEFAULT_CONFIRMATION_POLICY
    delivery_mode: str = DEFAULT_DELIVERY_MODE
    enabled: bool = True
    unavailable_reason: str = ""
    risk_level: str = "low"
    permissions: dict[str, Any] = field(default_factory=dict)
    version_fingerprint: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "framework": self.framework,
            "adapter": self.adapter,
            "source_paths": list(self.source_paths),
            "commands": list(self.commands),
            "natural_language_triggers": list(self.natural_language_triggers),
            "arguments_schema": json_safe(self.arguments_schema),
            "confirmation_policy": self.confirmation_policy,
            "delivery_mode": self.delivery_mode,
            "enabled": self.enabled,
            "unavailable_reason": self.unavailable_reason,
            "risk_level": self.risk_level,
            "permissions": json_safe(self.permissions),
            "version_fingerprint": self.version_fingerprint,
            "metadata": json_safe(self.metadata),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "CapabilityCard":
        _reject_unknown_fields(value)
        return cls(
            capability_id=_required_str(value, "capability_id"),
            framework=_optional_str(value, "framework", ""),
            adapter=_optional_str(value, "adapter", ""),
            source_paths=_str_list(value, "source_paths"),
            commands=_str_list(value, "commands"),
            natural_language_triggers=_str_list(value, "natural_language_triggers"),
            arguments_schema=_dict_field(value, "arguments_schema"),
            confirmation_policy=_choice_field(
                value,
                "confirmation_policy",
                DEFAULT_CONFIRMATION_POLICY,
                VALID_CONFIRMATION_POLICIES,
            ),
            delivery_mode=_choice_field(value, "delivery_mode", DEFAULT_DELIVERY_MODE, VALID_CAPABILITY_DELIVERY_MODES),
            enabled=_bool_field(value, "enabled", True),
            unavailable_reason=_optional_str(value, "unavailable_reason", ""),
            risk_level=_choice_field(value, "risk_level", "low", VALID_RISK_LEVELS),
            permissions=validate_capability_permissions(value.get("permissions", {})),
            version_fingerprint=_optional_str(value, "version_fingerprint", ""),
            metadata=_dict_field(value, "metadata"),
        )


@dataclass(frozen=True, slots=True)
class CapabilityMatch:
    """A scored match between user text and a capability card."""

    card: CapabilityCard
    score: float
    matched_terms: tuple[str, ...] = ()


def _required_str(value: Mapping[str, Any], field: str) -> str:
    item = value[field]
    if not isinstance(item, str):
        raise ValueError(f"{field} must be a string")
    normalized = item.strip()
    if not normalized:
        raise ValueError(f"{field} must not be empty")
    return normalized


def _reject_unknown_fields(value: Mapping[str, Any]) -> None:
    unknown = sorted(str(key) for key in value if key not in CAPABILITY_FIELDS)
    if unknown:
        joined = ", ".join(unknown)
        raise ValueError(f"capability entry contains unsupported field(s): {joined}")


def _optional_str(value: Mapping[str, Any], field: str, default: str) -> str:
    if field not in value:
        return default
    item = value[field]
    if not isinstance(item, str):
        raise ValueError(f"{field} must be a string")
    return item.strip()


def _choice_field(value: Mapping[str, Any], field: str, default: str, choices: frozenset[str]) -> str:
    item = _optional_str(value, field, default)
    if item not in choices:
        allowed = ", ".join(sorted(choices))
        raise ValueError(f"{field} must be one of: {allowed}")
    return item


def _str_list(value: Mapping[str, Any], field: str) -> list[str]:
    item = value.get(field, [])
    if not isinstance(item, list) or any(not isinstance(entry, str) for entry in item):
        raise ValueError(f"{field} must be a list of strings")
    return [entry.strip() for entry in item]


def _dict_field(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    item = value.get(field, {})
    if not isinstance(item, dict):
        raise ValueError(f"{field} must be an object")
    return dict(item)


def validate_capability_permissions(value: Any, *, field: str = "permissions") -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    unknown = sorted(str(key) for key in value if key not in VALID_CAPABILITY_PERMISSION_FIELDS)
    if unknown:
        joined = ", ".join(unknown)
        raise ValueError(f"{field} contains unsupported field(s): {joined}")
    permissions = dict(value)
    if "required" in permissions:
        required = permissions["required"]
        if not isinstance(required, str):
            raise ValueError(f"{field}.required must be a string")
        normalized = required.strip().casefold()
        if normalized not in VALID_CAPABILITY_PERMISSION_REQUIREMENTS:
            allowed = ", ".join(sorted(VALID_CAPABILITY_PERMISSION_REQUIREMENTS))
            raise ValueError(f"{field}.required must be one of: {allowed}")
        permissions["required"] = normalized
    return permissions


def _bool_field(value: Mapping[str, Any], field: str, default: bool) -> bool:
    if field not in value:
        return default
    item = value[field]
    if not isinstance(item, bool):
        raise ValueError(f"{field} must be a boolean")
    return item
