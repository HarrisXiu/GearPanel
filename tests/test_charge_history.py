import json
import os
import tempfile
import unittest
from unittest.mock import patch

import charge_history
import core
from drivers import Reading


class ChargeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "history.json")

    def observe(self, ts, charging, key="mouse", **kwargs):
        r = Reading(key, key, "test", level=50, charging=charging, ts=ts, **kwargs)
        self.assertEqual(charge_history.update([r], self.path), "")
        return r

    def test_first_discharge_is_unknown_even_at_full_battery(self):
        r = Reading("mouse", "mouse", "test", level=100, charging=False, ts=100)
        charge_history.update([r], self.path)
        self.assertIsNone(r.last_charge_end)
        self.assertEqual(r.charge_text, "暂无充电记录")

    def test_end_persists_until_next_charging_cycle(self):
        self.observe(100, True)
        self.assertEqual(self.observe(200, False).last_charge_end, 200)
        self.assertEqual(self.observe(500, False).last_charge_end, 200)
        self.observe(600, True)
        self.assertEqual(self.observe(700, False).last_charge_end, 700)

    def test_unknown_sleep_failed_reads_do_not_end_charge(self):
        self.observe(100, True)
        self.observe(200, None)
        self.observe(300, False, stale=True)
        failed = Reading("mouse", "mouse", "test", charging=False, ts=400)
        charge_history.update([failed], self.path)
        self.assertIsNone(failed.last_charge_end)
        self.assertEqual(self.observe(500, False).last_charge_end, 500)

    def test_existing_history_survives_offline_and_out_of_order_scans(self):
        self.observe(100, True)
        self.observe(200, False)
        self.assertEqual(charge_history.update([], self.path), "")
        self.observe(150, True)
        self.assertEqual(self.observe(300, False).last_charge_end, 200)

    def test_devices_and_separate_callers_merge(self):
        self.observe(100, True, key="a")
        self.observe(110, True, key="b")
        self.observe(120, False, key="a")
        self.observe(130, False, key="b")
        self.assertEqual(self.observe(140, False, key="a").last_charge_end, 120)
        self.assertEqual(self.observe(140, False, key="b").last_charge_end, 130)

    def test_clock_text_updates_without_scan_and_clamps_clock_rollback(self):
        r = Reading("a", "a", "test", level=50, last_charge_end=100)
        for now, expected in [(99, "0 分钟"), (220, "2 分钟"),
                              (3760, "1 小时 1 分钟"), (90100, "1 天 1 小时")]:
            with patch("drivers.time.time", return_value=now):
                self.assertEqual(r.charge_text, "距上次充电结束 " + expected)
        r.charging = True
        self.assertEqual(r.charge_text, "充电中")
        r.stale = True
        self.assertNotEqual(r.charge_text, "充电中")

    def test_corrupt_history_does_not_get_overwritten(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("broken")
        r = Reading("a", "a", "test", level=50, charging=True)
        self.assertTrue(charge_history.update([r], self.path))
        self.assertTrue(r.ok)
        self.assertEqual(r.charge_text, "充电记录不可用")
        with open(self.path, encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "broken")

    def test_failed_save_keeps_previous_file_and_cleans_temp(self):
        self.observe(100, True)
        with patch("charge_history.os.replace", side_effect=OSError("read only")):
            r = Reading("mouse", "mouse", "test", level=50, charging=False, ts=200)
            self.assertTrue(charge_history.update([r], self.path))
        self.assertEqual(os.listdir(self.folder.name), ["history.json"])
        with open(self.path, encoding="utf-8") as stream:
            self.assertTrue(json.load(stream)["mouse"]["charging"])

    def test_scan_updates_history_after_stale_filtering(self):
        from types import SimpleNamespace
        driver = SimpleNamespace(match=lambda _: True,
                                 read=lambda _: [Reading("scan", "scan", "test", level=50,
                                                          charging=True, ts=100)])
        iface = SimpleNamespace(vid=1, pid=2)
        core._last_good.pop("scan", None)
        self.addCleanup(core._last_good.pop, "scan", None)
        with patch("core.hidraw.enumerate_interfaces", return_value=[iface]), \
             patch("core.drivers.load_all", return_value=[driver]), \
             patch("charge_history.HISTORY_PATH", self.path):
            self.assertTrue(core.scan().readings[0].ok)
            driver.read = lambda _: [Reading("scan", "scan", "test", level=50,
                                             charging=False, ts=200)]
            self.assertEqual(core.scan().readings[0].last_charge_end, 200)


if __name__ == "__main__":
    unittest.main()
