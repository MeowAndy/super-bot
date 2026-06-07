"""OneBot v11 adapter."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from ....core.bot import Bot
from ....core.events import Event
from ....core.message import Message
from ....utils.async_ import maybe_await
from ...base import Adapter
from .events import normalize_onebot_v11_event
from .transport import OneBotV11ApiClient, OneBotV11ConnectionRegistry
from .transport.connection import normalize_self_id

ApiClient = Callable[[Bot, str, dict[str, Any]], Any | Awaitable[Any]]


class OneBotV11Adapter(Adapter):
    """Adapter that normalizes OneBot v11 payloads.

    It supports either an injected ``api_client`` for tests/custom transports or
    the built-in reverse WebSocket registry for multiple NapCat accounts.
    """

    name = "onebot.v11"

    def __init__(self, api_client: ApiClient | None = None) -> None:
        super().__init__()
        self.api_client = api_client
        self.connection_registry = OneBotV11ConnectionRegistry()
        self.ws_api_client = OneBotV11ApiClient(self.connection_registry)

    def normalize_event(self, payload: Mapping[str, Any]) -> Event:
        return normalize_onebot_v11_event(payload)

    def get_bot(self, self_id: str | int | None = None) -> Bot:
        return super().get_bot(normalize_self_id(self_id))

    async def call_api(self, bot: Bot, action: str, **params: Any) -> Any:
        if self.api_client is not None:
            return await maybe_await(self.api_client(bot, action, params))
        return await self.ws_api_client.call(bot, action, params)

    async def send(self, bot: Bot, target: Event | str | int, message: str | Message, **params: Any) -> Any:
        from ....core.events import MessageEvent

        message_obj = message if isinstance(message, Message) else Message(message)
        payload = dict(params)
        payload["message"] = message_obj.to_onebot()

        if isinstance(target, MessageEvent):
            if target.group_id:
                payload.setdefault("group_id", int(target.group_id))
                return await self.call_api(bot, "send_group_msg", **payload)
            if target.user_id:
                payload.setdefault("user_id", int(target.user_id))
                return await self.call_api(bot, "send_private_msg", **payload)

        if "group_id" in payload:
            return await self.call_api(bot, "send_group_msg", **payload)

        payload.setdefault("user_id", int(target))
        return await self.call_api(bot, "send_private_msg", **payload)
