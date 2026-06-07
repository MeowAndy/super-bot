"""Protocol adapter base class."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..core.bot import Bot
from ..core.events import Event
from ..core.message import Message

if TYPE_CHECKING:
    from ..core.app import SuperBot


class Adapter(ABC):
    """Base class for protocol adapters."""

    name = "base"

    def __init__(self) -> None:
        self.app: SuperBot | None = None
        self.bots: dict[str | None, Bot] = {}

    def bind(self, app: SuperBot) -> None:
        self.app = app

    def get_bot(self, self_id: str | int | None = None) -> Bot:
        if self.app is None:
            raise RuntimeError("adapter is not bound to an app")
        key = str(self_id) if self_id is not None else None
        if key not in self.bots:
            self.bots[key] = Bot(self.app, self, self_id=key)
        return self.bots[key]

    async def startup(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def handle_payload(self, payload: Mapping[str, Any]) -> Event:
        if self.app is None:
            raise RuntimeError("adapter is not bound to an app")
        event = self.normalize_event(payload)
        event.adapter_name = self.name
        bot = self.get_bot(event.self_id)
        await self.app.handle_event(bot, event)
        return event

    @abstractmethod
    def normalize_event(self, payload: Mapping[str, Any]) -> Event:
        raise NotImplementedError

    @abstractmethod
    async def call_api(self, bot: Bot, action: str, **params: Any) -> Any:
        raise NotImplementedError

    @abstractmethod
    async def send(self, bot: Bot, target: Event | str | int, message: str | Message, **params: Any) -> Any:
        raise NotImplementedError
