"""Bot instance exposed to handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .events import Event
from .message import Message

if TYPE_CHECKING:
    from ..adapters.base import Adapter
    from .app import SuperBot


class Bot:
    """A protocol-bound bot account."""

    def __init__(self, app: SuperBot, adapter: Adapter, *, self_id: str | None = None) -> None:
        self.app = app
        self.adapter = adapter
        self.self_id = str(self_id) if self_id is not None else None

    async def call_api(self, action: str, **params: Any) -> Any:
        return await self.adapter.call_api(self, action, **params)

    async def send(self, target: Event | str | int, message: str | Message, **params: Any) -> Any:
        return await self.adapter.send(self, target, message, **params)

    def __repr__(self) -> str:
        return f"Bot(adapter={self.adapter.name!r}, self_id={self.self_id!r})"
