# -*- coding: utf-8 -*-
"""ATK 无线鼠标（VID 0x373B）。协议 2 已在参考资料里验证过；协议 1 作为后备。"""

from __future__ import annotations

from . import Driver, register
from . import _compx


# ATK HUB 3.2.29，static/filter-BRWy5Cag.js：GetMouseCIDMID=0x10，
# GetEEPROM=0x08；mr()/la() 的 PAW3950Ultra 编码。只查型号与配置，不写设置。
# 接收器可配不同传感器，必须按鼠标 CID/MID 选择解码，不能仅看接收器 PID。
F1_V2_MODELS = {
    (1, 7): ("ATK F1 V2 Extreme", True),
    (1, 8): ("ATK F1 V2 Ultimate", True),
    (1, 12): ("ATK F1 V2 Ultra Max", False),
    (1, 13): ("ATK F1 V2 Leviatan", True),
}
F1_V2_PIDS = {0x11D9, 0x11E3, 0x11E4, 0x11ED, 0x11F0}


def _read_f1_v2_settings(dev, reading):
    identity = _compx._query1(dev, 0x10)
    if identity is None:
        reading.mouse_error = "鼠标型号查询没有回复，无法确认 DPI 编码"
        return
    model = F1_V2_MODELS.get(tuple(identity[6:8]))
    if model is None:
        reading.mouse_error = "该接收器所连接鼠标的 DPI 编码尚未适配"
        return
    reading.name, ultra = model
    _compx._read_eeprom_settings(dev, reading, ultra=ultra)


@register
class AtkDriver(Driver):
    brand = "ATK"
    kind = "mouse"
    vids = (0x373B,)

    def read(self, ifaces):
        name = f"ATK {ifaces[0].product}" if ifaces[0].product else "ATK 鼠标"
        key = self.key_of(ifaces)

        def proto1():
            return _compx.proto1(
                ifaces, self.brand, self.kind, key, name,
                settings_reader=(_read_f1_v2_settings
                                 if ifaces[0].pid in F1_V2_PIDS else None))
        r = (_compx.proto2(ifaces, self.brand, self.kind, key, name)
             or proto1())
        if r is None:
            return [self.fail(ifaces, "没找到已知的厂商接口（FF05 / FF02）", name)]
        if not r.ok and r.verified:                      # 协议 2 失败再试协议 1
            alt = proto1()
            if alt is not None and alt.ok:
                return [alt]
        if (ifaces[0].pid == 0x11D9 and r.name == "ATK F1 V2 Ultimate"
                and r.ok and r.dpi is not None and r.polling_rate is not None):
            r.verified = True
            r.source = "厂商协议 1 (FF02, 17B) · ATK F1 V2 已实测"
        return [r]
