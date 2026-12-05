from contextlib import nullcontext
import copy
import os
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import charge_history
import core
import device_settings as settings
from drivers import Reading
from drivers.vgn_keyboard import VgnKeyboardDriver
from hidraw import HidError
from i18n import device_name, diagnostic, set_language, tr
import settings_cherry as cherry
from settings_controls import RoundedMenu
import settings_vgn_kbd as vgn_kbd
from settings_window import SettingsWindow


def make_iface(vid=0x1CA6, pid=0x0103, usage_page=0xFFB0, usage=1, length=65):
    return SimpleNamespace(
        path=f"\\\\?\\hid#vid_{vid:04x}&pid_{pid:04x}",
        vid=vid,
        pid=pid,
        usage_page=usage_page,
        usage=usage,
        input_len=length,
        output_len=length,
        feature_len=0,
        product="VGN Flash Keyboard",
        manufacturer="VGN Flash Keyboard",
        vid_pid=f"{vid:04X}:{pid:04X}",
    )


class FakeVgnKeyboard:
    def __init__(self):
        # Relevant device information from the Flash Extreme response.
        self.info = bytearray.fromhex(
            "01 02 01 00 00 01 00 03 02 00 00 02 01 00 00 00 00"
        ).ljust(64, b"\0")
        self.feature = bytearray.fromhex("01 03 02 01 01 00").ljust(64, b"\0")
        self.profile = 0
        self.double_light = 0
        self.rate_list = bytes([0, 1, 2, 3, 4, 5])
        self.rate = 1
        self.sleep = 10
        self.base = bytearray([1, 20, 100, 50, 1, 7])
        self.palette = bytearray.fromhex(
            "00 00 00 00 00 00 ff 00 00 ff 00 00 00 ff ff 00 "
            "ff 00 00 00 ff 00 ff 00 ff ff 00 00 d2 16 de 00"
        )
        self.writes = []
        self.fail_once_field = None
        self.drop_on_rate = False
        self.disconnected = False
        self.reopened = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def reopen(self, timeout=6.0):
        self.disconnected = False
        self.reopened = True

    def _reply(self, payload):
        return (bytes([0]) + bytes(payload)).ljust(65, b"\0")

    def exchange(self, request, accept, **kwargs):
        assert len(request) == 65 and request[0] == 0
        if self.disconnected:
            raise HidError("设备已断开")
        p = request[1:]
        cmd = (p[0], p[1])
        if cmd == (1, 2):
            rep = self._reply(self.info)
        elif cmd == (1, 3):
            rep = self._reply(self.feature)
        elif cmd == (2, 3) and p[2] == 1:
            rep = self._reply([2, 3, 1, self.profile])
        elif cmd == (2, 5) and p[2] == 0:
            rep = self._reply(bytes([2, 5, 0, len(self.rate_list)]) + self.rate_list)
        elif cmd == (2, 5) and p[2] == 1:
            rep = self._reply([2, 5, 1, self.rate])
        elif cmd == (2, 5) and p[2] == 2:
            self.writes.append(("rate", p[3:4]))
            if self.fail_once_field != "rate":
                self.rate = p[3]
            else:
                self.fail_once_field = None
            if self.drop_on_rate:
                self.drop_on_rate = False
                self.disconnected = True
                raise HidError("USB 重枚举断开")
            rep = self._reply([2, 5, 2, self.rate])
        elif cmd == (2, 10) and p[2] == 0:
            rep = self._reply([2, 10, 0, self.double_light])
        elif cmd == (2, 13) and p[2] == 1:
            rep = self._reply(bytes([2, 13, 1]) + self.sleep.to_bytes(2, "little"))
        elif cmd == (2, 13) and p[2] == 0:
            self.writes.append(("sleep", p[3:5]))
            if self.fail_once_field != "sleep":
                self.sleep = int.from_bytes(p[3:5], "little")
            else:
                self.fail_once_field = None
            rep = self._reply(bytes([2, 13, 0]) + self.sleep.to_bytes(2, "little"))
        elif cmd == (5, 1) and p[2] == 0 and p[3] == 0:
            rep = self._reply(bytes([5, 1, 0, 0]) + self.base)
        elif cmd == (5, 1) and p[2] == 0 and p[3] == 1:
            rep = self._reply(bytes([5, 1, 0, 1]) + self.palette)
        elif cmd == (5, 2) and p[2] == 0 and p[3] == 0:
            self.writes.append(("base", p[4:10]))
            if self.fail_once_field != "base":
                self.base[:] = p[4:10]
            else:
                self.fail_once_field = None
            rep = self._reply(bytes([5, 2, 0, 0]) + self.base)
        elif cmd == (5, 2) and p[2] == 0 and p[3] == 1:
            self.writes.append(("palette", p[4:36]))
            if self.fail_once_field != "palette":
                self.palette[:] = p[4:36]
            else:
                self.fail_once_field = None
            rep = self._reply(bytes([5, 2, 0, 1]) + self.palette)
        else:
            raise AssertionError(f"unexpected command: {p[:12].hex(' ')}")
        return rep if accept(rep) else None


class VgnKeyboardProtocolTests(unittest.TestCase):
    def test_decode_live_captured_flash_extreme_and_neon_modes(self):
        dev = FakeVgnKeyboard()
        s = vgn_kbd.read(dev, "1CA6:0103")
        self.assertEqual(s.name, "VGN Flash Extreme")
        self.assertEqual(s.polling_rate, 4000)
        self.assertEqual(s.polling_rates, (250, 500, 1000, 2000, 4000, 8000))
        self.assertEqual(s.sleep_minutes, 10)
        self.assertEqual(s.light_mode, 20)
        self.assertIs(s.light_on, True)
        self.assertEqual(s.brightness, 4)
        self.assertEqual(s.speed, 2)
        self.assertEqual(s.light_direction, 1)
        self.assertEqual(s.color, "#DE16D2")
        self.assertIs(s.colorful, False)
        self.assertTrue(s.wired_only)
        self.assertEqual(s.light_modes[20], "常亮")
        self.assertEqual(s.light_modes[0], "波纹荡漾")

        dev.base[1] = 0
        neon = vgn_kbd.read(dev, "1CA6:0104")
        self.assertEqual(neon.name, "VGN Neon He+")
        self.assertEqual(neon.light_modes[0], "常亮")
        self.assertNotIn(20, neon.light_modes)

    def test_write_order_palette_preservation_light_off_and_restore(self):
        dev = FakeVgnKeyboard()
        before = vgn_kbd.read(dev, "1CA6:0103")
        original = copy.deepcopy(before.raw)

        values = dict(
            polling_rate=1000,
            sleep_minutes=0,
            light_on=True,
            light_mode=1,
            brightness=2,
            speed=3,
            light_direction=0,
            color="#3366ff",
            colorful=True,
        )
        changes = vgn_kbd.plan(before, values)
        self.assertEqual(list(changes), ["palette", "base", "sleep", "rate"])
        # Slot 7 BGR updated, H byte and slots 0-6 untouched
        self.assertEqual(changes["palette"][:28], before.raw["palette"][:28])
        self.assertEqual(changes["palette"][28:32], bytes([0xFF, 0x66, 0x33, 0x00]))
        self.assertEqual(changes["base"], bytes([1, 1, 50, 75, 0, 0]))
        self.assertEqual(changes["sleep"], b"\x00\x00")
        self.assertEqual(changes["rate"], b"\x03")

        vgn_kbd.write(dev, before, changes)
        self.assertEqual([name for name, _ in dev.writes], ["palette", "base", "sleep", "rate"])
        after = vgn_kbd.read(dev, "1CA6:0103")
        self.assertEqual(vgn_kbd.plan(after, values), {})
        self.assertEqual(after.polling_rate, 1000)
        self.assertEqual(after.sleep_minutes, 0)
        self.assertEqual(after.color, "#3366FF")
        self.assertIs(after.colorful, True)

        # Toggle light_on=False preserves mode, brightness, color, direction
        vgn_kbd.write(dev, after, vgn_kbd.plan(after, dict(light_on=False)))
        off = vgn_kbd.read(dev, "1CA6:0103")
        self.assertIs(off.light_on, False)
        self.assertEqual((off.light_mode, off.brightness, off.color), (1, 2, "#3366FF"))

        vgn_kbd.restore(dev, before)
        restored = vgn_kbd.read(dev, "1CA6:0103")
        self.assertEqual(restored.raw, original)

    def test_rate_change_reopen_recovery(self):
        dev = FakeVgnKeyboard()
        before = vgn_kbd.read(dev, "1CA6:0103")
        dev.drop_on_rate = True
        vgn_kbd.write(dev, before, vgn_kbd.plan(before, dict(polling_rate=8000)))
        self.assertTrue(dev.reopened)
        self.assertEqual(vgn_kbd.read(dev, "1CA6:0103").polling_rate, 8000)

    def test_safety_guards_and_validation(self):
        dev = FakeVgnKeyboard()
        before = vgn_kbd.read(dev, "1CA6:0103")

        for bad in (
            dict(polling_rate=125),
            dict(polling_rate=True),
            dict(sleep_minutes=7),
            dict(light_on=1),
            dict(light_mode=99),
            dict(brightness=5),
            dict(speed=-1),
            dict(light_direction=2),
            dict(color="#123"),
            dict(colorful="yes"),
            dict(unknown=0),
        ):
            with self.subTest(bad=bad), self.assertRaises(settings.SettingsError):
                vgn_kbd.plan(before, bad)
        self.assertEqual(dev.writes, [])

        for field, data in (("unknown", b"\x00"), ("rate", b"\x00\x01"), ("base", b"\x01")):
            with self.assertRaises(settings.SettingsError):
                vgn_kbd.write(dev, before, {field: data})

        dev.info[16] = 1  # bootloader / non-normal runModeVersion
        with self.assertRaisesRegex(settings.SettingsError, "非正常固件模式"):
            vgn_kbd.read(dev, "1CA6:0103")
        dev.info[16] = 0

        dev.feature[2] = 0x01  # mechanical, not magnetic
        with self.assertRaisesRegex(settings.SettingsError, "功能标识"):
            vgn_kbd.read(dev, "1CA6:0103")
        dev.feature[2] = 0x02

        dev.profile = 2
        with self.assertRaisesRegex(settings.SettingsError, "板载配置已切换"):
            vgn_kbd.write(dev, before, vgn_kbd.plan(before, dict(sleep_minutes=5)))
        self.assertEqual(dev.writes, [])

    def test_transaction_backup_stale_and_rollback(self):
        dev = FakeVgnKeyboard()
        before = vgn_kbd.read(dev, "1CA6:0103")
        original = copy.deepcopy(before.raw)
        with patch.object(settings, "device_lock", return_value=nullcontext()), \
             patch.object(settings, "_open_device", return_value=nullcontext(dev)), \
             patch.object(settings, "backup", return_value="backup.json") as backup:
            stale = copy.deepcopy(before)
            stale.raw["profile"] = b"\x01"
            with self.assertRaisesRegex(settings.SettingsError, "已发生变化"):
                settings.apply_settings("1CA6:0103", dict(sleep_minutes=30), stale)
            backup.assert_not_called()

            dev.fail_once_field = "base"
            with self.assertRaisesRegex(settings.SettingsError, "已恢复原配置"):
                settings.apply_settings("1CA6:0103", dict(sleep_minutes=30, brightness=1), before)
            backup.assert_called_once()
        self.assertEqual(vgn_kbd.read(dev, "1CA6:0103").raw, original)


class VgnKeyboardIntegrationTests(unittest.TestCase):
    def tearDown(self):
        set_language("zh-CN")

    def test_driver_matching_excludes_bootloader_and_reads_wired_state(self):
        drv = VgnKeyboardDriver()
        self.assertFalse(drv.match([make_iface(0x1CA6, 0x0534)]))
        self.assertFalse(drv.match([make_iface(0x1CA6, 0x0103, usage_page=0x0001, usage=6, length=9)]))
        self.assertTrue(drv.match([make_iface(0x1CA6, 0x0103)]))
        self.assertTrue(drv.match([make_iface(0x391D, 0x2002)]))

        fake = FakeVgnKeyboard()
        with patch("drivers.vgn_keyboard.HidDevice", return_value=fake):
            [r] = drv.read([make_iface(0x1CA6, 0x0103)])
        self.assertTrue(r.ok)
        self.assertTrue(r.wired)
        self.assertTrue(r.verified)
        self.assertEqual(r.name, "VGN Flash Extreme")
        self.assertEqual(r.polling_rate, 4000)
        self.assertEqual(r.sleep_minutes, 10)
        self.assertEqual(r.note, "固件 2.0.0.2")
        self.assertEqual(r.charge_text, "")
        self.assertEqual(r.parameter_text, "配置回报率 4000 Hz · 睡眠时间 10 分钟")

        set_language("en")
        self.assertEqual(r.parameter_text, "Polling rate 4000 Hz · Sleep timer 10 min")
        self.assertEqual(diagnostic(r.source), "VGN magnetic keyboard protocol (FFB0)")
        self.assertEqual(diagnostic(r.note), "Firmware 2.0.0.2")
        self.assertEqual(tr("常亮"), "Always On")
        self.assertEqual(device_name(r.name), "VGN Flash Extreme")

    def test_remember_and_charge_history_handle_wired_readings(self):
        with tempfile.TemporaryDirectory() as folder:
            hist = os.path.join(folder, "history.json")
            core._last_good.pop("1CA6:0103", None)
            self.addCleanup(core._last_good.pop, "1CA6:0103", None)
            good = Reading("1CA6:0103", "VGN Flash Extreme", "VGN", "keyboard",
                           wired=True, polling_rate=4000, sleep_minutes=10)
            core._remember(good)
            failed = Reading("1CA6:0103", "VGN Flash Extreme", "VGN", "keyboard",
                             wired=True, error="timeout")
            restored = core._remember(failed)
            self.assertTrue(restored.stale)
            self.assertTrue(restored.wired)
            self.assertEqual((restored.polling_rate, restored.sleep_minutes), (4000, 10))
            self.assertEqual(charge_history.update([good], hist), "")
            self.assertIsNone(good.last_charge_end)

    def test_settings_window_renders_and_extracts_vgn_and_cherry_values(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)

        vgn_s = vgn_kbd.read(FakeVgnKeyboard(), "1CA6:0103")
        win = SettingsWindow.__new__(SettingsWindow)
        win.tk, win.win = tk, root
        win.close_popup = Mock()
        win.draw = Mock()
        win.body = Mock()
        win.current = vgn_s
        win.render(vgn_s)
        self.assertEqual(win.values(), {
            "polling_rate": 4000,
            "sleep_minutes": 10,
            "light_on": True,
            "light_mode": 20,
            "brightness": 4,
            "speed": 2,
            "light_direction": 1,
            "color": "#DE16D2",
            "colorful": False,
        })

        cherry_s = settings.DeviceSettings(
            "046A:01DB", "Cherry MX 8.3 TKL Wireless", "keyboard", 500,
            wired_rate=125, light_mode=3, light_modes=cherry.LIGHT_MODES,
            polling_rates=tuple(reversed(cherry.RATES)), brightness=2, speed=0,
            color="#FF74D9", colorful=False, profile=0,
        )
        win.current = cherry_s
        win.render(cherry_s)
        self.assertEqual(win.values(), {
            "polling_rate": 500,
            "wired_rate": 125,
            "light_mode": 3,
            "brightness": 2,
            "speed": 0,
            "color": "#FF74D9",
            "colorful": False,
        })

    def test_rounded_menu_clamps_height_and_scrolls_for_21_modes(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        owner = SimpleNamespace(
            win=root, sc=1.0, S=lambda n: round(n),
            f_body=("Segoe UI", 10), f_btn=("Segoe UI", 10, "bold"),
        )
        choices = [(code, label) for code, label in vgn_kbd.FLASH_LIGHT_MODES.items()]
        menu = RoundedMenu(owner, (100, 100, 240), choices, 20, lambda _v: None)
        self.addCleanup(menu.close)
        self.assertTrue(menu.overflow)
        self.assertLessEqual(menu.height, 360)
        self.assertGreater(menu.content_h, menu.height)
        # Outer border PhotoImage must survive initial draw without GC eviction.
        border_img = menu.cv.itemcget(1, "image")
        self.assertIn(border_img, root.tk.eval("image names").split())

    def test_sleep_dropdown_opens_above_settings_window_and_selects_values(self):
        import time
        from panel import Panel
        p = Panel()
        p.root.geometry("+100+100")
        p.start()
        self.addCleanup(p.close)

        reading = Reading("1CA6:0103", "VGN Flash Extreme", "VGN", "keyboard",
                          wired=True, polling_rate=4000, sleep_minutes=10)
        fake_settings = vgn_kbd.read(FakeVgnKeyboard(), "1CA6:0103")
        with patch("settings_window.read_settings", return_value=fake_settings):
            sw = SettingsWindow(p.root, reading, lambda: None)
            self.addCleanup(sw.close)
            sw.win.geometry("+100+100")
            for _ in range(40):
                p.root.update()
                if sw.current is not None:
                    break
                time.sleep(0.02)
        p.root.update()
        self.assertIsNotNone(sw.current)

        x1, y1, x2, y2 = sw.body.bbox("sleep-time")
        sw.body.event_generate("<Enter>", x=(x1 + x2) // 2, y=(y1 + y2) // 2)
        sw.body.event_generate("<Motion>", x=(x1 + x2) // 2, y=(y1 + y2) // 2)
        sw.body.event_generate("<Button-1>", x=(x1 + x2) // 2, y=(y1 + y2) // 2)
        p.root.update()

        menu = sw.popup
        self.assertIsNotNone(menu)
        # Check this app's stacking order even if another app covers it.
        self.assertTrue(p.root.tk.eval("wm stackorder .").endswith(str(menu.win)))
        self.assertTrue(menu.list_cv.winfo_viewable())
        cx, cy = menu.list_w // 2, menu.row_h * 2 + menu.row_h // 2
        rx, ry = menu.list_cv.winfo_rootx() + cx, menu.list_cv.winfo_rooty() + cy
        menu.list_cv.event_generate("<Motion>", x=cx, y=cy)
        menu.list_cv.event_generate("<Button-1>", x=cx, y=cy, rootx=rx, rooty=ry)
        p.root.update()
        self.assertTrue(menu.closed)
        self.assertEqual(sw.values()["sleep_minutes"], 2)

        # Scroll down and pick 120 min (last option)
        sw.body.event_generate("<Motion>", x=(x1 + x2) // 2, y=(y1 + y2) // 2)
        sw.body.event_generate("<Button-1>", x=(x1 + x2) // 2, y=(y1 + y2) // 2)
        p.root.update()
        menu = sw.popup
        self.assertIsNotNone(menu)
        for _ in range(10):
            menu.list_cv.event_generate("<MouseWheel>", delta=-120)
        p.root.update()
        _, by1, _, by2 = menu.list_cv.bbox("option-12")
        vy = int((by1 + by2) // 2 - menu.list_cv.canvasy(0))
        menu.list_cv.event_generate(
            "<Button-1>", x=cx, y=vy,
            rootx=menu.list_cv.winfo_rootx() + cx,
            rooty=menu.list_cv.winfo_rooty() + vy,
        )
        p.root.update()
        self.assertTrue(menu.closed)
        self.assertEqual(sw.values()["sleep_minutes"], 120)


if __name__ == "__main__":
    unittest.main()
