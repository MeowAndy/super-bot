"""Executors that deliver bridge payloads to external bot frameworks."""

from __future__ import annotations

from typing import Any

from ..core.message import Message
from .base import BridgeResult


class OneBotMessageCommandExecutor:
    """Send message-command bridge payloads through a OneBot adapter.

    This is useful for frameworks such as Yunzai that can be triggered by
    sending a command into the same QQ group or private chat.
    """

    def __init__(self, adapter: Any, *, default_self_id: str | int | None = None) -> None:
        self.adapter = adapter
        self.default_self_id = str(default_self_id) if default_self_id is not None else None

    async def __call__(self, result: BridgeResult) -> dict[str, Any]:
        payload = result.payload
        if payload.get("type") != "message_command":
            raise RuntimeError(f"unsupported bridge payload type: {payload.get('type')!r}")

        command = str(payload.get("command") or "").strip()
        if not command:
            raise RuntimeError("bridge payload is missing command text")

        session = payload.get("session")
        if not isinstance(session, dict):
            session = {}

        self_id = session.get("self_id") or self.default_self_id
        bot = self.adapter.get_bot(self_id)
        message = Message(command).to_onebot()
        group_id = session.get("group_id")
        user_id = session.get("user_id")

        if _has_onebot_id(group_id):
            action = "send_group_msg"
            response = await bot.call_api(action, group_id=_onebot_id(group_id), message=message)
            target = {"type": "group", "group_id": str(group_id)}
        elif _has_onebot_id(user_id):
            action = "send_private_msg"
            response = await bot.call_api(action, user_id=_onebot_id(user_id), message=message)
            target = {"type": "private", "user_id": str(user_id)}
        else:
            raise RuntimeError("bridge payload session needs group_id or user_id")

        return {
            "result": f"已转发到目标框架：{command}",
            "action": action,
            "target": target,
            "capability_id": payload.get("capability_id"),
            "framework": getattr(result, "framework", ""),
            "delivery_mode": getattr(result, "delivery_mode", ""),
            "api_response": response,
        }


def _onebot_id(value: Any) -> int | str:
    try:
        return int(value)
    except (TypeError, ValueError):
        return str(value)


def _has_onebot_id(value: Any) -> bool:
    return value is not None and str(value).strip() != ""
