"""Foreground window tracker and focus restoration helper."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Optional, Tuple

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
else:
    _user32 = None


def get_foreground_hwnd() -> Optional[int]:
    if _user32 is None:
        return None
    h = _user32.GetForegroundWindow()
    return int(h) if h else None


def get_window_pid(hwnd: int) -> int:
    if _user32 is None or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def get_window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """Return (x, y, width, height) for the given HWND."""
    if _user32 is None or not hwnd:
        return None
    rect = wintypes.RECT()
    if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def restore_foreground_window(hwnd: Optional[int]) -> bool:
    if _user32 is None or not hwnd:
        return False
    if not _user32.IsWindow(wintypes.HWND(hwnd)):
        return False
    return bool(_user32.SetForegroundWindow(wintypes.HWND(hwnd)))
