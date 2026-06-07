"""Message primitives used by adapters and handlers."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class MessageSegment:
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def text(cls, text: str) -> "MessageSegment":
        return cls("text", {"text": str(text)})

    @classmethod
    def at(cls, user_id: str | int) -> "MessageSegment":
        return cls("at", {"qq": str(user_id)})

    @classmethod
    def image(cls, file: str | None = None, *, url: str | None = None) -> "MessageSegment":
        data: dict[str, Any] = {}
        if file is not None:
            data["file"] = file
        if url is not None:
            data["url"] = url
        return cls("image", data)

    @property
    def is_text(self) -> bool:
        return self.type == "text"

    @property
    def plain_text(self) -> str:
        return str(self.data.get("text", "")) if self.is_text else ""

    def to_onebot(self) -> dict[str, Any]:
        return {"type": self.type, "data": dict(self.data)}

    def __str__(self) -> str:
        if self.is_text:
            return self.plain_text
        if not self.data:
            return f"[{self.type}]"
        attrs = ",".join(f"{key}={value}" for key, value in self.data.items())
        return f"[{self.type}:{attrs}]"


class Message(Sequence[MessageSegment]):
    """A sequence of message segments."""

    def __init__(self, segments: str | MessageSegment | Iterable[MessageSegment] | None = None) -> None:
        self._segments: list[MessageSegment] = []
        if segments is None:
            return
        if isinstance(segments, str):
            self._segments.append(MessageSegment.text(segments))
            return
        if isinstance(segments, MessageSegment):
            self._segments.append(segments)
            return
        self._segments.extend(segments)

    @classmethod
    def from_text(cls, text: str) -> "Message":
        return cls(text)

    @classmethod
    def from_onebot(cls, value: Any) -> "Message":
        if value is None:
            return cls()
        if isinstance(value, str):
            return cls(value)
        if isinstance(value, Mapping):
            items = [value]
        else:
            try:
                items = list(value)
            except TypeError:
                return cls(str(value))

        segments = []
        for item in items:
            if not isinstance(item, Mapping):
                segments.append(MessageSegment.text(str(item)))
                continue
            segment_type = str(item.get("type", "unknown"))
            data = item.get("data") or {}
            if not isinstance(data, dict):
                data = {"value": data}
            segments.append(MessageSegment(segment_type, dict(data)))
        return cls(segments)

    @property
    def plain_text(self) -> str:
        return "".join(segment.plain_text for segment in self._segments if segment.is_text)

    def append(self, segment: str | MessageSegment) -> None:
        if isinstance(segment, str):
            segment = MessageSegment.text(segment)
        self._segments.append(segment)

    def extend(self, segments: Iterable[MessageSegment]) -> None:
        self._segments.extend(segments)

    def to_onebot(self) -> list[dict[str, Any]]:
        return [segment.to_onebot() for segment in self._segments]

    def __getitem__(self, index: int) -> MessageSegment:
        return self._segments[index]

    def __len__(self) -> int:
        return len(self._segments)

    def __iter__(self) -> Iterator[MessageSegment]:
        return iter(self._segments)

    def __str__(self) -> str:
        return "".join(str(segment) for segment in self._segments)

    def __repr__(self) -> str:
        return f"Message({self._segments!r})"
