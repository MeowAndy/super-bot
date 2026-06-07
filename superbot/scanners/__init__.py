"""External framework plugin scanners."""

from .base import ScannedPlugin
from .astrbot import AstrBotScanner
from .gsuid import GSUIDScanner
from .kivibot import KiviBotScanner
from .koishi import KoishiScanner
from .nonebot import NoneBotScanner
from .registry import ScanResult, ScannerConfig, ScannerRegistry
from .yunzai import YunzaiScanner

__all__ = [
    "AstrBotScanner",
    "GSUIDScanner",
    "KiviBotScanner",
    "KoishiScanner",
    "NoneBotScanner",
    "ScanResult",
    "ScannedPlugin",
    "ScannerConfig",
    "ScannerRegistry",
    "YunzaiScanner",
]
