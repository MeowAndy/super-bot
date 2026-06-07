"""Public API for super-bot."""

from .core import (
    Bot,
    Event,
    Finished,
    Message,
    MessageEvent,
    MessageSegment,
    NoticeEvent,
    RequestEvent,
    StopPropagation,
    SuperBot,
    TaskOrchestrator,
    TaskResult,
    create_app,
)
from .plugins import (
    PluginManager,
    load_plugins_from_package,
    on_command,
    on_event,
    on_message,
    on_notice,
    on_request,
)
from .capabilities import CapabilityCard, CapabilityIndex
from .llm import (
    ConfirmationStore,
    DecisionProvider,
    DecisionProviderError,
    JSONHTTPDecisionProvider,
    LLMDispatchDecision,
    TriggerGate,
)

__all__ = [
    "Bot",
    "CapabilityCard",
    "CapabilityIndex",
    "ConfirmationStore",
    "DecisionProvider",
    "DecisionProviderError",
    "Event",
    "Finished",
    "JSONHTTPDecisionProvider",
    "LLMDispatchDecision",
    "Message",
    "MessageEvent",
    "MessageSegment",
    "NoticeEvent",
    "PluginManager",
    "RequestEvent",
    "StopPropagation",
    "SuperBot",
    "TaskOrchestrator",
    "TaskResult",
    "TriggerGate",
    "create_app",
    "load_plugins_from_package",
    "on_command",
    "on_event",
    "on_message",
    "on_notice",
    "on_request",
]

__version__ = "0.1.0"
