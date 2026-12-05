"""设置页的圆角弹出菜单，与主面板共用 CanvasUI 和字体。"""
import colorsys
import ctypes
from ctypes import wintypes

import aa
from canvas_ui import CanvasUI, BG, CARD, CARD_BORDER, SURF, TEXT, MUTED, ACCENT, BTN, UI
from i18n import tr


def _attach_owner(win, owner_win):
    """将无标题栏弹出窗口挂到所属窗口上方，防止被 WindowChrome 所属弹窗盖住。"""
    try:
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user.GetAncestor.restype = wintypes.HWND
        set_owner = user.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user.SetWindowLongW
        set_owner.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_owner.restype = ctypes.c_void_p
        hwnd = user.GetAncestor(win.winfo_id(), 2)
        owner_hwnd = user.GetAncestor(owner_win.winfo_id(), 2)
        if hwnd and owner_hwnd:
            set_owner(hwnd, -8, owner_hwnd)
    except (OSError, AttributeError):
        pass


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
        self.scroll_drag = None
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
        S = self.S
        row_h = S(36)
        self.row_h = row_h
        self.content_h = max(row_h, row_h * len(self.choices))
        max_h = max(row_h + S(12), min(self.win.winfo_screenheight() - S(80), S(360)))
        height = min(self.content_h + S(12), max_h)
        self.overflow = self.content_h + S(12) > height
        y = max(S(16), min(y, self.win.winfo_screenheight() - height - S(36)))
        self.win.geometry(f"{width}x{height}+{max(0, x)}+{y}")
        self.cv = tk.Canvas(self.win, bg=transparent, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.width, self.height, self.transparent = width, height, transparent
        self.frame_img = aa.photo(self.tk, self.root, aa.rrect_rows(
            self.width, self.height, S(12), CARD, self.transparent, CARD_BORDER))
        self.cv.create_image(0, 0, anchor="nw", image=self.frame_img)
        list_w = max(S(40), self.width - S(12))
        list_h = max(row_h, self.height - S(12))
        self.list_cv = tk.Canvas(self.cv, bg=CARD, highlightthickness=0, borderwidth=0,
                                 yscrollincrement=row_h)
        self.cv.create_window(S(6), S(6), anchor="nw", window=self.list_cv,
                              width=list_w, height=list_h)
        self.list_w, self.list_h = list_w, list_h
        self.item_w = self.list_w - (S(10) if self.overflow else 0)
        self.bg_normal = aa.photo(self.tk, self.root, aa.rrect_rows(self.item_w, S(34), S(8), CARD, CARD))
        self.bg_hot = aa.photo(self.tk, self.root, aa.rrect_rows(self.item_w, S(34), S(8), BTN, CARD))
        self.row_bgs = []
        self.draw()
        self.list_cv.bind("<Motion>", self.on_motion)
        self.list_cv.bind("<Button-1>", self.on_press)
        self.list_cv.bind("<B1-Motion>", self.on_drag)
        self.list_cv.bind("<ButtonRelease-1>", lambda _e: setattr(self, "scroll_drag", None))
        self.list_cv.bind("<MouseWheel>", self.on_wheel)
        self.win.bind("<Escape>", lambda _e: self.close())
        self.win.bind("<Up>", lambda _e: self.move(-1))
        self.win.bind("<Down>", lambda _e: self.move(1))
        self.win.bind("<Return>", lambda _e: self.choose(self.selected))
        self.win.bind("<MouseWheel>", self.on_wheel)
        self.win.bind("<Button-1>", self.outside)
        self.win.update_idletasks()
        _attach_owner(self.win, owner.win)
        self.win.lift(owner.win)
        self.win.lift()
        self.ensure_visible(self.selected)
        self.win.grab_set()
        self.win.focus_force()

    def draw(self):
        S, cv = self.S, self.list_cv
        cv.delete("all")
        self.row_bgs = []
        for i, (_value, label) in enumerate(self.choices):
            y, tag = i * self.row_h, f"option-{i}"
            bg = self.bg_hot if i == self.selected else self.bg_normal
            item = cv.create_image(0, y + S(1), anchor="nw", tags=(tag,), image=bg)
            self.row_bgs.append(item)
            cv.create_text(S(12), y + self.row_h / 2, anchor="w", text=label,
                           fill=TEXT, font=self.f_body, tags=(tag,))
            if self.choices[i][0] == self.value:
                cv.create_text(self.item_w - S(12), y + self.row_h / 2, anchor="e",
                               text="✓", fill=ACCENT, font=self.f_btn, tags=(tag,))
        cv.configure(scrollregion=(0, 0, self.list_w, self.content_h))
        self.draw_thumb()

    def _index_at(self, y):
        index = int(self.list_cv.canvasy(y) // self.row_h)
        return index if 0 <= index < len(self.choices) else None

    def on_motion(self, event):
        if self.closed:
            return
        if self.overflow and event.x >= self.item_w:
            self.list_cv.configure(cursor="hand2")
            return
        index = self._index_at(event.y)
        if index is not None:
            self.list_cv.configure(cursor="hand2")
            self.highlight(index, scroll=False)
        else:
            self.list_cv.configure(cursor="")

    def on_press(self, event):
        if self.closed:
            return "break"
        if self.overflow and event.x >= self.item_w:
            self.scroll_drag = (event.y, self.list_cv.yview()[0])
            return "break"
        index = self._index_at(event.y)
        if index is not None:
            self.choose(index)
        return "break"

    def on_drag(self, event):
        if self.closed or not self.scroll_drag:
            return
        y0, first0 = self.scroll_drag
        self.list_cv.yview_moveto(first0 + (event.y - y0) / max(1, self.list_h))
        self.draw_thumb()

    def draw_thumb(self):
        S, cv = self.S, self.list_cv
        cv.delete("menu-thumb")
        if not self.overflow:
            return
        first, last = cv.yview()
        top = cv.canvasy(0)
        x = self.list_w - S(4)
        cv.create_line(x, top + first * self.list_h + S(3),
                       x, top + last * self.list_h - S(3),
                       fill="#323946", width=S(4), capstyle="round", tags=("menu-thumb",))

    def ensure_visible(self, index):
        if not self.overflow:
            return
        y0 = index * self.row_h
        y1 = y0 + self.row_h
        top = self.list_cv.canvasy(0)
        bot = top + self.list_h
        if y0 < top:
            self.list_cv.yview_moveto(y0 / max(1, self.content_h))
        elif y1 > bot:
            self.list_cv.yview_moveto((y1 - self.list_h) / max(1, self.content_h))
        self.draw_thumb()

    def on_wheel(self, event):
        if self.closed:
            return "break"
        if self.overflow:
            self.list_cv.yview_scroll(-int(event.delta / 120), "units")
            self.draw_thumb()
        return "break"

    def highlight(self, index, scroll=True):
        if index != self.selected and 0 <= index < len(self.row_bgs):
            old, self.selected = self.selected, index
            if 0 <= old < len(self.row_bgs):
                self.list_cv.itemconfigure(self.row_bgs[old], image=self.bg_normal)
            self.list_cv.itemconfigure(self.row_bgs[index], image=self.bg_hot)
            if scroll:
                self.ensure_visible(index)

    def move(self, delta):
        self.highlight((self.selected + delta) % len(self.choices), scroll=True)

    def choose(self, index):
        if self.closed:
            return
        value = self.choices[index][0]
        self.close()
        self.on_select(value)

    def outside(self, event):
        if self.closed:
            return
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
