from contextlib import nullcontext
import unittest
from unittest.mock import patch

import device_settings as settings
import settings_vgn as vgn


def reply(command, payload=b"", address=0, size=0):
    head = (bytes([8, command, 0, address >> 8, address & 255, size]) + payload).ljust(16, b"\0")
    return head + bytes([(0x55 - sum(head)) & 255])


class Mouse:
    def __init__(self, mid=23, connection=5):
        self.identity = bytes([118, mid, connection])
        self.profile = 0
        self.memory = bytearray.fromhex(
            "02 53 02 53 01 54 de ad be ef 00 00 0f 0f 00 37 16 16 00 29"
            "47 47 cc fb 47 47 cc fb 47 47 cc fb a3 a3 55 ba a3 a3 55 ba a3 a3 55 ba"
        )
        self.writes = []
        self.failed_address = None

    def exchange(self, request, accept, **kwargs):
        assert len(request) == 17 and sum(request) & 255 == 0x55
        command, size = request[1], request[5]
        address = int.from_bytes(request[3:5], "big")
        if command == 3:
            result = reply(3, b"\x01\x65\x03\x30")
        elif command == 1:
            assert size == 8 and request[10:14] == bytes(4)
            result = reply(1, bytes(4) + self.identity)
        elif command == 0x0E:
            result = reply(command, bytes([self.profile]))
        elif command == 8:
            result = reply(8, self.memory[address:address + size], address, size)
        elif command == 7:
            assert size == vgn.RECORD_SIZES[address]
            self.writes.append(address)
            if address != self.failed_address:
                self.memory[address:address + size] = request[6:6 + size]
            else:
                self.failed_address = None
            assert self.memory[4] < self.memory[2]
            result = reply(7, address=address, size=size)
        else:
            raise AssertionError(command)
        return result if accept(result) else None


class VgnSettingsTests(unittest.TestCase):
    key = "3554:FB52"

    def test_only_changed_records_written_and_disabled_stage_restored_byte_for_byte(self):
        dev = Mouse()
        original = bytes(dev.memory)
        before = vgn.read(dev, self.key)
        self.assertEqual((before.dpi_stages, before.current_stage, before.polling_rate),
                         ([(800, 800), (1150, 1150)], 1, 500))
        values = dict(dpi_stages=before.dpi_stages + [(42000, 1350)], current_stage=2,
                      polling_rate=250)
        vgn.write(dev, before, vgn.plan(before, values))
        self.assertEqual(dev.writes, [20, 2, 4, 0])
        self.assertEqual(vgn.plan(vgn.read(dev, self.key), values), {})
        vgn.restore(dev, before)
        self.assertEqual(dev.writes[4:], [20, 4, 2, 0])
        self.assertEqual(bytes(dev.memory), original)

    def test_3395_extended_range_and_connection_rate_limits(self):
        dev = Mouse(mid=17, connection=2)
        before = vgn.read(dev, "3554:FB53")
        self.assertEqual(before.polling_rates, (125, 250, 500, 1000))
        targets = dict(dpi_stages=[(26000, 36000)], current_stage=0)
        vgn.write(dev, before, vgn.plan(before, targets))
        self.assertEqual(vgn.read(dev, before.key).dpi_stages, [(26000, 36000)])
        for values in (dict(polling_rate=2000), dict(current_stage=2),
                       dict(dpi_stages=[(26050, 800)]), dict(dpi_stages=[(36100, 800)])):
            with self.subTest(values=values), self.assertRaises(settings.SettingsError):
                vgn.plan(before, values)

    def test_profile_change_prevents_mutating_different_profile(self):
        dev = Mouse()
        before = vgn.read(dev, self.key)
        dev.profile = 1
        with self.assertRaisesRegex(settings.SettingsError, "板载配置已切换"):
            vgn.write(dev, before, vgn.plan(before, dict(polling_rate=250)))
        self.assertEqual(dev.writes, [])

    def test_old_window_and_partial_failure_use_existing_transaction(self):
        dev = Mouse()
        before = vgn.read(dev, self.key)
        values = dict(dpi_stages=[(850, 850), (1200, 1250)], polling_rate=250)
        original = bytes(dev.memory)
        with patch.object(settings, "device_lock", return_value=nullcontext()), \
             patch.object(settings, "_open_device", return_value=nullcontext(dev)), \
             patch.object(settings, "backup", return_value="backup.json") as backup:
            dev.profile = 1
            with self.assertRaisesRegex(settings.SettingsError, "已发生变化"):
                settings.apply_settings(self.key, values, before)
            backup.assert_not_called()
            self.assertEqual(dev.writes, [])
            dev.profile = 0
            dev.failed_address = 16
            with self.assertRaisesRegex(settings.SettingsError, "已恢复原配置"):
                settings.apply_settings(self.key, values, before)
            backup.assert_called_once()
        self.assertEqual(bytes(dev.memory), original)
