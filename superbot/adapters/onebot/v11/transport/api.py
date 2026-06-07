"""API client routed through the OneBot connection registry."""

from __future__ import annotations

from typing import Any

from .....core.bot import Bot
from .registry import OneBotV11ConnectionRegistry


class OneBotV11ApiError(RuntimeError):
    """Raised when a OneBot API response reports failure."""

    def __init__(self, action: str, response: Any) -> None:
        self.action = action
        self.response = response
        if not isinstance(response, dict):
            super().__init__(f"{action} failed: OneBot API returned a non-object response")
            return
        retcode = response.get("retcode")
        message = response.get("message") or response.get("wording") or response.get("msg") or "OneBot API failed"
        super().__init__(f"{action} failed: {message} (retcode={retcode})")


class OneBotV11ApiClient:
    def __init__(self, registry: OneBotV11ConnectionRegistry) -> None:
        self.registry = registry

    async def call(self, bot: Bot, action: str, params: dict[str, Any]) -> Any:
        connection = self.registry.get(bot.self_id)
        if connection is None:
            raise RuntimeError(f"OneBot v11 connection is offline: self_id={bot.self_id!r}")
        response = await connection.call_api(action, params)
        if _is_failed_response(response):
            raise OneBotV11ApiError(action, response)
        return response


def _is_failed_response(response: Any) -> bool:
    if not isinstance(response, dict):
        return True
    status = response.get("status")
    retcode = response.get("retcode")
    if status is not None and str(status).casefold() != "ok":
        return True
    if retcode is None:
        return False
    try:
        return int(retcode) != 0
    except (TypeError, ValueError):
        return True
