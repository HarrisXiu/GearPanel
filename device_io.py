"""串行化本程序面板、托盘与设置窗口对同一设备的访问。"""
import ctypes
from ctypes import wintypes
from contextlib import contextmanager

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel.CreateMutexW.restype = wintypes.HANDLE
_kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel.WaitForSingleObject.restype = wintypes.DWORD
_kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]


@contextmanager
def named_lock(name):
    handle = _kernel.CreateMutexW(None, False, name)
    if not handle:
        raise OSError("无法创建设备通信锁")
    acquired = False
    try:
        status = _kernel.WaitForSingleObject(handle, 5000)
        if status not in (0, 0x80):
            raise OSError("设备正在通信，请稍后重试")
        acquired = True
        yield
    finally:
        if acquired:
            _kernel.ReleaseMutex(handle)
        _kernel.CloseHandle(handle)


def device_lock(vid, pid):
    return named_lock(f"Local\\BatteryMonitor-{vid:04X}-{pid:04X}")
