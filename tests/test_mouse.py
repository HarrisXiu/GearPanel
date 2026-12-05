import ctypes
from dataclasses import asdict
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from drivers import Reading
from drivers import _compx
from drivers.logitech import _mouse_settings
from mouse_rate import RateStats, RAWINPUTHEADER, RAWMOUSE, RawMouse
import core


def packet(command, data=b"", address=0, size=None):
    head = bytes([8, command, 0, address >> 8, address & 255,
                  len(data) if size is None else size]) + data
    head = head.ljust(16, b"\0")
    return head + bytes([(0x55 - sum(head)) & 255])


class QueryTests(unittest.TestCase):
    def test_vgn_voltage_matches_official_52_percent(self):
        self.assertEqual(_compx._vgn_voltage_level(3895, False), 52)
        self.assertEqual(_compx._vgn_voltage_level(3895, True), 52)

    def test_vgn_voltage_boundaries_and_rounding(self):
        for mv in (0, 65535, 2000):
            self.assertIsNone(_compx._vgn_voltage_level(mv, False))
        self.assertEqual(_compx._vgn_voltage_level(3050, False), 1)
        self.assertEqual(_compx._vgn_voltage_level(3540, False), 16)
        self.assertEqual(_compx._vgn_voltage_level(3880, False), 50)
        self.assertEqual(_compx._vgn_voltage_level(3900, False), 53)  # JS Math.round(52.5)
        self.assertEqual(_compx._vgn_voltage_level(4110, False), 100)
        self.assertEqual(_compx._vgn_voltage_level(4200, True), 99)

    def test_vgn_battery_uses_voltage_instead_of_raw_field(self):
        iface = SimpleNamespace(vid=0x3554, pid=0xFB52, usage_page=0xFF02, output_len=17)
        online = packet(3, b"\x01")
        # 官方 3895 mV = 0x0F37；原始百分比可能是 45 或 55，均应显示 52。
        for raw in (45, 55):
            reply = packet(4, bytes([raw, 0, 0x0F, 0x37]))
            with patch.object(_compx, "HidDevice"), \
                 patch.object(_compx, "_query1", side_effect=[online, reply]), \
                 patch.object(_compx, "_read_y2_settings"):
                r = _compx.proto1([iface], "VGN", "mouse", "3554:FB52", "VGN")
            self.assertEqual((r.level, r.battery_raw, r.battery_mv), (52, raw, 3895))

    def test_read_request_and_strict_reply_filter(self):
        good = packet(8, bytes([23, 23, 0, 39]), address=16)
        def exchange(request, accept, **kw):
            self.assertEqual(request[:6], bytes([8, 8, 0, 0, 16, 4]))
            self.assertEqual(sum(request) & 255, 0x55)
            self.assertTrue(accept(good))
            self.assertFalse(accept(good[:-1]))
            self.assertFalse(accept(good[:-1] + bytes([good[-1] ^ 1])))
            self.assertFalse(accept(packet(8, b"1234", address=12)))
            self.assertFalse(accept(packet(4, b"1234")))
            return good
        self.assertEqual(_compx._query1(SimpleNamespace(exchange=exchange), 8, 16, 4), good)

    def test_no_write_commands(self):
        for command in (2, 5, 7, 9, 13, 15):
            with self.assertRaises(ValueError):
                _compx._query1(None, command)

    def test_current_stage_not_first_stage(self):
        reading = Reading("3554:FB52", "VGN", "VGN", kind="mouse")
        config = packet(8, bytes([2, 83, 2, 83, 1, 84]), address=0)
        stage = packet(8, bytes([23, 23, 0, 39]), address=16)
        with patch.object(_compx, "_query1", side_effect=[config, stage]) as query:
            _compx._read_y2_settings(None, reading)
        self.assertEqual((reading.dpi, reading.dpi_y, reading.polling_rate), (1200, 1200, 500))
        self.assertEqual(query.call_args_list[1].args, (None, 8, 16, 4))

    def test_dpi_xy_high_bits_and_extension(self):
        reading = Reading("3554:FB52", "VGN", "VGN")
        config = packet(8, bytes([1, 84, 1, 84, 0, 85]))
        # X=300, Y=10, X extended x2; Y normal.
        data = bytes([44, 10, 5, (85 - 44 - 10 - 5) & 255])
        with patch.object(_compx, "_query1", side_effect=[config, packet(8, data, 12)]):
            _compx._read_y2_settings(None, reading)
        self.assertEqual((reading.dpi, reading.dpi_y), (30100, 550))

    def test_bad_stage_does_not_guess_dpi(self):
        reading = Reading("3554:FB52", "VGN", "VGN")
        with patch.object(_compx, "_query1", return_value=packet(8, bytes([2, 83, 2, 83, 3, 82]))):
            _compx._read_y2_settings(None, reading)
        self.assertIsNone(reading.dpi)
        self.assertTrue(reading.mouse_error)

    def test_timeout_does_not_invent_settings(self):
        reading = Reading("3554:FB52", "VGN", "VGN")
        with patch.object(_compx, "_query1", return_value=None):
            _compx._read_y2_settings(None, reading)
        self.assertIsNone(reading.dpi)
        self.assertIsNone(reading.polling_rate)

    def test_logitech_feature_units(self):
        r = Reading("046D:1234", "test", "罗技", kind="mouse")
        dpi = bytes([17, 1, 7, 0x21, 0, 0x04, 0xb0, 0, 0])
        with patch("drivers.logitech._feature_index", side_effect=[7, 0, 8]), \
             patch("drivers.logitech._hpp", side_effect=[dpi, bytes([17, 1, 8, 0x11, 2])]):
            _mouse_settings(None, 1, r)
        self.assertEqual((r.dpi, r.polling_rate), (1200, 500))

    def test_logitech_extended_rate_is_exponent(self):
        r = Reading("046D:1234", "test", "罗技", kind="mouse")
        with patch("drivers.logitech._feature_index", side_effect=[0, 0, 8]), \
             patch("drivers.logitech._hpp", return_value=bytes([17, 1, 8, 0x21, 6])):
            _mouse_settings(None, 1, r)
        self.assertEqual(r.polling_rate, 8000)

    def test_logitech_extended_dpi_reports_independent_axes(self):
        r = Reading("046D:C54D#1", "PRO X 2", "罗技", kind="mouse")
        dpi = bytes.fromhex("11 01 09 51 00 04 b0 03 20 05 14 03 20 02")
        with patch("drivers.logitech._feature_index", side_effect=[0, 9, 12]), \
             patch("drivers.logitech._hpp", side_effect=[dpi, bytes([17, 1, 12, 0x21, 3])]) as hpp:
            _mouse_settings(None, 1, r)
        self.assertEqual((r.dpi, r.dpi_y, r.polling_rate), (1200, 1300, 1000))
        hpp.assert_any_call(None, 1, 9, 5, b"\0")
        hpp.assert_any_call(None, 1, 12, 2, b"\x01")


class RateTests(unittest.TestCase):
    def make_rate(self, hz, seconds=2, origin=100):
        stats = RateStats()
        for i in range(round(hz * seconds) + 1):
            stats.feed(origin + i / hz)
        return stats

    def test_supported_rates(self):
        for hz in (125, 500, 1000, 4000, 8000):
            with self.subTest(hz=hz):
                stats = self.make_rate(hz)
                self.assertAlmostEqual(stats.average, hz, places=4)
                self.assertLessEqual(abs(stats.peak - hz), 4.01)
                self.assertLessEqual(abs(stats.current(102) - hz), 4.01)

    def test_idle_realtime_zero_peak_and_mean_retained(self):
        stats = self.make_rate(500)
        peak, average = stats.peak, stats.average
        self.assertEqual(stats.current(110), 0)
        self.assertEqual(stats.peak, peak)
        self.assertEqual(stats.average, average)
        for i in range(501):
            stats.feed(120 + i / 500)
        self.assertAlmostEqual(stats.average, 500)

    def test_mean_is_time_weighted(self):
        stats = self.make_rate(500)
        stats.pause()
        for i in range(1001):
            stats.feed(120 + i / 1000)
        self.assertAlmostEqual(stats.average, 2000 / 3)

    def test_reset_and_single_sample(self):
        stats = self.make_rate(1000)
        stats.reset()
        self.assertEqual((stats.peak, stats.average, stats.total), (0, 0, 0))
        stats.feed(100)
        self.assertEqual(stats.current(100), 0)
        self.assertEqual(stats.average, 0)

    def test_pause_clears_current_but_preserves_results(self):
        stats = self.make_rate(500)
        peak = stats.peak
        stats.pause()
        self.assertEqual(stats.current(103), 0)
        self.assertEqual(stats.peak, peak)
        self.assertAlmostEqual(stats.average, 500)

    def test_out_of_order_sample_ignored(self):
        stats = RateStats()
        stats.feed(2)
        stats.feed(1)
        self.assertEqual(stats.total, 1)


class IntegrationTests(unittest.TestCase):
    def test_raw_input_struct_layout(self):
        self.assertEqual(ctypes.sizeof(RAWMOUSE), 24)
        self.assertEqual(RAWMOUSE.dx.offset, 12)
        self.assertEqual(ctypes.sizeof(RAWINPUTHEADER), 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 16)

    def test_raw_listener_start_stop_reopen(self):
        for _ in range(2):
            raw = RawMouse("3554:FB52")
            try:
                self.assertEqual(raw.error, "")
                self.assertTrue(raw.hwnd)
                self.assertEqual(raw.ident, ("vid_3554", "pid_fb52"))
                self.assertEqual(raw.drain(), [])
            finally:
                raw.close()
            self.assertFalse(raw.thread.is_alive())

    def test_json_and_stale_settings(self):
        r = Reading("test", "mouse", "test", kind="mouse", level=55,
                    dpi=1200, dpi_y=1200, polling_rate=500)
        saved = dict(core._last_good)
        try:
            core._remember(r)
            failed = core._remember(Reading("test", "failed", "test"))
            self.assertTrue(failed.stale)
            self.assertEqual((failed.level, failed.dpi, failed.polling_rate), (55, 1200, 500))
            fresh = core._remember(Reading("test", "fresh", "test", level=54))
            self.assertIsNone(fresh.dpi)
            self.assertEqual(asdict(r)["polling_rate"], 500)
        finally:
            core._last_good.clear()
            core._last_good.update(saved)


if __name__ == "__main__":
    unittest.main()
