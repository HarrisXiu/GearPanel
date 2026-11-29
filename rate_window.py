# -*- coding: utf-8 -*-
"""与主面板共用 CanvasUI 控件的回报率测试弹窗。"""
import ctypes as ct
from ctypes import wintypes as wt
import time

import aa
from canvas_ui import (CanvasUI, BG, CARD, CARD_BORDER, SURF, SURF_BORDER,
                       TEXT, MUTED, DIM, ACCENT, ACCENT_HI, UI)
from mouse_rate import RawMouse, RateStats
from i18n import device_name, diagnostic, tr


class RateWindow(CanvasUI):
    def __init__(self, parent, reading):
        import tkinter as tk
        from tkinter import font as tkfont
        from panel import _dark_titlebar, _glyph_layers
        self.tk, self.reading = tk, reading
        self.glyph_layers = _glyph_layers
        self.stats = RateStats()
        self.closed = self.paused = False
        self.after_id = self.layout_job = None
        self.cache, self.used = {}, set()
        self.status_text = "等待鼠标移动"
        win = self.root = self.win = tk.Toplevel(parent)
        win.title(tr("鼠标回报率测试"))
        win.configure(bg=BG)
        win.transient(parent)
        self.sc = max(1.0, parent.winfo_fpixels("1i") / 96)
        S = self.S
        width, height = S(784), S(560)
        x = max(0, min(parent.winfo_rootx() + S(36), win.winfo_screenwidth() - width))
        y = max(0, min(parent.winfo_rooty() + S(36), win.winfo_screenheight() - height - S(60)))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.minsize(S(660), S(500))
        win.protocol("WM_DELETE_WINDOW", self.close)
        _dark_titlebar(win)
        families = set(tkfont.families(win))
        num = next((f for f in ("Segoe UI Variable Display", "Segoe UI") if f in families), UI)
        def F(family, size, weight="normal"):
            return tkfont.Font(root=win, family=family, size=size, weight=weight)
        self.f_title = F(UI, 19, "bold")
        self.f_small = F(UI, 9)
        self.f_body = F(UI, 10)
        self.f_btn = F(UI, 10, "bold")
        self.f_word = F(UI, 14, "bold")
        self.f_num = F(num, 28, "bold")
        self.cv = tk.Canvas(win, bg=BG, highlightthickness=0, borderwidth=0)
        self.cv.pack(fill="both", expand=True)
        self.area = tk.Canvas(win, bg=BG, highlightthickness=0, borderwidth=0)
        self.area.bind("<Leave>", self.leave)
        win.bind("<Configure>", self.resize)
        win.update_idletasks()
        u = ct.WinDLL("user32", use_last_error=True)
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        self.foreground = u.GetAncestor(win.winfo_id(), 2)
        self.raw = RawMouse(reading.key)
        self.raw.foreground = self.foreground
        self.draw()
        self.tick()

    def resize(self, event):
        if event.widget is not self.win or self.closed:
            return
        if self.layout_job:
            self.win.after_cancel(self.layout_job)
        self.layout_job = self.win.after(50, self.draw)

    def update_language(self):
        self.win.title(tr("鼠标回报率测试"))
        if self.layout_job:
            self.win.after_cancel(self.layout_job)
        self.draw()

    def draw(self):
        if self.closed:
            return
        self.layout_job = None
        S, cv = self.S, self.cv
        width, height = self.win.winfo_width(), self.win.winfo_height()
        if width < S(200):
            return
        self.used.clear()
        cv.delete("all")
        pad, gap = S(28), S(16)
        full = width - pad * 2
        cv.create_text(pad, S(43), anchor="w", text=tr("鼠标回报率测试"), fill=TEXT, font=self.f_title)
        sub = device_name(self.reading.name)
        if self.reading.polling_rate:
            sub += tr(" · 配置 {hz} Hz", hz=self.reading.polling_rate)
        cv.create_text(pad, S(73), anchor="w", text=sub, fill=MUTED, font=self.f_small)
        self.button("pause", width - pad - S(120), S(28), 120, 38,
                    tr("继续测试") if self.paused else tr("暂停测试"), BG, self.toggle_pause, primary=True)
        card_w = (full - gap * 2) // 3
        self.value_items = []
        descriptions = (tr("250 ms 滑动窗口峰值"), tr("最近 250 ms 的报告频率"), tr("有效滑动时间内的平均值"))
        for i, label in enumerate((tr("最高回报率"), tr("实时回报率"), tr("平均回报率"))):
            x, y, h = pad + i * (card_w + gap), S(104), S(116)
            cv.create_image(x, y, anchor="nw", image=self.rrect(card_w, h, S(18), CARD, BG, CARD_BORDER))
            cv.create_text(x + S(20), y + S(25), anchor="w", text=label, fill=MUTED, font=self.f_small)
            cx, cy = x + S(20), y + S(64)
            number = cv.create_text(cx, cy, anchor="w", text="0", fill=TEXT, font=self.f_num)
            unit = cv.create_text(cx + S(30), cy + S(7), anchor="w", text="Hz", fill=DIM, font=self.f_small)
            cv.create_text(x + S(20), y + S(97), anchor="w", text=descriptions[i], fill=DIM, font=self.f_small)
            self.value_items.append((number, unit, cx, cy))

        area_y, area_h = S(236), height - S(340)
        self.area.place(x=pad, y=area_y, width=full, height=area_h)
        self.area.delete("all")
        self.area.create_image(0, 0, anchor="nw", image=self.rrect(full, area_h, S(18), SURF, BG, SURF_BORDER))
        mid = area_h / 2
        d = S(48)
        badge = self.img(("mouse-rate-badge", d), lambda: aa.shape_rows(
            d, d, SURF,
            [(aa.mix(ACCENT, SURF, .16), lambda px, py: aa.sd_circle(px, py, d / 2, d / 2, d / 2 - .5))]
            + self.glyph_layers("mouse", d, ACCENT_HI)))
        self.area.create_image(full / 2, mid - S(30), image=badge)
        self.area.create_text(full / 2, mid + S(17), text=tr("在这里快速移动鼠标"), fill=TEXT, font=self.f_word)
        self.area.create_text(full / 2, mid + S(47), text=tr("仅统计当前鼠标 · 离开区域或切换窗口时停止采样"),
                              fill=MUTED, font=self.f_small)
        self.status_id = cv.create_text(pad, height - S(82), anchor="w", fill=MUTED, font=self.f_small)
        cv.create_text(pad, height - S(46), anchor="w", text=tr("持续快速画圈，观察回报率变化"), fill=MUTED, font=self.f_small)
        cv.create_text(pad, height - S(25), anchor="w", text=tr("Windows 原始输入 · 暂停或重置后可重新测试"), fill=DIM, font=self.f_small)
        self.button("reset", width - pad - S(104), height - S(63), 104, 38,
                    tr("重置统计"), BG, self.reset)
        self.update_values()
        self.cache = {key: value for key, value in self.cache.items() if key in self.used}

    def update_values(self):
        cv, S = self.cv, self.S
        values = (self.stats.peak, self.stats.current(time.perf_counter()), self.stats.average)
        for i, ((number, unit, x, y), value) in enumerate(zip(self.value_items, values)):
            text = f"{value:.0f}"
            cv.itemconfigure(number, text=text, fill=ACCENT_HI if i == 1 and value > 0 else TEXT)
            cv.coords(unit, x + self.f_num.measure(text) + S(7), y + S(7))
        cv.itemconfigure(self.status_id, text=diagnostic(self.status_text))

    def leave(self, _event=None):
        if hasattr(self, "raw"):
            self.raw.region = None
            self.raw.drain()
        self.stats.pause()

    def reset(self):
        self.raw.drain()
        self.stats.reset()
        self.status_text = "已重置 · 请在区域内持续快速画圈"
        self.update_values()

    def toggle_pause(self):
        self.paused = not self.paused
        self.leave()
        self.draw()

    def tick(self):
        if self.closed:
            return
        a, raw = self.area, self.raw
        x, y = a.winfo_rootx(), a.winfo_rooty()
        bounds = (x, y, x + a.winfo_width(), y + a.winfo_height())
        pointer = a.winfo_pointerxy()
        active = (not self.paused and self.win.state() == "normal"
                  and raw.user.GetForegroundWindow() == self.foreground
                  and bounds[0] <= pointer[0] < bounds[2] and bounds[1] <= pointer[1] < bounds[3])
        raw.region = bounds if active else None
        for stamp in raw.drain():
            self.stats.feed(stamp)
        if not active:
            self.stats.pause()
        rate = self.stats.current(time.perf_counter())
        if raw.error:
            status = raw.error
        elif self.paused:
            status = f"已暂停 · {self.stats.total:,} 份移动报告"
        elif not active:
            status = "请将当前鼠标移入滑动区域"
        elif not rate:
            status = "等待当前鼠标移动 · 请持续快速画圈"
        else:
            status = f"正在采样 · {self.stats.total:,} 份移动报告 · {self.stats.duration:.1f} 秒有效滑动"
        self.status_text = status
        self.update_values()
        self.after_id = self.win.after(100, self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.after_id:
            self.win.after_cancel(self.after_id)
        if self.layout_job:
            self.win.after_cancel(self.layout_job)
        self.raw.close()
        self.win.destroy()
