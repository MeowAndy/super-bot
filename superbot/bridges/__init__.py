"""External framework bridge APIs."""

from .base import BridgeResult, CapabilityCall
from .executor import OneBotMessageCommandExecutor
from .yunzai import MessageCommandBridge, YunzaiBridge

__all__ = [
    "BridgeResult",
    "CapabilityCall",
    "MessageCommandBridge",
    "OneBotMessageCommandExecutor",
    "YunzaiBridge",
]
