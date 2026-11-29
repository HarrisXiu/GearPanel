# -*- coding: utf-8 -*-
"""鼠标实际回报率测试：Windows Raw Input，独立接收线程，纯标准库。

只统计指定鼠标在滑动区域内的相对移动报告，忽略按键、滚轮、触摸板和其它鼠标。
实时/峰值采用 250ms 滑动窗口；平均值按有效移动报告的间隔加权计算。
这是 Windows 收到的报告频率，不能当作 USB 总线分析仪测得的轮询频率。
API: https://learn.microsoft.com/en-us/windows/win32/inputdev/using-raw-input
"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from collections import deque
import re
import threading
import time


class RateStats:
    WINDOW = 0.25
    IDLE = 0.10

    def __init__(self):
        self.reset()

    def reset(self):
        self.events = deque()
        self.started = self.last = None
        self.intervals = self.total = 0
        self.duration = self.peak = 0.0

    def pause(self):
        """离开区域/失焦时停止当前移动段，但保留本次测试结果。"""
        self.events.clear()
        self.started = self.last = None

    def feed(self, stamp):
        if self.last is not None and stamp < self.last:
            return
        if self.started is None:
            self.started = stamp
        if self.last is not None:
            dt = stamp - self.last
            if dt <= self.IDLE:
                self.duration += dt
                self.intervals += 1
        self.last = stamp
        self.total += 1
        self.events.append(stamp)
        # 按每个事件更新峰值，避免 UI 更新间隔影响结果。
        self.current(stamp)

    def current(self, now):
        cutoff = now - self.WINDOW
        while self.events and self.events[0] <= cutoff:
            self.events.popleft()
        rate = 0.0
        if self.started is not None and now - self.started >= self.WINDOW:
            rate = len(self.events) / self.WINDOW
            self.peak = max(self.peak, rate)
        return rate

    @property
    def average(self):
        return self.intervals / self.duration if self.duration > 0 else 0.0


class RAWINPUTDEVICE(ct.Structure):
    _fields_ = [("page", wt.USHORT), ("usage", wt.USHORT),
                ("flags", wt.DWORD), ("target", wt.HWND)]


class RAWINPUTHEADER(ct.Structure):
    _fields_ = [("kind", wt.DWORD), ("size", wt.DWORD),
                ("device", wt.HANDLE), ("wparam", wt.WPARAM)]


class RAWMOUSE(ct.Structure):
    _fields_ = [("flags", wt.USHORT), ("buttons", wt.ULONG),
                ("raw_buttons", wt.ULONG), ("dx", wt.LONG),
                ("dy", wt.LONG), ("extra", wt.ULONG)]


class RAWINPUT(ct.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


LRESULT = ct.c_ssize_t
WNDPROC = ct.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASS(ct.Structure):
    _fields_ = [("style", wt.UINT), ("proc", WNDPROC),
                ("class_extra", ct.c_int), ("window_extra", ct.c_int),
                ("instance", wt.HINSTANCE), ("icon", wt.HICON),
                ("cursor", wt.HANDLE), ("background", wt.HBRUSH),
                ("menu", wt.LPCWSTR), ("name", wt.LPCWSTR)]


class RawMouse:
    """消息窗口属于独立线程；Tk 线程只更新矩形边界并取走时间戳。"""

    def __init__(self, key):
        match = re.match(r"([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})", key)
        self.ident = (f"vid_{match[1]}".lower(), f"pid_{match[2]}".lower()) if match else None
        self.region = None
        self.foreground = None
        self.samples = deque()
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.error = ""
        self.hwnd = None
        self.thread = threading.Thread(target=self._run, daemon=True, name="mouse-raw-input")
        self.thread.start()
        if not self.ready.wait(2):
            self.error = "原始输入初始化超时"

    def drain(self):
        with self.lock:
            stamps = list(self.samples)
            self.samples.clear()
        return stamps

    def close(self):
        self.region = None
        if self.hwnd:
            self.user.PostMessageW(self.hwnd, 0x0010, 0, 0)
        self.thread.join(timeout=1)

    def _run(self):
        self.user = u = ct.WinDLL("user32", use_last_error=True)
        k = ct.WinDLL("kernel32", use_last_error=True)
        u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.DefWindowProcW.restype = LRESULT
        u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                     ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                                     wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        u.CreateWindowExW.restype = wt.HWND
        u.RegisterClassW.argtypes = [ct.POINTER(WNDCLASS)]
        u.RegisterClassW.restype = wt.ATOM
        u.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        u.RegisterRawInputDevices.argtypes = [ct.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT]
        u.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID, ct.POINTER(wt.UINT), wt.UINT]
        u.GetRawInputData.restype = wt.UINT
        u.GetRawInputDeviceInfoW.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID, ct.POINTER(wt.UINT)]
        u.GetRawInputDeviceInfoW.restype = wt.UINT
        u.GetForegroundWindow.restype = wt.HWND
        u.GetCursorPos.argtypes = [ct.POINTER(wt.POINT)]
        u.GetMessageW.argtypes = [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        u.GetMessageW.restype = ct.c_int
        u.TranslateMessage.argtypes = [ct.POINTER(wt.MSG)]
        u.DispatchMessageW.argtypes = [ct.POINTER(wt.MSG)]
        u.DispatchMessageW.restype = LRESULT
        u.DestroyWindow.argtypes = [wt.HWND]
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        k.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        k.GetModuleHandleW.restype = wt.HMODULE
        names = {}
        raw = RAWINPUT()
        header_size = ct.sizeof(RAWINPUTHEADER)

        def receive(handle):
            size = wt.UINT(ct.sizeof(raw))
            count = u.GetRawInputData(handle, 0x10000003, ct.byref(raw), ct.byref(size), header_size)
            if count == 0xFFFFFFFF or count < ct.sizeof(raw) or raw.header.kind != 0:
                return
            mouse = raw.mouse
            if mouse.flags & 1 or not (mouse.dx or mouse.dy):
                return
            region = self.region
            if region is None or u.GetForegroundWindow() != self.foreground:
                return
            point = wt.POINT()
            if not u.GetCursorPos(ct.byref(point)):
                return
            if not (region[0] <= point.x < region[2] and region[1] <= point.y < region[3]):
                return
            device = raw.header.device
            if not device:
                return  # 排除 SendInput 等没有物理设备来源的事件
            if device not in names:
                length = wt.UINT(0)
                u.GetRawInputDeviceInfoW(device, 0x20000007, None, ct.byref(length))
                name = ct.create_unicode_buffer(length.value + 1)
                result = u.GetRawInputDeviceInfoW(device, 0x20000007, name, ct.byref(length))
                names[device] = name.value.lower() if result != 0xFFFFFFFF else ""
            if self.ident and not all(part in names[device] for part in self.ident):
                return
            with self.lock:
                self.samples.append(time.perf_counter())

        @WNDPROC
        def proc(hwnd, message, wparam, lparam):
            if message == 0x00FF:  # WM_INPUT：默认过程仍需清理系统资源
                try:
                    receive(lparam)
                except Exception as exc:
                    self.error = f"读取原始输入失败：{exc}"
            elif message == 0x0010:
                u.DestroyWindow(hwnd)
                return 0
            elif message == 0x0002:
                u.PostQuitMessage(0)
                return 0
            return u.DefWindowProcW(hwnd, message, wparam, lparam)

        instance = k.GetModuleHandleW(None)
        name = f"BatteryMonitorMouseRate_{id(self)}"
        wc = WNDCLASS(proc=proc, instance=instance, name=name)
        registered = False
        try:
            if not u.RegisterClassW(ct.byref(wc)):
                raise ct.WinError(ct.get_last_error())
            registered = True
            self.hwnd = u.CreateWindowExW(0, name, "", 0, 0, 0, 0, 0,
                                         wt.HWND(-3), None, instance, None)
            if not self.hwnd:
                raise ct.WinError(ct.get_last_error())
            rid = RAWINPUTDEVICE(1, 2, 0x100, self.hwnd)  # RIDEV_INPUTSINK
            if not u.RegisterRawInputDevices(ct.byref(rid), 1, ct.sizeof(rid)):
                raise ct.WinError(ct.get_last_error())
            self.ready.set()
            msg = wt.MSG()
            while True:
                result = u.GetMessageW(ct.byref(msg), None, 0, 0)
                if result == -1:
                    raise ct.WinError(ct.get_last_error())
                if result == 0:
                    break
                u.TranslateMessage(ct.byref(msg))
                u.DispatchMessageW(ct.byref(msg))
        except Exception as exc:
            self.error = f"无法启用 Windows 原始鼠标输入：{exc}"
        finally:
            rid = RAWINPUTDEVICE(1, 2, 1, None)  # RIDEV_REMOVE
            u.RegisterRawInputDevices(ct.byref(rid), 1, ct.sizeof(rid))
            if self.hwnd:
                u.DestroyWindow(self.hwnd)
                self.hwnd = None
            if registered:
                u.UnregisterClassW(name, instance)
            self.ready.set()
