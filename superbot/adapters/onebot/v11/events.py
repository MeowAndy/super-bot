"""OneBot v11 event normalization."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from ....core.events import Event, MessageEvent, NoticeEvent, RequestEvent
from ....core.message import Message


def normalize_onebot_v11_event(payload: Mapping[str, Any]) -> Event:
    raw = dict(payload)
    post_type = str(raw.get("post_type", "unknown"))
    event_time = _to_datetime(raw.get("time"))
    self_id = _optional_str(raw.get("self_id"))
    user_id = _optional_str(raw.get("user_id"))

    if post_type == "message":
        message_type = str(raw.get("message_type", "unknown"))
        message = Message.from_onebot(raw.get("message", raw.get("raw_message", "")))
        return MessageEvent(
            type="message",
            detail_type=message_type,
            self_id=self_id,
            user_id=user_id,
            time=event_time,
            raw=raw,
            message=message,
            raw_message=str(raw.get("raw_message", message.plain_text)),
            message_id=_optional_str(raw.get("message_id")),
            group_id=_optional_str(raw.get("group_id")),
            guild_id=_optional_str(raw.get("guild_id")),
            channel_id=_optional_str(raw.get("channel_id")),
        )

    if post_type == "notice":
        return NoticeEvent(
            type="notice",
            detail_type=_optional_str(raw.get("notice_type")),
            self_id=self_id,
            user_id=user_id,
            time=event_time,
            raw=raw,
        )

    if post_type == "request":
        return RequestEvent(
            type="request",
            detail_type=_optional_str(raw.get("request_type")),
            self_id=self_id,
            user_id=user_id,
            time=event_time,
            raw=raw,
        )

    return Event(
        type=post_type,
        detail_type=_optional_str(raw.get(f"{post_type}_type")),
        self_id=self_id,
        user_id=user_id,
        time=event_time,
        raw=raw,
    )


def _to_datetime(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc)


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None
