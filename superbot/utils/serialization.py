"""Helpers for returning JSON-compatible API and persistence payloads."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from math import isfinite
from os import PathLike
from typing import Any


def json_safe(value: Any) -> Any:
    """Convert common Python extension values into JSON-compatible shapes."""

    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, PathLike):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [json_safe(item) for item in sorted(value, key=repr)]
    return str(value)
