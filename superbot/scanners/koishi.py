"""Koishi plugin scanner."""

from __future__ import annotations

import re
from pathlib import Path

from .generic import FrameworkScanProfile, SourceTreeScanner

PROFILE = FrameworkScanProfile(
    framework="koishi",
    adapter="koishi.source",
    source_suffixes=(".ts", ".js", ".json", ".yaml", ".yml"),
    command_patterns=(
        re.compile(r"\.command\(\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"ctx\.command\(\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"\.alias\(\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"command\s*[:=]\s*['\"]([^'\"]+)['\"]"),
        re.compile(r"name\s*:\s*['\"]([^'\"]+)['\"]"),
    ),
    command_list_patterns=(
        re.compile(r"\.alias\(\s*[\[{(]([^\]\})]*)[\]\})]"),
        re.compile(r"(?:commands?|aliases?)\s*[:=]\s*[\[{(]([^\]\})]*)[\]\})]"),
    ),
    trigger_keywords={
        "画图": ("draw", "image", "画图", "绘图", "出图"),
        "点歌": ("music", "song", "点歌", "播放"),
        "服务": ("service", "schema", "console", "服务"),
    },
    plugin_subdirs=("external", "plugins", "packages"),
)


class KoishiScanner(SourceTreeScanner):
    def __init__(self, root: str | Path) -> None:
        super().__init__(root, PROFILE)
