# -*- coding: utf-8 -*-
"""ATK / VXE / VGN 一类无线鼠标共用的两种私有协议（Report ID 0x08）。

协议 2（Nordic 54L15，实测过：ATK 373B:1216）
    接口 usage page 0xFF05，64 字节
    请求  08 7D 72 02 00 01 07 01 00…
    回复  [1]==0x72 且 [5]==0x07，电量 = [7]

协议 1（Nordic 52840，VGN HUB 官方网页驱动；Y2 Master 已实测）
    接口 usage page 0xFF02，17 字节
    请求  08 04 00×14 + 校验字节，校验 = (0x55 - sum(前 16 字节)) & 0xFF
    回复  [0]==0x08、[1]==0x04、[2]==0，电量 = [6]，[7] 为充电状态
    查询在线：命令 0x03，回复 [6] 为在线状态；休眠时不继续查电量。
    Y2 Master：命令 0x08 只读当前 DPI 档位和配置回报率，见 _read_y2_settings。
"""

from __future__ import annotations

import math
from typing import Optional

from hidraw import HidDevice, HidError, pad
from . import Reading


# 官方 VGN HUB https://drive.vgnlab.com.cn/ 的 deviceMouse 实现：
# sendCommand / getDeviceEepromBuffer / updateMouseDpi / eepromValueToDpi。
# 电量驱动仅发送查询命令；VGN 和 ATK 设置模块各自限制允许写入的字段。
Y2_MASTER_PIDS = {0xFB52, 0xFB53}
RATE_CODES = {125: 8, 250: 4, 500: 2, 1000: 1, 2000: 16, 4000: 32, 8000: 64}
RATES_BY_CODE = {code: hz for hz, code in RATE_CODES.items()}

# VGN HUB 的 Wi() 电压换算表：每一个点相隔 5 个百分点。
# 百分比字段会随负载波动；官方对有电压上报的设备优先使用这条曲线。
VGN_VOLTAGES = (3050, 3420, 3480, 3540, 3600, 3660, 3720, 3760, 3800,
                3840, 3880, 3920, 3940, 3960, 3980, 4000, 4020, 4040,
                4060, 4080, 4110)


def _vgn_voltage_level(mv: int, charging: bool) -> Optional[int]:
    """复现官方基础电压曲线及 Math.round，不依赖厂商软件的本地历史缓存。"""
    if not 3000 <= mv <= 4500:
        return None
    if mv >= VGN_VOLTAGES[-1]:
        return 99 if charging else 100
    level = 0.0
    for i, upper in enumerate(VGN_VOLTAGES):
        if mv < upper:
            if i:
                lower = VGN_VOLTAGES[i - 1]
                level = (i - 1) * 5 + 5 * (mv - lower) / (upper - lower)
            break
    # 官方对恰好 0 / 15 的估算结果保留 1% / 16%；真正 0% 由设备字段处理。
    if level in (0, 15):
        level += 1
    return math.floor(level + 0.5)


def _query1(dev, command, address=0, size=0):
    if command not in (0x03, 0x04, 0x08, 0x0E, 0x10):
        raise ValueError("仅允许读取命令")
    head = bytes([8, command, 0, address >> 8, address & 255, size]) + bytes(10)
    request = head + bytes([(0x55 - sum(head)) & 255])

    def accept(rep):
        if len(rep) != 17 or rep[:3] != bytes([8, command, 0]):
            return False
        if sum(rep) & 255 != 0x55:
            return False
        return command != 8 or rep[3:6] == request[3:6]

    return dev.exchange(request, accept, timeout=0.25, retries=2)


def decode_dpi50(low, high, extra):
    return (low + (high << 8) + 1) * 50 * (1 << extra.bit_count())


def _read_eeprom_settings(dev, reading, *, ultra=False):
    """共用档位布局；PAW3950 Ultra 使用 10 DPI / 扩展区 50 DPI 编码。"""
    rep = _query1(dev, 8, 0, 6)
    if rep is None:
        reading.mouse_error = "DPI 配置没有回复"
        return
    config = rep[6:12]
    rate, stages, stage = config[0], config[2], config[4]
    if (config[0] + config[1]) & 255 == 0x55:
        reading.polling_rate = RATES_BY_CODE.get(rate)
    if (not 1 <= stages <= 8 or stage >= stages
            or (config[2] + config[3]) & 255 != 0x55
            or (config[4] + config[5]) & 255 != 0x55):
        reading.mouse_error = "DPI 档位数据无效"
        return
    rep = _query1(dev, 8, 12 + stage * 4, 4)
    if rep is None:
        reading.mouse_error = "当前 DPI 档位没有回复"
        return
    x, y, flags, crc = rep[6:10]
    if (x + y + flags + crc) & 255 != 0x55:
        reading.mouse_error = "DPI 档位校验失败"
        return
    def decode(low, high, extra):
        if ultra:
            raw = low + (high << 8)
            value = raw * 50 + 10050 if extra & 2 else (raw + 1) * 10
            return value * (2 if extra & 1 else 1)
        return decode_dpi50(low, high, extra)
    reading.dpi = decode(x, (flags >> 2) & 3, flags & 3)
    reading.dpi_y = decode(y, (flags >> 6) & 3, (flags >> 4) & 3)


def _read_y2_settings(dev, reading):
    """Y2 Master 的 3395/3950 传感器：每档 4 字节，基础步长 50 DPI。"""
    _read_eeprom_settings(dev, reading)


def proto2(ifaces, brand: str, kind: str, key: str, name: str
           ) -> Optional[Reading]:
    iface = next((i for i in ifaces
                  if i.usage_page == 0xFF05 and i.output_len == 64), None)
    if iface is None:
        return None
    r = Reading(key=key, name=name, brand=brand, kind=kind,
                source="厂商协议 2 (FF05, 64B)")
    with HidDevice(iface) as dev:
        reply = dev.exchange(
            pad(bytes([0x08, 0x7D, 0x72, 0x02, 0x00, 0x01, 0x07, 0x01]), 64),
            accept=lambda x: len(x) > 7 and x[1] == 0x72 and x[5] == 0x07,
            timeout=0.4, retries=3)
    if reply is None:
        r.error = "鼠标没有回复（多半在休眠，动一下鼠标再试）"
    elif reply[7] > 100:
        r.error = f"电量字节异常：0x{reply[7]:02X}"
    else:
        r.level = reply[7]
    return r


def proto1(ifaces, brand: str, kind: str, key: str, name: str, *, settings_reader=None
           ) -> Optional[Reading]:
    iface = next((i for i in ifaces
                  if i.usage_page == 0xFF02 and i.output_len == 17), None)
    if iface is None:
        return None
    r = Reading(key=key, name=name, brand=brand, kind=kind, verified=False,
                source="厂商协议 1 (FF02, 17B) · 未实测")
    with HidDevice(iface) as dev:
        online = _query1(dev, 3)
        if online is not None and online[6] == 0:
            r.error = "接收器已连接，鼠标离线或休眠（切到 2.4G 并移动鼠标）"
            return r
        reply = _query1(dev, 4)
        if ifaces[0].vid == 0x3554 and ifaces[0].pid in Y2_MASTER_PIDS:
            try:
                _read_y2_settings(dev, r)
            except HidError as exc:
                r.mouse_error = f"鼠标参数读取失败：{exc}"
        elif settings_reader is not None:
            try:
                settings_reader(dev, r)
            except HidError as exc:
                r.mouse_error = f"鼠标参数读取失败：{exc}"
    if reply is None:
        r.error = "鼠标没有回复（多半在休眠，动一下鼠标再试）"
    elif reply[6] > 100:
        r.error = f"电量字节异常：0x{reply[6]:02X}"
    else:
        r.level, r.charging = reply[6], bool(reply[7])
        if ifaces[0].vid == 0x3554 and ifaces[0].pid in Y2_MASTER_PIDS:
            r.battery_raw = reply[6]
            r.battery_mv = int.from_bytes(reply[8:10], "big")
            level = _vgn_voltage_level(r.battery_mv, r.charging)
            if level is not None:
                r.level = 0 if r.battery_raw == 0 else level
                r.source += " · VGN 官方电压曲线"
                r.note = f"官方电压曲线估算 · {r.battery_mv} mV · 原始字段 {r.battery_raw}%"
            else:
                r.note = "设备原始电量（未上报有效电压）"
    return r
