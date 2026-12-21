"""Global Windows hotkeys via RegisterHotKey + WM_HOTKEY (0% idle CPU)."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

from ..core.logger import get_logger
from ..localization import tr

logger = get_logger("win32.hotkeys")

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_VK_MAP: Dict[str, int] = {
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord("0") + d for d in range(10)},
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    **{f"NUM{i}": 0x60 + i for i in range(10)},
    **{f"NUMPAD{i}": 0x60 + i for i in range(10)},
    "SPACE": 0x20,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "TAB": 0x09,
    "BACKSPACE": 0x08,
    "INS": 0x2D,
    "INSERT": 0x2D,
    "DEL": 0x2E,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PAGEUP": 0x21,
    "PGDN": 0x22,
    "PAGEDOWN": 0x22,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "+": 0xBB,
    "-": 0xBD,
    "`": 0xC0,
    "~": 0xC0,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\ ": 0xDC,
    "ADD": 0x6B,
    "SUB": 0x6D,
    "MUL": 0x6A,
    "DIV": 0x6F,
}


def parse_hotkey(spec: str) -> Optional[Tuple[int, int]]:
    """Parse 'Alt+W', 'Ctrl+Shift+F1', 'Num1' -> (win32_mods, vk_code)."""
    if not spec or not spec.strip():
        return None
    parts = [p.strip().upper() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    vk: Optional[int] = None
    for p in parts:
        if p in ("ALT", "META"):
            mods |= MOD_ALT
        elif p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p in ("WIN", "SUPER"):
            mods |= MOD_WIN
        elif p in _VK_MAP:
            vk = _VK_MAP[p]
        else:
            return None
    if vk is None:
        return None
    return mods, vk


if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]
else:
    _user32 = None
    _MSG = None


class _WinEventFilter(QAbstractNativeEventFilter):
    def __init__(self, manager: "GlobalHotkeyManager") -> None:
        super().__init__()
        self._manager = manager

    def nativeEventFilter(self, event_type, message):  # type: ignore[override]
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                addr = int(message)
                msg = _MSG.from_address(addr)
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    action = self._manager._id_to_action.get(hk_id)
                    if action:
                        self._manager.triggered.emit(action)
                        return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    triggered = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._next_id = 100
        self._action_to_id: Dict[str, int] = {}
        self._id_to_action: Dict[int, str] = {}
        self._filter = _WinEventFilter(self)
        self._installed = False

    def install(self, app) -> None:
        if not self._installed:
            app.installNativeEventFilter(self._filter)
            self._installed = True

    def register(self, action_id: str, spec: str) -> Tuple[bool, str]:
        self.unregister(action_id)
        if not spec or not spec.strip():
            return True, tr("hotkeys.cleared")
        parsed = parse_hotkey(spec)
        if parsed is None:
            return False, tr("hotkeys.invalid", spec=spec)
        if _user32 is None:
            return False, tr("hotkeys.unavailable")

        mods, vk = parsed
        hk_id = self._next_id
        self._next_id += 1
        ok = _user32.RegisterHotKey(None, hk_id, mods, vk)
        if not ok:
            err = ctypes.get_last_error()
            msg = tr("hotkeys.register_failed", spec=spec, err=err)
            logger.warning(msg)
            return False, msg

        self._action_to_id[action_id] = hk_id
        self._id_to_action[hk_id] = action_id
        logger.info("Registered hotkey '%s' -> %s (id=%d)", spec, action_id, hk_id)
        return True, tr("hotkeys.registered", spec=spec)

    def unregister(self, action_id: str) -> None:
        hk_id = self._action_to_id.pop(action_id, None)
        if hk_id is not None:
            self._id_to_action.pop(hk_id, None)
            if _user32 is not None:
                _user32.UnregisterHotKey(None, hk_id)

    def unregister_prefix(self, prefix: str) -> None:
        for action_id in [k for k in self._action_to_id if k.startswith(prefix)]:
            self.unregister(action_id)

    def unregister_all(self) -> None:
        for hk_id in list(self._id_to_action.keys()):
            if _user32 is not None:
                _user32.UnregisterHotKey(None, hk_id)
        self._action_to_id.clear()
        self._id_to_action.clear()
