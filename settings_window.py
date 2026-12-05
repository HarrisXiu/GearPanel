"""设备设置：与主面板共用圆角、颜色、字体和 CanvasUI 控件。"""
import queue
import re
import threading

import aa
from canvas_ui import (CanvasUI, BG, CARD, CARD_BORDER, SURF, SURF_BORDER,
                       TRACK, BTN, TEXT, MUTED, DIM, ACCENT, ACCENT_HI, ACCENT_OFF, AMBER, UI)
from device_settings import read_settings, apply_settings, SettingsError
from settings_controls import RoundedMenu, ColorPicker
from window_chrome import WindowChrome
from i18n import device_name, diagnostic, tr


class SettingsWindow(CanvasUI):
    def __init__(self, parent, reading, on_applied):
        import tkinter as tk
        from tkinter import font as tkfont
        from panel import _dark_titlebar, _glyph_layers
        self.tk, self.reading, self.glyph_layers = tk, reading, _glyph_layers
        self.key, self.on_applied = reading.key, on_applied
        self.closed = self.busy = self.applying = False
        self.current = None
        self.results = queue.Queue()
        self.cache, self.used, self.entries = {}, set(), {}
        self.popup = None
        self.layout_job = None
        self.status_color = MUTED
        self.stage_vars = []
        self.win = self.root = tk.Toplevel(parent)
        self.separate_axes = tk.BooleanVar(master=self.win, value=False)
        self.status = tk.StringVar(master=self.win, value="正在读取设备设置…")
        self.win.title(self.window_title())
        self.win.configure(bg=BG)
        self.win.overrideredirect(True)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.sc = max(1.0, parent.winfo_fpixels("1i") / 96)
        S = self.S
        width = S(740)
        height = min(S(704 if reading.kind == "mouse" else 804), self.win.winfo_screenheight() - S(90))
        x = max(0, min(parent.winfo_rootx() + (parent.winfo_width() - width) // 2,
                       self.win.winfo_screenwidth() - width))
        y = max(0, min(parent.winfo_rooty() + S(20), self.win.winfo_screenheight() - height - S(48)))
        self.win.geometry(f"{width}x{height}+{x}+{y}")
        self.win.minsize(S(660), min(S(540), height))
        def F(size, weight="normal"):
            return tkfont.Font(root=self.win, family=UI, size=size, weight=weight)
        self.f_title, self.f_name = F(19, "bold"), F(12, "bold")
        self.f_word, self.f_btn = F(11, "bold"), F(10, "bold")
        self.f_body, self.f_small, self.f_sub = F(10), F(9), F(9)
        opts = dict(bg=BG, highlightthickness=0, borderwidth=0)
        self.head = tk.Canvas(self.win, height=S(104), **opts)
        self.foot = tk.Canvas(self.win, height=S(112), **opts)
        self.body = tk.Canvas(self.win, yscrollincrement=S(24), **opts)
        self.head.pack(side="top", fill="x")
        self.foot.pack(side="bottom", fill="x")
        self.body.pack(side="top", fill="both", expand=True)
        self.cv = self.head
        self.chrome = WindowChrome(self, self.head, minimum=(S(660), min(S(540), height)))
        self.body.configure(yscrollcommand=self.scroll_changed)
        self.win.bind("<Configure>", self.resize)
        self.win.bind("<MouseWheel>", self._wheel)
        self.body.bind("<B1-Motion>", self.drag_scroll)
        self.body.bind("<ButtonRelease-1>", lambda _e: setattr(self, "scroll_drag", None))
        self.scroll_drag = None
        self.status.trace_add("write", lambda *_args: self.queue_draw())
        _dark_titlebar(self.win)
        self.win.update_idletasks()
        self.draw()
        self.after_id = self.win.after(100, self.pump)
        self.reload()

    def resize(self, event):
        if event.widget == self.win:
            geometry = (event.x, event.y, event.width, event.height)
            if geometry != getattr(self, "last_window_geometry", None):
                self.last_window_geometry = geometry
                self.close_popup()
            size = (event.width, event.height)
            if size != getattr(self, "last_window_size", None):
                self.last_window_size = size
                self.queue_draw()

    def window_title(self):
        return f"{tr('设备设置')} · {device_name(self.reading.name)}"

    def update_language(self):
        self.close_popup()
        self.win.title(self.window_title())
        self.queue_draw()

    def queue_draw(self):
        if self.closed or self.layout_job is not None:
            return
        self.layout_job = self.win.after_idle(self.draw)

    def draw(self):
        if self.closed:
            return
        self.layout_job = None
        if self.win.winfo_width() < self.S(200):
            return
        self.used.clear()
        self.draw_head()
        self.draw_body()
        self.draw_footer()
        self.cache = {key: value for key, value in self.cache.items() if key in self.used}

    def text(self, x, y, value, font=None, color=TEXT, **kwargs):
        kwargs.setdefault("anchor", "w")
        return self.cv.create_text(x, y, text=value, fill=color,
                                   font=font or self.f_body, **kwargs)

    def card(self, x, y, w, h):
        self.cv.create_image(x, y, anchor="nw", image=self.rrect(w, h, self.S(18), CARD, BG, CARD_BORDER))

    def draw_head(self):
        self.cv = cv = self.head
        cv.delete("all")
        S, w = self.S, self.win.winfo_width()
        self.text(S(28), S(40), tr("设备设置"), self.f_title)
        kind = tr("鼠标") if self.reading.kind == "mouse" else tr("键盘")
        name = f"{device_name(self.reading.name)} · {kind}"
        while self.f_sub.measure(name) > w - S(130):
            name = name[:-2] + "…"
        self.text(S(28), S(72), name, self.f_sub, MUTED)
        d = S(46)
        badge = self.img(("settings-badge", self.reading.kind, d), lambda: aa.shape_rows(
            d, d, BG, [(aa.mix(ACCENT, BG, .16),
                       lambda x, y: aa.sd_circle(x, y, d / 2, d / 2, d / 2 - .5))]
            + self.glyph_layers(self.reading.kind, d, ACCENT_HI)))
        cv.create_image(w - S(28) - d, S(29), anchor="nw", image=badge)
        self.chrome.draw_close(cv, w)

    def choice_bar(self, tag, x, y, w, options, value, fn, bg=CARD):
        S, cv = self.S, self.cv
        h = S(36)
        cv.create_image(x, y, anchor="nw", image=self.rrect(w, h, S(10), SURF, bg))
        cell = (w - S(6)) / len(options)
        for index, (key, label) in enumerate(options):
            xx, item_tag = x + S(3) + index * cell, f"{tag}-{index}"
            selected = key == value
            fill = ACCENT if selected and not self.busy else ACCENT_OFF if selected else SURF
            cv.create_image(xx + S(1), y + S(3), anchor="nw", tags=(item_tag,),
                            image=self.rrect(round(cell - S(2)), h - S(6), S(8), fill, SURF))
            cv.create_text(xx + cell / 2, y + h / 2, text=label, tags=(item_tag,),
                           font=self.f_btn if selected else self.f_small,
                           fill="white" if selected and not self.busy else MUTED if self.busy else TEXT)
            self.hover(item_tag, cursor="" if self.busy else "hand2")
            if self.busy:
                cv.tag_unbind(item_tag, "<Button-1>")
            else:
                self.click(item_tag, lambda v=key: fn(v))

    def set_value(self, variable, value):
        if not self.busy:
            variable.set(value)
            self.queue_draw()

    def field(self, x, y, w, h, variable):
        S, cv = self.S, self.cv
        name = str(variable)
        self.visible_entries.add(name)
        entry = self.entries.get(name)
        if entry is None:
            entry = self.tk.Entry(cv, textvariable=variable, font=self.f_body,
                                  bg=SURF, fg=TEXT, insertbackground=TEXT, relief="flat",
                                  borderwidth=0, highlightthickness=0, selectbackground=ACCENT,
                                  selectforeground="white", disabledbackground=SURF,
                                  disabledforeground=MUTED, exportselection=False)
            self.entries[name] = entry
            entry.bind("<FocusIn>", lambda _e, widget=entry: self.field_focus(widget, True))
            entry.bind("<FocusOut>", lambda _e, widget=entry: self.field_focus(widget, False))
        entry.configure(state="disabled" if self.busy else "normal")
        normal = self.rrect(w, h, S(10), SURF, CARD, SURF_BORDER)
        hot = self.rrect(w, h, S(10), SURF, CARD, ACCENT)
        focused = self.win.focus_get() == entry
        border = cv.create_image(x, y, anchor="nw", image=hot if focused else normal)
        entry._border = (cv, border, normal, hot)
        cv.create_window(x + S(12), y + h / 2, anchor="w", window=entry,
                         width=max(S(24), w - S(24)), height=S(24))

    def field_focus(self, entry, focused):
        canvas, item, normal, hot = entry._border
        canvas.itemconfigure(item, image=hot if focused else normal)

    def draw_body(self):
        self.cv = cv = self.body
        focus = self.win.focus_get()
        cv.delete("all")
        self.visible_entries = set()
        S = self.S
        x, y, w = S(28), S(4), cv.winfo_width() - S(56)
        if w < S(200):
            return
        if self.current is None:
            self.card(x, y, w, S(184))
            self.text(x + S(24), y + S(40), tr("读取设备设置"), self.f_name)
            self.text(x + S(24), y + S(76), tr("正在读取…") if self.busy else tr("暂未读取到当前配置"), color=MUTED)
            hint = tr("请移动鼠标唤醒后，点击下方重新读取。") if self.reading.kind == "mouse" else tr("请确认键盘已连接，再点击下方重新读取。")
            self.text(x + S(24), y + S(112), hint, self.f_small, DIM)
            bottom = y + S(200)
        else:
            y = self.draw_rates(x, y, w) + S(16)
            if self.current.kind == "mouse":
                bottom = self.draw_mouse(x, y, w)
            else:
                if self.current.sleep_minutes is not None:
                    y = self.draw_sleep(x, y, w) + S(16)
                bottom = self.draw_lights(x, y, w)
        for name, entry in list(self.entries.items()):
            if name not in self.visible_entries:
                entry.destroy()
                del self.entries[name]
        cv.configure(scrollregion=(0, 0, cv.winfo_width(), bottom + S(12)))
        if focus in self.entries.values():
            focus.focus_set()
        self.draw_scrollbar()

    def draw_rates(self, x, y, w):
        S = self.S
        keyboard = self.current.kind == "keyboard"
        wired_only = keyboard and self.current.wired_only
        h = S(118 if wired_only else 166 if keyboard else 130)
        self.card(x, y, w, h)
        self.text(x + S(22), y + S(29), tr("有线回报率") if wired_only else tr("回报率"), self.f_name)
        self.text(x + w - S(22), y + S(29), tr("设备配置 · Hz"), self.f_small, MUTED, anchor="e")
        options = [(f"{hz} Hz", str(hz)) for hz in self.current.polling_rates]
        if wired_only:
            self.choice_bar("rate", x + S(20), y + S(58), w - S(40), options,
                            self.rate.get(), lambda value: self.set_value(self.rate, value))
        elif keyboard:
            for i, (label, variable) in enumerate(((tr("2.4G 无线"), self.rate), (tr("有线连接"), self.wired_rate))):
                yy = y + S(58 + i * 48)
                self.text(x + S(22), yy + S(18), label, color=MUTED)
                self.choice_bar(f"rate-{i}", x + S(164), yy, w - S(186), options,
                                variable.get(), lambda value, var=variable: self.set_value(var, value))
        else:
            self.choice_bar("rate", x + S(20), y + S(58), w - S(40), options,
                            self.rate.get(), lambda value: self.set_value(self.rate, value))
            self.text(x + S(22), y + S(111), tr("实际回报率可在主面板中单独测试"), self.f_small, DIM)
        return y + h

    def draw_sleep(self, x, y, w):
        S = self.S
        h = S(100)
        self.card(x, y, w, h)
        self.text(x + S(22), y + S(32), tr("睡眠时间"), self.f_name)
        self.text(x + S(22), y + S(60), tr("无操作后自动关闭键盘灯光"), self.f_small, MUTED)
        control_x, control_w = x + w - S(266), S(244)
        options = [(m, tr("永不休眠") if m == 0 else tr("{minutes} 分钟", minutes=m))
                   for m in self.current.sleep_options]
        self.dropdown("sleep-time", control_x, y + S(32), control_w, self.sleep_minutes, options)
        return y + h

    def draw_mouse(self, x, y, w):
        S, cv = self.S, self.cv
        count = len(self.stage_vars)
        h = S(190 + count * 50)
        self.card(x, y, w, h)
        self.text(x + S(22), y + S(29), tr("DPI 档位"), self.f_name)
        maximum = self.current.max_dpi_stages
        self.text(x + S(122), y + S(29), f"{count} / {maximum}", self.f_small, MUTED)
        if not self.current.fixed_dpi_stages:
            self.button("add-stage", x + w - S(136), y + S(16), 114, 34, tr("+ 新增档位"), CARD,
                        self.add_stage, enabled=not self.busy and count < maximum)
        self.text(x + S(22), y + S(56), tr("选择当前档位，自由输入 DPI 数值"), self.f_small, MUTED)
        self.text(x + S(22), y + S(88), tr("分别设置 X / Y 轴"), color=TEXT)
        self.text(x + w - S(78), y + S(88), tr("独立调节") if self.separate_axes.get() else tr("同步调整"),
                  self.f_small, MUTED, anchor="e")
        self.toggle("axes", x + w - S(66), y + S(76), self.separate_axes.get(),
                    self.set_axes, bg=CARD, enabled=not self.busy)
        cv.create_line(x + S(22), y + S(113), x + w - S(22), y + S(113), fill=CARD_BORDER)
        self.text(x + S(32), y + S(133), tr("当前 / 档位"), self.f_small, DIM)
        separate = self.separate_axes.get()
        input_x, input_w = x + S(146), w - S(246)
        self.text(input_x, y + S(133), "X DPI" if separate else tr("DPI · X/Y 同步"), self.f_small, DIM)
        if separate:
            self.text(input_x + (input_w + S(12)) / 2, y + S(133), "Y DPI", self.f_small, DIM)
        for i, (xv, yv) in enumerate(self.stage_vars):
            yy, selected, tag = y + S(148 + 50 * i), self.stage.get() == i, f"stage-{i}"
            row_fill = aa.mix(ACCENT, SURF, .10) if selected else SURF
            cv.create_image(x + S(20), yy, anchor="nw", image=self.rrect(w - S(40), S(42), S(11), row_fill, CARD))
            cv.create_rectangle(x + S(22), yy, input_x - S(10), yy + S(42), fill=row_fill,
                                outline="", tags=(tag,))
            cx, cy = x + S(37), yy + S(21)
            d = S(16)
            radio = self.img(("radio", d, selected, row_fill), lambda on=selected, bg=row_fill: aa.shape_rows(
                d, d, bg, [(ACCENT if on else DIM, lambda px, py: aa.stroke(aa.sd_circle(px, py, d / 2, d / 2, d / 2 - 1), 1.3))]
                + ([(ACCENT, lambda px, py: aa.sd_circle(px, py, d / 2, d / 2, d * .22))] if on else [])))
            cv.create_image(cx, cy, image=radio, tags=(tag,))
            self.text(x + S(53), cy, tr("档位 {stage:02d}", stage=i + 1), self.f_btn,
                      ACCENT_HI if selected else TEXT, tags=(tag,))
            self.hover(tag, cursor="hand2" if not self.busy else "")
            if not self.busy:
                self.click(tag, lambda index=i: self.set_value(self.stage, index))
            else:
                cv.tag_unbind(tag, "<Button-1>")
            if separate:
                fw = round((input_w - S(12)) / 2)
                self.field(input_x, yy + S(3), fw, S(36), xv)
                self.field(input_x + fw + S(12), yy + S(3), fw, S(36), yv)
            else:
                self.field(input_x, yy + S(3), input_w, S(36), xv)
            if not self.current.fixed_dpi_stages:
                self.button(f"delete-{i}", x + w - S(86), yy + S(5), 58, 32, tr("删除"), row_fill,
                            lambda index=i: self.remove_stage(index), enabled=not self.busy and count > 1)
        self.text(x + S(22), y + h - S(21), tr(self.current.dpi_hint), self.f_small, DIM)
        return y + h

    def dropdown(self, tag, x, y, w, variable, choices):
        S, cv = self.S, self.cv
        options = list(choices)
        current_val = variable.get()
        display = next((label for val, label in options if val == current_val), str(current_val))
        item = cv.create_image(x, y, anchor="nw", tags=(tag,), image=self.rrect(w, S(36), S(10), SURF, CARD, SURF_BORDER))
        self.text(x + S(13), y + S(18), display, color=MUTED if self.busy else TEXT, tags=(tag,))
        cv.create_line(x + w - S(23), y + S(15), x + w - S(18), y + S(20),
                       x + w - S(13), y + S(15), fill=MUTED, width=S(1.5), tags=(tag,))
        self.hover(tag, cursor="" if self.busy else "hand2")
        if not self.busy:
            def open_menu():
                self.close_popup()
                bounds = (cv.winfo_rootx() + int(x), cv.winfo_rooty() + int(y - cv.canvasy(0) + S(40)), int(w))
                self.popup = RoundedMenu(self, bounds, options,
                                         variable.get(), lambda value: self.set_value(variable, value))
            self.click(tag, open_menu)
        else:
            cv.tag_unbind(tag, "<Button-1>")

    def _light_modes(self):
        if self.current.light_modes:
            return self.current.light_modes
        from settings_cherry import LIGHT_MODES
        return LIGHT_MODES

    def draw_lights(self, x, y, w):
        modes = self._light_modes()
        has_dir = self.current.light_direction is not None
        S, cv = self.S, self.cv
        dy = S(50) if has_dir else 0
        h = S(446 if has_dir else 396)
        self.card(x, y, w, h)
        self.text(x + S(22), y + S(29), tr("键盘灯光"), self.f_name)
        self.text(x + S(22), y + S(56), tr("灯效、明暗与色彩"), self.f_small, MUTED)
        self.text(x + w - S(78), y + S(32), tr("已开启") if self.light_on.get() else tr("已关闭"), self.f_small, MUTED, anchor="e")
        self.toggle("light-on", x + w - S(66), y + S(20), self.light_on.get(),
                    lambda value: self.set_value(self.light_on, value), bg=CARD, enabled=not self.busy)
        control_x, control_w = x + w - S(266), S(244)
        self.text(x + S(22), y + S(94), tr("灯效模式"))
        self.dropdown("light-mode", control_x, y + S(76), control_w, self.mode,
                      [(code, tr(label)) for code, label in modes.items()])
        for i, (label, variable) in enumerate(((tr("亮度"), self.brightness), (tr("速度"), self.speed))):
            yy = y + S(130 + 50 * i)
            self.text(x + S(22), yy + S(18), label)
            self.choice_bar(f"light-step-{i}", control_x, yy, control_w,
                            [(value, str(value)) for value in range(5)], variable.get(),
                            lambda value, var=variable: self.set_value(var, value))
        if has_dir:
            yy_dir = y + S(230)
            self.text(x + S(22), yy_dir + S(18), tr("灯效方向"))
            self.choice_bar("light-dir", control_x, yy_dir, control_w,
                            [(0, tr("正向")), (1, tr("反向"))], self.light_direction.get(),
                            lambda value: self.set_value(self.light_direction, value))
        self.text(x + S(22), y + S(246) + dy, tr("灯光颜色"))
        color = self.color.get()
        valid_color = color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else MUTED
        cv.create_image(control_x - S(42), y + S(228) + dy, anchor="nw",
                        image=self.rrect(S(34), S(36), S(10), valid_color, CARD))
        self.field(control_x, y + S(228) + dy, S(142), S(36), self.color)
        self.button("custom-color", control_x + S(152), y + S(228) + dy, 92, 36, tr("更多颜色"), CARD,
                    self.choose_color, enabled=not self.busy)
        self.text(x + S(22), y + S(296) + dy, tr("常用颜色"), self.f_small, MUTED)
        palette = ("#FF74D9", "#5B8CFF", "#A78BFA", "#34D399", "#FBBF24", "#FF6B6B", "#FFFFFF")
        for i, value in enumerate(palette):
            xx, tag = x + w - S(266) + S(36 * i), f"color-{i}"
            selected = value.lower() == color.lower()
            cv.create_image(xx, y + S(280) + dy, anchor="nw", tags=(tag,),
                            image=self.rrect(S(28), S(30), S(9), value, CARD, TEXT if selected else None))
            if selected:
                cv.create_text(xx + S(14), y + S(295) + dy, text="✓", fill=BG, font=self.f_btn, tags=(tag,))
            self.hover(tag, cursor="" if self.busy else "hand2")
            if not self.busy:
                self.click(tag, lambda value=value: self.set_value(self.color, value))
            else:
                cv.tag_unbind(tag, "<Button-1>")
        cv.create_line(x + S(22), y + S(329) + dy, x + w - S(22), y + S(329) + dy, fill=CARD_BORDER)
        self.text(x + S(22), y + S(355) + dy, tr("多彩模式"))
        self.toggle("colorful", x + w - S(66), y + S(343) + dy, self.colorful.get(),
                    lambda value: self.set_value(self.colorful, value), bg=CARD, enabled=not self.busy)
        self.text(x + S(22), y + S(379) + dy, tr("颜色与速度的效果取决于所选灯效"), self.f_small, DIM)
        return y + h

    def draw_footer(self):
        self.cv = cv = self.foot
        S, w = self.S, self.win.winfo_width()
        cv.delete("all")
        status = diagnostic(self.status.get())
        item = self.text(S(48), S(23), status, self.f_small, self.status_color,
                         width=w - S(96), anchor="nw")
        box = cv.bbox(item)
        status_h = box[3] - box[1] if box else S(18)
        h = max(S(112), status_h + S(84))
        self.foot.configure(height=h)
        cv.create_image(S(28), S(6), anchor="nw", tags=("footer-bg",),
                        image=self.rrect(w - S(56), h - S(22), S(16), SURF, BG, SURF_BORDER))
        cv.tag_lower("footer-bg")
        self.button("reload", w - S(286), h - S(65), 112, 38, tr("重新读取"), SURF,
                    self.reload, enabled=not self.busy)
        self.button("apply", w - S(160), h - S(65), 112, 38,
                    tr("正在应用…") if self.applying else tr("应用设置"), SURF, self.apply,
                    primary=True, enabled=not self.busy and self.current is not None)
        self.text(S(48), h - S(45), tr("修改后点击应用"), self.f_small, DIM)
        self.chrome.draw_grip(cv, w, h)

    def scroll_changed(self, first, last):
        self.draw_scrollbar(float(first), float(last))

    def draw_scrollbar(self, first=None, last=None):
        cv, S = self.body, self.S
        cv.delete("scroll-thumb")
        if first is None:
            first, last = cv.yview()
        self.overflow = last - first < .999
        if not self.overflow:
            return
        region = cv.cget("scrollregion").split()
        total = float(region[3]) if region else 1
        # 放在可见区域的坐标系中，滚动时保持贴右边。
        top = cv.canvasy(0)
        x = cv.winfo_width() - S(13)
        height = cv.winfo_height()
        cv.create_line(x, top + first * height + S(4), x, top + last * height - S(4),
                       fill="#323946", width=S(6), capstyle="round", tags=("scroll-thumb",))
        cv.tag_bind("scroll-thumb", "<Button-1>", lambda e: setattr(self, "scroll_drag", (e.y, cv.yview()[0], total)))
        cv.tag_bind("scroll-thumb", "<Enter>", lambda _e: cv.configure(cursor="hand2"))
        cv.tag_bind("scroll-thumb", "<Leave>", lambda _e: cv.configure(cursor=""))

    def drag_scroll(self, event):
        if self.scroll_drag:
            y, first, total = self.scroll_drag
            self.body.yview_moveto(first + (event.y - y) / max(1, total))

    def _wheel(self, event):
        self.close_popup()
        if getattr(self, "overflow", False):
            self.body.yview_scroll(-int(event.delta / 120) * 2, "units")

    def draw_stages(self):
        self.queue_draw()

    def set_axes(self, value):
        self.separate_axes.set(value)
        self.toggle_axes()

    def render(self, settings):
        tk = self.tk
        self.close_popup()
        self.rate = tk.StringVar(master=self.win, value=f"{settings.polling_rate} Hz")
        if settings.kind == "mouse":
            if any(x != y for x, y in settings.dpi_stages):
                self.separate_axes.set(True)
            self.stage_vars = [self.stage_variables(x, y) for x, y in settings.dpi_stages]
            self.stage = tk.IntVar(master=self.win, value=settings.current_stage)
        else:
            self.wired_rate = tk.StringVar(master=self.win, value=f"{settings.wired_rate} Hz")
            light_on = settings.brightness > 0 if settings.light_on is None else settings.light_on
            self.light_on = tk.BooleanVar(master=self.win, value=light_on)
            self.mode = tk.IntVar(master=self.win, value=settings.light_mode)
            brightness_val = settings.brightness if settings.light_on is not None else (settings.brightness or 2)
            self.brightness = tk.IntVar(master=self.win, value=brightness_val)
            self.speed = tk.IntVar(master=self.win, value=settings.speed)
            if settings.light_direction is not None:
                self.light_direction = tk.IntVar(master=self.win, value=settings.light_direction)
            if settings.sleep_minutes is not None:
                self.sleep_minutes = tk.IntVar(master=self.win, value=settings.sleep_minutes)
            self.color = tk.StringVar(master=self.win, value=settings.color)
            self.colorful = tk.BooleanVar(master=self.win, value=settings.colorful)
        self.draw()
        self.body.yview_moveto(0)

    def stage_variables(self, x, y):
        xv = self.tk.StringVar(master=self.win, value=x)
        yv = self.tk.StringVar(master=self.win, value=y)
        xname, yname = str(xv), str(yv)
        def sync(*_args):
            if not self.separate_axes.get():
                self.win.tk.globalsetvar(yname, self.win.tk.globalgetvar(xname))
        xv.trace_add("write", sync)
        return xv, yv

    def toggle_axes(self):
        if not self.separate_axes.get():
            for x, y in self.stage_vars:
                y.set(x.get())
        self.draw_stages()

    def add_stage(self):
        if self.busy or self.current.fixed_dpi_stages:
            return
        if len(self.stage_vars) >= self.current.max_dpi_stages:
            self.status.set(f"最多支持 {self.current.max_dpi_stages} 个 DPI 档位")
            return
        x, y = self.stage_vars[-1]
        self.stage_vars.append(self.stage_variables(x.get(), y.get() if self.separate_axes.get() else x.get()))
        self.draw_stages()

    def remove_stage(self, index):
        if self.busy or self.current.fixed_dpi_stages or len(self.stage_vars) <= 1:
            return
        self.stage_vars.pop(index)
        selected = self.stage.get()
        self.stage.set(max(0, selected - 1) if selected >= index else selected)
        self.draw_stages()

    def choose_color(self):
        self.close_popup()
        initial = self.color.get() if re.fullmatch(r"#[0-9a-fA-F]{6}", self.color.get()) else "#FFFFFF"
        self.popup = ColorPicker(self, initial, lambda color: self.set_value(self.color, color))

    def values(self):
        values = {"polling_rate": int(self.rate.get().split()[0])}
        if self.current.kind == "mouse":
            separate = self.separate_axes.get()
            values.update(dpi_stages=[(int(x.get()), int(y.get() if separate else x.get()))
                                      for x, y in self.stage_vars],
                          current_stage=self.stage.get())
        elif self.current.wired_only:
            values.update(
                light_on=self.light_on.get(),
                light_mode=self.mode.get(),
                brightness=self.brightness.get(),
                speed=self.speed.get(),
                color=self.color.get(),
                colorful=self.colorful.get(),
            )
            if self.current.light_direction is not None:
                values["light_direction"] = self.light_direction.get()
            if self.current.sleep_minutes is not None:
                values["sleep_minutes"] = self.sleep_minutes.get()
        else:
            values.update(wired_rate=int(self.wired_rate.get().split()[0]),
                          light_mode=self.mode.get(),
                          brightness=self.brightness.get() if self.light_on.get() else 0,
                          speed=self.speed.get(), color=self.color.get(), colorful=self.colorful.get())
        return values

    def start_job(self, action, job):
        if self.busy:
            return
        self.close_popup()
        self.busy, self.applying = True, action == "apply"
        self.status_color = MUTED
        self.status.set("正在应用并核对设备设置…" if self.applying else "正在读取设备设置…")
        self.set_controls()
        def worker():
            try:
                self.results.put((action, job(), None))
            except Exception as exc:
                self.results.put((action, None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def set_controls(self):
        self.queue_draw()

    def reload(self):
        self.start_job("read", lambda: read_settings(self.key))

    def apply(self):
        if self.busy or self.current is None:
            return
        try:
            values = self.values()
            from device_settings import _handler
            _handler(self.key).plan(self.current, values)
        except (ValueError, StopIteration) as exc:
            self.status_color = AMBER
            self.status.set(str(exc) if isinstance(exc, SettingsError) else "请输入有效的整数 DPI 和设置值")
            return
        self.start_job("apply", lambda: apply_settings(self.key, values, self.current))

    def pump(self):
        if self.closed:
            return
        try:
            action, settings, error = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = self.applying = False
            if error:
                self.status_color = AMBER
                self.status.set(error)
            else:
                self.current = settings
                self.render(settings)
                self.status_color = ACCENT if action == "apply" else MUTED
                self.status.set("已应用，设备读回核对成功。" if action == "apply" else "已读取当前设置。")
                if action == "apply":
                    self.on_applied()
            self.set_controls()
        self.after_id = self.win.after(100, self.pump)

    def close_popup(self):
        if self.popup is not None and not self.popup.closed:
            self.popup.close()
        self.popup = None

    def close(self):
        if self.applying:
            self.status.set("正在完成设备写入与核对，请稍候。")
            return False
        if not self.closed:
            self.closed = True
            self.chrome.dispose()
            self.close_popup()
            self.win.after_cancel(self.after_id)
            if self.layout_job is not None:
                self.win.after_cancel(self.layout_job)
            self.win.destroy()
        return True
