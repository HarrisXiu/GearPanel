# -*- coding: utf-8 -*-
"""面板与测试弹窗共用的颜色、抗锯齿圆角和画布控件。"""
import aa

BG = "#0c0e12"
CARD, CARD_BORDER, CARD_BORDER_HI = "#171b22", "#232933", "#3b4d72"
SURF, SURF_BORDER = "#13161c", "#20252e"
TRACK, BTN, BTN_HI = "#262c37", "#232934", "#2d3441"
TEXT, MUTED, DIM, AMBER = "#eef1f6", "#8d96a7", "#5f6879", "#f2a65a"
ACCENT, ACCENT_HI, ACCENT_OFF = "#5b8cff", "#7099ff", "#2a3754"
UI = "Microsoft YaHei UI"


class CanvasUI:
    def S(self, n):
        return int(round(n * self.sc))

    def img(self, key, make):
        self.used.add(key)
        if key not in self.cache:
            self.cache[key] = aa.photo(self.tk, self.root, make())
        return self.cache[key]

    def rrect(self, w, h, r, fill, bg, border=None):
        return self.img(("rr", w, h, r, fill, bg, border),
                        lambda: aa.rrect_rows(w, h, r, fill, bg, border))

    def hover(self, tag, item=None, normal=None, hot=None, cursor="hand2"):
        cv = self.cv
        def enter(_e):
            if hot is not None:
                cv.itemconfigure(item, image=hot)
            cv.configure(cursor=cursor)
        def leave(_e):
            if hot is not None:
                cv.itemconfigure(item, image=normal)
            cv.configure(cursor="")
        cv.tag_bind(tag, "<Enter>", enter)
        cv.tag_bind(tag, "<Leave>", leave)

    def click(self, tag, fn):
        self.cv.tag_bind(tag, "<Button-1>", lambda _e: fn())

    def button(self, tag, x, y, w, h, text, bg, fn, primary=False, enabled=True):
        S, cv = self.S, self.cv
        W, H = S(w), S(h)
        if primary:
            base, hot = (ACCENT, ACCENT_HI) if enabled else (ACCENT_OFF, ACCENT_OFF)
        else:
            base, hot = BTN, BTN_HI
        n = self.rrect(W, H, S(10), base, bg)
        hh = self.rrect(W, H, S(10), hot, bg)
        item = cv.create_image(x, y, anchor="nw", image=n, tags=(tag,))
        fg = "#ffffff" if primary and enabled else TEXT if enabled else MUTED
        cv.create_text(x + W / 2, y + H / 2, text=text, fill=fg,
                       font=self.f_btn if primary else self.f_body, tags=(tag,))
        if enabled:
            self.hover(tag, item, n, hh)
            self.click(tag, fn)
        else:
            cv.tag_unbind(tag, "<Button-1>")
            self.hover(tag, cursor="")

    def pill(self, x, y, text, color, tags):
        S = self.S
        w, h = self.f_small.measure(text) + S(18), S(22)
        fill = aa.mix(color, CARD, .16)
        self.cv.create_image(x, y, anchor="w", tags=tags,
                             image=self.rrect(w, h, h / 2, fill, CARD))
        self.cv.create_text(x + w / 2, y, text=text, fill=color, font=self.f_small,
                            tags=tags)
        return x + w + S(8)

    def toggle(self, tag, x, y, value, fn, bg=SURF, enabled=True):
        S, cv = self.S, self.cv
        w, h = S(44), S(24)
        color = ACCENT if value else TRACK
        cv.create_image(x, y, anchor="nw", tags=(tag,),
                        image=self.rrect(w, h, h / 2, color, bg))
        d = h - S(6)
        knob = self.img(("toggle-knob", d, color, enabled), lambda: aa.shape_rows(
            d, d, color, [("#ffffff" if enabled else MUTED,
                          lambda px, py: aa.sd_circle(px, py, d / 2, d / 2, d / 2 - .5))]))
        cv.create_image(x + (w - S(3) - d if value else S(3)), y + S(3),
                        anchor="nw", image=knob, tags=(tag,))
        self.hover(tag, cursor="hand2" if enabled else "")
        if enabled:
            self.click(tag, lambda: fn(not value))
        else:
            cv.tag_unbind(tag, "<Button-1>")
