"""OneBot v11 adapter primitives and reverse WebSocket transport."""

from .adapter import ApiClient, OneBotV11Adapter
from .constants import (
    DEFAULT_ONEBOT_V11_WS_PATH,
    DEFAULT_ONEBOT_V11_WS_PATHS,
    DEFAULT_ONEBOT_V11_WS_PORT,
)
from .transport import (
    OneBotV11ApiClient,
    OneBotV11ApiError,
    OneBotV11Connection,
    OneBotV11ReverseWSServer,
    OneBotV11ConnectionRegistry,
)

__all__ = [
    "ApiClient",
    "DEFAULT_ONEBOT_V11_WS_PATH",
    "DEFAULT_ONEBOT_V11_WS_PATHS",
    "DEFAULT_ONEBOT_V11_WS_PORT",
    "OneBotV11Adapter",
    "OneBotV11ApiClient",
    "OneBotV11ApiError",
    "OneBotV11Connection",
    "OneBotV11ConnectionRegistry",
    "OneBotV11ReverseWSServer",
]
