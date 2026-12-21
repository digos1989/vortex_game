"""GameAnalyzer: static PE inspection (x86/x64/ARM64), pluggable engine registry & version diffs."""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import EngineeringReport, Game
from ..win32.pe_info import compute_file_sha256, discover_primary_exe, read_pe_versions
from .engines import EngineRegistry

logger = get_logger("studio.game_analyzer")

_GRAPHICS_DLLS = {
    "d3d11.dll": "DirectX 11",
    "d3d12.dll": "DirectX 12",
    "d3d9.dll": "DirectX 9",
    "dxgi.dll": "DXGI",
    "vulkan-1.dll": "Vulkan",
    "opengl32.dll": "OpenGL",
}
_SDK_DLLS = {
    "steam_api64.dll": "Steamworks",
    "steam_api.dll": "Steamworks",
    "eossdk-win64-shipping.dll": "Epic Online Services",
    "uplay_r1_loader64.dll": "Ubisoft Connect",
    "upc_r2_loader64.dll": "Ubisoft Connect",
    "goggalaxy64.dll": "GOG Galaxy",
}
_ENGINE_DLLS = {
    "unityplayer.dll": "Unity",
    "gameassembly.dll": "Unity IL2CPP",
    "mono-2.0-bdwgc.dll": "Unity Mono",
    "tier0.dll": "Source",
    "bink2w64.dll": "Bink Video",
}
_MACHINE_MAP = {
    0x8664: "x64",
    0x014C: "x86",
    0xAA64: "ARM64",
}


def _shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    freq = [0] * 256
    for b in data:
        freq[b] += 1
    n = len(data)
    ent = 0.0
    for count in freq:
        if count:
            p = count / n
            ent -= p * math.log2(p)
    return round(ent, 3)


def _inspect_pe_static(exe_path: str) -> Tuple[str, str, Dict[str, List[str]], List[dict], bool]:
    """Return (arch, subsystem, imports_summary, sections_summary, packed_hint)."""
    imports_summary: Dict[str, List[str]] = {"graphics": [], "sdks": [], "engine": [], "other_count": []}
    sections_summary: List[dict] = []
    if not exe_path or not os.path.isfile(exe_path):
        return "", "", imports_summary, sections_summary, False

    try:
        import pefile  # type: ignore

        pe = pefile.PE(exe_path, fast_load=True)
        try:
            pe.parse_data_directories(
                directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]]
            )
            machine = pe.FILE_HEADER.Machine
            arch = _MACHINE_MAP.get(machine, f"0x{machine:X}")
            sub_val = pe.OPTIONAL_HEADER.Subsystem
            subsystem = {2: "GUI", 3: "Console"}.get(sub_val, f"Subsystem {sub_val}")

            try:
                ts = datetime.fromtimestamp(pe.FILE_HEADER.TimeDateStamp, tz=timezone.utc).strftime("%Y-%m-%d")
            except (OSError, OverflowError, ValueError):
                ts = ""
            if ts:
                imports_summary["compile_date"] = [ts]

            gfx: set[str] = set()
            sdks: set[str] = set()
            eng: set[str] = set()
            dll_count = 0
            if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
                for entry in pe.DIRECTORY_ENTRY_IMPORT:
                    dll_name = entry.dll.decode("ascii", errors="ignore").lower()
                    dll_count += 1
                    if dll_name in _GRAPHICS_DLLS:
                        gfx.add(_GRAPHICS_DLLS[dll_name])
                    if dll_name in _SDK_DLLS:
                        sdks.add(_SDK_DLLS[dll_name])
                    if dll_name in _ENGINE_DLLS:
                        eng.add(_ENGINE_DLLS[dll_name])

            imports_summary["graphics"] = sorted(gfx)
            imports_summary["sdks"] = sorted(sdks)
            imports_summary["engine"] = sorted(eng)
            imports_summary["dll_count"] = [str(dll_count)]

            packed_hint = False
            for sec in pe.sections[:16]:
                sname = sec.Name.rstrip(b"\x00").decode("ascii", errors="ignore")
                raw_size = int(sec.SizeOfRawData)
                sample = sec.get_data()[:65536] if raw_size > 0 else b""
                ent = _shannon_entropy(sample)
                if raw_size >= 65536 and ent >= 7.25:
                    packed_hint = True
                sections_summary.append(
                    {
                        "name": sname,
                        "virtual_size": int(sec.Misc_VirtualSize),
                        "raw_size": raw_size,
                        "entropy": ent,
                    }
                )
            return arch, subsystem, imports_summary, sections_summary, packed_hint
        finally:
            pe.close()
    except Exception as exc:
        logger.debug("pefile inspection failed for %s: %s", exe_path, exc)
        return "", "", imports_summary, sections_summary, False


def detect_engine_and_frameworks(install_dir: str) -> Tuple[str, str, List[str]]:
    """Backward-compatible helper delegating to EngineRegistry."""
    res = EngineRegistry().inspect(install_dir)
    return res.engine_type, res.variant, res.frameworks


class GameAnalyzer:
    """Produces and persists structured technical EngineeringReports per game installation."""

    def __init__(self, db: Database, engine_registry: EngineRegistry | None = None) -> None:
        self.db = db
        self.engine_registry = engine_registry or EngineRegistry()

    def analyze_game(self, game: Game, *, persist: bool = True, max_hash_mb: int = 512) -> EngineeringReport:
        exe_path = game.exe_path
        if (not exe_path or not os.path.isfile(exe_path)) and game.install_dir:
            exe_path = discover_primary_exe(game.install_dir, game.title)

        file_ver, prod_ver = read_pe_versions(exe_path) if exe_path else ("", "")
        exe_sha = ""
        if exe_path and os.path.isfile(exe_path):
            try:
                if os.path.getsize(exe_path) <= max_hash_mb * 1024 * 1024:
                    exe_sha = compute_file_sha256(exe_path)
            except OSError:
                pass

        arch, subsystem, imports_summary, sections_summary, packed_hint = _inspect_pe_static(exe_path)
        eng_res = self.engine_registry.inspect(game.install_dir)
        imports_summary["engine_adapter"] = eng_res.to_dict()

        prev = self.db.get_latest_engineering_report(game.id)
        diff: dict = {"has_previous": prev is not None, "changes": []}
        if prev is not None:
            prev_ver = prev.file_version or prev.product_version
            cur_ver = file_ver or prod_ver
            if prev_ver != cur_ver:
                diff["changes"].append(f"version: {prev_ver or 'N/A'} -> {cur_ver or 'N/A'}")
            if prev.exe_sha256 and exe_sha and prev.exe_sha256 != exe_sha:
                diff["changes"].append(f"sha256 changed: {prev.exe_sha256[:10]} -> {exe_sha[:10]}")
            prev_fw = set(json.loads(prev.mod_frameworks_json or "[]"))
            added_fw = sorted(set(eng_res.frameworks) - prev_fw)
            if added_fw:
                diff["changes"].append(f"frameworks added: {', '.join(added_fw)}")

        report = EngineeringReport(
            id=new_id(),
            game_id=game.id,
            exe_path=exe_path,
            exe_sha256=exe_sha,
            file_version=file_ver,
            product_version=prod_ver,
            architecture=arch,
            subsystem=subsystem,
            engine_type=eng_res.engine_type,
            engine_variant=eng_res.variant,
            mod_frameworks_json=json.dumps(eng_res.frameworks, ensure_ascii=False),
            imports_summary_json=json.dumps(imports_summary, ensure_ascii=False),
            sections_summary_json=json.dumps(sections_summary, ensure_ascii=False),
            packed_hint=packed_hint,
            opportunities_json="[]",
            version_diff_json=json.dumps(diff, ensure_ascii=False),
            analyzed_at=now_iso(),
        )
        if persist:
            self.db.insert_engineering_report(report)
        return report
