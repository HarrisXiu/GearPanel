"""设置弹窗的深色无标题栏窗口：圆角、拖动、关闭和右下角缩放。"""
import ctypes
from ctypes import wintypes

from canvas_ui import BG, BTN_HI, MUTED, UI


class WindowChrome:
    def __init__(self, owner, header, drag_height=104, minimum=None):
        self.owner, self.win, self.header = owner, owner.win, header
        self.drag_height, self.minimum = owner.S(drag_height), minimum
        self.drag = self.resize_drag = None
        self.round_job = None
        self.last_size = None
        self.owner_attached = False
        self.win.overrideredirect(True)
        header.bind("<Button-1>", self.start_drag, add="+")
        header.bind("<B1-Motion>", self.move, add="+")
        header.bind("<ButtonRelease-1>", self.release, add="+")
        self.win.bind("<Alt-F4>", lambda _e: owner.close())
        self.win.bind("<Configure>", self.changed, add="+")
        self.win.bind("<Map>", self.changed, add="+")

    def draw_close(self, canvas, width):
        owner, S = self.owner, self.owner.S
        x, y = width - S(42), S(8)
        tag = "window-close"
        normal = owner.rrect(S(28), S(28), S(10), BG, BG)
        hot = owner.rrect(S(28), S(28), S(10), BTN_HI, BG)
        image = canvas.create_image(x, y, anchor="nw", image=normal, tags=(tag,))
        canvas.create_text(x + S(14), y + S(13), text="×", fill=MUTED,
                           font=(UI, 15), tags=(tag,))
        owner.hover(tag, image, normal, hot)
        owner.click(tag, owner.close)

    def start_drag(self, event):
        if event.y > self.drag_height:
            return
        item = self.header.find_withtag("current")
        if item and "window-close" in self.header.gettags(item[0]):
            return
        self.drag = (event.x_root - self.win.winfo_x(), event.y_root - self.win.winfo_y())

    def move(self, event):
        if self.drag is not None:
            x, y = self.drag
            self.win.geometry(f"{event.x_root - x:+d}{event.y_root - y:+d}")

    def release(self, _event=None):
        self.drag = self.resize_drag = None

    def draw_grip(self, canvas, width, height):
        if self.minimum is None:
            return
        S = self.owner.S
        tag = "window-resize"
        canvas.create_rectangle(width - S(22), height - S(22), width, height,
                                fill=BG, outline="", tags=(tag,))
        for shift in (0, 5):
            canvas.create_line(width - S(8 + shift), height - S(7),
                               width - S(7), height - S(8 + shift),
                               fill=MUTED, width=S(1), tags=(tag,))
        canvas.tag_bind(tag, "<Enter>", lambda _e: canvas.configure(cursor="size_nw_se"))
        canvas.tag_bind(tag, "<Leave>", lambda _e: canvas.configure(cursor=""))
        canvas.tag_bind(tag, "<Button-1>", self.start_resize)
        canvas.bind("<B1-Motion>", self.resize)
        canvas.bind("<ButtonRelease-1>", self.release)

    def start_resize(self, event):
        self.resize_drag = (event.x_root, event.y_root, self.win.winfo_width(), self.win.winfo_height())

    def resize(self, event):
        if self.resize_drag is not None:
            x, y, width, height = self.resize_drag
            minimum_w, minimum_h = self.minimum
            width = max(minimum_w, width + event.x_root - x)
            height = max(minimum_h, height + event.y_root - y)
            self.win.geometry(f"{width}x{height}")

    def changed(self, event):
        if event.widget is self.win and self.round_job is None:
            self.round_job = self.win.after_idle(self.round_corners)

    def round_corners(self):
        self.round_job = None
        if self.owner.closed:
            return
        size = (self.win.winfo_width(), self.win.winfo_height())
        if size == self.last_size or min(size) < 20:
            return
        self.last_size = size
        try:
            user = ctypes.WinDLL("user32", use_last_error=True)
            gdi = ctypes.WinDLL("gdi32", use_last_error=True)
            user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user.GetAncestor.restype = wintypes.HWND
            set_owner = user.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user.SetWindowLongW
            set_owner.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_owner.restype = ctypes.c_void_p
            user.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
            user.SetWindowRgn.restype = ctypes.c_int
            gdi.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
            gdi.CreateRoundRectRgn.restype = wintypes.HANDLE
            gdi.DeleteObject.argtypes = [wintypes.HANDLE]
            hwnd = user.GetAncestor(self.win.winfo_id(), 2)
            if not self.owner_attached:
                parent = self.win.master
                if parent is not None:
                    parent_hwnd = user.GetAncestor(parent.winfo_id(), 2)
                    set_owner(hwnd, -8, parent_hwnd)  # GWLP_HWNDPARENT：弹窗始终在所属面板上方。
                self.owner_attached = True
                self.win.lift()
                self.win.focus_set()
            radius = self.owner.S(24)
            region = gdi.CreateRoundRectRgn(0, 0, size[0] + 1, size[1] + 1, radius, radius)
            if region and not user.SetWindowRgn(hwnd, region, True):
                gdi.DeleteObject(region)
        except (OSError, AttributeError):
            pass

    def dispose(self):
        if self.round_job is not None:
            self.win.after_cancel(self.round_job)
            self.round_job = None
