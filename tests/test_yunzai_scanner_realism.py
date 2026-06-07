"""Focused Yunzai scanner realism tests for noisy source trees."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from superbot.scanners.yunzai import YunzaiScanner


class YunzaiScannerRealismTests(unittest.TestCase):
    def test_yunzai_scanner_ignores_generated_and_cache_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#paint(.*)$' }", encoding="utf-8")
            for dirname, command in (
                ("generated", "#generated"),
                ("cache", "#cached"),
                (".cache", "#hidden_cached"),
                ("build", "#built"),
                ("dist", "#dist"),
            ):
                nested = plugin / dirname
                nested.mkdir()
                (nested / "stale.js").write_text(
                    f"export default {{ reg: '^{command}(.*)$' }}",
                    encoding="utf-8",
                )

            plugins = YunzaiScanner(root).scan()

            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0].name, "paint")
            self.assertEqual(plugins[0].commands, ["#paint {prompt}"])
            self.assertEqual([Path(path).name for path in plugins[0].source_paths], ["index.js"])

    def test_yunzai_config_only_plugin_dirs_without_commands_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_only = root / "plugins" / "metadata_only"
            metadata_only.mkdir(parents=True)
            (metadata_only / "package.json").write_text(
                '{"name": "metadata-only", "description": "documentation only"}',
                encoding="utf-8",
            )
            (metadata_only / "README.md").write_text("No command declarations here.", encoding="utf-8")
            real_plugin = root / "plugins" / "paint"
            real_plugin.mkdir(parents=True)
            (real_plugin / "index.js").write_text("export default { reg: '^#paint(.*)$' }", encoding="utf-8")

            plugins = YunzaiScanner(root).scan()
            by_name = {plugin.name: plugin for plugin in plugins}

            self.assertNotIn("metadata_only", by_name)
            self.assertIn("paint", by_name)

    def test_yunzai_cache_named_plugin_root_is_not_excluded_by_its_own_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "cache"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_text("export default { reg: '^#cache(.*)$' }", encoding="utf-8")

            plugins = YunzaiScanner(root).scan()

            self.assertEqual([plugin.name for plugin in plugins], ["cache"])
            self.assertEqual(plugins[0].commands, ["#cache {prompt}"])

    def test_yunzai_scanner_tolerates_non_utf8_source_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin = root / "plugins" / "paint"
            plugin.mkdir(parents=True)
            (plugin / "index.js").write_bytes(b"export default { reg: '^#paint(.*)$' }\xff\xfe")

            plugins = YunzaiScanner(root).scan()

            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0].commands, ["#paint {prompt}"])


if __name__ == "__main__":
    unittest.main()
