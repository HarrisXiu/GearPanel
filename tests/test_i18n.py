from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import config
from drivers import Reading
from i18n import diagnostic, set_language, tr


class LanguageTests(unittest.TestCase):
    def tearDown(self):
        set_language("zh-CN")

    def test_existing_config_and_persistent_language(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text('{"interval": 300, "hidden": ["device"], "language": "invalid"}',
                            encoding="utf-8")
            with patch.object(config, "CONFIG_PATH", str(path)):
                settings = config.load()
                self.assertEqual(settings["language"], "zh-CN")
                settings["language"] = "en"
                self.assertTrue(config.save(settings, "language"))
                # Another window saving the size must not overwrite the language.
                self.assertTrue(config.save({"window": [840, 610]}, "window"))
                saved = config.load()
                self.assertEqual(saved["language"], "en")
                self.assertEqual(saved["interval"], 300)
                self.assertEqual(saved["hidden"], ["device"])
                self.assertEqual(saved["window"], [840, 610])

    def test_reading_formats_in_both_languages_without_mutating_data(self):
        reading = Reading("3554:FB52", "VGN Y2 Master", "VGN", kind="mouse",
                          level=50, dpi=1150, dpi_y=1200, polling_rate=500)
        self.assertEqual(reading.parameter_text, "DPI 1150 × 1200 · 配置回报率 500 Hz")
        set_language("en")
        self.assertEqual(tr("外设面板"), "GearPanel")
        self.assertEqual(reading.parameter_text, "DPI 1150 × 1200 · Polling rate 500 Hz")
        self.assertEqual(reading.charge_text, "No charge history")
        set_language("zh-CN")
        self.assertEqual(reading.charge_text, "暂无充电记录")

    def test_nested_settings_errors_preserve_the_backup_path(self):
        error = "应用失败：VGN 配置读取超时（地址 20）；已恢复原配置。备份：C:\\Backup\\device.json"
        set_language("en")
        self.assertEqual(diagnostic(error), "Apply failed: Timed out reading VGN address 20. "
                         "Original settings restored. Backup: C:\\Backup\\device.json")
        self.assertEqual(diagnostic("Custom plugin message"), "Custom plugin message")
