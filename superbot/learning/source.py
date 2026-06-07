"""Source-level capability learning from scanner output."""

from __future__ import annotations

import re

from ..capabilities import CapabilityCard
from ..scanners.base import ScannedPlugin


class SourceLearner:
    """Turn scanned plugin facts into capability cards.

    This first learner is deliberately deterministic. A later LLM-backed learner
    can enrich the same card schema without changing downstream dispatch code.
    """

    def learn(self, plugin: ScannedPlugin) -> list[CapabilityCard]:
        capability_kind = _guess_capability_kind(plugin)
        capability_id = _capability_id_for(plugin, capability_kind)
        command_template = _choose_command_template(plugin.commands, capability_kind)
        commands = list(plugin.commands)
        if command_template and command_template not in commands:
            commands.insert(0, command_template)
        metadata = dict(plugin.metadata)
        aliases = [str(item) for item in metadata.get("aliases", []) if item]
        if capability_kind not in aliases:
            aliases.insert(0, capability_kind)
        return [
            CapabilityCard(
                capability_id=capability_id,
                framework=plugin.framework,
                adapter=plugin.adapter,
                source_paths=plugin.source_paths,
                commands=commands,
                natural_language_triggers=plugin.natural_language_triggers,
                arguments_schema=_arguments_schema_for(capability_kind),
                confirmation_policy="auto",
                enabled=True,
                risk_level=_risk_level_for(capability_kind),
                permissions={},
                version_fingerprint=plugin.version_fingerprint,
                metadata={
                    **metadata,
                    "plugin_name": plugin.name,
                    "plugin_root": plugin.root_path,
                    "command_template": command_template,
                    "capability_kind": capability_kind,
                    "aliases": aliases,
                },
            )
        ]


def _guess_capability_kind(plugin: ScannedPlugin) -> str:
    haystack = f"{plugin.name} {' '.join(plugin.commands)} {' '.join(plugin.natural_language_triggers)}".casefold()
    if any(term in haystack for term in ("bnn", "draw", "image", "画", "绘", "出图")):
        return "image.draw"
    if any(term in haystack for term in ("music", "song", "点歌", "播放")):
        return "music.play"
    if any(term in haystack for term in ("ban", "kick", "禁言", "踢")):
        return "group.manage"
    safe_name = _slug(plugin.name)
    return f"{plugin.framework}.{safe_name}"


def _capability_id_for(plugin: ScannedPlugin, capability_kind: str) -> str:
    if capability_kind.startswith(f"{plugin.framework}."):
        return capability_kind
    safe_plugin = _slug(plugin.name)
    return f"{plugin.framework}.{safe_plugin}.{capability_kind}"


def _slug(value: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff]+", ".", value.strip(), flags=re.UNICODE)
    slug = re.sub(r"_+", ".", slug).strip(".").casefold()
    return slug or "plugin"


def _choose_command_template(commands: list[str], capability_id: str) -> str:
    if capability_id == "image.draw":
        for command in commands:
            if "bnn" in command.casefold():
                return "#bnn {prompt}"
        for command in commands:
            if any(term in command for term in ("画", "绘", "图")):
                return f"{command} {{prompt}}" if "{prompt}" not in command else command
    if commands:
        command = commands[0]
        return command if "{prompt}" in command else f"{command} {{prompt}}"
    return ""


def _arguments_schema_for(capability_id: str) -> dict[str, object]:
    if capability_id in {"image.draw", "music.play"}:
        return {"prompt": {"type": "string", "required": True}}
    return {}


def _risk_level_for(capability_id: str) -> str:
    if capability_id.startswith("group.manage"):
        return "high"
    return "low"
