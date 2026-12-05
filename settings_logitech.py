"""Logitech PRO X 2 LIGHTSPEED, HID++ onboard profile format 7.

Sector transfers and CRC follow libratbag's hidpp20.c. Format 7 offsets
and active-profile reload follow Solaar PR 3345. No mode or profile switches:
the only writable sector is the active, enabled onboard profile, which is
reloaded after writing. The wired rate, LOD, buttons and other bytes are copied.
"""
from binascii import crc_hqx
from struct import iter_unpack, pack, unpack_from

from device_settings import DeviceSettings, LOGITECH_KEYS, SettingsError
from drivers.logitech import (EXTENDED_DPI, EXTENDED_RATE, EXTENDED_RATES, LIGHTSPEED_RATE,
                              ONBOARD_PROFILES, _extended_dpi, _feature_index, _hpp)

USAGE_PAGE, USAGE, REPORT_LEN = 0xFF00, 2, 20
SECTOR_SIZE = 255
STAGES = 5
PRO_X_2_MODEL = bytes.fromhex("40 a9 c0 9b 00 00")


class _Mouse:
    def __init__(self, dev, key):
        if key not in LOGITECH_KEYS:
            raise SettingsError("此连接不支持罗技 PRO X 2 设置")
        self.dev = dev
        dev.hpp_timeout = .5
        self.slot = int(key.partition("#")[2])
        identity = self.request(self.feature(3), 0)
        if identity[7:13] != PRO_X_2_MODEL:
            raise SettingsError("仅支持罗技 PRO X 2 的板载设置")
        self.identity = identity[1:5] + identity[7:13]
        self.profile = self.feature(ONBOARD_PROFILES)
        if self.request(self.profile, 2)[0] != 1:
            raise SettingsError("请先在 G HUB 中开启罗技板载内存模式")
        desc = self.request(self.profile, 0)
        if desc[:3] != b"\x01\x07\x01" or int.from_bytes(desc[7:9], "big") != SECTOR_SIZE:
            raise SettingsError("不支持此罗技板载配置格式")
        self.sector = int.from_bytes(self.request(self.profile, 4)[:2], "big")
        count = desc[3]
        if not 1 <= count <= 5 or not 0 < self.sector < desc[6]:
            raise SettingsError("罗技板载配置不是可写的活动配置")
        headers = self.block(0, 0)
        if count > 4:
            headers += self.block(0, 16)
        if not any(int.from_bytes(headers[i:i + 2], "big") == self.sector
                   and headers[i + 2] == 1 for i in range(0, count * 4, 4)):
            raise SettingsError("罗技板载配置不是可写的活动配置")

    def feature(self, feature_id):
        feature = _feature_index(self.dev, self.slot, feature_id)
        if not feature:
            raise SettingsError("请移动罗技鼠标唤醒设备后重试")
        return feature

    def request(self, feature, fn, data=b"", *, write=False):
        # Write-data advances the sector transfer cursor. Never resend a write
        # after a timeout, since the device may already have applied it.
        reply = _hpp(self.dev, self.slot, feature, fn, data, timeout=.5,
                     retries=1 if write else 2)
        if reply is None:
            raise SettingsError("罗技鼠标没有确认配置命令")
        return reply[4:]

    def block(self, sector, offset):
        data = self.request(self.profile, 5, pack(">HH", sector, offset))
        if len(data) != 16:
            raise SettingsError("罗技板载配置数据不完整")
        return data

    def read_sector(self):
        data = b"".join(self.block(self.sector, offset) for offset in range(0, 240, 16))
        return data + self.block(self.sector, SECTOR_SIZE - 16)[1:]

    def active_stage(self):
        stage = self.request(self.profile, 0xB)[0]
        if stage >= STAGES:
            raise SettingsError("罗技 DPI 档位无效")
        return stage

    def check_target(self, snapshot):
        if snapshot.raw["identity"] != self.identity:
            raise SettingsError("罗技鼠标已更换，请重新读取")
        if snapshot.profile != self.sector:
            raise SettingsError("罗技板载配置已切换，请重新读取")

    def check_profile(self):
        selected = self.request(self.profile, 4)[:2]
        if selected != pack(">H", self.sector) or self.request(self.profile, 2)[0] != 1:
            raise SettingsError("罗技板载配置已切换，请重新读取")

    def apply(self, profile, stage, *, sector_changed, stage_changed):
        self.check_profile()
        if sector_changed:
            self.request(self.profile, 6, pack(">HHH", self.sector, 0, SECTOR_SIZE), write=True)
            for offset in range(0, SECTOR_SIZE, 16):
                self.request(self.profile, 7, profile[offset:offset + 16], write=True)
            self.request(self.profile, 8, write=True)
            if self.read_sector() != profile:
                raise SettingsError("罗技板载配置写后核对失败")
            self.check_profile()
            self.request(self.profile, 3, pack(">H", self.sector), write=True)
        if sector_changed or stage_changed:
            self.check_profile()
            self.request(self.profile, 0xC, bytes([stage]), write=True)
        dpi = self.request(self.feature(EXTENDED_DPI), 5, b"\0")
        # 0x8061 defaults to the USB cable. Query the same transport we wrote.
        rate = self.request(self.feature(EXTENDED_RATE), 2, LIGHTSPEED_RATE)[0]
        if (_extended_dpi(dpi) != _stage(profile, stage) or rate != profile[0]
                or self.active_stage() != stage):
            raise SettingsError("罗技当前 DPI 或回报率与板载设置不一致")


def _stage(profile, index):
    return unpack_from("<HH", profile, 4 + index * 5)


def _with_crc(data):
    return data[:-2] + pack(">H", crc_hqx(data[:-2], 0xFFFF))


def _dpi_choices(mouse, feature, axis):
    # Extended DPI lists advertise explicit values and (0xE000 | step, end)
    # ranges. The three-byte header repeats on each page.
    data = bytearray()
    for page in range(16):
        part = mouse.request(feature, 2, bytes([0, axis, page]))
        if len(part) != 16 or part[:3] != bytes([0, axis, page]):
            raise SettingsError("罗技 DPI 能力数据无效")
        data.extend(part[3:])
        if data[-2:] == b"\0\0":
            break
    else:
        raise SettingsError("罗技 DPI 能力数据无效")
    values = iter(word for word, in iter_unpack(">H", data[:len(data) & ~1]))
    allowed = []
    for value in values:
        if value == 0:
            break
        if value >= 0xE000:
            step, end = value & 0x1FFF, next(values, 0)
            if not allowed or not step or not allowed[-1] < end < 0xE000:
                raise SettingsError("罗技 DPI 能力数据无效")
            allowed.extend(range(allowed[-1] + step, end + 1, step))
        else:
            allowed.append(value)
    if not allowed:
        raise SettingsError("罗技 DPI 能力数据无效")
    return pack(f">{len(allowed)}H", *allowed)


def read(dev, key):
    mouse = _Mouse(dev, key)
    blob = mouse.read_sector()
    stage = mouse.active_stage()
    if (_with_crc(blob) != blob or blob[0] >= len(EXTENDED_RATES)
            or blob[2] >= STAGES or blob[3] >= STAGES):
        raise SettingsError("罗技板载配置校验失败")
    feature = mouse.feature(EXTENDED_DPI)
    if not mouse.request(feature, 1, b"\0")[2] & 1:
        raise SettingsError("罗技 DPI 能力数据无效")
    x_choices = _dpi_choices(mouse, feature, 0)
    y_choices = _dpi_choices(mouse, feature, 1)
    mask = int.from_bytes(mouse.request(mouse.feature(EXTENDED_RATE), 1, LIGHTSPEED_RATE)[:2], "big")
    rates = tuple(rate for code, rate in enumerate(EXTENDED_RATES)
                  if mask & (1 << code) or code == blob[0])
    stages = [_stage(blob, i) for i in range(STAGES)]
    if any(not x or not y for x, y in stages):
        raise SettingsError("罗技 DPI 档位无效")
    mouse.check_profile()
    raw = {"identity": mouse.identity, "profile": blob, "stage": bytes([stage]),
           "sector": pack(">H", mouse.sector), "dpi_x": x_choices, "dpi_y": y_choices,
           "rate_mask": pack(">H", mask)}
    return DeviceSettings(key, "Logitech PRO X 2", "mouse", EXTENDED_RATES[blob[0]],
                          stages, stage, profile=mouse.sector, raw=raw, max_dpi_stages=STAGES,
                          fixed_dpi_stages=True, polling_rates=rates,
                          dpi_hint="板载配置固定五档，DPI 步长由鼠标决定")


def plan(before, values):
    if set(values) - {"polling_rate", "current_stage", "dpi_stages"}:
        raise SettingsError("未知鼠标设置项")
    stage = values.get("current_stage", before.current_stage)
    rate = values.get("polling_rate", before.polling_rate)
    stages = values.get("dpi_stages", before.dpi_stages)
    if type(stage) is not int or not 0 <= stage < STAGES:
        raise SettingsError("请选择有效的当前 DPI 档位")
    if not isinstance(stages, (list, tuple)) or len(stages) != STAGES:
        raise SettingsError("罗技板载配置需要五个 DPI 档位")
    if type(rate) is not int or rate not in before.polling_rates:
        raise SettingsError("当前连接方式不支持所选回报率")
    original = before.raw["profile"]
    blob = bytearray(original)
    blob[0] = EXTENDED_RATES.index(rate)
    allowed = [{v for v, in iter_unpack(">H", before.raw[key])} for key in ("dpi_x", "dpi_y")]
    for index, pair in enumerate(stages):
        if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                or any(type(v) is not int for v in pair)):
            raise SettingsError("每档需要 X、Y 两个整数 DPI 数值")
        if tuple(pair) != before.dpi_stages[index]:
            if any(value != old and value not in options
                   for value, old, options in zip(pair, before.dpi_stages[index], allowed)):
                raise SettingsError("当前罗技鼠标不支持所选 DPI 数值")
            offset = 4 + index * 5
            blob[offset:offset + 4] = pack("<HH", *pair)
    blob = _with_crc(bytes(blob))
    changes = {"profile": blob} if blob != original else {}
    if stage != before.current_stage:
        changes["stage"] = stage
    return changes


def write(dev, before, changes):
    mouse = _Mouse(dev, before.key)
    mouse.check_target(before)
    mouse.apply(changes.get("profile", before.raw["profile"]),
                changes.get("stage", before.current_stage),
                sector_changed="profile" in changes, stage_changed="stage" in changes)


def restore(dev, before):
    mouse = _Mouse(dev, before.key)
    mouse.check_target(before)
    previous = before.raw["profile"]
    # Re-select the original active DPI after any committed profile reload.
    mouse.apply(previous, before.current_stage, sector_changed=mouse.read_sector() != previous,
                stage_changed=mouse.active_stage() != before.current_stage)
