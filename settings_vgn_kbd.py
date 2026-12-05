"""VGN 有线磁轴键盘设置（Sparklink V2 协议，0xFFB0:0x0001，65 字节）。

协议来源：VGN HUB 公开脚本 index-zyg6Py1A.js 与 vendor-sparklink-C3yUOiTm.js，
并已在真机 1CA6:0103（VGN Flash Extreme）上通过只读探测与写后核对验证。
只读写固件信息/特征、当前配置索引、回报率、灯光休眠时间、主键盘灯效与调色板，
绝不匹配或通信 Bootloader（1CA6:0534），不发送校准/按键映射/固件/恢复出厂命令。
"""
import re
import time

from device_settings import DeviceSettings, SettingsError
from hidraw import HidDevice, HidError, enumerate_interfaces, pad

USAGE_PAGE, USAGE, REPORT_LEN = 0xFFB0, 1, 65
MODELS = {
    "1CA6:0103": "VGN Flash Extreme",
    "1CA6:0104": "VGN Neon He+",
    "1CA6:0105": "VGN Neon75 Extreme",
    "391D:2002": "VGN Neon68 Extreme+",
}
VERIFIED_KEYS = {"1CA6:0103"}

RATE_BY_CODE = {0: 8000, 1: 4000, 2: 2000, 3: 1000, 4: 500, 5: 250, 6: 125}
CODE_BY_RATE = {hz: code for code, hz in RATE_BY_CODE.items()}
SLEEP_OPTIONS = (0, 1, 2, 3, 5, 10, 15, 20, 25, 30, 45, 60, 120)

COMMON_LIGHT_MODES = {
    1: "潮起潮落",
    2: "涟漪轻漾",
    3: "旋转风暴",
    4: "幸运彩虹",
    5: "闪耀彩虹",
    6: "熠熠生辉",
    7: "移动窗格",
    8: "波形变换",
    9: "移形换影",
    10: "行云流水",
    11: "正弦曲线",
    12: "百花齐放",
    13: "斑斓镶嵌",
    14: "雨落如注",
    15: "跃动不息",
    16: "踏雪无痕",
    17: "踏雪寻梅",
    18: "镭射穿云",
    19: "水波荡漾",
}
FLASH_LIGHT_MODES = {20: "常亮", 0: "波纹荡漾", **COMMON_LIGHT_MODES}
NEON_LIGHT_MODES = {0: "常亮", **COMMON_LIGHT_MODES}

FIELD_SIZES = {"palette": 32, "base": 6, "sleep": 2, "rate": 1}
WRITE_ORDER = ("palette", "base", "sleep", "rate")
ALLOWED_FIELDS = {
    "polling_rate", "sleep_minutes", "light_on", "light_mode",
    "brightness", "speed", "light_direction", "color", "colorful",
}


class _ReconnectableHidDevice:
    """包装 HidDevice，在切换高回报率引发 USB 重枚举时支持重连句柄。"""

    def __init__(self, iface):
        self.iface = iface
        self._dev = HidDevice(iface)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._dev is not None:
            self._dev.close()
            self._dev = None

    def exchange(self, request, accept, timeout=0.6, retries=1, drain=True):
        if self._dev is None:
            raise HidError("设备句柄已关闭")
        return self._dev.exchange(request, accept, timeout=timeout, retries=retries, drain=drain)

    def reopen(self, timeout=6.0):
        self.close()
        deadline = time.monotonic() + timeout
        target = (self.iface.vid, self.iface.pid, USAGE_PAGE, USAGE, REPORT_LEN)
        while time.monotonic() < deadline:
            found = [i for i in enumerate_interfaces()
                     if (i.vid, i.pid, i.usage_page, i.usage, i.output_len) == target]
            if len(found) == 1:
                try:
                    self.iface = found[0]
                    self._dev = HidDevice(found[0])
                    return
                except HidError:
                    self._dev = None
            time.sleep(0.15)
        raise SettingsError("键盘更改回报率后重连超时，请重新读取设置")


def open_device(iface):
    return _ReconnectableHidDevice(iface)


def light_modes_for(key):
    return FLASH_LIGHT_MODES if key == "1CA6:0103" else NEON_LIGHT_MODES


def firmware_version(identity_bytes):
    if len(identity_bytes) >= 10:
        return ".".join(str(b) for b in identity_bytes[6:10])
    return ""


def frame(*payload):
    if len(payload) > REPORT_LEN - 1:
        raise SettingsError("VGN 键盘配置包长度无效")
    return pad(bytes((0, *payload)), REPORT_LEN)


def _exchange(dev, payload, accept=None, timeout=0.4, retries=2, error_msg=None):
    req = frame(*payload)
    check = accept or (lambda r: len(r) == REPORT_LEN and r[0] == 0 and r[1:3] == req[1:3])
    reply = dev.exchange(req, check, timeout=timeout, retries=retries)
    if reply is None:
        raise SettingsError(error_msg or f"VGN 键盘命令 0x{payload[0]:02X}-{payload[1]:02X} 没有回复，请关闭官方驱动后重试")
    return reply[1:]


def _identity(dev, key):
    if key not in MODELS:
        raise SettingsError("该 VGN 键盘型号暂不支持设置")
    info = _exchange(dev, (1, 2), error_msg="VGN 键盘信息查询超时，请确认有线连接后重试")
    if info[2] != 1:
        raise SettingsError("当前设备不是键盘，拒绝继续操作")
    if info[16] != 0:
        raise SettingsError("键盘当前处于非正常固件模式，已拒绝操作")
    feature = _exchange(dev, (1, 3), error_msg="VGN 键盘功能查询超时，请确认有线连接后重试")
    if not (feature[2] & 0x02) or not (feature[3] & 0x01) or not (feature[4] & 0x01):
        raise SettingsError("当前键盘功能标识不匹配有线磁轴 RGB 键盘")
    return bytes(info[2:17])


def _profile(dev):
    rep = _exchange(dev, (2, 3, 1),
                    accept=lambda r: len(r) == REPORT_LEN and r[:4] == b"\x00\x02\x03\x01",
                    error_msg="无法读取 VGN 键盘当前配置档")
    if rep[3] > 3:
        raise SettingsError("VGN 键盘当前配置档号无效")
    return bytes(rep[3:4])


def _read_rate_list(dev):
    rep = _exchange(dev, (2, 5, 0),
                    accept=lambda r: len(r) == REPORT_LEN and r[:4] == b"\x00\x02\x05\x00",
                    error_msg="无法读取 VGN 键盘支持回报率列表")
    count = rep[3]
    if count == 0 or count > 60:
        raise SettingsError("VGN 键盘回报率列表无效")
    rates = sorted({RATE_BY_CODE[code] for code in rep[4:4 + count] if code in RATE_BY_CODE})
    if not rates:
        raise SettingsError("VGN 键盘回报率列表不含已知档位")
    return tuple(rates)


def _read_rate(dev):
    rep = _exchange(dev, (2, 5, 1),
                    accept=lambda r: len(r) == REPORT_LEN and r[:4] == b"\x00\x02\x05\x01",
                    error_msg="无法读取 VGN 键盘当前回报率")
    return bytes(rep[3:4])


def _read_sleep(dev):
    rep = _exchange(dev, (2, 13, 1),
                    accept=lambda r: len(r) == REPORT_LEN and r[:4] == b"\x00\x02\x0d\x01",
                    error_msg="无法读取 VGN 键盘睡眠时间")
    return bytes(rep[3:5])


def _read_double_light(dev):
    rep = _exchange(dev, (2, 10, 0),
                    accept=lambda r: len(r) == REPORT_LEN and r[:4] == b"\x00\x02\x0a\x00",
                    error_msg="无法读取 VGN 键盘灯光模式类型")
    return bytes(rep[3:4])


def _read_base(dev):
    rep = _exchange(dev, (5, 1, 0, 0),
                    accept=lambda r: len(r) == REPORT_LEN and r[:5] == b"\x00\x05\x01\x00\x00",
                    error_msg="无法读取 VGN 键盘灯光基础配置")
    return bytes(rep[4:10])


def _read_palette(dev):
    rep = _exchange(dev, (5, 1, 0, 1),
                    accept=lambda r: len(r) == REPORT_LEN and r[:5] == b"\x00\x05\x01\x00\x01",
                    error_msg="无法读取 VGN 键盘调色板")
    return bytes(rep[4:36])


def _assert_profile(dev, expected):
    if _profile(dev) != expected:
        raise SettingsError("VGN 键盘板载配置已切换，请重新读取")


def _check_target(dev, before):
    if _identity(dev, before.key) != before.raw["identity"]:
        raise SettingsError("VGN 键盘状态或固件已变化，请重新读取")
    _assert_profile(dev, before.raw["profile"])


def read(dev, key):
    identity = _identity(dev, key)
    profile = _profile(dev)
    double_light = _read_double_light(dev)
    rate_list = _read_rate_list(dev)
    rate_raw = _read_rate(dev)
    sleep_raw = _read_sleep(dev)
    base_raw = _read_base(dev)
    palette_raw = _read_palette(dev)
    _assert_profile(dev, profile)

    rate = RATE_BY_CODE.get(rate_raw[0])
    sleep_minutes = int.from_bytes(sleep_raw, "little")
    open_val, mode, luminance, speed, direction, select_static = base_raw
    light_modes = light_modes_for(key)

    if rate is None or sleep_minutes > 1440:
        raise SettingsError("VGN 键盘回报率或睡眠时间数据无效")
    if (mode not in light_modes or luminance not in (0, 25, 50, 75, 100)
            or speed not in (0, 25, 50, 75, 100) or direction not in (0, 1)
            or select_static > 7):
        raise SettingsError("VGN 键盘灯光配置不在已适配范围内")

    rates = tuple(sorted(set(rate_list) | {rate}))
    sleep_options = tuple(sorted(set(SLEEP_OPTIONS) | {sleep_minutes}))
    slot = select_static if 1 <= select_static <= 7 else 7
    b, g, r = palette_raw[4 * slot:4 * slot + 3]
    color = f"#{r:02X}{g:02X}{b:02X}"

    raw = {
        "identity": identity,
        "profile": profile,
        "double_light": double_light,
        "rate": rate_raw,
        "sleep": sleep_raw,
        "base": base_raw,
        "palette": palette_raw,
    }
    return DeviceSettings(
        key=key,
        name=MODELS[key],
        kind="keyboard",
        polling_rate=rate,
        polling_rates=rates,
        wired_only=True,
        light_mode=mode,
        light_modes=light_modes,
        light_on=(open_val != 0),
        brightness=luminance // 25,
        speed=speed // 25,
        light_direction=direction,
        color=color,
        colorful=(select_static == 0),
        sleep_minutes=sleep_minutes,
        sleep_options=sleep_options,
        profile=profile[0],
        raw=raw,
    )


def plan(before, values):
    if set(values) - ALLOWED_FIELDS:
        raise SettingsError("未知键盘设置项")

    rate = values.get("polling_rate", before.polling_rate)
    if type(rate) is not int or rate not in before.polling_rates:
        raise SettingsError("当前键盘不支持所选回报率")

    sleep_minutes = values.get("sleep_minutes", before.sleep_minutes)
    if type(sleep_minutes) is not int or sleep_minutes not in before.sleep_options:
        raise SettingsError("不支持的睡眠时间选项")

    light_on = values.get("light_on", before.light_on)
    if type(light_on) is not bool:
        raise SettingsError("灯光开关值无效")

    mode = values.get("light_mode", before.light_mode)
    if type(mode) is not int or mode not in before.light_modes:
        raise SettingsError("不支持的键盘灯效")

    brightness = values.get("brightness", before.brightness)
    speed = values.get("speed", before.speed)
    if type(brightness) is not int or not 0 <= brightness <= 4 or type(speed) is not int or not 0 <= speed <= 4:
        raise SettingsError("亮度与速度必须为 0–4 的整数")

    direction = values.get("light_direction", before.light_direction)
    if type(direction) is not int or direction not in (0, 1):
        raise SettingsError("灯效方向值无效")

    color = values.get("color", before.color)
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise SettingsError("颜色格式应为 #RRGGBB")
    color = color.upper()

    colorful = values.get("colorful", before.colorful)
    if type(colorful) is not bool:
        raise SettingsError("多彩开关值无效")

    palette = bytearray(before.raw["palette"])
    color_changed = color != before.color.upper()
    if color_changed:
        r_val, g_val, b_val = bytes.fromhex(color[1:])
        palette[28:31] = bytes((b_val, g_val, r_val))

    base = bytearray(before.raw["base"])
    if not light_on:
        base[0] = 0
    else:
        default_open = 3 if before.raw["double_light"][0] == 1 else 1
        base[0] = before.raw["base"][0] or default_open
    base[1] = mode
    base[2] = brightness * 25
    base[3] = speed * 25
    base[4] = direction
    if colorful:
        base[5] = 0
    elif before.raw["base"][5] == 0 or color_changed:
        base[5] = 7
    else:
        base[5] = before.raw["base"][5]

    targets = {
        "palette": bytes(palette),
        "base": bytes(base),
        "sleep": sleep_minutes.to_bytes(2, "little"),
        "rate": bytes([CODE_BY_RATE[rate]]),
    }
    return {field: data for field, data in targets.items() if data != before.raw[field]}


def _write_field(dev, field, data):
    if field == "palette":
        _exchange(dev, (5, 2, 0, 1, *data),
                  accept=lambda r: len(r) == REPORT_LEN and r[0] == 0 and r[1] == 5 and r[2] in (1, 2) and r[3:5] == b"\x00\x01",
                  timeout=0.5, retries=2)
        if _read_palette(dev) != data:
            raise SettingsError("VGN 键盘调色板写后核对失败")
    elif field == "base":
        _exchange(dev, (5, 2, 0, 0, *data),
                  accept=lambda r: len(r) == REPORT_LEN and r[0] == 0 and r[1] == 5 and r[2] in (1, 2) and r[3:5] == b"\x00\x00",
                  timeout=0.5, retries=2)
        if _read_base(dev) != data:
            raise SettingsError("VGN 键盘灯光配置写后核对失败")
    elif field == "sleep":
        _exchange(dev, (2, 13, 0, *data),
                  accept=lambda r: len(r) == REPORT_LEN and r[:3] == b"\x00\x02\x0d",
                  timeout=0.5, retries=2)
        if _read_sleep(dev) != data:
            raise SettingsError("VGN 键盘睡眠时间写后核对失败")
    elif field == "rate":
        try:
            _exchange(dev, (2, 5, 2, *data),
                      accept=lambda r: len(r) == REPORT_LEN and r[:3] == b"\x00\x02\x05",
                      timeout=0.5, retries=1)
        except (HidError, SettingsError):
            pass
        try:
            current = _read_rate(dev)
        except (HidError, SettingsError):
            if not hasattr(dev, "reopen"):
                raise
            dev.reopen(timeout=6.0)
            current = _read_rate(dev)
        if current != data:
            raise SettingsError("VGN 键盘回报率写后核对失败")


def write(dev, before, changes):
    if set(changes) - FIELD_SIZES.keys():
        raise SettingsError("拒绝写入允许范围外的键盘设置")
    for field, data in changes.items():
        if not isinstance(data, bytes) or len(data) != FIELD_SIZES[field]:
            raise SettingsError("拒绝写入允许范围外的键盘设置")
    _check_target(dev, before)
    for field in WRITE_ORDER:
        if field not in changes:
            continue
        _assert_profile(dev, before.raw["profile"])
        _write_field(dev, field, changes[field])


def restore(dev, before):
    try:
        _check_target(dev, before)
    except (HidError, SettingsError):
        if not hasattr(dev, "reopen"):
            raise
        dev.reopen(timeout=6.0)
        _check_target(dev, before)
    current = {
        "palette": _read_palette(dev),
        "base": _read_base(dev),
        "sleep": _read_sleep(dev),
        "rate": _read_rate(dev),
    }
    diff = {field: before.raw[field] for field in WRITE_ORDER if current[field] != before.raw[field]}
    if diff:
        write(dev, before, diff)
