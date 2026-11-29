from types import SimpleNamespace
import unittest
from unittest.mock import patch

from drivers import Reading, _compx
from drivers.atk import AtkDriver, _read_f1_v2_settings
from hidraw import HidError


def packet(command, data=b"", address=0):
    head = (bytes([8, command, 0, address >> 8, address & 255, len(data)])
            + data).ljust(16, b"\0")
    return head + bytes([(0x55 - sum(head)) & 255])


class AtkTests(unittest.TestCase):
    def test_f1_v2_receiver_reads_current_dpi_and_rate(self):
        iface = SimpleNamespace(vid=0x373B, pid=0x11D9, vid_pid="373B:11D9",
                                product="Wireless mouse 8k dongle-L",
                                usage_page=0xFF02, output_len=17)
        replies = [packet(3, b"\x01"), packet(4, b"\x28\0"),
                   packet(16, b"\x01\x08\x4c"),
                   packet(8, bytes.fromhex("02 53 02 53 01 54")),
                   packet(8, bytes.fromhex("77 77 00 67"), 16)]
        with patch.object(_compx, "HidDevice"), \
             patch.object(_compx, "_query1", side_effect=replies) as query:
            reading, = AtkDriver().read([iface])
        self.assertEqual(reading.name, "ATK F1 V2 Ultimate")
        self.assertEqual((reading.level, reading.dpi, reading.dpi_y,
                          reading.polling_rate), (40, 1200, 1200, 500))
        self.assertEqual(query.call_args_list[-1].args[1:], (8, 16, 4))

    def test_ultra_10_dpi_high_bits_and_extended_range(self):
        for data, expected in [
                (bytes([43, 10, 4, 28]), (3000, 110)),
                (bytes([0, 144, 0x32, 147]), (10050, 34500))]:
            reading = Reading("test", "ATK", "ATK")
            config = packet(8, bytes.fromhex("40 15 01 54 00 55"))
            with patch.object(_compx, "_query1", side_effect=[config, packet(8, data, 12)]):
                _compx._read_eeprom_settings(None, reading, ultra=True)
            self.assertEqual((reading.dpi, reading.dpi_y), expected)
            self.assertEqual(reading.polling_rate, 8000)

    def test_unknown_or_missing_identity_does_not_guess(self):
        for identity in (None, packet(16, b"\x01\xff")):
            reading = Reading("test", "ATK", "ATK")
            with patch.object(_compx, "_query1", return_value=identity) as query:
                _read_f1_v2_settings(None, reading)
            self.assertEqual(query.call_count, 1)
            self.assertIsNone(reading.dpi)
            self.assertIsNone(reading.polling_rate)
            self.assertTrue(reading.mouse_error)

    def test_settings_error_preserves_battery(self):
        iface = SimpleNamespace(vid=0x373B, pid=0x11D9,
                                usage_page=0xFF02, output_len=17)
        with patch.object(_compx, "HidDevice"), \
             patch.object(_compx, "_query1", side_effect=[packet(3, b"\x01"),
                                                         packet(4, b"\x28\0")]):
            def fail(*args):
                raise HidError("timeout")
            reading = _compx.proto1([iface], "ATK", "mouse", "test", "ATK",
                                    settings_reader=fail)
        self.assertEqual(reading.level, 40)
        self.assertIn("timeout", reading.mouse_error)

    def test_offline_does_not_query_settings(self):
        iface = SimpleNamespace(vid=0x373B, pid=0x11D9,
                                usage_page=0xFF02, output_len=17)
        with patch.object(_compx, "HidDevice"), \
             patch.object(_compx, "_query1", return_value=packet(3, b"\0")) as query, \
             patch("drivers.atk._read_f1_v2_settings") as settings:
            reading = _compx.proto1([iface], "ATK", "mouse", "test", "ATK",
                                    settings_reader=settings)
        self.assertFalse(reading.ok)
        self.assertEqual(query.call_count, 1)
        settings.assert_not_called()

    def test_identity_reply_filter_rejects_other_commands_and_bad_checksum(self):
        good = packet(16, b"\x01\x08\x4c")
        def exchange(request, accept, **kwargs):
            self.assertEqual(request[:6], bytes([8, 16, 0, 0, 0, 0]))
            self.assertEqual(sum(request) & 255, 0x55)
            self.assertTrue(accept(good))
            self.assertFalse(accept(packet(4, b"\x01\x08\x4c")))
            self.assertFalse(accept(good[:-1] + bytes([good[-1] ^ 1])))
            return good
        self.assertEqual(_compx._query1(SimpleNamespace(exchange=exchange), 16), good)


if __name__ == "__main__":
    unittest.main()
