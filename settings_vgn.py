"""VGN Y2 Master settings from VGN HUB's deviceMouse implementation.

FF02:0002, Report 08, 17 bytes. Command 01 identifies model and connection,
0E reads the active profile, 08 reads EEPROM, and 07 writes selected records.
Only rate (0), stage count (2), active stage (4), and eight DPI records
(12 through 43) are editable. Checksums sum to 0x55, modulo 256.
"""
from secrets import token_bytes

from device_settings import DeviceSettings, SettingsError
from drivers._compx import RATE_CODES, RATES_BY_CODE, _query1, decode_dpi50

USAGE_PAGE, USAGE, REPORT_LEN = 0xFF02, 2, 17
DPI_ADDRESSES = tuple(range(12, 44, 4))
RECORD_SIZES = {0: 2, 2: 2, 4: 2, **dict.fromkeys(DPI_ADDRESSES, 4)}
# VGN HUB's Y2 Master family MIDs and deviceMouse connection types.
MIDS_3395 = {17, 18, 19, 20, 25, 26, 27, 55}
MIDS_3950 = {21, 22, 23, 24, 56, 75, 76}
RATE_LIMITS = {0: 1000, 1: 4000, 2: 1000, 3: 8000, 4: 2000, 5: 8000}


def _frame(command, address, data):
    head = (bytes([8, command, 0, address >> 8, address & 255, len(data)])
            + data.ljust(10, b"\0"))
    return head + bytes([(0x55 - sum(head)) & 255])


def _identity(dev):
    online = _query1(dev, 3)
    if online is None or online[6] != 1:
        raise SettingsError("VGN 鼠标离线或休眠，请切到 2.4G 或接入数据线并移动鼠标")
    request = _frame(1, 0, token_bytes(4) + bytes(4))
    reply = dev.exchange(request, lambda r: len(r) == 17 and r[:3] == b"\x08\x01\0"
                         and sum(r) & 255 == 0x55, timeout=.25, retries=2)
    if reply is None:
        raise SettingsError("VGN 鼠标型号查询超时，请移动鼠标后重试")
    cid, mid, connection = reply[10:13]
    if cid != 118 or mid not in MIDS_3395 | MIDS_3950 or connection not in RATE_LIMITS:
        raise SettingsError("当前鼠标型号或连接方式不支持 VGN Y2 Master 设置")
    # 在线回复携带鼠标地址，用于识别同一接收器是否已换配对鼠标。
    return reply[10:13] + online[7:10]


def _profile(dev):
    reply = _query1(dev, 0x0E)
    if reply is None or reply[6] not in (0, 1, 2, 3):
        raise SettingsError("无法读取 VGN 当前板载配置，请重新连接鼠标")
    return reply[6:7]


def _read(dev, address, size):
    reply = _query1(dev, 8, address, size)
    if reply is None:
        raise SettingsError(f"VGN 配置读取超时（地址 {address}）")
    return reply[6:6 + size]


def read(dev, key):
    identity = _identity(dev)
    profile = _profile(dev)
    config = _read(dev, 0, 6)
    raw = {"identity": identity, "profile": profile}
    for address in (0, 2, 4):
        raw[str(address)] = config[address:address + 2]
    for address in DPI_ADDRESSES[::2]:
        pair = _read(dev, address, 8)
        raw[str(address)], raw[str(address + 4)] = pair[:4], pair[4:]
    _assert_profile(dev, profile)
    rate, count, current = RATES_BY_CODE.get(config[0]), config[2], config[4]
    if (rate is None or not 1 <= count <= len(DPI_ADDRESSES) or current >= count
            or any(sum(raw[str(address)]) & 255 != 0x55 for address in (0, 2, 4))):
        raise SettingsError("VGN 回报率或 DPI 档位数据无效")
    stages = [_decode_dpi(raw[str(address)]) for address in DPI_ADDRESSES[:count]]
    rates = tuple(hz for hz in RATE_CODES if hz <= RATE_LIMITS[identity[2]])
    if rate not in rates:
        # EEPROM is shared between connections and may retain a higher configured rate.
        rates += (rate,)
    hint = ("50–42000 DPI · 步长 50" if identity[1] in MIDS_3950 else
            "50–26000 DPI · 步长 50 / 26100–36000 DPI · 步长 100")
    return DeviceSettings(key, "VGN Y2 Master", "mouse", rate, stages, current,
                          profile=profile[0], raw=raw, dpi_hint=hint, polling_rates=rates)


def _decode_dpi(data):
    x, y, flags, _ = data
    if sum(data) & 255 != 0x55:
        raise SettingsError("VGN DPI 档位校验失败")
    return (decode_dpi50(x, flags >> 2 & 3, flags & 3),
            decode_dpi50(y, flags >> 6, flags >> 4 & 3))


def _encode_dpi(pair, mid):
    is_3950 = mid in MIDS_3950
    maximum = 42000 if is_3950 else 36000

    def axis(value):
        if type(value) is not int or not 50 <= value <= maximum:
            raise SettingsError(f"VGN DPI 必须是 50–{maximum} 的整数")
        doubled = not is_3950 and value > 26000
        step = 100 if doubled else 50
        if value % step:
            raise SettingsError(f"当前 DPI 区间的步长为 {step}")
        raw = value // step - 1
        return raw & 255, (raw >> 8) << 2 | int(doubled)

    x, xflags = axis(pair[0])
    y, yflags = axis(pair[1])
    flags = xflags | yflags << 4
    return bytes([x, y, flags, (0x55 - x - y - flags) & 255])


def plan(before, values):
    if set(values) - {"polling_rate", "dpi_stages", "current_stage"}:
        raise SettingsError("未知鼠标设置项")
    rate = values.get("polling_rate", before.polling_rate)
    stages = values.get("dpi_stages", before.dpi_stages)
    current = values.get("current_stage", before.current_stage)
    if type(rate) is not int or rate not in before.polling_rates:
        raise SettingsError("当前连接方式不支持所选回报率")
    if not isinstance(stages, (tuple, list)) or not 1 <= len(stages) <= len(DPI_ADDRESSES):
        raise SettingsError("VGN DPI 档位数量必须为 1–8")
    if type(current) is not int or not 0 <= current < len(stages):
        raise SettingsError("请选择有效的当前 DPI 档位")
    changes = {}
    for index, pair in enumerate(stages):
        if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                or any(type(value) is not int for value in pair)):
            raise SettingsError("每档需要 X、Y 两个整数 DPI 数值")
        if index < len(before.dpi_stages) and tuple(pair) == before.dpi_stages[index]:
            continue
        address = DPI_ADDRESSES[index]
        data = _encode_dpi(pair, before.raw["identity"][1])
        if before.raw[str(address)] != data:
            changes[address] = data
    for address, value in ((0, RATE_CODES[rate]), (2, len(stages)), (4, current)):
        if before.raw[str(address)][0] != value:
            changes[address] = bytes([value, 0x55 - value])
    return changes


def _assert_profile(dev, expected):
    if _profile(dev) != expected:
        raise SettingsError("VGN 板载配置已切换，请重新读取")


def _check_target(dev, before):
    if _identity(dev) != before.raw["identity"]:
        raise SettingsError("VGN 鼠标或连接方式已变化，请重新读取")
    _assert_profile(dev, before.raw["profile"])


def _write(dev, before, changes, previous_count):
    for address, data in changes.items():
        if not isinstance(data, bytes) or len(data) != RECORD_SIZES.get(address):
            raise SettingsError("拒绝写入允许范围外的 VGN 配置")
    _check_target(dev, before)
    # Write stage data first. When shrinking, select the new active slot before reducing count.
    shrinking = 2 in changes and changes[2][0] < previous_count
    order = (*DPI_ADDRESSES, 4, 2, 0) if shrinking else (*DPI_ADDRESSES, 2, 4, 0)
    for address in order:
        if address not in changes:
            continue
        _assert_profile(dev, before.raw["profile"])
        data = changes[address]
        request = _frame(7, address, data)
        dev.exchange(request, lambda r: len(r) == 17 and r[:3] == b"\x08\x07\0"
                     and r[3:6] == request[3:6] and sum(r) & 255 == 0x55,
                     timeout=.25, retries=1)
        if _read(dev, address, len(data)) != data:
            raise SettingsError(f"VGN 配置写后核对失败（地址 {address}）")


def write(dev, before, changes):
    _write(dev, before, changes, len(before.dpi_stages))


def restore(dev, before):
    _check_target(dev, before)
    current = {address: _read(dev, address, size) for address, size in RECORD_SIZES.items()}
    changes = {address: before.raw[str(address)] for address, data in current.items()
               if before.raw[str(address)] != data}
    _write(dev, before, changes, current[2][0])
