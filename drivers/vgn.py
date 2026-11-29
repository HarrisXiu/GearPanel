# -*- coding: utf-8 -*-
"""VGN / VXE 无线鼠标（VID 0x3554，Compx 方案）。

Y2 Master 接收器 3554:FB52 已实测；其它型号保持未验证状态。
与 ATK 同一套 Report ID 0x08 私有协议，先试协议 1 再试协议 2。
如果你的型号读不出来，用 `python main.py --sniff 3554:XXXX` 抓官方驱动的报文，
再把结果写进 devices.json（见 README）。
"""

from __future__ import annotations

from . import Driver, register
from . import _compx

VERIFIED_PROTO1_PIDS = {0xFB52}  # 只标记本机实际验证过的接收器


@register
class VgnDriver(Driver):
    brand = "VGN"
    kind = "mouse"
    verified = False
    vids = (0x3554,)

    def read(self, ifaces):
        name = f"VGN {ifaces[0].product}" if ifaces[0].product else "VGN 鼠标"
        key = self.key_of(ifaces)
        for proto in (_compx.proto1, _compx.proto2):
            r = proto(ifaces, self.brand, self.kind, key, name)
            if r is not None and r.ok:
                r.verified = (proto is _compx.proto1 and ifaces[0].pid in VERIFIED_PROTO1_PIDS)
                if r.verified:
                    r.source = r.source.replace(" · 未实测", "")
                return [r]
        r = _compx.proto1(ifaces, self.brand, self.kind, key, name) \
            or _compx.proto2(ifaces, self.brand, self.kind, key, name)
        if r is None:
            return [self.fail(ifaces, "没找到已知的厂商接口（FF02 / FF05）", name)]
        r.verified = (ifaces[0].pid in VERIFIED_PROTO1_PIDS
                      and r.source.startswith("厂商协议 1"))
        if r.verified:
            r.source = r.source.replace(" · 未实测", "")
        return [r]
