"""Win32 PE version reader, streaming SHA-256 hasher, and Unity/mod-framework detector."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Dict, Tuple

from ..core.logger import get_logger

logger = get_logger("win32.pe_info")


class _VS_FIXEDFILEINFO(ctypes.Structure):
    _fields_ = [
        ("dwSignature", wintypes.DWORD),
        ("dwStrucVersion", wintypes.DWORD),
        ("dwFileVersionMS", wintypes.DWORD),
        ("dwFileVersionLS", wintypes.DWORD),
        ("dwProductVersionMS", wintypes.DWORD),
        ("dwProductVersionLS", wintypes.DWORD),
        ("dwFileFlagsMask", wintypes.DWORD),
        ("dwFileFlags", wintypes.DWORD),
        ("dwFileOS", wintypes.DWORD),
        ("dwFileType", wintypes.DWORD),
        ("dwFileSubtype", wintypes.DWORD),
        ("dwFileDateMS", wintypes.DWORD),
        ("dwFileDateLS", wintypes.DWORD),
    ]


_FIXED_SIGNATURE = 0xFEEF04BD


def _format_ver(ms: int, ls: int) -> str:
    return f"{(ms >> 16) & 0xFFFF}.{ms & 0xFFFF}.{(ls >> 16) & 0xFFFF}.{ls & 0xFFFF}"


def read_pe_versions(exe_path: Path | str) -> Tuple[str, str]:
    """Read (file_version, product_version) from a Windows PE executable using version.dll."""
    path_str = str(exe_path)
    if not path_str or not os.path.isfile(path_str) or sys.platform != "win32":
        return "", ""
    try:
        ver = ctypes.WinDLL("version", use_last_error=True)
        ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD

        ver.GetFileVersionInfoW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        ver.GetFileVersionInfoW.restype = wintypes.BOOL

        ver.VerQueryValueW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        ver.VerQueryValueW.restype = wintypes.BOOL

        handle = wintypes.DWORD(0)
        size = ver.GetFileVersionInfoSizeW(path_str, ctypes.byref(handle))
        if not size:
            return "", ""

        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path_str, 0, size, buf):
            return "", ""

        lp_buf = ctypes.c_void_p()
        u_len = wintypes.UINT(0)
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(lp_buf), ctypes.byref(u_len)):
            return "", ""
        if not lp_buf.value or u_len.value < ctypes.sizeof(_VS_FIXEDFILEINFO):
            return "", ""

        info = ctypes.cast(lp_buf, ctypes.POINTER(_VS_FIXEDFILEINFO)).contents
        if info.dwSignature != _FIXED_SIGNATURE:
            return "", ""

        file_ver = _format_ver(info.dwFileVersionMS, info.dwFileVersionLS)
        prod_ver = _format_ver(info.dwProductVersionMS, info.dwProductVersionLS)
        return file_ver, prod_ver
    except Exception as exc:
        logger.debug("read_pe_versions failed for %s: %s", path_str, exc)
        return "", ""


def compute_file_sha256(file_path: Path | str, chunk_size: int = 1024 * 1024) -> str:
    """Compute lowercase SHA-256 hex digest of a file using streaming reads."""
    p = Path(file_path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    try:
        with p.open("rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError as exc:
        logger.debug("compute_file_sha256 failed for %s: %s", p, exc)
        return ""


def read_steam_buildid(install_dir: Path | str, steam_appid: str) -> str:
    """Read Steam 'buildid' from appmanifest_<appid>.acf next to steamapps/common/<game>."""
    if not install_dir or not steam_appid:
        return ""
    try:
        root = Path(install_dir).resolve()
        # Typical layout: <library>/steamapps/common/<GameDir>
        candidates = [
            root.parents[1] / f"appmanifest_{steam_appid}.acf" if len(root.parents) >= 2 else None,
            root.parent / f"appmanifest_{steam_appid}.acf" if len(root.parents) >= 1 else None,
        ]
        for acf in candidates:
            if acf and acf.is_file():
                txt = acf.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"buildid"\s+"(\d+)"', txt)
                if m:
                    return m.group(1)
    except OSError as exc:
        logger.debug("read_steam_buildid failed for %s: %s", install_dir, exc)
    return ""


def detect_unity_framework(install_dir: Path | str) -> Dict[str, str]:
    """Detect engine family (unity/unreal/anvil/rage/native) and installed mod frameworks."""
    result = {"engine_type": "", "mod_framework": ""}
    if not install_dir:
        return result
    root = Path(install_dir)
    if not root.is_dir():
        return result

    try:
        if (root / "UnityPlayer.dll").is_file() or any(root.glob("*_Data/Managed")):
            result["engine_type"] = "unity"
        elif (root / "Engine" / "Binaries").is_dir():
            result["engine_type"] = "unreal"
        elif (root / "DataPC.forge").is_file() or any(root.glob("*.forge")):
            result["engine_type"] = "anvil"
        elif (root / "RDR2.exe").is_file() or (root / "common_0.rpf").is_file():
            result["engine_type"] = "rage"
        else:
            result["engine_type"] = "native"

        if (root / "BepInEx").is_dir():
            result["mod_framework"] = "BepInEx"
        elif (root / "MelonLoader").is_dir():
            result["mod_framework"] = "MelonLoader"
        elif (root / "ForgerPatches").is_dir():
            result["mod_framework"] = "Forger"
        elif (root / "AnvilToolkit.exe").is_file():
            result["mod_framework"] = "AnvilToolkit"
    except OSError as exc:
        logger.debug("detect_unity_framework failed for %s: %s", root, exc)
    return result


def discover_primary_exe(install_dir: Path | str, title: str = "") -> str:
    """Best-effort discovery of a game's primary executable when launcher metadata omits it."""
    if not install_dir:
        return ""
    root = Path(install_dir)
    if not root.is_dir():
        return ""

    ignore_tokens = (
        "unins",
        "setup",
        "crash",
        "redist",
        "vcredist",
        "dxsetup",
        "updater",
        "launcher",
        "helper",
        "report",
    )
    candidates: list[tuple[int, str]] = []
    title_tokens = [t.lower() for t in title.replace(":", " ").replace("-", " ").split() if len(t) > 2]
    try:
        # Check root and 1 level deep only (keeps scanning instant)
        paths = list(root.glob("*.exe"))
        for sub in root.iterdir():
            if sub.is_dir() and sub.name.lower() not in ("redist", "_commonredist", "support", "logs"):
                paths.extend(sub.glob("*.exe"))
        for p in paths:
            nl = p.name.lower()
            if any(tok in nl for tok in ignore_tokens):
                continue
            try:
                size_mb = p.stat().st_size / (1024 * 1024)
            except OSError:
                continue
            score = int(min(size_mb, 200))
            if any(tok in nl for tok in title_tokens):
                score += 500
            if p.parent == root:
                score += 50
            candidates.append((score, str(p)))
    except OSError:
        return ""

    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]
