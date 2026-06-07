"""Message-command bridges that convert capability calls into chat commands."""

from __future__ import annotations

import re

from ..delivery import INHERIT_DELIVERY_MODE, SUPERBOT_SEND
from .base import BridgeResult, CapabilityCall


class MessageCommandBridge:
    """Build a generic message-command payload for chat-command frameworks."""

    def __init__(self, framework: str) -> None:
        self.framework = framework

    def build(self, call: CapabilityCall) -> BridgeResult:
        template = str(call.card.metadata.get("command_template") or "")
        if not template and call.card.commands:
            template = call.card.commands[0]
        command = _render_template(template, call.arguments)
        delivery_mode = call.delivery_mode or call.card.delivery_mode
        if not delivery_mode or delivery_mode == INHERIT_DELIVERY_MODE:
            delivery_mode = SUPERBOT_SEND
        return BridgeResult(
            framework=self.framework,
            payload={
                "type": "message_command",
                "command": command,
                "capability_id": call.card.capability_id,
                "session": dict(call.session),
            },
            delivery_mode=delivery_mode,
            expects_result=delivery_mode == "superbot_send",
        )


class YunzaiBridge(MessageCommandBridge):
    framework = "yunzai"

    def __init__(self) -> None:
        super().__init__(self.framework)


def _render_template(template: str, arguments: dict[str, object]) -> str:
    if not template:
        template = "{prompt}"
    rendered = template
    for key, value in arguments.items():
        rendered = rendered.replace("{" + key + "}", str(value))
    fallback = str(arguments.get("prompt", ""))
    rendered = re.sub(r"\{[A-Za-z_][A-Za-z0-9_]*\}", fallback, rendered)
    return " ".join(rendered.split()).strip()
