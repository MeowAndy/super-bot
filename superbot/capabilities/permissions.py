"""Permission and risk policy checks for capability calls."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
from typing import Any

from .models import CapabilityCard, VALID_CAPABILITY_PERMISSION_REQUIREMENTS


@dataclass(frozen=True, slots=True)
class PermissionSubject:
    user_id: str | None = None
    group_id: str | None = None
    is_owner: bool = False


@dataclass(slots=True)
class PermissionDecision:
    allowed: bool
    reason: str = "allowed"
    requires_review: bool = False


@dataclass(slots=True)
class PermissionPolicy:
    owners: set[str] = field(default_factory=set)
    user_whitelist: set[str] = field(default_factory=set)
    user_blacklist: set[str] = field(default_factory=set)
    group_whitelist: set[str] = field(default_factory=set)
    group_blacklist: set[str] = field(default_factory=set)
    high_risk_requires_owner: bool = True
    _lock: Any = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def check(self, card: CapabilityCard, subject: PermissionSubject) -> PermissionDecision:
        user_id = _normalize_id(subject.user_id)
        group_id = _normalize_id(subject.group_id)
        with self._lock:
            owners = _normalize_id_set(self.owners)
            user_whitelist = _normalize_id_set(self.user_whitelist)
            user_blacklist = _normalize_id_set(self.user_blacklist)
            group_whitelist = _normalize_id_set(self.group_whitelist)
            group_blacklist = _normalize_id_set(self.group_blacklist)
            high_risk_requires_owner = self.high_risk_requires_owner
        is_owner = subject.is_owner or user_id in owners

        if not card.enabled:
            return PermissionDecision(False, card.unavailable_reason or "capability_disabled")
        if user_id and user_id in user_blacklist:
            return PermissionDecision(False, "user_blacklisted")
        if group_id and group_id in group_blacklist:
            return PermissionDecision(False, "group_blacklisted")
        if user_whitelist and user_id not in user_whitelist and not is_owner:
            return PermissionDecision(False, "user_not_whitelisted")
        if group_whitelist and group_id and group_id not in group_whitelist and not is_owner:
            return PermissionDecision(False, "group_not_whitelisted")

        required_value = card.permissions.get("required")
        if required_value is not None:
            if not isinstance(required_value, str):
                return PermissionDecision(False, "capability_permission_invalid")
            required = required_value.strip().casefold()
            if required not in VALID_CAPABILITY_PERMISSION_REQUIREMENTS:
                return PermissionDecision(False, "capability_permission_invalid")
        else:
            required = ""
        if required == "owner" and not is_owner:
            return PermissionDecision(False, "owner_required")
        if high_risk_requires_owner and card.risk_level in {"high", "critical"} and not is_owner:
            return PermissionDecision(False, "high_risk_owner_required", requires_review=True)
        return PermissionDecision(True)


def _normalize_id(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_id_set(values: Any) -> set[str]:
    if values is None:
        return set()
    if isinstance(values, str):
        values = [values]
    else:
        try:
            values = list(values)
        except TypeError:
            values = [values]
    return {normalized for value in values if (normalized := _normalize_id(value))}
