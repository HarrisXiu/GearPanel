"""VT3S Air Max 设置，来自官方 RAPOO HUB index-D1SIX0zk.js (2026-11-10)。

VT_nrf54L: Hx / Sx / jx、l1、J6 / Rx。FF00:000E Output 06，
FF00:000F Feature 08；Windows 应答首字节直接为 ACK，不含 Report ID。
读：[06, A5(无线)/FF(有线), A4, 长度, 地址LE32]；写命令 A5，
数据位于第 8 字节。ACK 01 成功、02 忙，读数据从应答 [4:] 开始。
配置基址 0x600 + profile*0x400，共 8 份；本模块只允许当前配置的
回报率 +640、X +648(14B)、启用档数减一 +662、当前档 +664、Y +712(14B)。
不调用模式切换、配对、重置、固件命令。仅开放本机型号的两个 PID。
"""
from contextlib import contextmanager, ExitStack
import time

from device_settings import DeviceSettings, SettingsError
from hidraw import HidDevice, enumerate_interfaces

USAGE_PAGE, USAGE, REPORT_LEN = 0xFF00, 0x0E, 33
SUPPORTED = {"24AE:14A2", "24AE:46A2"}
RATE_CODES = {125: 8, 250: 4, 500: 2, 1000: 1, 2000: 132, 4000: 130, 8000: 129}
MAX_STAGES = 7
FIELDS = {"rate": (640, 1), "x": (648, 14), "count": (662, 1),
          "current": (664, 1), "y": (712, 14)}


@contextmanager
def open_device(iface):
    """Windows 将输出和 Feature 分成不同 collection，严格唯一定位两个接口。"""
    if iface.vid_pid not in SUPPORTED:
        raise SettingsError("设置功能目前仅适配雷柏 VT3S Air Max")
    siblings = [i for i in enumerate_interfaces()
                if (i.vid, i.pid, i.usage_page) == (iface.vid, iface.pid, USAGE_PAGE)]
    outputs = [i for i in siblings if i.usage == USAGE and i.output_len == REPORT_LEN]
    features = [i for i in siblings if i.usage == 15 and i.feature_len == REPORT_LEN]
    if len(outputs) != 1 or outputs[0].path != iface.path or len(features) != 1:
        raise SettingsError("雷柏配置接口不完整，或存在多个同型号设备")
    with ExitStack() as stack:
        tx = stack.enter_context(HidDevice(iface))
        rx = stack.enter_context(HidDevice(features[0]))
        yield _Transport(tx, rx, 0xA5 if iface.pid == 0x14A2 else 0xFF)


class _Transport:
    def __init__(self, tx, rx, connection):
        self.tx, self.rx, self.connection = tx, rx, connection

    def command(self, command, address, size, data=b""):
        request = bytes([6, self.connection, command, size]) + address.to_bytes(4, "little") + data
        self.tx.write(request.ljust(REPORT_LEN, b"\0"))
        # 协议没有请求序号/地址回显。按官方流程发出后等待，再读取 Feature；
        # 本应用的跨进程 device_lock 串行化所有请求，忙时只重读，绝不重发写入。
        for _ in range(5):
            time.sleep(.01 if self.connection == 0xA5 else .002)
            reply = self.rx.get_feature(8, REPORT_LEN)
            if len(reply) != REPORT_LEN:
                raise SettingsError("雷柏配置应答长度错误")
            if reply[0] == 2:
                time.sleep(.05)
                continue
            if reply[0] != 1:
                raise SettingsError(f"雷柏鼠标离线或配置查询失败（ACK {reply[0]:02X}），请移动鼠标重试")
            return reply[4:4 + size] if command == 0xA4 else b""
        raise SettingsError("雷柏鼠标忙或休眠，请移动鼠标后重试")


def _base(profile):
    if type(profile) is not int or not 0 <= profile < 8:
        raise SettingsError("雷柏配置索引无效")
    return 0x600 + profile * 0x400


def _profile(dev):
    profile = dev.command(0xA4, 0x10C, 1)[0]
    _base(profile)
    return profile


def _read_field(dev, profile, field):
    offset, size = FIELDS[field]
    return dev.command(0xA4, _base(profile) + offset, size)


def _assert_profile(dev, profile):
    if _profile(dev) != profile:
        raise SettingsError("雷柏当前配置已切换，请重新读取")


def read(dev, key):
    profile = _profile(dev)
    raw = {"profile": bytes([profile])}
    for field in FIELDS:
        raw[field] = _read_field(dev, profile, field)
    _assert_profile(dev, profile)
    count, current = raw["count"][0] + 1, raw["current"][0]
    rate = next((hz for hz, code in RATE_CODES.items() if code == raw["rate"][0]), None)
    if rate is None or not 1 <= count <= MAX_STAGES or not 0 <= current < count:
        raise SettingsError("雷柏回报率或 DPI 档位数据无效")
    stages = [(int.from_bytes(raw["x"][i:i+2], "little"),
               int.from_bytes(raw["y"][i:i+2], "little")) for i in range(0, count * 2, 2)]
    for pair in stages:
        _encode_pair(pair)
    return DeviceSettings(key, "雷柏 VT3S Air Max", "mouse", rate, stages, current,
                          profile=profile, raw=raw, max_dpi_stages=MAX_STAGES,
                          dpi_hint="1–60000 DPI · 步长 1")


def _encode_pair(pair):
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise SettingsError("每档需要 X、Y 两个 DPI 数值")
    if any(type(v) is not int or not 1 <= v <= 60000 for v in pair):
        raise SettingsError("雷柏 DPI 必须是 1–60000 的整数")
    return tuple(v.to_bytes(2, "little") for v in pair)


def plan(before, values):
    if set(values) - {"polling_rate", "dpi_stages", "current_stage"}:
        raise SettingsError("未知鼠标设置项")
    rate = values.get("polling_rate", before.polling_rate)
    stages = values.get("dpi_stages", before.dpi_stages)
    current = values.get("current_stage", before.current_stage)
    if type(rate) is not int or rate not in RATE_CODES:
        raise SettingsError("不支持的雷柏回报率")
    if not isinstance(stages, (list, tuple)) or not 1 <= len(stages) <= MAX_STAGES:
        raise SettingsError("雷柏 DPI 档位数量必须为 1–7")
    if type(current) is not int or not 0 <= current < len(stages):
        raise SettingsError("请选择有效的当前 DPI 档位")
    encoded = [_encode_pair(pair) for pair in stages]
    targets = {}
    for axis, index in (("x", 0), ("y", 1)):
        data = bytearray(before.raw[axis])
        data[:len(stages) * 2] = b"".join(pair[index] for pair in encoded)
        targets[axis] = bytes(data)  # 保留未启用档位的数据，便于无损恢复。
    targets.update(count=bytes([len(stages) - 1]), current=bytes([current]),
                   rate=bytes([RATE_CODES[rate]]))
    return {field: data for field, data in targets.items() if data != before.raw[field]}


def _write_field(dev, profile, field, data):
    if field not in FIELDS or not isinstance(data, bytes) or len(data) != FIELDS[field][1]:
        raise SettingsError("拒绝写入允许范围外的雷柏设置")
    _assert_profile(dev, profile)
    offset, size = FIELDS[field]
    dev.command(0xA5, _base(profile) + offset, size, data)
    if _read_field(dev, profile, field) != data:
        raise SettingsError(f"雷柏 {field} 写后核对失败")


def write(dev, before, changes):
    # 增档先写 X/Y，缩档先移动当前档，保证不出现引用未启用档位的中间状态。
    if set(changes) - FIELDS.keys():
        raise SettingsError("未知雷柏配置字段")
    for field, data in changes.items():
        if not isinstance(data, bytes) or len(data) != FIELDS[field][1]:
            raise SettingsError("雷柏配置字段长度无效")
    shrinking = changes.get("count", before.raw["count"])[0] < before.raw["count"][0]
    order = ("x", "y", "current", "count", "rate") if shrinking else ("x", "y", "count", "current", "rate")
    for field in order:
        if field in changes:
            _write_field(dev, before.profile, field, changes[field])


def restore(dev, before):
    # 从真实中间状态制定恢复顺序；仅恢复本事务覆盖的设置字段。
    _assert_profile(dev, before.profile)
    raw = {field: _read_field(dev, before.profile, field) for field in FIELDS}
    # 失败可能留下无效 DPI/档位，恢复不能依赖完整配置解码成功。
    current = DeviceSettings(before.key, before.name, "mouse", 0,
                             profile=before.profile, raw=raw)
    write(dev, current, {field: before.raw[field] for field in FIELDS
                         if current.raw[field] != before.raw[field]})
