"""Plugin registration and dispatch APIs."""

from .manager import (
    DEFAULT_MANAGER,
    Handler,
    PluginManager,
    command_rule,
    load_plugins_from_package,
    on_command,
    on_event,
    on_message,
    on_notice,
    on_request,
)

__all__ = [
    "DEFAULT_MANAGER",
    "Handler",
    "PluginManager",
    "command_rule",
    "load_plugins_from_package",
    "on_command",
    "on_event",
    "on_message",
    "on_notice",
    "on_request",
]
