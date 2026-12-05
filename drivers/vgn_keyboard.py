# -*- coding: utf-8 -*-
"""VGN 有线磁轴键盘（Sparklink V2 协议，0xFFB0:0x0001，65 字节）。

已实测：1CA6:0103（VGN Flash Extreme）。
同协议族未实测：1CA6:0104（VGN Neon He+）、1CA6:0105（VGN Neon75 Extreme）、
391D:2002（VGN Neon68 Extreme+）。绝不匹配 Bootloader 1CA6:0534。
"""

from __future__ import annotations

from device_settings import SettingsError
from hidraw import HidDevice, HidError
import settings_vgn_kbd
from . import Driver, Reading, register


@register
class VgnKeyboardDriver(Driver):
    brand = "VGN"
    kind = "keyboard"
    verified = False

    def match(self, ifaces) -> bool:
        if not ifaces or ifaces[0].vid_pid not in settings_vgn_kbd.MODELS:
            return False
        return any((i.usage_page, i.usage, i.input_len, i.output_len) ==
                   (settings_vgn_kbd.USAGE_PAGE, settings_vgn_kbd.USAGE,
                    settings_vgn_kbd.REPORT_LEN, settings_vgn_kbd.REPORT_LEN)
                   for i in ifaces)

    def read(self, ifaces):
        iface = next(
            i for i in ifaces
            if (i.usage_page, i.usage, i.input_len, i.output_len) ==
            (settings_vgn_kbd.USAGE_PAGE, settings_vgn_kbd.USAGE,
             settings_vgn_kbd.REPORT_LEN, settings_vgn_kbd.REPORT_LEN)
        )
        key = self.key_of(ifaces)
        verified = key in settings_vgn_kbd.VERIFIED_KEYS
        try:
            with HidDevice(iface) as dev:
                s = settings_vgn_kbd.read(dev, key)
        except (SettingsError, HidError) as exc:
            return [Reading(
                key=key,
                name=settings_vgn_kbd.MODELS[key],
                brand=self.brand,
                kind=self.kind,
                wired=True,
                source="VGN 磁轴键盘协议 (FFB0)",
                error=str(exc),
                verified=verified,
            )]
        fw = settings_vgn_kbd.firmware_version(s.raw["identity"])
        return [Reading(
            key=key,
            name=s.name,
            brand=self.brand,
            kind=self.kind,
            wired=True,
            polling_rate=s.polling_rate,
            sleep_minutes=s.sleep_minutes,
            source="VGN 磁轴键盘协议 (FFB0)",
            note=f"固件 {fw}" if fw else "",
            verified=verified,
        )]
