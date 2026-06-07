"""AstrBot plugin scanner."""

from __future__ import annotations

import re
from pathlib import Path

from .base import ScannedPlugin
from .generic import FrameworkScanProfile, SourceTreeScanner

PROFILE = FrameworkScanProfile(
    framework="astrbot",
    adapter="astrbot.source",
    source_suffixes=(".py", ".json", ".yaml", ".yml", ".md"),
    command_patterns=(
        re.compile(r"@(?:filter\.)?(?:command|command_group|regex)\(\s*['\"]([^'\"]+)['\"]\)?"),
        re.compile(r"command\s*=\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"commands?\s*[:=]\s*\[?['\"]([^'\"]+)['\"]"),
    ),
    command_list_patterns=(
        re.compile(r"@(?:filter\.)?(?:command|command_group)\(\s*[\[{(]([^\]\})]*)[\]\})]"),
        re.compile(r"commands?\s*[:=]\s*[\[{(]([^\]\})]*)[\]\})]"),
    ),
    trigger_keywords={
        "画图": ("draw", "image", "画图", "绘图", "出图"),
        "工具调用": ("tool", "function", "agent", "工具"),
        "管理": ("permission", "admin", "管理", "权限"),
    },
    plugin_subdirs=("data/plugins", "plugins"),
)


class AstrBotScanner(SourceTreeScanner):
    def __init__(self, root: str | Path) -> None:
        super().__init__(root, PROFILE)
