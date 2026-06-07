"""Focused regression tests for generic scanner multi-root discovery."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from superbot.scanners.generic import SourceTreeScanner
from superbot.scanners.nonebot import PROFILE as NONEBOT_PROFILE
from superbot.scanners.nonebot import NoneBotScanner


class ScannerMultiRootTests(unittest.TestCase):
    def test_nonebot_scans_later_candidate_when_earlier_candidate_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "plugins").mkdir(parents=True)
            plugin = root / "plugins" / "weather"
            plugin.mkdir(parents=True)
            (plugin / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )

            plugins = NoneBotScanner(root).scan()

            self.assertEqual([plugin.name for plugin in plugins], ["weather"])
            self.assertIn("weather", plugins[0].commands)

    def test_source_tree_scanner_deduplicates_repeated_candidate_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "weather"
            plugin.mkdir(parents=True)
            (plugin / "__init__.py").write_text(
                'from nonebot import on_command\nweather = on_command("weather")\n',
                encoding="utf-8",
            )
            profile = replace(NONEBOT_PROFILE, plugin_subdirs=("plugins", "plugins"))

            plugins = SourceTreeScanner(root, profile).scan()

            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0].name, "weather")
            self.assertEqual(plugins[0].root_path, str(plugin))


if __name__ == "__main__":
    unittest.main()
