"""NoneBot plugin scanner."""

from __future__ import annotations

import re
from pathlib import Path

from .generic import FrameworkScanProfile, SourceTreeScanner

PROFILE = FrameworkScanProfile(
    framework="nonebot",
    adapter="nonebot.source",
    source_suffixes=(".py", ".toml", ".json", ".yaml", ".yml"),
    command_patterns=(
        re.compile(r"on_regex\(\s*(?:[rRuUbBfF]{1,2})?['\"]\^?([^'\"\\\s\(\)\[\]\{\}\|\+\?\*\.\$]+)"),
        re.compile(r"on_(?:command|startswith|fullmatch|keyword)\(\s*(?:[rRuUbBfF]{1,2})?['\"]([^'\"]+)['\"]"),
        re.compile(r"CommandGroup\(\s*(?:[rRuUbBfF]{1,2})?['\"]([^'\"]+)['\"]"),
    ),
    command_list_patterns=(
        re.compile(r"on_(?:command|startswith|fullmatch|keyword)\(\s*[\[{(]([^\]\})]*)[\]\})]"),
        re.compile(r"CommandGroup\(\s*[\[{(]([^\]\})]*)[\]\})]"),
        re.compile(r"aliases\s*=\s*[\[{(]([^\]\})]*)[\]\})]"),
    ),
    trigger_keywords={
        "画图": ("draw", "image", "画图", "绘图", "出图"),
        "点歌": ("music", "song", "点歌", "播放"),
        "群管理": ("permission", "SUPERUSER", "ban", "kick", "禁言", "踢"),
    },
    plugin_subdirs=("src/plugins", "plugins", "nonebot_plugin"),
)


class NoneBotScanner(SourceTreeScanner):
    def __init__(self, root: str | Path) -> None:
        super().__init__(root, PROFILE)
