"""设置页的圆角弹出菜单，与主面板共用 CanvasUI 和字体。"""
import colorsys

import aa
from canvas_ui import CanvasUI, BG, CARD, CARD_BORDER, SURF, TEXT, MUTED, ACCENT, BTN, UI
from i18n import tr


class RoundedMenu(CanvasUI):
    def __init__(self, owner, bounds, choices, value, on_select):
        import tkinter as tk
        self.tk, self.sc = tk, owner.sc
        self.cache, self.used = {}, set()
        self.f_body, self.f_btn = owner.f_body, owner.f_btn
        self.choices, self.on_select = list(choices), on_select
        self.value = value
        self.selected = next((i for i, (key, _) in enumerate(self.choices) if key == value), 0)
        self.closed = False
        self.root = self.win = tk.Toplevel(owner.win)
        self.win.overrideredirect(True)
        self.win.transient(owner.win)
        transparent = "#010203"
        self.win.configure(bg=transparent)
        try:
            self.win.wm_attributes("-transparentcolor", transparent)
        except tk.TclError:
            transparent = BG
        x, y, width = bounds
        height = self.S(12 + 36 * len(self.choices))
        y = min(y, self.win.winfo_screenheight() - height - self.S(36))
        self.win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        self.cv = tk.Canvas(self.win, bg=transparent, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.width, self.height, self.transparent = width, height, transparent
        self.draw()
        self.win.bind("<Escape>", lambda _e: self.close())
        self.win.bind("<Up>", lambda _e: self.move(-1))
        self.win.bind("<Down>", lambda _e: self.move(1))
        self.win.bind("<Return>", lambda _e: self.choose(self.selected))
        self.win.bind("<Button-1>", self.outside)
        self.win.grab_set()
        self.win.focus_set()

    def draw(self):
        S, cv = self.S, self.cv
        self.used.clear()
        cv.delete("all")
        cv.create_image(0, 0, anchor="nw", image=self.rrect(
            self.width, self.height, S(12), CARD, self.transparent, CARD_BORDER))
        for i, (_value, label) in enumerate(self.choices):
            y, tag = S(6 + 36 * i), f"option-{i}"
            selected = i == self.selected
            cv.create_image(S(6), y, anchor="nw", tags=(tag,), image=self.rrect(
                self.width - S(12), S(34), S(8), BTN if selected else CARD, CARD))
            cv.create_text(S(18), y + S(17), anchor="w", text=label,
                           fill=TEXT, font=self.f_body, tags=(tag,))
            if self.choices[i][0] == self.value:
                cv.create_text(self.width - S(20), y + S(17), anchor="e",
                               text="✓", fill=ACCENT, font=self.f_btn, tags=(tag,))
            self.click(tag, lambda index=i: self.choose(index))
            cv.tag_bind(tag, "<Enter>", lambda _e, index=i: self.highlight(index))
        self.cache = {key: val for key, val in self.cache.items() if key in self.used}

    def highlight(self, index):
        if index != self.selected:
            self.selected = index
            self.draw()

    def move(self, delta):
        self.highlight((self.selected + delta) % len(self.choices))

    def choose(self, index):
        value = self.choices[index][0]
        self.close()
        self.on_select(value)

    def outside(self, event):
        if not (self.win.winfo_rootx() <= event.x_root < self.win.winfo_rootx() + self.width
                and self.win.winfo_rooty() <= event.y_root < self.win.winfo_rooty() + self.height):
            self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            self.win.grab_release()
            self.win.destroy()


class ColorPicker(CanvasUI):
    """同主题 HSV 颜色选择器；确认后才更新设置页的草稿。"""
    def __init__(self, owner, value, on_select):
        import tkinter as tk
        from panel import _dark_titlebar
        from window_chrome import WindowChrome
        self.tk, self.sc, self.on_select = tk, owner.sc, on_select
        self.f_body, self.f_btn, self.f_small = owner.f_body, owner.f_btn, owner.f_small
        self.f_title = owner.f_name
        self.cache, self.used = {}, set()
        self.closed = False
        self.root = self.win = tk.Toplevel(owner.win)
        self.win.title(tr("灯光颜色"))
        self.win.configure(bg=BG)
        self.win.overrideredirect(True)
        self.win.transient(owner.win)
        self.win.resizable(False, False)
        S = self.S
        w, h = S(368), S(442)
        x = max(0, min(owner.win.winfo_rootx() + (owner.win.winfo_width() - w) // 2,
                       self.win.winfo_screenwidth() - w))
        y = max(0, min(owner.win.winfo_rooty() + S(64), self.win.winfo_screenheight() - h - S(48)))
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.hue, self.saturation, self.value = colorsys.rgb_to_hsv(*(v / 255 for v in aa.rgb(value)))
        self.cv = tk.Canvas(self.win, bg=BG, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.chrome = WindowChrome(self, self.cv, drag_height=64)
        self.sv_hue, self.sv_image = None, None
        self.hue_image = self.gradient(S(320), S(18), hue_strip=True)
        self.draw()
        self.cv.bind("<Button-1>", self.pick)
        self.cv.bind("<B1-Motion>", self.pick)
        self.win.bind("<Escape>", lambda _e: self.close())
        self.win.bind("<Return>", lambda _e: self.confirm())
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        _dark_titlebar(self.win)
        self.win.grab_set()
        self.win.focus_set()

    def hex_value(self):
        return aa.hexc(tuple(round(v * 255) for v in colorsys.hsv_to_rgb(
            self.hue, self.saturation, self.value))).upper()

    def gradient(self, width, height, hue_strip=False):
        rows = []
        radius = self.S(9)
        for y in range(height):
            row = []
            for x in range(width):
                rgb = colorsys.hsv_to_rgb(x / max(1, width - 1), 1, 1) if hue_strip else colorsys.hsv_to_rgb(
                    self.hue, x / max(1, width - 1), 1 - y / max(1, height - 1))
                color = tuple(round(v * 255) for v in rgb)
                if (x < radius or x >= width - radius) and (y < radius or y >= height - radius):
                    alpha = aa.cov(aa.sd_rrect(x + .5, y + .5, width / 2, height / 2,
                                              width / 2, height / 2, radius))
                    color = aa.blend(color, aa.rgb(BG), alpha)
                row.append(aa.hexc(color))
            rows.append(row)
        return aa.photo(self.tk, self.win, rows)

    def draw(self):
        S, cv = self.S, self.cv
        self.used.clear()
        cv.delete("all")
        cv.create_text(S(24), S(30), anchor="w", text=tr("灯光颜色"), fill=TEXT, font=self.f_title)
        cv.create_text(S(24), S(54), anchor="w", text=tr("选择色相，再调整明暗与饱和度"), fill=MUTED, font=self.f_small)
        if self.sv_hue != self.hue:
            self.sv_image = self.gradient(S(320), S(190))
            self.sv_hue = self.hue
        cv.create_image(S(24), S(76), anchor="nw", image=self.sv_image)
        cv.create_image(S(24), S(284), anchor="nw", image=self.hue_image)
        # 白色轮廓配深色内描边，在任何颜色上都清晰可见。
        px, py = S(24) + self.saturation * S(320), S(76) + (1 - self.value) * S(190)
        for radius, color, line_width in ((S(7), BG, S(3)), (S(6), "#ffffff", S(2))):
            cv.create_oval(px - radius, py - radius, px + radius, py + radius,
                           outline=color, width=line_width)
        hx = S(24) + self.hue * S(320)
        cv.create_oval(hx - S(6), S(287), hx + S(6), S(299),
                       fill=TEXT, outline=BG, width=S(2))
        color = self.hex_value()
        cv.create_image(S(24), S(326), anchor="nw",
                        image=self.rrect(S(320), S(48), S(12), CARD, BG, CARD_BORDER))
        cv.create_image(S(34), S(336), anchor="nw",
                        image=self.rrect(S(34), S(28), S(8), color, CARD))
        cv.create_text(S(82), S(350), anchor="w", text=color, fill=TEXT, font=self.f_btn)
        self.button("cancel", S(132), S(390), 96, 36, tr("取消"), BG, self.close)
        self.button("confirm", S(240), S(390), 104, 36, tr("使用此颜色"), BG, self.confirm, primary=True)
        self.chrome.draw_close(cv, S(368))
        self.cache = {key: value for key, value in self.cache.items() if key in self.used}

    def pick(self, event):
        S = self.S
        if S(24) <= event.x <= S(344) and S(76) <= event.y <= S(266):
            self.saturation = min(1, max(0, (event.x - S(24)) / S(320)))
            self.value = 1 - min(1, max(0, (event.y - S(76)) / S(190)))
        elif S(24) <= event.x <= S(344) and S(276) <= event.y <= S(310):
            self.hue = min(1, max(0, (event.x - S(24)) / S(320)))
        else:
            return
        self.draw()

    def confirm(self):
        color = self.hex_value()
        self.close()
        self.on_select(color)

    def close(self):
        if not self.closed:
            self.closed = True
            self.chrome.dispose()
            self.win.grab_release()
            self.win.destroy()
