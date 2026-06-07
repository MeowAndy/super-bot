"""Internal helpers."""

from __future__ import annotations

import inspect
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")


async def maybe_await(value: T | Awaitable[T]) -> T:
    if inspect.isawaitable(value):
        return await value
    return value


async def call_with_optional_await(func: Callable[..., T | Awaitable[T]], *args: Any, **kwargs: Any) -> T:
    return await maybe_await(func(*args, **kwargs))
