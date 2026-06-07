"""Normalized event models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .message import Message


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class Event:
    """Base normalized event."""

    type: str
    detail_type: str | None = None
    self_id: str | None = None
    user_id: str | None = None
    time: datetime = field(default_factory=utc_now)
    raw: dict[str, Any] = field(default_factory=dict)
    adapter_name: str = ""
    state: dict[str, Any] = field(default_factory=dict)

    def get_session_id(self) -> str:
        parts = [self.adapter_name, self.type, self.detail_type, self.self_id, self.user_id]
        return ":".join(str(part) for part in parts if part is not None and part != "")


@dataclass(slots=True)
class MessageEvent(Event):
    """Normalized message event."""

    message: Message = field(default_factory=Message)
    raw_message: str = ""
    message_id: str | None = None
    group_id: str | None = None
    guild_id: str | None = None
    channel_id: str | None = None
    is_tome: bool = False

    def get_session_id(self) -> str:
        if self.group_id:
            return f"{self.adapter_name}:group:{self.group_id}:{self.user_id or ''}"
        if self.guild_id or self.channel_id:
            return f"{self.adapter_name}:guild:{self.guild_id or ''}:{self.channel_id or ''}:{self.user_id or ''}"
        return f"{self.adapter_name}:private:{self.user_id or ''}"


@dataclass(slots=True)
class NoticeEvent(Event):
    """Normalized notice event."""


@dataclass(slots=True)
class RequestEvent(Event):
    """Normalized request event."""
