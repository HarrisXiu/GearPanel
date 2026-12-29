"""MX 8.3 TKL Wireless 046A:01DB 的官方配置协议。

来源：本机 CHERRY Utility 2026-04-14，4dd640/4dd8e0（配置读写）、
4d9eb0/4da0e0（开始/应用）、500f2a（保留字段后写 0x38B）。
型号表 4072dd 指定 DefaultLightName[52]；存储编号直接来自该灯效表。
读回复的校验和只覆盖头部；写请求覆盖头部及数据。
"""
import re
import time

from device_settings import DeviceSettings, SettingsError
from drivers.cherry import build_frame

USAGE_PAGE, REPORT_LEN = 0xFF1C, 64
# MX 8.3 的有线和无线字段均按官方 polling_rate_option_N 的升序编号。
RATES = (125, 250, 500, 1000)
LIGHT_MODES = {3: "静态", 6: "波浪", 7: "混色", 8: "呼吸", 9: "滚动",
               5: "彩雨", 10: "贪吃蛇", 11: "扫描", 0: "雷达",
               1: "涟漪", 2: "响应", 4: "已存自定义灯效"}


def frame(command, size=0, offset=0, data=b"", flag=0):
    if command not in (1, 2, 5, 6):
        raise SettingsError("拒绝非设置协议命令")
    if not 0 <= size <= 56 or not 0 <= offset <= 0xFFFF:
        raise SettingsError("配置包长度或地址无效")
    if len(data) != (size if command == 6 else 0):
        raise SettingsError("配置包数据长度无效")
    return build_frame(command, size, offset.to_bytes(2, "little") + bytes([flag]) + data)


def exchange(dev, command, size=0, offset=0, data=b"", flag=0):
    request = frame(command, size, offset, data, flag)
    def accept(rep):
        if len(rep) != 64 or rep[0] != 4 or rep[3:7] != request[3:7]:
            return False
        if command == 6:
            # 本机固件回显前 32B 数据，但保留整个写请求的校验和与 0x55 标志。
            return rep[1:8] == request[1:8] and rep[8:8 + min(size, 32)] == request[8:8 + min(size, 32)]
        checksum = int.from_bytes(rep[1:3], "little")
        return checksum in (sum(rep[3:8]) & 65535, sum(rep[3:]) & 65535)
    reply = dev.exchange(request, accept, timeout=0.4, retries=2 if command == 5 else 1)
    if reply is None:
        raise SettingsError(f"键盘命令 0x{command:02X} 没有回复，请关闭官方软件后重试")
    if reply[7] in (0xFE, 0xFF):
        raise SettingsError("键盘拒绝配置请求")
    return reply


def read(dev, key):
    profile = exchange(dev, 5, 1)[8]
    if not 0 <= profile <= 4:
        raise SettingsError("键盘当前配置档号无效")
    offset = profile * 64
    # 分包读，避免部分固件对大读请求的差异。
    data = b"".join(exchange(dev, 5, 32, offset + i)[8:40] for i in (0, 32))
    if data[0] != profile or max(data[0x35], data[0x36]) >= len(RATES):
        raise SettingsError("键盘配置档或回报率无效")
    if data[1] not in LIGHT_MODES or data[2] > 4 or data[3] > 4:
        raise SettingsError("键盘灯效配置不在已适配范围内")
    return DeviceSettings(key, "Cherry MX 8.3 TKL Wireless", "keyboard", RATES[data[0x36]],
                          wired_rate=RATES[data[0x35]], light_mode=data[1],
                          light_modes=LIGHT_MODES, polling_rates=RATES,
                          brightness=data[2], speed=4 - data[3],
                          color="#" + data[6:9].hex().upper(), colorful=bool(data[5]),
                          profile=profile, raw={"profile": data})


def plan(before, values):
    if set(values) - {"polling_rate", "wired_rate", "light_mode", "brightness", "speed", "color", "colorful"}:
        raise SettingsError("未知键盘设置项")
    data = bytearray(before.raw["profile"])
    for name, address in (("polling_rate", 0x36), ("wired_rate", 0x35)):
        if name in values:
            value = values[name]
            if type(value) is not int or value not in RATES:
                raise SettingsError("键盘回报率必须为 125 / 250 / 500 / 1000 Hz")
            data[address] = RATES.index(value)
    if "light_mode" in values:
        mode = values["light_mode"]
        if type(mode) is not int or mode not in LIGHT_MODES:
            raise SettingsError("不支持的键盘灯效")
        data[1] = mode
    for name, address in (("brightness", 2), ("speed", 3)):
        if name in values:
            value = values[name]
            if type(value) is not int or not 0 <= value <= 4:
                raise SettingsError("亮度与速度必须为 0–4 的整数")
            data[address] = 4 - value if name == "speed" else value
    if "color" in values:
        color = values["color"]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise SettingsError("颜色格式应为 #RRGGBB")
        data[6:9] = bytes.fromhex(color[1:])
    if "colorful" in values:
        if type(values["colorful"]) is not bool:
            raise SettingsError("多彩开关值无效")
        data[5] = int(values["colorful"])
    return {before.profile * 64: bytes(data[:56])} if data != before.raw["profile"] else {}


def write(dev, before, changes):
    # 仅允许当前档前 56B，不开放任意地址或键位/固件写入。
    if any(offset != before.profile * 64 or len(data) != 56 for offset, data in changes.items()):
        raise SettingsError("拒绝写入当前配置档以外的地址")
    try:
        exchange(dev, 1)
        for offset, data in changes.items():
            # 该接收器的无线转发每包只应用前 32B；56B 必须拆成 32+24。
            for start in range(0, len(data), 32):
                chunk = data[start:start + 32]
                exchange(dev, 6, len(chunk), offset + start, chunk, 0x55)
    finally:
        time.sleep(0.01)  # 官方应用命令之前延迟 10 ms。
        exchange(dev, 2)


def restore(dev, before):
    write(dev, before, {before.profile * 64: before.raw["profile"][:56]})
