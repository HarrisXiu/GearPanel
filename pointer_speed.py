"""读取和保存当前 Windows 用户的全局指针速度。"""

import ctypes
from ctypes import wintypes

MIN_PERCENT = 10
MAX_PERCENT = 200
STEP_PERCENT = 10
DEFAULT_PERCENT = 100

SPI_GETMOUSESPEED = 0x0070
SPI_SETMOUSESPEED = 0x0071
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02


def _system_parameters(action, param, flags=0):
    spi = ctypes.WinDLL("user32", use_last_error=True).SystemParametersInfoW
    spi.argtypes = (wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT)
    spi.restype = wintypes.BOOL
    if not spi(action, 0, param, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def get_percent() -> int:
    level = ctypes.c_int()
    _system_parameters(SPI_GETMOUSESPEED, ctypes.byref(level))
    return level.value * STEP_PERCENT


def parse_percent(text: str) -> int:
    percent = int(text.strip().removesuffix("%"))
    if not MIN_PERCENT <= percent <= MAX_PERCENT or percent % STEP_PERCENT != 0:
        raise ValueError(percent)
    return percent


def set_percent(percent: int) -> None:
    level = parse_percent(str(percent)) // STEP_PERCENT
    _system_parameters(SPI_SETMOUSESPEED, level, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE)
