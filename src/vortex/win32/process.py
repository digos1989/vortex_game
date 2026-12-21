"""Windows process enumeration, module snapshots, launching, priority & affinity."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psutil

from ..core.logger import get_logger
from ..core.models import Game
from ..localization import tr

logger = get_logger("win32.process")

TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * 256),
        ("szExePath", wintypes.WCHAR * 260),
    ]


if sys.platform == "win32":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    _kernel32.Module32FirstW.restype = wintypes.BOOL
    _kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    _kernel32.Module32NextW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
else:
    _kernel32 = None


@dataclass
class ProcessInfo:
    pid: int
    name: str
    exe: str
    ram_mb: float
    cpu_percent: float


def list_running_processes() -> List[ProcessInfo]:
    """Return user-visible running processes sorted by memory usage descending."""
    results: List[ProcessInfo] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
        try:
            info = proc.info
            pid = info.get("pid") or 0
            name = info.get("name") or ""
            if pid <= 4 or not name:
                continue
            mem = info.get("memory_info")
            ram_mb = (mem.rss / (1024 * 1024)) if mem else 0.0
            results.append(
                ProcessInfo(
                    pid=int(pid),
                    name=name,
                    exe=info.get("exe") or "",
                    ram_mb=ram_mb,
                    cpu_percent=float(info.get("cpu_percent") or 0.0),
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    results.sort(key=lambda p: p.ram_mb, reverse=True)
    return results


def list_process_modules(pid: int) -> Dict[str, Tuple[int, int]]:
    """Return {module_name_lower: (base_addr, size)} for the target PID."""
    modules: Dict[str, Tuple[int, int]] = {}
    if _kernel32 is None or pid <= 0:
        return modules

    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return modules

    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = _kernel32.Module32FirstW(snap, ctypes.byref(me))
        while ok:
            name_l = me.szModule.lower()
            base = int(me.modBaseAddr or 0)
            size = int(me.modBaseSize)
            if name_l and name_l not in modules:
                modules[name_l] = (base, size)
            ok = _kernel32.Module32NextW(snap, ctypes.byref(me))
    finally:
        _kernel32.CloseHandle(snap)
    return modules


def find_process_for_game(game: Game) -> Optional[ProcessInfo]:
    """Find a currently running process matching the game's executable name/path."""
    if not game.exe_path and not game.install_dir:
        return None
    target_name = Path(game.exe_path).name.lower() if game.exe_path else ""
    install_norm = str(Path(game.install_dir)).lower() if game.install_dir else ""
    for proc in list_running_processes():
        if target_name and proc.name.lower() == target_name:
            return proc
        if install_norm and proc.exe and proc.exe.lower().startswith(install_norm):
            return proc
    return None


def launch_game(game: Game) -> Tuple[bool, str]:
    """Launch a game via direct executable or platform URI."""
    try:
        if game.exe_path and Path(game.exe_path).exists() and not game.launch_uri:
            cwd = str(Path(game.exe_path).parent)
            args = [game.exe_path]
            if game.launch_args.strip():
                import shlex
                args.extend(shlex.split(game.launch_args, posix=False))
            subprocess.Popen(args, cwd=cwd)
            logger.info("Launched executable: %s", game.exe_path)
            return True, tr("services.launched_ok", title=game.title)

        if game.launch_uri:
            os.startfile(game.launch_uri)
            logger.info("Launched URI: %s", game.launch_uri)
            return True, tr("services.launched_uri", title=game.title)

        if game.exe_path and Path(game.exe_path).exists():
            cwd = str(Path(game.exe_path).parent)
            subprocess.Popen([game.exe_path], cwd=cwd)
            return True, tr("services.launched_ok", title=game.title)

        return False, tr("services.launch_no_target")
    except Exception as exc:
        logger.exception("Failed to launch %s", game.title)
        return False, tr("services.launch_failed", error=exc)


_PRIORITY_MAP = {
    "idle": psutil.IDLE_PRIORITY_CLASS if sys.platform == "win32" else 19,
    "below_normal": psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10,
    "normal": psutil.NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0,
    "above_normal": psutil.ABOVE_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else -5,
    "high": psutil.HIGH_PRIORITY_CLASS if sys.platform == "win32" else -10,
}


def set_process_priority(pid: int, level: str) -> Tuple[bool, str]:
    lvl = level.lower()
    if lvl not in _PRIORITY_MAP:
        return False, tr("services.priority_unknown", level=level)
    try:
        p = psutil.Process(pid)
        p.nice(_PRIORITY_MAP[lvl])
        logger.info("Set PID %d priority to %s", pid, lvl)
        return True, tr("services.priority_set", level=tr(f"common.priority_{lvl}"))
    except Exception as exc:
        return False, tr("services.priority_failed", error=exc)


def set_process_affinity(pid: int, cpu_list: List[int]) -> Tuple[bool, str]:
    try:
        p = psutil.Process(pid)
        p.cpu_affinity(cpu_list)
        logger.info("Set PID %d affinity to %s", pid, cpu_list)
        return True, tr("services.affinity_set", count=len(cpu_list))
    except Exception as exc:
        return False, tr("services.affinity_failed", error=exc)
