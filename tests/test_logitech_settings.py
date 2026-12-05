from contextlib import nullcontext
from struct import pack, unpack
import unittest
from unittest.mock import patch

import device_settings as settings
import settings_logitech as logitech


class Mouse:
    key = "046D:C54D#1"
    features = {3: 2, 0x2202: 9, 0x8061: 12, 0x8100: 13}

    def __init__(self):
        blob = bytearray(b"\xA9" * 255)
        blob[:4] = bytes([3, 2, 3, 0])
        for i, value in enumerate((800, 1200, 1600, 2400, 3200)):
            blob[4 + i * 5:9 + i * 5] = pack("<HHB", value, value, 2)
        self.profile = logitech._with_crc(bytes(blob))
        self.active = self.profile
        self.stage = 0
        self.sector = 1
        self.mode = 1
        self.partial = None
        self.fail_reload = False
        self.writes = []

    def find(self, dev, slot, feature):
        assert slot == 1
        return self.features[feature]

    def hpp(self, dev, slot, feature, fn, params, *, timeout, retries):
        assert slot == 1
        data = b""
        if feature == 2:
            data = bytes.fromhex("02 01 02 03 04 00 0c 40 a9 c0 9b 00 00")
        elif feature == 9 and fn == 1:
            data = b"\0\5\x0F"
        elif feature == 9 and fn == 2:
            assert len(params) == 3 and params[2] == 0
            data = params + pack(">4H", 100, 0xE032, 44000, 0)
        elif feature == 9 and fn == 5:
            x, y = logitech._stage(self.active, self.stage)
            data = b"\0" + pack(">4H", x, 800, y, 800)
        elif feature == 12 and fn == 1:
            assert params == logitech.LIGHTSPEED_RATE
            data = b"\0\x7f"
        elif feature == 12 and fn == 2:
            data = self.active[:1] if params == logitech.LIGHTSPEED_RATE else self.active[1:2]
        elif feature == 13:
            if fn == 0:
                data = bytes.fromhex("01 07 01 05 01 05 10 00 ff")
            elif fn == 2:
                data = bytes([self.mode])
            elif fn == 4:
                data = pack(">H", self.sector)
            elif fn == 5:
                sector, offset = unpack(">HH", params)
                if sector == 0:
                    data = bytes.fromhex("000101ff 000200ff 000300ff 000400ff") if offset == 0 else bytes(16)
                else:
                    assert sector == self.sector and offset <= 239
                    data = self.profile[offset:offset + 16]
            elif fn == 0xB:
                data = bytes([self.stage])
            else:
                assert retries == 1
                self.writes.append(fn)
                if fn == 6:
                    assert unpack(">HHH", params) == (1, 0, 255)
                    self.partial = bytearray()
                elif fn == 7:
                    self.partial.extend(params)
                elif fn == 8:
                    assert len(self.partial) == 255
                    self.profile = bytes(self.partial)
                elif fn == 3:
                    assert params == b"\0\1"
                    if self.fail_reload:
                        self.fail_reload = False
                        return None
                    self.active = self.profile
                    self.stage = self.profile[2]
                elif fn == 0xC:
                    self.stage = params[0]
                else:
                    raise AssertionError(fn)
        else:
            raise AssertionError((feature, fn))
        return bytes([17, slot, feature, fn << 4]) + data.ljust(16, b"\0")


class LogitechProfileTests(unittest.TestCase):
    def setUp(self):
        self.mouse = Mouse()
        for name, method in (("_feature_index", self.mouse.find), ("_hpp", self.mouse.hpp)):
            patcher = patch.object(logitech, name, method)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_sector_apply_only_changes_requested_fields_and_restores(self):
        mouse = self.mouse
        before = logitech.read(mouse, mouse.key)
        values = {"dpi_stages": [(850, 900), *before.dpi_stages[1:]],
                  "current_stage": 1, "polling_rate": 500}
        logitech.write(mouse, before, logitech.plan(before, values))
        after = logitech.read(mouse, mouse.key)
        self.assertEqual(logitech.plan(after, values), {})
        self.assertEqual(mouse.writes, [6] + [7] * 16 + [8, 3, 0xC])
        original = before.raw["profile"]
        self.assertEqual(mouse.profile[1:4], original[1:4])
        self.assertEqual(mouse.profile[8:-2], original[8:-2])
        logitech.restore(mouse, before)
        self.assertEqual(logitech.read(mouse, mouse.key).raw, before.raw)

    def test_stage_only_leaves_flash_untouched_and_limits_are_checked(self):
        mouse = self.mouse
        before = logitech.read(mouse, mouse.key)
        logitech.write(mouse, before, logitech.plan(before, {"current_stage": 2}))
        self.assertEqual(mouse.writes, [0xC])
        self.assertEqual(mouse.profile, before.raw["profile"])
        for invalid in ({"dpi_stages": [(801, 800)] * 5}, {"dpi_stages": [(800, 800)]},
                        {"polling_rate": 300}, {"current_stage": 5}):
            with self.subTest(invalid=invalid), self.assertRaises(settings.SettingsError):
                logitech.plan(before, invalid)

    def test_rollback_when_committed_sector_cannot_reload(self):
        mouse = self.mouse
        before = logitech.read(mouse, mouse.key)
        mouse.fail_reload = True
        with patch.object(settings, "_open_device", return_value=nullcontext(mouse)), \
             patch.object(settings, "device_lock", return_value=nullcontext()), \
             patch.object(settings, "backup", return_value="backup.json"):
            with self.assertRaisesRegex(settings.SettingsError, "已恢复原配置"):
                settings.apply_settings(mouse.key, {"polling_rate": 500}, before)
        self.assertEqual(logitech.read(mouse, mouse.key).raw, before.raw)

    def test_host_mode_does_not_write(self):
        self.mouse.mode = 2
        with self.assertRaisesRegex(settings.SettingsError, "板载内存模式"):
            logitech.read(self.mouse, self.mouse.key)
        self.assertEqual(self.mouse.writes, [])
