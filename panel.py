# -*- coding: utf-8 -*-
"""panel.py —— 面板：圆角 / 圆环 / 开关都是 aa.py 抗锯齿生成的贴图；拖动边框可改大小"""

from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
import traceback

import aa
import config
import core
import paths
import pointer_speed
from canvas_ui import (CanvasUI, BG, CARD, CARD_BORDER, CARD_BORDER_HI, SURF,
                       SURF_BORDER, TRACK, BTN, BTN_HI, TEXT, MUTED, DIM, AMBER,
                       ACCENT, ACCENT_HI, ACCENT_OFF, UI)
from i18n import current_language, device_name, diagnostic, set_language, tr

KIND_LABEL = {"keyboard": "键盘", "mouse": "鼠标", "headset": "耳机", "other": "设备"}
KIND_ORDER = {"keyboard": 0, "mouse": 1, "headset": 2, "other": 3}
INTERVAL_SHORT = {30: "30 秒", 60: "1 分", 120: "2 分", 300: "5 分", 600: "10 分",
                  1800: "30 分"}

# 版面（逻辑像素，实际会乘 DPI 缩放）
PAD, GAP, CW, CH = 28, 16, 372, 226
FW = CW * 2 + GAP                              # 默认内容区宽度（两列）
MIN_CW = 300                                   # 卡片最窄宽度：再窄就换成少一列
MAX_COLS = 3
MIN_FW = 592                                   # 内容区最窄宽度（设置栏一行要放得下）
SETTINGS_H = 180
RING, RING_LW, BADGE = 96, 10, 46


def level_hex(level) -> str:
    return config.rgb_hex(config.level_rgb(level))


def _glyph_layers(kind: str, D: float, col: str):
    """设备图标（画在直径 D 的圆形徽章里），返回 aa.shape_rows 的图层。"""
    c, lw = D / 2, max(1.6, D * .045)
    st, rr, seg = aa.stroke, aa.sd_rrect, aa.sd_segment
    if kind == "keyboard":
        L = [(col, lambda x, y: st(rr(x, y, c, c, .30 * D, .19 * D, .06 * D), lw))]
        for ky in (-.075, .015):
            for kx in (-.18, -.06, .06, .18):
                L.append((col, lambda x, y, kx=kx, ky=ky:
                          rr(x, y, c + kx * D, c + ky * D, .032 * D, .026 * D, .01 * D)))
        L.append((col, lambda x, y: seg(x, y, c - .1 * D, c + .1 * D,
                                        c + .1 * D, c + .1 * D) - lw / 2))
        return L
    if kind == "mouse":
        return [(col, lambda x, y: st(rr(x, y, c, c, .17 * D, .26 * D, .17 * D), lw)),
                (col, lambda x, y: seg(x, y, c, c - .26 * D, c, c - .07 * D) - lw / 2),
                (col, lambda x, y: seg(x, y, c - .17 * D, c - .07 * D,
                                       c + .17 * D, c - .07 * D) - lw / 2)]
    if kind == "headset":
        cy = c + .03 * D
        return [(col, lambda x, y: max(st(aa.sd_circle(x, y, c, cy, .22 * D), lw), y - cy)),
                (col, lambda x, y: rr(x, y, c - .22 * D, c + .12 * D, .055 * D, .1 * D, .04 * D)),
                (col, lambda x, y: rr(x, y, c + .22 * D, c + .12 * D, .055 * D, .1 * D, .04 * D))]
    return [(col, lambda x, y: st(rr(x, y, c - .03 * D, c, .24 * D, .14 * D, .04 * D), lw)),
            (col, lambda x, y: rr(x, y, c + .25 * D, c, .025 * D, .06 * D, .01 * D)),
            (col, lambda x, y: rr(x, y, c - .1 * D, c, .12 * D, .08 * D, .02 * D))]


def _enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _dark_titlebar(root) -> None:
    """Win10 1809+ / Win11：标题栏变深，和面板融为一体。"""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        r, g, b = aa.rgb(BG)
        t = aa.rgb(TEXT)
        for attr, val in ((20, 1), (35, (b << 16) | (g << 8) | r),
                          (36, (t[2] << 16) | (t[1] << 8) | t[0])):
            v = ctypes.c_int(val)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)
    except Exception:
        pass


HEAD_H = 104                                   # 顶栏高度
FOOT_H = SETTINGS_H + PAD - 4                  # 底栏高度（设置区 + 下边距）
THUMB, THUMB_HI = "#323946", "#4a5466"


class Panel(CanvasUI):
    """窗口分三块画布：顶栏（固定）/ 卡片区（可滚动）/ 设置栏（贴底）。
    拖动窗口边框时按新宽度重排：列数 1~3 自动切换，卡片跟着变宽变窄。"""

    def __init__(self):
        import tkinter as tk
        from tkinter import font as tkfont
        self.tk = tk
        _enable_dpi()
        self.root = tk.Tk()
        self.cfg = config.load()
        set_language(self.cfg["language"])
        self.root.title(tr("外设面板"))
        self.root.configure(bg=BG)
        self.root.resizable(True, True)
        try:
            self.root.iconbitmap(default=paths.resource(os.path.join("assets", "app.ico")))
        except Exception:
            pass
        self.sc = max(1.0, self.root.winfo_fpixels("1i") / 96)
        fams = set(tkfont.families(self.root))
        num = next((f for f in ("Segoe UI Variable Display", "Segoe UI") if f in fams), UI)

        def F(family, size, weight="normal"):
            return tkfont.Font(root=self.root, family=family, size=size, weight=weight)
        self.f_title, self.f_sub = F(UI, 19, "bold"), F(UI, 9)
        self.f_name, self.f_small = F(UI, 12, "bold"), F(UI, 9)
        self.f_word, self.f_body = F(UI, 11, "bold"), F(UI, 10)
        self.f_btn, self.f_seg = F(UI, 10, "bold"), F(UI, 9)
        self.f_num, self.f_pct = F(num, 24, "bold"), F(num, 11)
        self.f_num3 = F(num, 19, "bold")                 # 三位数（100）用小一号，别顶到圆环

        S = self.S
        opts = dict(bg=BG, highlightthickness=0, borderwidth=0)
        self.head = tk.Canvas(self.root, height=S(HEAD_H), **opts)
        self.foot = tk.Canvas(self.root, height=S(FOOT_H), **opts)
        self.body = tk.Canvas(self.root, yscrollincrement=S(24), **opts)
        self.head.pack(side="top", fill="x")
        self.foot.pack(side="bottom", fill="x")
        self.body.pack(side="top", fill="both", expand=True)
        self.cv = self.head                              # 控件函数画到"当前画布"上
        _dark_titlebar(self.root)

        self.init_pointer_speed()
        self.language_error = False
        self.state = {"busy": False, "auto": True, "boot": config.autostart_enabled(),
                      "tray": False, "scanned": False}
        self.readings: list = []
        self.rate_window = None
        self.rate_key = None
        self.settings_windows = {}
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.updated = ""
        self.cache: dict = {}
        self.used: set = set()
        self.size = (0, 0)               # 上次排版时的窗口尺寸
        self.relayout_job = None
        self.save_job = None
        self.overflow = False            # 卡片区内容是否超出（需要滚动）
        self.visible_h = 0
        self.drag = None
        # 没存过窗口大小时，扫描到设备后自动把窗口拉到刚好放下；用户拖过边框就不再自动改
        self.auto_size = not (self.cfg.get("window") or [])
        self.expect_size = None
        self.rings: dict = {}            # 设备 key -> 环形表状态（贴图 / 当前值 / 目标值 …）
        self.animating = False
        self.timer = None
        self.retry_job = None
        self.results: "queue.Queue" = queue.Queue()
        self.charge_minute = None
        self.charge_widths = {}

    # ---- 控件 ----------------------------------------------------------

    def toggle(self, tag, x, y, value, fn):
        S, cv = self.S, self.cv
        W, H = S(44), S(24)
        tc = ACCENT if value else TRACK
        track = self.rrect(W, H, H / 2, tc, SURF)
        d = H - S(6)
        knob = self.img(("knob", d, tc), lambda: aa.shape_rows(
            d, d, tc, [("#ffffff", lambda px, py: aa.sd_circle(px, py, d / 2, d / 2, d / 2 - .5))]))
        cv.create_image(x, y, anchor="nw", image=track, tags=(tag,))
        kx = x + W - S(3) - d if value else x + S(3)
        cv.create_image(kx, y + S(3), anchor="nw", image=knob, tags=(tag,))
        self.hover(tag)
        self.click(tag, lambda: fn(not value))

    def segmented(self, x, y, options, value, fn):
        S, cv = self.S, self.cv
        cw, H = S(54), S(32)
        W = cw * len(options) + S(6)
        cv.create_image(x, y, anchor="nw", image=self.rrect(W, H, S(10), TRACK, SURF))
        sel = self.rrect(cw - S(4), H - S(8), S(8), ACCENT, TRACK)
        for i, (val, label) in enumerate(options):
            tag = f"seg{val}"
            sx = x + S(3) + i * cw
            on = val == value
            if on:
                cv.create_image(sx + S(2), y + S(4), anchor="nw", image=sel)
            # 透明的点击区域，鼠标在字的间隙里也能点中
            cv.create_rectangle(sx, y, sx + cw, y + H, outline="", fill="", tags=(tag,))
            t = cv.create_text(sx + cw / 2, y + H / 2, text=label,
                               fill="#ffffff" if on else MUTED,
                               font=self.f_btn if on else self.f_seg, tags=(tag,))
            if on:
                for seq in ("<Button-1>", "<Enter>", "<Leave>"):
                    cv.tag_unbind(tag, seq)
                continue
            cv.tag_bind(tag, "<Enter>", lambda e, t=t: (
                cv.itemconfigure(t, fill=TEXT), cv.configure(cursor="hand2")))
            cv.tag_bind(tag, "<Leave>", lambda e, t=t: (
                cv.itemconfigure(t, fill=MUTED), cv.configure(cursor="")))
            self.click(tag, lambda v=val: fn(v))
        return W

    def init_pointer_speed(self):
        tk = self.tk
        self.speed_range = {"low": pointer_speed.MIN_PERCENT, "high": pointer_speed.MAX_PERCENT,
                            "step": pointer_speed.STEP_PERCENT}
        self.speed_hint = ("{low}%–{high}% · 每档 {step}%", self.speed_range)
        self.speed_color = MUTED
        try:
            percent = pointer_speed.get_percent()
        except OSError:
            percent = pointer_speed.DEFAULT_PERCENT
            self.speed_hint, self.speed_color = ("无法读取当前指针速度", {}), AMBER
        self.speed_value = tk.StringVar(master=self.foot, value=str(percent))
        self.speed_level = percent
        self.speed_slider = tk.Canvas(self.foot, bg=SURF, borderwidth=0,
                                      highlightthickness=0, cursor="hand2", takefocus=True)
        self.speed_slider.bind("<Button-1>", self.drag_pointer_slider)
        self.speed_slider.bind("<B1-Motion>", self.drag_pointer_slider)
        for event in ("<Configure>", "<FocusIn>", "<FocusOut>"):
            self.speed_slider.bind(event, self.draw_pointer_slider)
        for key, step in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
            self.speed_slider.bind(f"<{key}>", lambda _e, step=step: self.set_pointer_draft(
                self.speed_level + step * pointer_speed.STEP_PERCENT))
        self.speed_slider.bind("<Home>", lambda _e: self.set_pointer_draft(pointer_speed.MIN_PERCENT))
        self.speed_slider.bind("<End>", lambda _e: self.set_pointer_draft(pointer_speed.MAX_PERCENT))
        self.speed_entry = tk.Entry(
            self.foot, textvariable=self.speed_value, justify="right", font=self.f_btn,
            bg=BTN, fg=TEXT, insertbackground=TEXT, selectbackground=ACCENT,
            relief="flat", bd=0, highlightthickness=0,
        )
        self.speed_value.trace_add("write", self.sync_pointer_slider)
        self.speed_entry.bind("<FocusIn>", self.draw_pointer_field)
        self.speed_entry.bind("<FocusOut>", self.draw_pointer_field)
        for widget in (self.speed_slider, self.speed_entry):
            widget.bind("<Return>", self.apply_pointer_speed)
            widget.bind("<KP_Enter>", self.apply_pointer_speed)

    def draw_pointer_slider(self, _event=None):
        S, cv = self.S, self.speed_slider
        cv.delete("all")
        left, right = S(13), cv.winfo_width() - S(13)
        if right <= left:
            return
        middle = cv.winfo_height() / 2
        minimum, maximum = pointer_speed.MIN_PERCENT, pointer_speed.MAX_PERCENT
        thumb = left + (right - left) * (self.speed_level - minimum) / (maximum - minimum)
        cv.create_line(left, middle, right, middle, width=S(6), capstyle="round", fill=TRACK)
        cv.create_line(left, middle, thumb, middle, width=S(6), capstyle="round", fill=ACCENT)
        if cv.focus_get() is cv:
            halo = S(12)
            cv.create_oval(thumb - halo, middle - halo, thumb + halo, middle + halo,
                           fill=ACCENT_OFF, outline="")
        radius = S(8)
        cv.create_oval(thumb - radius, middle - radius, thumb + radius, middle + radius,
                       fill=TEXT, outline=ACCENT, width=S(2))

    def drag_pointer_slider(self, event):
        self.speed_slider.focus_set()
        inset = self.S(13)
        track_width = max(1, self.speed_slider.winfo_width() - 2 * inset)
        minimum, maximum = pointer_speed.MIN_PERCENT, pointer_speed.MAX_PERCENT
        step = pointer_speed.STEP_PERCENT
        index = round((event.x - inset) * ((maximum - minimum) // step) / track_width)
        return self.set_pointer_draft(minimum + index * step)

    def set_pointer_draft(self, percent):
        percent = max(pointer_speed.MIN_PERCENT, min(pointer_speed.MAX_PERCENT, percent))
        self.speed_value.set(str(percent))
        return "break"

    def sync_pointer_slider(self, *_args):
        try:
            percent = pointer_speed.parse_percent(self.speed_value.get())
        except ValueError:
            return
        if self.speed_level != percent:
            self.speed_level = percent
            self.draw_pointer_slider()

    def apply_pointer_speed(self, _event=None):
        try:
            percent = pointer_speed.parse_percent(self.speed_value.get())
            pointer_speed.set_percent(percent)
        except ValueError:
            self.speed_hint = ("请输入 {low}–{high} 之间、{step} 的倍数", self.speed_range)
            self.speed_color = AMBER
        except OSError:
            self.speed_hint, self.speed_color = ("Windows 未能保存指针速度，请重试", {}), AMBER
        else:
            self.speed_value.set(str(percent))
            self.speed_hint, self.speed_color = ("已应用 {percent}%", {"percent": percent}), ACCENT
        message, values = self.speed_hint
        self.foot.itemconfigure("pointer-speed-hint", text=tr(message, **values), fill=self.speed_color)
        return "break"


    # ---- 卡片 ----------------------------------------------------------
    def charge_label(self, r, width):
        if r.wired:
            return tr("有线直连")
        text = r.charge_text
        if self.f_small.measure(text) > width:
            prefix = tr("距上次充电结束 {elapsed}", elapsed="")
            if text.startswith(prefix):
                text = tr("充电后 {elapsed}", elapsed=text[len(prefix):])
        if self.f_small.measure(text) <= width:
            return text
        while text and self.f_small.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def card(self, i, x, y, W, r):
        S, cv = self.S, self.cv
        H = S(CH)
        tag = f"card{i}"
        n = self.rrect(W, H, S(18), CARD, BG, CARD_BORDER)
        hot = self.rrect(W, H, S(18), CARD, BG, CARD_BORDER_HI)
        bgi = cv.create_image(x, y, anchor="nw", image=n, tags=(tag,))
        self.hover(tag, bgi, n, hot, cursor="")

        ok = r.ok
        col = (ACCENT_HI if ok else MUTED) if r.wired else (level_hex(r.level) if ok else MUTED)
        # 设备徽章
        D = S(BADGE)
        badge = self.img(("badge", r.kind, col, D), lambda: aa.shape_rows(
            D, D, CARD,
            [(aa.mix(col, CARD, .15),
              lambda px, py: aa.sd_circle(px, py, D / 2, D / 2, D / 2 - .5))]
            + _glyph_layers(r.kind, D, col)))
        cv.create_image(x + S(20), y + S(20), anchor="nw", image=badge, tags=(tag,))
        # 名称 / 品牌
        tx = x + S(20) + D + S(14)
        ring_d = S(RING)
        maxw = W - (tx - x) - ring_d - S(36)
        name = r.name if r.key in self.cfg["names"] else device_name(r.name)
        if self.f_name.measure(name) > maxw:
            while name and self.f_name.measure(name + "…") > maxw:
                name = name[:-1]
            name += "…"
        cv.create_text(tx, y + S(33), anchor="w", text=name, fill=TEXT,
                       font=self.f_name, tags=(tag,))
        cv.create_text(tx, y + S(56), anchor="w", fill=MUTED, font=self.f_small,
                       text=f"{tr(r.brand)} · {tr(KIND_LABEL.get(r.kind, '设备'))}", tags=(tag,))

        # 状态词 + 标签
        lx, ly = x + S(20), y + S(98)
        if r.wired:
            if ok:
                word = tr("有线连接")
                cv.create_text(lx, ly, anchor="w", text=word, fill=col, font=self.f_word,
                               tags=(tag,))
                lx += self.f_word.measure(word) + S(12)
            if r.stale:
                lx = self.pill(lx, ly, tr("未响应"), AMBER, (tag,))
        else:
            if ok:
                word = (tr("电量充足") if r.level >= 60 else tr("电量中等") if r.level >= 30
                        else tr("电量偏低"))
                cv.create_text(lx, ly, anchor="w", text=word, fill=col, font=self.f_word,
                               tags=(tag,))
                lx += self.f_word.measure(word) + S(12)
            if r.charging:
                lx = self.pill(lx, ly, tr("⚡ 充电中"), level_hex(100), (tag,))
            if r.stale:
                lx = self.pill(lx, ly, tr("休眠中"), AMBER, (tag,))
        # 底部一行
        when = time.strftime("%H:%M", time.localtime(r.ts))
        if r.stale:
            foot = (tr("显示 {when} 的读数，请检查设备连接", when=when) if r.wired
                    else tr("显示 {when} 的读数，动一下设备即可刷新", when=when))
            fc = DIM
        elif not ok:
            foot, fc = diagnostic(r.error) or tr("读取失败"), AMBER
        else:
            foot, fc = tr("{when} 读取", when=when), DIM
            if r.note.startswith("设备原始电量"):
                foot = tr("{when} 读取 · 原始电量", when=when)
            elif r.note.startswith("官方电压曲线"):
                foot = tr("{when} 读取 · 电压估算", when=when)
        cv.create_text(x + S(20), y + S(127), anchor="w", text=foot, fill=fc,
                       font=self.f_small, width=W - ring_d - S(56), tags=(tag,))

        if r.kind == "mouse":
            dpi = str(r.dpi) if r.dpi is not None else tr("未读取 / 暂不支持")
            if r.dpi_y is not None and r.dpi_y != r.dpi:
                dpi += f" × {r.dpi_y}"
            cv.create_text(x + S(20), y + S(153), anchor="w",
                           text=f"DPI  {dpi}", fill=MUTED, font=self.f_small, tags=(tag,))
            rate = f"{r.polling_rate} Hz" if r.polling_rate else tr("未读取")
            cv.create_text(x + S(20), y + S(177), anchor="w",
                           text=f"{tr('配置回报率')}  {rate}", fill=DIM, font=self.f_small, tags=(tag,))
            button_tag = f"rate-test-{i}"
            cv.create_text(x + W - S(20), y + S(177), anchor="e", text=tr("回报率测试 →"),
                           fill=ACCENT_HI, font=self.f_small, tags=(tag, button_tag))
            cv.tag_bind(button_tag, "<Button-1>", lambda _e, r=r: self.open_rate(r))
            cv.tag_bind(button_tag, "<Enter>", lambda _e: cv.configure(cursor="hand2"))
            cv.tag_bind(button_tag, "<Leave>", lambda _e: cv.configure(cursor=""))

        if r.kind == "keyboard" and r.wired:
            if r.polling_rate is not None:
                cv.create_text(x + S(20), y + S(153), anchor="w",
                               text=f"{tr('配置回报率')}  {r.polling_rate} Hz", fill=MUTED,
                               font=self.f_small, tags=(tag,))
            if r.sleep_minutes is not None:
                sleep = (tr("永不休眠") if r.sleep_minutes == 0
                         else tr("{minutes} 分钟", minutes=r.sleep_minutes))
                cv.create_text(x + S(20), y + S(177), anchor="w",
                               text=f"{tr('睡眠时间')}  {sleep}", fill=DIM,
                               font=self.f_small, tags=(tag,))
        elif r.kind == "keyboard" and r.polling_rate is not None:
            cv.create_text(x + S(20), y + S(153), anchor="w",
                           text=f"{tr('2.4G 配置回报率')}  {r.polling_rate} Hz", fill=MUTED,
                           font=self.f_small, tags=(tag,))
            if r.wired_polling_rate is not None:
                cv.create_text(x + S(20), y + S(177), anchor="w",
                               text=f"{tr('有线配置回报率')}  {r.wired_polling_rate} Hz", fill=DIM,
                               font=self.f_small, tags=(tag,))
        from device_settings import supports
        has_settings = supports(r.key) and (r.brand != "罗技" or r.kind == "mouse")
        settings_text = tr("设备设置 →")
        charge_width = W - S(40)
        if has_settings:
            charge_width -= self.f_small.measure(settings_text) + S(16)
        self.charge_widths[i] = charge_width
        cv.create_text(x + S(20), y + S(207), anchor="w",
                       text=self.charge_label(r, charge_width),
                       fill=DIM, font=self.f_small, tags=(tag, f"charge-clock-{i}"))
        if has_settings:
            settings_tag = f"settings-{i}"
            cv.create_text(x + W - S(20), y + S(207), anchor="e", text=settings_text,
                           fill=ACCENT_HI, font=self.f_small, tags=(tag, settings_tag))
            cv.tag_bind(settings_tag, "<Button-1>", lambda _e, r=r: self.open_settings(r))
            cv.tag_bind(settings_tag, "<Enter>", lambda _e: cv.configure(cursor="hand2"))
            cv.tag_bind(settings_tag, "<Leave>", lambda _e: cv.configure(cursor=""))

        # 环形电量表 / 有线标识环
        raster = self.cache.get(("raster", ring_d))
        if raster is None:
            raster = self.cache[("raster", ring_d)] = aa.Ring(ring_d, S(RING_LW), TRACK, CARD)
        rx, ry = x + W - S(22) - ring_d, y + (H - ring_d) / 2
        cx, cy = rx + ring_d / 2, ry + ring_d / 2
        if r.wired:
            wired_ring = self.img(("wired-ring", ring_d, ok, col),
                                  lambda: raster.rows(1.0 if ok else 0.0, col))
            cv.create_image(rx, ry, anchor="nw", image=wired_ring, tags=(tag,))
            cv.create_text(cx, cy, text="USB" if ok else "--",
                           fill=TEXT if ok else MUTED, font=self.f_num3, tags=(tag,))
            return
        ent = self.rings.get(r.key)
        if ent is None:
            ent = self.rings[r.key] = {
                "img": aa.photo(self.tk, self.root, raster.rows(0, col)), "cur": 0.0}
        ent.update(target=float(r.level) if ok else 0.0, col=col, raster=raster, ok=ok,
                   dirty=True, cv=cv)
        cv.create_image(rx, ry, anchor="nw", image=ent["img"], tags=(tag,))
        label = str(r.level) if ok else "--"
        fnum = self.f_num3 if len(label) >= 3 else self.f_num
        nw, pw = fnum.measure(label), self.f_pct.measure("%") if ok else 0
        right = cx + (nw - pw) / 2 if ok else cx + nw / 2
        ent["item"] = cv.create_text(right, cy, anchor="e",
                                     text=str(int(round(ent["cur"]))) if ok else "--",
                                     fill=TEXT if ok else MUTED, font=fnum, tags=(tag,))
        if ok:
            cv.create_text(right + S(2), cy + S(5), anchor="w", text="%", fill=MUTED,
                           font=self.f_pct, tags=(tag,))

    def animate(self):
        moving = False
        for ent in self.rings.values():
            cur, target = ent["cur"], ent["target"]
            if abs(target - cur) < 0.3:
                cur = target
            else:
                cur += (target - cur) * 0.2
                moving = True
            if cur != ent["cur"] or ent.get("dirty"):
                ent["cur"], ent["dirty"] = cur, False
                aa.put(ent["img"], ent["raster"].rows(cur / 100, ent["col"]))
                if ent["ok"]:
                    ent["cv"].itemconfigure(ent["item"], text=str(int(round(cur))))
        self.animating = moving
        if moving:
            self.root.after(16, self.animate)

    # ---- 版面 ----------------------------------------------------------
    def grid(self, avail: int, n: int) -> tuple[int, int]:
        """按可用宽度决定列数和卡片宽度。"""
        S = self.S
        cols = max(1, min(MAX_COLS, n or 1, (avail + S(GAP)) // (S(MIN_CW) + S(GAP))))
        return cols, (avail - (cols - 1) * S(GAP)) // cols

    def cards_height(self, width: int) -> int:
        """给定窗口宽度时，卡片区内容的总高度。"""
        S = self.S
        full = max(S(MIN_FW), width - 2 * S(PAD))
        cols, _ = self.grid(full, len(self.readings))
        rows = max(1, -(-len(self.readings) // cols))
        return rows * (S(CH) + S(GAP))

    def max_height(self) -> int:
        return self.root.winfo_screenheight() - self.S(80)

    def layout(self):
        S = self.S
        self.used = set()
        width, height = self.root.winfo_width(), self.root.winfo_height()
        if width <= 1:                                  # 窗口还没显示出来
            width, height = self.initial_size()
        self.size = (width, height)
        x0 = S(PAD)
        full = max(S(MIN_FW), width - 2 * x0)
        self.draw_head(x0, full)
        self.draw_body(x0, full, width, height)
        self.draw_foot(x0, full)
        # 最小尺寸：设置栏放得下、至少露出一行卡片（更多的卡片可以滚动查看）
        self.root.minsize(S(MIN_FW) + 2 * x0, S(HEAD_H) + S(FOOT_H) + S(CH) + S(GAP))
        for k in [k for k in self.cache if k[0] == "rr" and k not in self.used]:
            del self.cache[k]                           # 旧尺寸的圆角图不再需要
        if not self.animating:
            self.animating = True
            self.root.after(16, self.animate)

    def draw_head(self, x0, full):
        S = self.S
        cv = self.cv = self.head
        cv.delete("all")
        cv.create_text(x0, S(44), anchor="w", text=tr("外设面板"), fill=TEXT,
                       font=self.f_title)
        if not self.state["scanned"]:
            sub = tr("正在扫描设备…")
        else:
            n = len(self.readings)
            sub = ((tr("{n} 台设备 · ", n=n) if n else "")
                   + tr("{when} 更新", when=self.updated))
            if not self.state["auto"]:
                sub += tr(" · 自动刷新已关闭")
        cv.create_text(x0, S(72), anchor="w", text=sub, fill=MUTED, font=self.f_sub)
        busy = self.state["busy"]
        self.button("refresh", x0 + full - S(124), S(30), 124, 38,
                    tr("读取中…") if busy else tr("↻  立即刷新"), BG, self.refresh,
                    primary=True, enabled=not busy)
        self.button("language", x0 + full - S(230), S(30), 94, 38,
                    "中文" if current_language() == "en" else "English",
                    BG, self.change_language)
        cv.create_text(x0 + full - S(183), S(77), text=tr("语言"), fill=MUTED, font=self.f_small)
        if self.language_error:
            cv.create_text(x0 + full - S(124), S(91), anchor="e",
                           text=tr("无法保存语言设置"), fill=AMBER, font=self.f_small)

    def draw_body(self, x0, full, width, height):
        S = self.S
        cv = self.cv = self.body
        first = cv.yview()[0] if self.overflow else 0.0   # 重排后保持滚动位置
        cv.delete("all")
        self.charge_widths.clear()
        rs = self.readings
        cols, cw = self.grid(full, len(rs))
        if not rs:
            cv.create_image(x0, 0, anchor="nw",
                            image=self.rrect(full, S(CH), S(18), BG, BG, CARD_BORDER))
            mid = S(CH) / 2
            if self.state["scanned"]:
                cv.create_text(x0 + full / 2, mid - S(12), text=tr("没有检测到设备"),
                               fill=TEXT, font=self.f_word)
                cv.create_text(x0 + full / 2, mid + S(14), fill=DIM,
                               text=tr("插上 2.4G 接收器后会自动出现"), font=self.f_small)
            else:
                cv.create_text(x0 + full / 2, mid, text=tr("正在扫描设备…"),
                               fill=MUTED, font=self.f_body)
        for i, r in enumerate(rs):
            self.card(i, x0 + (i % cols) * (cw + S(GAP)),
                      (i // cols) * (S(CH) + S(GAP)), cw, r)
        alive = {r.key for r in rs}
        for k in [k for k in self.rings if k not in alive]:
            del self.rings[k]

        content = self.cards_height(width)
        self.visible_h = max(1, height - S(HEAD_H) - S(FOOT_H))
        self.overflow = content > self.visible_h + 1
        cv.configure(scrollregion=(0, 0, width, max(content, self.visible_h)))
        cv.yview_moveto(first if self.overflow else 0.0)
        self.draw_thumb()

    def draw_foot(self, x0, full):
        S = self.S
        cv = self.cv = self.foot
        cv.delete("all")
        sh = S(SETTINGS_H)
        cv.create_image(x0, 0, anchor="nw",
                        image=self.rrect(full, sh, S(16), SURF, BG, SURF_BORDER))
        r1, r2 = S(32), S(84)
        cv.create_text(x0 + S(20), r1, anchor="w", text=tr("刷新间隔"), fill=TEXT,
                       font=self.f_body)
        self.segmented(x0 + S(98), r1 - S(16),
                       [(s, tr(INTERVAL_SHORT[s])) for s, _ in config.INTERVALS],
                       self.cfg["interval"], self.on_interval)
        tw = S(44)
        self.toggle("tg_auto", x0 + full - S(20) - tw, r1 - S(12), self.state["auto"],
                    self.on_auto)
        cv.create_text(x0 + full - S(32) - tw, r1, anchor="e", text=tr("自动刷新"),
                       fill=TEXT, font=self.f_body)
        cv.create_line(x0 + S(20), S(58), x0 + full - S(20), S(58), fill=SURF_BORDER)
        self.toggle("tg_boot", x0 + S(20), r2 - S(12), self.state["boot"], self.on_boot)
        lab = tr("开机自启")
        cv.create_text(x0 + S(20) + tw + S(12), r2, anchor="w", text=lab, fill=TEXT,
                       font=self.f_body)
        cv.create_text(x0 + S(20) + tw + S(24) + self.f_body.measure(lab), r2,
                       anchor="w", text=tr("任务管理器「启动」可见"), fill=DIM,
                       font=self.f_small)
        self.button("tray", x0 + full - S(20) - S(108), r2 - S(17), 108, 34,
                    tr("退出托盘") if self.state["tray"] else tr("启动托盘"), SURF,
                    self.on_tray)
        self.draw_pointer_speed(x0, full)

    def draw_pointer_speed(self, x0, full):
        S, cv = self.S, self.foot
        right = x0 + full
        cv.create_line(x0 + S(20), S(110), right - S(20), S(110), fill=SURF_BORDER)
        cv.create_text(x0 + S(20), S(135), anchor="w", text=tr("Windows 指针速度"),
                       fill=TEXT, font=self.f_btn)
        cv.create_text(x0 + S(20), S(157), anchor="w", text=tr("影响所有鼠标"),
                       fill=MUTED, font=self.f_small)
        slider_x = x0 + S(178)
        field_x = right - S(224)
        self.speed_slider.place(x=slider_x, y=S(122), width=field_x - S(14) - slider_x,
                                height=S(30))
        message, values = self.speed_hint
        cv.create_text(slider_x + S(10), S(159), anchor="w", text=tr(message, **values),
                       fill=self.speed_color, font=self.f_small, tags=("pointer-speed-hint",))
        cv.create_image(field_x, S(124), anchor="nw", tags=("pointer-speed-field",))
        self.draw_pointer_field()
        self.speed_entry.place(x=field_x + S(9), y=S(129), width=S(45), height=S(24))
        cv.create_text(field_x + S(62), S(141), anchor="w", text="%", fill=MUTED, font=self.f_body)
        self.button("apply-pointer-speed", right - S(128), S(124), 108, 34, tr("应用速度"),
                    SURF, self.apply_pointer_speed, primary=True)

    def draw_pointer_field(self, _event=None):
        S = self.S
        border = ACCENT if self.speed_entry.focus_get() is self.speed_entry else SURF_BORDER
        self.foot.itemconfigure("pointer-speed-field", image=self.rrect(S(84), S(34), S(10),
                                                                        BTN, SURF, border))

    # ---- 滚动 ----------------------------------------------------------
    def draw_thumb(self, hot=False):
        """卡片区右侧的细滚动条（只在内容放不下时出现），可拖动。"""
        S, cv = self.S, self.body
        cv.delete("thumb")
        if not self.overflow:
            return
        top, bot = cv.yview()
        track = self.visible_h - S(GAP)
        oy = cv.canvasy(0)
        x = self.size[0] - S(PAD) / 2
        cv.create_line(x, oy + top * track + S(4), x, oy + bot * track - S(4),
                       width=S(6), capstyle="round", fill=THUMB_HI if hot else THUMB,
                       tags=("thumb",))
        cv.tag_bind("thumb", "<Enter>", lambda e: self.draw_thumb(True))
        cv.tag_bind("thumb", "<Leave>", lambda e: self.drag or self.draw_thumb(False))
        cv.tag_bind("thumb", "<Button-1>", lambda e: setattr(
            self, "drag", (e.y, cv.yview()[0])))
        cv.tag_bind("thumb", "<B1-Motion>", self.on_thumb_drag)
        cv.tag_bind("thumb", "<ButtonRelease-1>", lambda e: (
            setattr(self, "drag", None), self.draw_thumb(False)))

    def on_thumb_drag(self, e):
        if not self.drag:
            return
        y0, top0 = self.drag
        self.body.yview_moveto(top0 + (e.y - y0) / max(1, self.visible_h - self.S(GAP)))
        self.draw_thumb(True)

    def on_wheel(self, e):
        if e.widget.winfo_toplevel() == self.root and self.overflow:
            self.body.yview_scroll(int(-e.delta / 120) * 2, "units")
            self.draw_thumb()

    # ---- 窗口大小 ------------------------------------------------------
    def initial_size(self) -> tuple[int, int]:
        """上次的窗口大小（按逻辑像素存盘）；没有就用默认两列、一行卡片的大小。"""
        S = self.S
        saved = self.cfg.get("window") or []
        if len(saved) == 2:
            w, h = S(saved[0]), S(saved[1])
        else:
            w, h = S(FW + 2 * PAD), S(HEAD_H) + S(FOOT_H) + S(CH) + S(GAP)
        w = min(max(w, S(MIN_FW + 2 * PAD)), self.root.winfo_screenwidth())
        return w, min(max(h, S(HEAD_H + FOOT_H + CH + GAP)), self.max_height())

    def fit_height(self):
        """没被用户调过大小时：窗口高度刚好放下所有卡片（不超过屏幕）。"""
        if not self.auto_size:
            return
        w = self.root.winfo_width()
        want = min(self.S(HEAD_H) + self.S(FOOT_H) + self.cards_height(w),
                   self.max_height())
        if want != self.root.winfo_height():
            self.expect_size = (w, want)
            self.root.geometry(f"{w}x{want}")

    def on_resize(self, e):
        if e.widget is not self.root:
            return
        size = (self.root.winfo_width(), self.root.winfo_height())
        if size == self.size:
            return
        if size != self.expect_size:                    # 用户拖了边框 / 最大化
            self.auto_size = False
            if self.save_job:
                self.root.after_cancel(self.save_job)
            self.save_job = self.root.after(800, self.save_size)
        # 拖动边框时事件很密，停顿一下再重排，拖起来不卡
        if self.relayout_job:
            self.root.after_cancel(self.relayout_job)
        self.relayout_job = self.root.after(30, self.layout)

    def save_size(self):
        self.save_job = None
        w, h = self.size
        self.cfg["window"] = [round(w / self.sc), round(h / self.sc)]
        config.save(self.cfg, "window")

    # ---- 事件 ----------------------------------------------------------
    def open_rate(self, reading):
        from rate_window import RateWindow
        window = self.rate_window
        if window is not None and not window.closed:
            if self.rate_key == reading.key:
                window.win.deiconify()
                window.win.lift()
                window.win.focus_force()
                return
            window.close()
        self.rate_key = reading.key
        self.rate_window = RateWindow(self.root, reading)

    def close(self):
        for window in self.settings_windows.values():
            if not window.close():
                window.win.lift()
                return
        if self.rate_window is not None:
            self.rate_window.close()
        self.root.destroy()

    def open_settings(self, reading):
        from settings_window import SettingsWindow
        window = self.settings_windows.get(reading.key)
        if window is not None and not window.closed:
            window.win.deiconify()
            window.win.lift()
            window.win.focus_force()
            return
        self.settings_windows[reading.key] = SettingsWindow(self.root, reading, self.settings_applied)

    def settings_applied(self):
        if self.state["busy"]:
            self.root.after(200, self.settings_applied)
        else:
            self.refresh()

    def on_interval(self, v):
        self.cfg["interval"] = v
        config.save(self.cfg, "interval")
        self.reschedule()
        self.layout()
        self.refresh()

    def on_auto(self, v):
        self.state["auto"] = v
        self.reschedule()
        self.layout()

    def change_language(self):
        import tray
        previous = current_language()
        language = "zh-CN" if previous == "en" else "en"
        self.cfg["language"] = language
        self.language_error = not config.save(self.cfg, "language")
        if self.language_error:
            self.cfg["language"] = previous
        else:
            set_language(language)
            self.root.title(tr("外设面板"))
            for window in self.settings_windows.values():
                if not window.closed:
                    window.update_language()
            if self.rate_window is not None and not self.rate_window.closed:
                self.rate_window.update_language()
            tray.reload_config()
        self.layout()

    def on_boot(self, v):
        ok = config.set_autostart(v)
        self.state["boot"] = v if ok else config.autostart_enabled()
        self.layout()

    def on_tray(self):
        import tray
        if tray.is_running():
            tray.quit_running()
        else:
            tray.start_detached()
        self.root.after(1500, self.sync_tray)

    def sync_tray(self):
        import tray
        running = tray.is_running()
        if running != self.state["tray"]:
            self.state["tray"] = running
            self.layout()

    # ---- 刷新 ----------------------------------------------------------
    def worker(self):
        try:
            self.results.put(core.scan())
        except Exception:
            traceback.print_exc()
            self.results.put(core.ScanResult(errors=["扫描异常"]))

    def refresh(self):
        if self.state["busy"]:
            return
        self.state["busy"] = True
        self.layout()
        threading.Thread(target=self.worker, daemon=True).start()

    def apply(self, res):
        self.readings = sorted(config.visible(res.readings, self.cfg),
                               key=lambda r: (KIND_ORDER.get(r.kind, 9), r.name))
        self.updated = time.strftime("%H:%M:%S")
        self.state["busy"] = False
        self.state["scanned"] = True
        self.fit_height()
        self.layout()
        if self.retry_job:
            self.root.after_cancel(self.retry_job)
            self.retry_job = None
        if any(not r.ok for r in self.readings):
            # 有设备还没读到（比如雷柏鼠标要等它主动上报）：10 秒后补刷一次，不用等满一个周期
            self.retry_job = self.root.after(10_000, self.refresh)

    def reschedule(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.state["auto"]:
            self.timer = self.root.after(self.cfg["interval"] * 1000, self.tick)

    def tick(self):
        self.refresh()
        self.reschedule()

    def pump(self):                  # 后台线程只往队列放，界面更新都在主线程
        try:
            while True:
                self.apply(self.results.get_nowait())
        except queue.Empty:
            pass
        except Exception:
            traceback.print_exc()
            self.state["busy"] = False
        minute = int(time.time() // 60)
        if minute != self.charge_minute:
            self.charge_minute = minute
            for i, r in enumerate(self.readings):
                width = self.charge_widths.get(i, self.S(MIN_CW - 40))
                self.body.itemconfigure(f"charge-clock-{i}", text=self.charge_label(r, width))
        self.root.after(150, self.pump)

    def start(self) -> None:
        """设好窗口大小和事件，画第一帧（run() 和测试脚本共用）。"""
        w, h = self.initial_size()
        self.expect_size = (w, h)
        self.root.geometry(f"{w}x{h}")
        self.root.bind("<Configure>", self.on_resize)
        self.root.bind_all("<MouseWheel>", self.on_wheel)
        try:
            import tray
            self.state["tray"] = tray.is_running()
        except Exception:
            pass
        self.layout()

    def run(self) -> int:
        self.start()
        self.root.after(100, self.refresh)
        self.root.after(150, self.pump)
        self.reschedule()

        def tray_loop():
            self.sync_tray()
            self.root.after(2000, tray_loop)
        self.root.after(2000, tray_loop)
        self.root.mainloop()
        return 0


def run() -> int:
    return Panel().run()
