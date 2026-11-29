from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import device_settings as settings
import settings_rapoo as rapoo
from drivers import Reading
from drivers import rapoo as driver


class Mouse:
    def __init__(self, profile=0):
        self.profile = profile
        self.memory = bytearray(0x2800)
        base = rapoo._base(profile)
        self.memory[base + 640] = 2
        self.memory[base + 662] = 2
        self.memory[base + 664] = 1
        for axis in (648, 712):
            self.memory[base + axis:base + axis + 14] = b"".join(
                v.to_bytes(2, "little") for v in (800, 1200, 1300, 800, 900, 1000, 1100))
        self.writes = []
        self.fail_at = None

    def command(self, command, address, size, data=b""):
        if address == 0x10C:
            assert command == 0xA4 and size == 1
            return bytes([self.profile])
        assert (address - rapoo._base(self.profile), size) in rapoo.FIELDS.values()
        if command == 0xA4:
            return bytes(self.memory[address:address + size])
        assert command == 0xA5 and len(data) == size
        self.writes.append((address, data))
        if len(self.writes) == self.fail_at:
            # 模拟命令已被应用，但 ACK 丢失。
            self.memory[address:address + size] = data
            raise OSError("lost ACK")
        self.memory[address:address + size] = data
        base = rapoo._base(self.profile)
        assert self.memory[base + 664] <= self.memory[base + 662], "invalid intermediate stage"
        return b""


class RapooSettingsTests(unittest.TestCase):
    def test_reads_selected_profile_and_current_stage(self):
        dev = Mouse(5)
        before = rapoo.read(dev, "24AE:14A2")
        self.assertEqual((before.profile, before.current_stage, before.polling_rate), (5, 1, 500))
        self.assertEqual(before.dpi_stages, [(800, 800), (1200, 1200), (1300, 1300)])
        self.assertEqual(before.max_dpi_stages, 7)
        self.assertEqual(dev.writes, [])

    def test_asymmetric_single_dpi_steps_all_rates_and_exact_restore(self):
        dev = Mouse()
        original = bytes(dev.memory)
        before = rapoo.read(dev, "24AE:14A2")
        for rate in rapoo.RATE_CODES:
            values = dict(polling_rate=rate, dpi_stages=[(1, 60000), (1231, 1243)], current_stage=0)
            changes = rapoo.plan(before, values)
            rapoo.write(dev, before, changes)
            after = rapoo.read(dev, before.key)
            self.assertEqual(rapoo.plan(after, values), {})
            rapoo.restore(dev, before)
            self.assertEqual(bytes(dev.memory), original)

    def test_add_seven_and_shrink_from_last_to_first(self):
        dev = Mouse(7)
        before = rapoo.read(dev, "24AE:14A2")
        stages = [(800 + i, 900 + i) for i in range(7)]
        rapoo.write(dev, before, rapoo.plan(before, dict(dpi_stages=stages, current_stage=6)))
        after = rapoo.read(dev, before.key)
        self.assertEqual(after.dpi_stages, stages)
        rapoo.write(dev, after, rapoo.plan(after, dict(dpi_stages=[(1200, 1201)], current_stage=0)))
        shrunk = rapoo.read(dev, before.key)
        self.assertEqual(shrunk.dpi_stages, [(1200, 1201)])
        self.assertEqual(shrunk.raw["x"][2:], after.raw["x"][2:])

    def test_invalid_values_rejected_before_hardware_access(self):
        before = rapoo.read(Mouse(), "24AE:14A2")
        for values in (dict(polling_rate=300), dict(polling_rate=True), dict(current_stage=3),
                       dict(current_stage=False), dict(dpi_stages=[]), dict(dpi_stages=[(800, 800)] * 8),
                       dict(dpi_stages=[(0, 800)]), dict(dpi_stages=[(60001, 800)]),
                       dict(dpi_stages=[(1.5, 800)]), dict(dpi_stages=[(True, 800)]),
                       dict(dpi_stages=[("1200", 800)]), dict(dpi_stages=[(800,)]), dict(unknown=1)):
            with self.subTest(values=values), patch.object(settings, "_open_device") as opened:
                with self.assertRaises(settings.SettingsError):
                    settings.apply_settings(before.key, values, before)
                opened.assert_not_called()

    def test_profile_change_prevents_writing_or_restoring_other_profile(self):
        dev = Mouse()
        before = rapoo.read(dev, "24AE:14A2")
        dev.profile = 1
        with self.assertRaisesRegex(settings.SettingsError, "配置已切换"):
            rapoo.write(dev, before, rapoo.plan(before, dict(polling_rate=250)))
        with self.assertRaises(settings.SettingsError):
            rapoo.restore(dev, before)
        self.assertEqual(dev.writes, [])

    def test_invalid_data_and_profile_fail_without_writes(self):
        for offset, value in ((640, 255), (662, 7), (664, 3), (648, 0)):
            dev = Mouse()
            dev.memory[rapoo._base(0) + offset] = value
            if offset == 648:
                dev.memory[rapoo._base(0) + offset + 1] = 0
            with self.subTest(offset=offset), self.assertRaises(settings.SettingsError):
                rapoo.read(dev, "24AE:14A2")
            self.assertEqual(dev.writes, [])
        with self.assertRaises(settings.SettingsError):
            rapoo._base(8)

    def test_write_allowlist_and_lengths(self):
        dev = Mouse()
        before = rapoo.read(dev, "24AE:14A2")
        for changes in ({"firmware": b"x"}, {"x": bytes(15)}, {"rate": b""}):
            with self.assertRaises(settings.SettingsError):
                rapoo.write(dev, before, changes)
        self.assertEqual(dev.writes, [])

    def test_every_partial_failure_restores_all_original_bytes(self):
        for failure in range(1, 6):
            dev = Mouse()
            before = rapoo.read(dev, "24AE:14A2")
            original = bytes(dev.memory)
            dev.fail_at = failure
            with patch.object(settings, "device_lock", return_value=nullcontext()), \
                 patch.object(settings, "_open_device", return_value=nullcontext(dev)), \
                 patch.object(settings, "backup", return_value="backup.json") as backup:
                with self.assertRaisesRegex(settings.SettingsError, "已恢复原配置"):
                    settings.apply_settings(before.key, dict(polling_rate=250, current_stage=3,
                        dpi_stages=[(801, 802), (1201, 1202), (1301, 1302), (1401, 1402)]), before)
                backup.assert_called_once()
            self.assertEqual(bytes(dev.memory), original)

    def test_restore_does_not_require_valid_intermediate_dpi(self):
        dev = Mouse()
        before = rapoo.read(dev, "24AE:14A2")
        dev.memory[rapoo._base(0) + 648:rapoo._base(0) + 650] = bytes(2)
        rapoo.restore(dev, before)
        self.assertEqual(rapoo.read(dev, before.key).raw, before.raw)

    def test_stale_configuration_never_writes(self):
        dev = Mouse()
        before = rapoo.read(dev, "24AE:14A2")
        dev.memory[rapoo._base(0) + 664] = 0
        with patch.object(settings, "device_lock", return_value=nullcontext()), \
             patch.object(settings, "_open_device", return_value=nullcontext(dev)), \
             patch.object(settings, "backup") as backup:
            with self.assertRaisesRegex(settings.SettingsError, "已发生变化"):
                settings.apply_settings(before.key, dict(polling_rate=250), before)
            backup.assert_not_called()
        self.assertEqual(dev.writes, [])


class TransportTests(unittest.TestCase):
    def test_busy_wait_uses_feature_collection_and_never_resends(self):
        tx, rx = Mock(), Mock()
        rx.get_feature.side_effect = [bytes([2]) + bytes(32), bytes([1, 0, 0, 0, 3]) + bytes(28)]
        dev = rapoo._Transport(tx, rx, 0xA5)
        with patch.object(rapoo.time, "sleep"):
            self.assertEqual(dev.command(0xA4, 0x10C, 1), b"\x03")
        tx.write.assert_called_once_with(bytes.fromhex("06 a5 a4 01 0c 01 00 00") + bytes(25))
        rx.get_feature.assert_called_with(8, 33)

    def test_wired_write_payload_offset_and_padding(self):
        tx, rx = Mock(), Mock()
        rx.get_feature.return_value = b"\x01" + bytes(32)
        with patch.object(rapoo.time, "sleep"):
            rapoo._Transport(tx, rx, 0xFF).command(0xA5, 0x880, 1, b"\x84")
        tx.write.assert_called_once_with(bytes.fromhex("06 ff a5 01 80 08 00 00 84") + bytes(24))

    def test_short_failed_or_busy_reply_never_returns_data(self):
        for reply in (b"\x01", bytes(33), b"\x02" + bytes(32)):
            tx, rx = Mock(), Mock()
            rx.get_feature.return_value = reply
            with patch.object(rapoo.time, "sleep"), self.assertRaises(settings.SettingsError):
                rapoo._Transport(tx, rx, 0xA5).command(0xA4, 0x10C, 1)
            tx.write.assert_called_once()

    def test_supported_models_and_exact_output_collection(self):
        self.assertTrue(settings.supports("24ae:14a2"))
        self.assertTrue(settings.supports("24AE:46A2"))
        self.assertFalse(settings.supports("24AE:1420"))
        good = SimpleNamespace(vid=0x24AE, pid=0x14A2, usage_page=0xFF00, usage=14, output_len=33)
        wrong = SimpleNamespace(**(vars(good) | {"usage": 2}))
        with patch.object(settings, "enumerate_interfaces", return_value=[wrong, good]):
            self.assertIs(settings._interface("24AE:14A2", rapoo), good)

    def test_driver_keeps_battery_when_settings_query_fails(self):
        iface = SimpleNamespace(vid=0x24AE, pid=0x14A2, usage_page=0xFF00, usage=2, input_len=19)
        r = Reading("24AE:14A2", "雷柏", "雷柏", kind="mouse", level=88, dpi=1200, dpi_y=1200)
        with patch.object(driver, "_vt_read", return_value=r), \
             patch.object(settings, "read_settings", side_effect=settings.SettingsError("offline")):
            result = driver.RapooDriver().read([iface])[0]
        self.assertEqual((result.level, result.dpi, result.mouse_error), (88, 1200, "offline"))


if __name__ == "__main__":
    unittest.main()
