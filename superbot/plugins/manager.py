"""Plugin registration and event dispatch."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from itertools import count
from types import ModuleType
from typing import Any, TypeVar

from ..core.bot import Bot
from ..core.events import Event, MessageEvent, NoticeEvent, RequestEvent
from ..core.exceptions import StopPropagation
from ..utils.async_ import call_with_optional_await, maybe_await

HandlerFunc = Callable[[Bot, Event], Any | Awaitable[Any]]
RuleFunc = Callable[[Bot, Event], bool | Awaitable[bool]]
DispatchErrorHook = Callable[["Handler", Event, str, Exception], Any | Awaitable[Any]]
E = TypeVar("E", bound=Event)

_order_counter = count()


@dataclass(order=True)
class Handler:
    priority: int
    order: int = field(default_factory=lambda: next(_order_counter), compare=True)
    event_type: type[Event] = field(compare=False, default=Event)
    rule: RuleFunc | None = field(compare=False, default=None)
    callback: HandlerFunc = field(compare=False, default=lambda bot, event: None)
    block: bool = field(compare=False, default=False)
    name: str = field(compare=False, default="")

    async def matches(self, bot: Bot, event: Event) -> bool:
        if not isinstance(event, self.event_type):
            return False
        if self.rule is None:
            return True
        return bool(await maybe_await(self.rule(bot, event)))

    async def run(self, bot: Bot, event: Event) -> Any:
        return await call_with_optional_await(self.callback, bot, event)


class PluginManager:
    """Stores handlers and dispatches normalized events."""

    def __init__(self) -> None:
        self.handlers: list[Handler] = []

    def clone(self) -> "PluginManager":
        manager = PluginManager()
        manager.handlers = list(self.handlers)
        return manager

    def register(
        self,
        callback: HandlerFunc,
        *,
        event_type: type[Event] = Event,
        rule: RuleFunc | None = None,
        priority: int = 10,
        block: bool = False,
        name: str | None = None,
    ) -> HandlerFunc:
        handler = Handler(
            priority=priority,
            event_type=event_type,
            rule=rule,
            callback=callback,
            block=block,
            name=name or _handler_name(callback),
        )
        self.handlers.append(handler)
        self.handlers.sort()
        return callback

    def on_event(
        self,
        event_type: type[E] = Event,
        *,
        rule: RuleFunc | None = None,
        priority: int = 10,
        block: bool = False,
        name: str | None = None,
    ) -> Callable[[Callable[[Bot, E], Any | Awaitable[Any]]], Callable[[Bot, E], Any | Awaitable[Any]]]:
        def decorator(func: Callable[[Bot, E], Any | Awaitable[Any]]) -> Callable[[Bot, E], Any | Awaitable[Any]]:
            self.register(
                func,
                event_type=event_type,
                rule=rule,
                priority=priority,
                block=block,
                name=name,
            )
            return func

        return decorator

    def on_message(
        self,
        *,
        rule: RuleFunc | None = None,
        priority: int = 10,
        block: bool = False,
        name: str | None = None,
    ) -> Callable[[Callable[[Bot, MessageEvent], Any | Awaitable[Any]]], Callable[[Bot, MessageEvent], Any | Awaitable[Any]]]:
        return self.on_event(MessageEvent, rule=rule, priority=priority, block=block, name=name)

    def on_notice(
        self,
        *,
        rule: RuleFunc | None = None,
        priority: int = 10,
        block: bool = False,
        name: str | None = None,
    ) -> Callable[[Callable[[Bot, NoticeEvent], Any | Awaitable[Any]]], Callable[[Bot, NoticeEvent], Any | Awaitable[Any]]]:
        return self.on_event(NoticeEvent, rule=rule, priority=priority, block=block, name=name)

    def on_request(
        self,
        *,
        rule: RuleFunc | None = None,
        priority: int = 10,
        block: bool = False,
        name: str | None = None,
    ) -> Callable[[Callable[[Bot, RequestEvent], Any | Awaitable[Any]]], Callable[[Bot, RequestEvent], Any | Awaitable[Any]]]:
        return self.on_event(RequestEvent, rule=rule, priority=priority, block=block, name=name)

    def on_command(
        self,
        command: str,
        *,
        aliases: Iterable[str] = (),
        prefixes: Iterable[str] = ("/", "!", ""),
        ignore_case: bool = True,
        priority: int = 5,
        block: bool = True,
        name: str | None = None,
    ) -> Callable[[Callable[[Bot, MessageEvent], Any | Awaitable[Any]]], Callable[[Bot, MessageEvent], Any | Awaitable[Any]]]:
        commands = (command, *_tuple_values(aliases))
        rule = command_rule(commands, prefixes=prefixes, ignore_case=ignore_case)
        return self.on_message(rule=rule, priority=priority, block=block, name=name or f"command:{command}")

    async def dispatch(self, bot: Bot, event: Event, *, error_hook: DispatchErrorHook | None = None) -> None:
        for handler in list(self.handlers):
            try:
                matched = await handler.matches(bot, event)
            except Exception as exc:
                await _notify_dispatch_error(error_hook, handler, event, "match", exc)
                raise
            if not matched:
                continue
            try:
                await handler.run(bot, event)
            except StopPropagation:
                break
            except Exception as exc:
                await _notify_dispatch_error(error_hook, handler, event, "run", exc)
                raise
            if handler.block:
                break


DEFAULT_MANAGER = PluginManager()


def command_rule(
    commands: Iterable[str],
    *,
    prefixes: Iterable[str] = ("/", "!", ""),
    ignore_case: bool = True,
) -> RuleFunc:
    command_names = _tuple_values(commands)
    prefix_values = _tuple_values(prefixes)
    if not command_names:
        raise ValueError("at least one command is required")
    for command_name in command_names:
        if not isinstance(command_name, str):
            raise ValueError("command names must be strings")
        if not command_name.strip():
            raise ValueError("command names must not be empty")
        if command_name != command_name.strip():
            raise ValueError("command names must not have surrounding whitespace")
    if not prefix_values:
        raise ValueError("at least one command prefix is required")
    for prefix in prefix_values:
        if not isinstance(prefix, str):
            raise ValueError("command prefixes must be strings")

    async def rule(bot: Bot, event: Event) -> bool:
        del bot
        if not isinstance(event, MessageEvent):
            return False
        text = event.message.plain_text.strip()
        if ignore_case:
            normalized_text = text.casefold()
            normalized_commands = tuple(item.casefold() for item in command_names)
        else:
            normalized_text = text
            normalized_commands = command_names

        for prefix in prefix_values:
            normalized_prefix = prefix.casefold() if ignore_case else prefix
            if not normalized_text.startswith(normalized_prefix):
                continue
            body = normalized_text[len(normalized_prefix) :]
            original_body = text[len(prefix) :]
            for command_name, normalized_command in zip(command_names, normalized_commands):
                if body == normalized_command:
                    event.state["command"] = command_name
                    event.state["command_arg"] = ""
                    return True
                if body.startswith(normalized_command + " "):
                    event.state["command"] = command_name
                    event.state["command_arg"] = original_body[len(command_name) :].strip()
                    return True
        return False

    return rule


def _tuple_values(value: Iterable[str] | str) -> tuple[Any, ...]:
    if isinstance(value, str):
        return (value,)
    return tuple(value)


def on_event(
    event_type: type[E] = Event,
    *,
    rule: RuleFunc | None = None,
    priority: int = 10,
    block: bool = False,
    name: str | None = None,
) -> Callable[[Callable[[Bot, E], Any | Awaitable[Any]]], Callable[[Bot, E], Any | Awaitable[Any]]]:
    return DEFAULT_MANAGER.on_event(event_type, rule=rule, priority=priority, block=block, name=name)


def on_message(
    *,
    rule: RuleFunc | None = None,
    priority: int = 10,
    block: bool = False,
    name: str | None = None,
) -> Callable[[Callable[[Bot, MessageEvent], Any | Awaitable[Any]]], Callable[[Bot, MessageEvent], Any | Awaitable[Any]]]:
    return DEFAULT_MANAGER.on_message(rule=rule, priority=priority, block=block, name=name)


def on_notice(
    *,
    rule: RuleFunc | None = None,
    priority: int = 10,
    block: bool = False,
    name: str | None = None,
) -> Callable[[Callable[[Bot, NoticeEvent], Any | Awaitable[Any]]], Callable[[Bot, NoticeEvent], Any | Awaitable[Any]]]:
    return DEFAULT_MANAGER.on_notice(rule=rule, priority=priority, block=block, name=name)


def on_request(
    *,
    rule: RuleFunc | None = None,
    priority: int = 10,
    block: bool = False,
    name: str | None = None,
) -> Callable[[Callable[[Bot, RequestEvent], Any | Awaitable[Any]]], Callable[[Bot, RequestEvent], Any | Awaitable[Any]]]:
    return DEFAULT_MANAGER.on_request(rule=rule, priority=priority, block=block, name=name)


def on_command(
    command: str,
    *,
    aliases: Iterable[str] = (),
    prefixes: Iterable[str] = ("/", "!", ""),
    ignore_case: bool = True,
    priority: int = 5,
    block: bool = True,
    name: str | None = None,
) -> Callable[[Callable[[Bot, MessageEvent], Any | Awaitable[Any]]], Callable[[Bot, MessageEvent], Any | Awaitable[Any]]]:
    return DEFAULT_MANAGER.on_command(
        command,
        aliases=aliases,
        prefixes=prefixes,
        ignore_case=ignore_case,
        priority=priority,
        block=block,
        name=name,
    )


def load_plugins_from_package(package: str | ModuleType) -> list[ModuleType]:
    module = importlib.import_module(package) if isinstance(package, str) else package
    if not hasattr(module, "__path__"):
        raise ValueError(f"not a package: {module.__name__}")

    loaded: list[ModuleType] = []
    for name in _iter_package_module_names(module):
        loaded.append(importlib.import_module(name))
    return loaded


def _iter_package_module_names(module: ModuleType) -> Iterable[str]:
    prefix = module.__name__ + "."
    for info in pkgutil.iter_modules(module.__path__, prefix):
        yield info.name
        if info.ispkg:
            child = importlib.import_module(info.name)
            if hasattr(child, "__path__"):
                yield from _iter_package_module_names(child)


def _handler_name(callback: HandlerFunc) -> str:
    if inspect.ismethod(callback) or inspect.isfunction(callback):
        return f"{callback.__module__}.{callback.__qualname__}"
    return repr(callback)


async def _notify_dispatch_error(
    error_hook: DispatchErrorHook | None,
    handler: Handler,
    event: Event,
    phase: str,
    exc: Exception,
) -> None:
    if error_hook is None:
        return
    await maybe_await(error_hook(handler, event, phase, exc))
