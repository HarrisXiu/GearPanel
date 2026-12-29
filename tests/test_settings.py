from contextlib import nullcontext
import copy
import unittest
from unittest.mock import patch

import device_settings as settings
import settings_atk as atk
import settings_cherry as cherry
from drivers._compx import _query1


def atk_packet(command, data=b"", address=0, size=0):
    head = (bytes([8, command, 0, address >> 8, address & 255, size]) + data).ljust(16, b"\0")
    return head + bytes([(0x55 - sum(head)) & 255])


class AtkDevice:
    def __init__(self):
        self.memory = bytearray(44)
        self.memory[:10] = bytes.fromhex("02 53 02 53 01 54 00 55 00 55")
        self.memory[12:20] = atk.encode_dpi(800, 800) + atk.encode_dpi(1200, 1200)
        self.writes = []
        self.offline = self.fail_once = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def exchange(self, request, accept, **kwargs):
        assert len(request) == 17 and sum(request) & 255 == 0x55
        command, address, size = request[1], int.from_bytes(request[3:5], "big"), request[5]
        if command == 3:
            reply = atk_packet(3, bytes([int(not self.offline)]))
        elif command == 16:
            reply = atk_packet(16, b"\x01\x08\x4c")
        elif command == 8:
            reply = atk_packet(8, bytes(self.memory[address:address + size]), address, size)
        elif command == 7:
            self.writes.append((address, request[6:6 + size]))
            if not self.fail_once:
                self.memory[address:address + size] = request[6:6 + size]
            self.fail_once = False
            reply = atk_packet(7, address=address, size=size)
        else:
            raise AssertionError(f"unexpected command {command}")
        return reply if accept(reply) else None


class CherryDevice:
    def __init__(self):
        self.memory = bytearray(64)
        self.memory[:9] = bytes.fromhex("00 03 02 04 00 00 ff 74 d9")
        for offset, value in ((20, 42), (22, 84), (23, 41), (53, 3), (54, 1), (60, 61)):
            self.memory[offset] = value
        self.writes = []
        self.commands = []

    def exchange(self, request, accept, **kwargs):
        assert len(request) == 64 and int.from_bytes(request[1:3], "little") == sum(request[3:])
        command, size, offset = request[3], request[4], int.from_bytes(request[5:7], "little")
        self.commands.append(command)
        if command == 5:
            reply = bytearray(request)
            reply[8:8 + min(size, 32)] = self.memory[offset:offset + min(size, 32)]
        elif command == 6:
            assert size <= 32, "receiver only applies 32 bytes per packet"
            self.memory[offset:offset + size] = request[8:8 + size]
            self.writes.append((offset, size))
            reply = request
        elif command in (1, 2):
            reply = request
        else:
            raise AssertionError(f"unexpected command {command}")
        return bytes(reply) if accept(reply) else None


class AtkSettingTests(unittest.TestCase):
    def test_dpi_roundtrip_boundaries_and_independent_axes(self):
        for x in (10, 800, 1230, 10000, 10050, 30000, 30100, 42000):
            for y in (10, 1240, 10000, 20050, 42000):
                with self.subTest(x=x, y=y):
                    data = atk.encode_dpi(x, y)
                    self.assertEqual(sum(data) & 255, 0x55)
                    self.assertEqual(atk.decode_dpi(data), (x, y))

    def test_invalid_dpi_is_not_rounded(self):
        for value in (0, -1, 42010, 1201, 10010, 30050, 1.5, True, "1200"):
            with self.subTest(value=value), self.assertRaises(settings.SettingsError):
                atk.encode_dpi(value, 1200)

    def test_add_stage_select_and_preserve_other_config(self):
        dev = AtkDevice()
        before = atk.read(dev, "373B:11D9")
        values = dict(polling_rate=250, dpi_stages=[(800, 810), (1200, 1200), (1230, 1240)], current_stage=2)
        changes = atk.plan(before, values)
        self.assertEqual(list(changes)[-1], 0)
        self.assertEqual(changes[0][6:], before.raw["config"][6:])
        atk.write(dev, before, changes)
        after = atk.read(dev, before.key)
        self.assertEqual((after.dpi_stages, after.current_stage, after.polling_rate),
                         (values["dpi_stages"], 2, 250))
        self.assertEqual(atk.plan(after, values), {})
        atk.restore(dev, before)
        self.assertEqual(atk.read(dev, before.key).raw, before.raw)

    def test_all_eight_stages_and_remove_to_one(self):
        dev = AtkDevice()
        before = atk.read(dev, "373B:11D9")
        stages = [(800 + i * 10, 1200 + i * 10) for i in range(8)]
        atk.write(dev, before, atk.plan(before, dict(dpi_stages=stages, current_stage=7)))
        after = atk.read(dev, before.key)
        self.assertEqual(after.dpi_stages, stages)
        atk.write(dev, after, atk.plan(after, dict(dpi_stages=[stages[0]], current_stage=0)))
        self.assertEqual(atk.read(dev, before.key).dpi_stages, [stages[0]])

    def test_invalid_stage_and_rate_never_write(self):
        dev = AtkDevice()
        before = atk.read(dev, "373B:11D9")
        for values in (dict(dpi_stages=[]), dict(dpi_stages=[(800, 800)] * 9),
                       dict(current_stage=8), dict(polling_rate=300), dict(unknown=1)):
            with self.assertRaises(settings.SettingsError):
                atk.plan(before, values)
        self.assertEqual(dev.writes, [])

    def test_rejects_write_addresses_outside_settings(self):
        for address, data in ((4, bytes(10)), (44, bytes(8)), (0, bytes(8)), (12, bytes(10))):
            with self.assertRaises(settings.SettingsError):
                atk.build_write(address, data)
        with self.assertRaises(ValueError):
            _query1(None, 7)

    def test_offline_never_writes(self):
        dev = AtkDevice()
        before = atk.read(dev, "373B:11D9")
        dev.offline = True
        with self.assertRaises(settings.SettingsError):
            atk.write(dev, before, atk.plan(before, dict(polling_rate=250)))
        self.assertEqual(dev.writes, [])


class CherrySettingTests(unittest.TestCase):
    def test_mx83_rate_codes_match_cherry_utility(self):
        rates = (125, 250, 500, 1000)
        for field, offset in (("wired_rate", 0x35), ("polling_rate", 0x36)):
            for code, hz in enumerate(rates):
                with self.subTest(field=field, hz=hz):
                    dev = CherryDevice()
                    dev.memory[offset] = code
                    current = cherry.read(dev, "046A:01DB")
                    self.assertEqual(current.polling_rates, rates)
                    self.assertEqual(getattr(current, field), hz)
                    target = (code + 1) % len(rates)
                    expected = dev.memory[:56]
                    expected[offset] = target
                    self.assertEqual(cherry.plan(current, {field: rates[target]}),
                                     {0: bytes(expected)})

    def test_split_write_rate_lights_and_preserve_unrelated_bytes(self):
        dev = CherryDevice()
        before = cherry.read(dev, "046A:01DB")
        self.assertEqual((before.wired_rate, before.polling_rate), (1000, 250))
        values = dict(wired_rate=500, polling_rate=125, light_mode=8,
                      brightness=3, speed=2, color="#3366ff", colorful=True)
        changes = cherry.plan(before, values)
        cherry.write(dev, before, changes)
        after = cherry.read(dev, before.key)
        self.assertEqual(cherry.plan(after, values), {})
        self.assertEqual(dev.writes, [(0, 32), (32, 24)])
        for index in (20, 22, 23, 60):
            self.assertEqual(after.raw["profile"][index], before.raw["profile"][index])
        self.assertEqual((after.color, after.speed, after.light_mode), ("#3366FF", 2, 8))
        cherry.restore(dev, before)
        self.assertEqual(cherry.read(dev, before.key).raw, before.raw)

    def test_frame_checksum_includes_payload_and_offset(self):
        data = bytes(range(24))
        request = cherry.frame(6, 24, 32, data, 0x55)
        self.assertEqual(request[3:8], bytes([6, 24, 32, 0, 0x55]))
        self.assertEqual(int.from_bytes(request[1:3], "little"), sum(request[3:]))

    def test_light_off_preserves_mode_color_and_other_data(self):
        dev = CherryDevice()
        before = cherry.read(dev, "046A:01DB")
        cherry.write(dev, before, cherry.plan(before, dict(brightness=0)))
        after = cherry.read(dev, before.key)
        differences = [i for i, (a, b) in enumerate(zip(before.raw["profile"], after.raw["profile"])) if a != b]
        self.assertEqual(differences, [2])

    def test_invalid_values_rejected(self):
        before = cherry.read(CherryDevice(), "046A:01DB")
        for values in (dict(polling_rate=8000), dict(wired_rate=True), dict(brightness=5),
                       dict(speed=-1), dict(light_mode=24), dict(color="#12"),
                       dict(colorful=1), dict(unknown=0)):
            with self.subTest(values=values), self.assertRaises(settings.SettingsError):
                cherry.plan(before, values)

    def test_wrong_reply_header_not_accepted(self):
        class WrongDevice:
            def exchange(self, request, accept, **kwargs):
                reply = bytearray(request)
                reply[5] += 1
                self.accepted = accept(bytes(reply))
                return None
        dev = WrongDevice()
        with self.assertRaises(settings.SettingsError):
            cherry.exchange(dev, 5, 32)
        self.assertFalse(dev.accepted)

    def test_apply_command_sent_on_failed_write(self):
        dev = CherryDevice()
        before = cherry.read(dev, "046A:01DB")
        original_exchange = dev.exchange
        def fail(request, accept, **kwargs):
            if request[3] == 6:
                return None
            return original_exchange(request, accept, **kwargs)
        dev.exchange = fail
        with self.assertRaises(settings.SettingsError):
            cherry.write(dev, before, cherry.plan(before, dict(brightness=3)))
        self.assertEqual(dev.commands[-1], 2)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.dev = AtkDevice()
        self.before = atk.read(self.dev, "373B:11D9")
        self.patches = [patch.object(settings, "device_lock", return_value=nullcontext()),
                        patch.object(settings, "_interface"),
                        patch.object(settings, "HidDevice", return_value=self.dev),
                        patch.object(settings, "backup", return_value="backup.json")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_apply_verifies_readback(self):
        after = settings.apply_settings(self.before.key, dict(polling_rate=250), self.before)
        self.assertEqual(after.polling_rate, 250)
        settings.backup.assert_called_once()

    def test_changed_device_state_refuses_stale_overwrite(self):
        stale = copy.deepcopy(self.before)
        stale.raw["config"] = bytes(10)
        with self.assertRaisesRegex(settings.SettingsError, "已发生变化"):
            settings.apply_settings(stale.key, dict(polling_rate=250), stale)
        self.assertEqual(self.dev.writes, [])
        settings.backup.assert_not_called()

    def test_backup_failure_does_not_write(self):
        settings.backup.side_effect = PermissionError("read only")
        with self.assertRaises(PermissionError):
            settings.apply_settings(self.before.key, dict(polling_rate=250), self.before)
        self.assertEqual(self.dev.writes, [])

    def test_failed_readback_restores_every_original_byte(self):
        original = bytes(self.dev.memory)
        self.dev.fail_once = True
        with self.assertRaisesRegex(settings.SettingsError, "已恢复原配置"):
            settings.apply_settings(self.before.key, dict(polling_rate=250), self.before)
        self.assertEqual(bytes(self.dev.memory), original)

    def test_no_changes_does_not_back_up_or_write(self):
        settings.apply_settings(self.before.key, dict(polling_rate=500), self.before)
        settings.backup.assert_not_called()
        self.assertEqual(self.dev.writes, [])

    def test_invalid_values_do_not_access_hardware(self):
        with self.assertRaises(settings.SettingsError):
            settings.apply_settings(self.before.key, dict(polling_rate=300), self.before)
        settings.HidDevice.assert_not_called()


if __name__ == "__main__":
    unittest.main()
