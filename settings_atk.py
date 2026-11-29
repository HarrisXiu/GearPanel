"""ATK F1 V2 Ultimate：官方 HUB 3.2.29 的 SetEEPROM(7)。

FF02 / Report 08 / 17B；只写地址 0 的 10B 配置或地址 12..43 的 8B DPI 对。
保留未更改字段，按 CID/MID 1,8 限定传感器；查询函数仍严格只读。
"""
from device_settings import DeviceSettings, SettingsError
from drivers._compx import _query1

USAGE_PAGE, REPORT_LEN = 0xFF02, 17
RATE_CODES = {1000: 1, 500: 2, 250: 4, 125: 8, 2000: 16, 4000: 32, 8000: 64}


def decode_dpi(data):
    x, y, flags, crc = data
    if sum(data) & 255 != 0x55:
        raise SettingsError("DPI 档位校验失败")
    def axis(low, high, extra):
        raw = low | high << 8
        value = raw * 50 + 10050 if extra & 2 else (raw + 1) * 10
        return value * (2 if extra & 1 else 1)
    return axis(x, flags >> 2 & 3, flags & 3), axis(y, flags >> 6 & 3, flags >> 4 & 3)


def encode_dpi(x, y):
    def axis(value):
        if type(value) is not int or not 10 <= value <= 42000:
            raise SettingsError("DPI 必须是 10–42000 的整数")
        if value <= 10000:
            step, raw, extra = 10, value // 10 - 1, 0
        elif value <= 30000:
            step, raw, extra = 50, (value - 10050) // 50, 2
        else:
            step, raw, extra = 100, (value // 2 - 10050) // 50, 3
        if value % step:
            raise SettingsError("DPI 步长：≤10000 为 10，10050–30000 为 50，>30000 为 100")
        return raw & 255, raw >> 8, extra
    xl, xh, xf = axis(x)
    yl, yh, yf = axis(y)
    flags = xh << 2 | yh << 6 | xf | yf << 4
    data = bytes([xl, yl, flags, (0x55 - xl - yl - flags) & 255])
    if decode_dpi(data) != (x, y):
        raise SettingsError("DPI 无法精确编码")
    return data


def _online(dev):
    rep = _query1(dev, 3)
    if rep is None or rep[6] != 1:
        raise SettingsError("鼠标离线或休眠，请移动鼠标后重新读取")
    rep = _query1(dev, 0x10)
    if rep is None or tuple(rep[6:8]) != (1, 8):
        raise SettingsError("设置功能目前仅适配 ATK F1 V2 Ultimate")


def _read(dev, address, size):
    rep = _query1(dev, 8, address, size)
    if rep is None:
        raise SettingsError("鼠标配置读取超时")
    return rep[6:6 + size]


def read(dev, key):
    _online(dev)
    config = _read(dev, 0, 10)
    if any((config[i] + config[i + 1]) & 255 != 0x55 for i in (0, 2, 4)):
        raise SettingsError("鼠标配置校验失败")
    rate = next((hz for hz, code in RATE_CODES.items() if code == config[0]), None)
    if rate is None or not 1 <= config[2] <= 8 or config[4] >= config[2]:
        raise SettingsError("鼠标档位或回报率无效")
    raw = {"config": config}
    for offset in range(12, 44, 8):
        raw[str(offset)] = _read(dev, offset, 8)
    data = b"".join(raw[str(offset)] for offset in range(12, 44, 8))
    stages = [decode_dpi(data[i * 4:i * 4 + 4]) for i in range(config[2])]
    return DeviceSettings(key, "ATK F1 V2 Ultimate", "mouse", rate,
                          stages, config[4], raw=raw)


def plan(before, values):
    if set(values) - {"polling_rate", "dpi_stages", "current_stage"}:
        raise SettingsError("未知鼠标设置项")
    rate = values.get("polling_rate", before.polling_rate)
    stages = values.get("dpi_stages", before.dpi_stages)
    current = values.get("current_stage", before.current_stage)
    if type(rate) is not int or rate not in RATE_CODES:
        raise SettingsError("不支持的鼠标回报率")
    if not isinstance(stages, (list, tuple)) or not 1 <= len(stages) <= 8:
        raise SettingsError("DPI 档位数量必须为 1–8")
    if type(current) is not int or not 0 <= current < len(stages):
        raise SettingsError("请选择有效的当前 DPI 档位")
    encoded = []
    for pair in stages:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise SettingsError("每档需要 X、Y 两个 DPI 数值")
        encoded.append(encode_dpi(*pair))
    changes = {}
    for offset in range(12, 44, 8):
        old = before.raw[str(offset)]
        data = bytearray(old)
        for j in range(2):
            index = (offset - 12) // 4 + j
            if index < len(encoded):
                data[j * 4:j * 4 + 4] = encoded[index]
        if data != old:
            changes[offset] = bytes(data)
    config = bytearray(before.raw["config"])
    for index, value in ((0, RATE_CODES[rate]), (2, len(stages)), (4, current)):
        config[index:index + 2] = bytes([value, (0x55 - value) & 255])
    if config != before.raw["config"]:
        changes[0] = bytes(config)  # 最后更新档数和当前档，避免引用尚未写入的档位。
    return changes


def build_write(address, data):
    if (address == 0 and len(data) == 10) or (address in (12, 20, 28, 36) and len(data) == 8):
        head = (bytes([8, 7, 0, address >> 8, address & 255, len(data)]) + data).ljust(16, b"\0")
        return head + bytes([(0x55 - sum(head)) & 255])
    raise SettingsError("拒绝写入允许范围外的鼠标地址")


def write(dev, before, changes):
    _online(dev)
    for address, data in changes.items():
        request = build_write(address, data)
        dev.exchange(request, lambda r: len(r) == 17 and r[:3] == b"\x08\x07\0"
                     and r[3:6] == request[3:6] and sum(r) & 255 == 0x55,
                     timeout=0.35, retries=1)
        if _read(dev, address, len(data)) != data:
            raise SettingsError(f"鼠标地址 {address} 写后核对失败")


def restore(dev, before):
    changes = {offset: before.raw[str(offset)] for offset in range(12, 44, 8)}
    changes[0] = before.raw["config"]
    write(dev, before, changes)
