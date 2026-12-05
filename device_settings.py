"""当前实机的设置入口：读取、验证、备份、应用、读回核对。"""
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Optional
import uuid

from device_io import device_lock
from hidraw import enumerate_interfaces, HidDevice, HidError
from paths import ROOT


class SettingsError(ValueError):
    pass


@dataclass
class DeviceSettings:
    key: str
    name: str
    kind: str
    polling_rate: int
    dpi_stages: list[tuple[int, int]] = field(default_factory=list)
    current_stage: int = 0
    wired_rate: int = 0
    wired_only: bool = False
    light_mode: int = 3
    light_modes: dict[int, str] = field(default_factory=dict)
    light_on: Optional[bool] = None
    brightness: int = 0
    speed: int = 0
    light_direction: Optional[int] = None
    color: str = "#FFFFFF"
    colorful: bool = False
    sleep_minutes: Optional[int] = None
    sleep_options: tuple[int, ...] = ()
    profile: int = 0
    raw: dict = field(default_factory=dict, repr=False)
    max_dpi_stages: int = 8
    dpi_hint: str = "10–42000 DPI · 步长随区间为 10 / 50 / 100"
    polling_rates: tuple[int, ...] = (125, 250, 500, 1000, 2000, 4000, 8000)
    fixed_dpi_stages: bool = False


LOGITECH_KEYS = {f"046D:C54D#{slot}" for slot in range(1, 7)}

SUPPORTED = {
    "373B:11D9", "046A:01DB", "24AE:14A2", "24AE:46A2",
    "3554:FB52", "3554:FB53", "1CA6:0103", "1CA6:0104", "1CA6:0105", "391D:2002",
}


def supports(key):
    key = key.upper()
    return key in SUPPORTED or key in LOGITECH_KEYS


def _handler(key):
    if key in LOGITECH_KEYS:
        import settings_logitech
        return settings_logitech
    if key in {"3554:FB52", "3554:FB53"}:
        import settings_vgn
        return settings_vgn
    if key in {"1CA6:0103", "1CA6:0104", "1CA6:0105", "391D:2002"}:
        import settings_vgn_kbd
        return settings_vgn_kbd
    if key in {"24AE:14A2", "24AE:46A2"}:
        import settings_rapoo
        return settings_rapoo
    if key == "373B:11D9":
        import settings_atk
        return settings_atk
    if key == "046A:01DB":
        import settings_cherry
        return settings_cherry
    raise SettingsError("该设备暂不支持调节设置")


def _device_ids(key):
    vid, pid = key.partition("#")[0].split(":")
    return int(vid, 16), int(pid, 16)


def _interface(key, handler):
    vid, pid = _device_ids(key)
    found = [i for i in enumerate_interfaces()
             if (i.vid, i.pid, i.usage_page, i.output_len) ==
             (vid, pid, handler.USAGE_PAGE, handler.REPORT_LEN)]
    if hasattr(handler, "USAGE"):
        found = [i for i in found if i.usage == handler.USAGE]
    if len(found) != 1:
        raise SettingsError("设备未连接，或连接了多个同型号设备，无法唯一定位")
    return found[0]


def read_settings(key):
    key = key.upper()
    handler = _handler(key)
    vid, pid = _device_ids(key)
    with device_lock(vid, pid), _open_device(key, handler) as dev:
        return handler.read(dev, key)


def _open_device(key, handler):
    return getattr(handler, "open_device", HidDevice)(_interface(key, handler))


def backup(settings):
    folder = Path(ROOT) / "settings-backups"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    key = settings.key.replace(":", "-").replace("#", "-slot")
    path = folder / f"{key}-{stamp}-{uuid.uuid4().hex[:8]}.json"
    data = dict(version=1, key=settings.key, name=settings.name,
                raw={k: v.hex() for k, v in settings.raw.items()})
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    return path


def apply_settings(key, values, expected):
    key = key.upper()
    handler = _handler(key)
    if expected is None or expected.key != key:
        raise SettingsError("请先读取当前设备设置")
    # 编码与取值验证先完成；非法输入不会发出任何设备写入。
    handler.plan(expected, values)
    vid, pid = _device_ids(key)
    with device_lock(vid, pid), _open_device(key, handler) as dev:
        before = handler.read(dev, key)
        if before.raw != expected.raw:
            raise SettingsError("设备设置已发生变化，请重新读取后再应用")
        changes = handler.plan(before, values)
        if not changes:
            return before
        path = backup(before)  # 备份失败时停止，不更改设备。
        try:
            handler.write(dev, before, changes)
            after = handler.read(dev, key)
            if handler.plan(after, values):
                raise SettingsError("写后读取结果与目标设置不一致")
            return after
        except (OSError, ValueError) as exc:
            try:
                handler.restore(dev, before)
                restored = handler.read(dev, key)
                if restored.raw != before.raw:
                    raise SettingsError("恢复后配置不一致")
            except (OSError, ValueError) as restore_error:
                raise SettingsError(f"应用失败：{exc}；恢复失败：{restore_error}。备份：{path}") from exc
            raise SettingsError(f"应用失败：{exc}；已恢复原配置。备份：{path}") from exc
