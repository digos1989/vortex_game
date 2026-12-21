"""GameFileAnalyzer: format header sniffing, hardened extraction & SQLite provenance logging."""
from __future__ import annotations

import json
import os
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.config import get_data_dir
from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import ExtractionRecord
from ..win32.pe_info import compute_file_sha256

logger = get_logger("studio.file_analyzer")

MAX_EXTRACT_FILE_BYTES = 100 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_ZIP_RATIO = 100.0
MAX_ZIP_ENTRIES = 5000

# Explicit discipline taxonomy so distinct engineering workflows are never conflated
DISCIPLINES: Dict[str, str] = {
    "resource_extraction": "Read-only extraction of open/authorized assets and configs",
    "mod_creation": "Declarative reversible mod packages with backup/rollback",
    "trainer_creation": "Runtime memory option packages built from verified discoveries",
    "file_modification": "Reversible replacement/patching of authorized local game files",
    "memory_modification": "User-mode single-player memory inspection and safe locking",
}

OPEN_CONFIG_EXTS = {".json", ".ini", ".cfg", ".xml", ".yaml", ".yml", ".toml", ".csv", ".txt"}
ARCHIVE_EXTS = {".zip"}
SAVE_EXTS = {".sav", ".save", ".dat"}
CONTAINER_EXTS = {".pak", ".rpf", ".forge", ".pck", ".assets", ".bundle", ".vpk", ".bsa", ".ba2"}
BINARY_EXTS = {".exe", ".dll", ".so"}

_MAGIC_HEADERS = (
    (b"PK\x03\x04", "ZIP"),
    (b"UnityFS", "Unity AssetBundle (UnityFS)"),
    (b"UnityWeb", "Unity AssetBundle (UnityWeb)"),
    (b"RPF8", "RAGE RPF8"),
    (b"RPF7", "RAGE RPF7"),
    (b"RPF", "RAGE RPF"),
    (b"scimitar", "Anvil Forge (scimitar)"),
    (b"GDPC", "Godot PCK"),
    (b"BSA\x00", "Bethesda BSA"),
    (b"BTDX", "Bethesda BA2"),
    (b"MZ", "Windows PE"),
)


def _sniff_magic(path: Path) -> str:
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
        for magic, label in _MAGIC_HEADERS:
            if head.startswith(magic):
                return label
        if path.suffix.lower() == ".pak":
            # Unreal PAK stores magic 0x5A6F12E1 near footer
            sz = path.stat().st_size
            if sz >= 256:
                with path.open("rb") as fh:
                    fh.seek(max(0, sz - 256))
                    tail = fh.read(256)
                if b"\xE1\x12\x6F\x5A" in tail:
                    return "Unreal PAK"
        return ""
    except OSError:
        return ""


def _is_unsafe_zip_member(info: zipfile.ZipInfo) -> Optional[str]:
    name = info.filename
    norm = name.replace("\\", "/")
    if norm.startswith("/") or ":" in name or ".." in Path(norm).parts:
        return f"Path traversal blocked: {name}"
    # POSIX symlink mode bit check (0o120000)
    mode = (info.external_attr >> 16) & 0o170000
    if mode == 0o120000:
        return f"Symlink blocked inside archive: {name}"
    return None


@dataclass
class InspectedFile:
    rel_path: str
    ext: str
    size_bytes: int
    category: str  # open_config | open_archive | save | container | binary | other
    extractable: bool
    magic: str = ""
    discipline: str = "resource_extraction"


@dataclass
class FileAnalysisSummary:
    install_dir: str
    scanned_count: int = 0
    truncated: bool = False
    open_configs: List[InspectedFile] = field(default_factory=list)
    open_archives: List[InspectedFile] = field(default_factory=list)
    containers: List[InspectedFile] = field(default_factory=list)
    saves: List[InspectedFile] = field(default_factory=list)
    binaries: List[InspectedFile] = field(default_factory=list)
    all_files: List[InspectedFile] = field(default_factory=list)


class GameFileAnalyzer:
    """Bounded read-only scanner for game files and hardened extractor with provenance logging."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self.db = db

    def scan_directory(self, install_dir: str, *, max_files: int = 400, max_depth: int = 4) -> FileAnalysisSummary:
        summary = FileAnalysisSummary(install_dir=install_dir)
        if not install_dir:
            return summary
        root = Path(install_dir)
        if not root.is_dir():
            return summary

        base_depth = len(root.parts)
        for cur_root, dirs, files in os.walk(root):
            cur_p = Path(cur_root)
            if len(cur_p.parts) - base_depth >= max_depth:
                dirs[:] = []
            dirs[:] = [d for d in dirs if d.lower() not in ("_commonredist", "redist", "__pycache__", ".git")]
            for fname in files:
                if summary.scanned_count >= max_files:
                    summary.truncated = True
                    return summary
                fp = cur_p / fname
                try:
                    size = fp.stat().st_size
                except OSError:
                    continue
                ext = fp.suffix.lower()
                rel = str(fp.relative_to(root)).replace("\\", "/")
                magic = ""
                if ext in OPEN_CONFIG_EXTS:
                    cat, extractable, disc = "open_config", True, "mod_creation"
                elif ext in ARCHIVE_EXTS:
                    cat, extractable, disc = "open_archive", True, "resource_extraction"
                    magic = _sniff_magic(fp)
                elif ext in CONTAINER_EXTS:
                    cat, extractable, disc = "container", False, "resource_extraction"
                    magic = _sniff_magic(fp)
                elif ext in SAVE_EXTS:
                    cat, extractable, disc = "save", True, "file_modification"
                elif ext in BINARY_EXTS:
                    cat, extractable, disc = "binary", False, "memory_modification"
                    magic = _sniff_magic(fp)
                else:
                    cat, extractable, disc = "other", False, "resource_extraction"

                item = InspectedFile(
                    rel_path=rel,
                    ext=ext,
                    size_bytes=size,
                    category=cat,
                    extractable=extractable,
                    magic=magic,
                    discipline=disc,
                )
                summary.all_files.append(item)
                summary.scanned_count += 1
                if cat == "open_config":
                    summary.open_configs.append(item)
                elif cat == "open_archive":
                    summary.open_archives.append(item)
                elif cat == "container":
                    summary.containers.append(item)
                elif cat == "save":
                    summary.saves.append(item)
                elif cat == "binary":
                    summary.binaries.append(item)
        return summary

    def extract_open_resource(
        self,
        install_dir: str,
        rel_path: str,
        *,
        game_id: str = "",
        out_dir: Path | None = None,
        origin: str = "local_game_install",
        license_note: str = "User local installation — authorized inspection only",
    ) -> Tuple[bool, str, dict]:
        """Safely copy an open config file or extract a safe ZIP to staging with full provenance."""
        root = Path(install_dir).resolve()
        src = (root / rel_path).resolve()
        try:
            src.relative_to(root)
        except ValueError:
            return False, "Path traversal blocked.", {}

        if not src.is_file():
            return False, f"File not found: {rel_path}", {}
        if src.stat().st_size > MAX_EXTRACT_FILE_BYTES:
            return False, f"File exceeds extraction size limit ({MAX_EXTRACT_FILE_BYTES // (1024 * 1024)} MB).", {}

        ext = src.suffix.lower()
        fmt = _sniff_magic(src) or ext
        if ext not in OPEN_CONFIG_EXTS and ext not in ARCHIVE_EXTS:
            return False, f"Format '{ext}' is not an open extractable format (no DRM/container bypass).", {}

        dst_root = out_dir or (get_data_dir() / "cache" / "extracted")
        dst_root.mkdir(parents=True, exist_ok=True)
        sha = compute_file_sha256(src)
        extracted_files: List[str] = []
        output_sha = ""

        try:
            if ext in OPEN_CONFIG_EXTS:
                dst = dst_root / src.name
                shutil.copy2(src, dst)
                extracted_files.append(str(dst))
                output_sha = compute_file_sha256(dst)
            else:
                sub = dst_root / src.stem
                sub.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(src, "r") as zf:
                    infos = zf.infolist()
                    if len(infos) > MAX_ZIP_ENTRIES:
                        return False, f"Archive exceeds max entry limit ({MAX_ZIP_ENTRIES}).", {}
                    total_uncomp = sum(i.file_size for i in infos)
                    total_comp = max(1, sum(i.compress_size for i in infos))
                    if total_uncomp > MAX_ZIP_UNCOMPRESSED_BYTES:
                        return False, "Archive exceeds uncompressed size safety limit.", {}
                    if (total_uncomp / total_comp) > MAX_ZIP_RATIO:
                        return False, f"Archive expansion ratio exceeds safety limit ({MAX_ZIP_RATIO}x).", {}
                    for member in infos:
                        err = _is_unsafe_zip_member(member)
                        if err:
                            return False, err, {}
                        clean_rel = member.filename.replace("\\", "/")
                        target = (sub / clean_rel).resolve()
                        try:
                            target.relative_to(sub.resolve())
                        except ValueError:
                            return False, f"Blocked unsafe ZIP path: {member.filename}", {}
                        if member.is_dir():
                            target.mkdir(parents=True, exist_ok=True)
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with zf.open(member, "r") as mf, target.open("wb") as out_f:
                                shutil.copyfileobj(mf, out_f)
                            extracted_files.append(str(target))
                if extracted_files:
                    output_sha = compute_file_sha256(extracted_files[0])
        except Exception as exc:
            return False, f"Extraction failed: {exc}", {}

        limitations = "Extracted resources are raw copies; not automatically validated as mods."
        meta = {
            "source_rel_path": rel_path,
            "sha256": sha,
            "output_sha256": output_sha,
            "format_detected": fmt,
            "tool_used": "VORTEX GameFileAnalyzer",
            "origin": origin,
            "license": license_note,
            "limitations": limitations,
            "discipline": "resource_extraction",
            "extracted_files": extracted_files,
        }
        (dst_root / f"{src.stem}.meta.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        if self.db is not None:
            self.db.insert_extraction_record(
                ExtractionRecord(
                    id=new_id(),
                    game_id=game_id,
                    source_path=rel_path,
                    source_sha256=sha,
                    format_detected=fmt,
                    tool_used="VORTEX GameFileAnalyzer",
                    result_status="ok",
                    output_sha256=output_sha,
                    license_note=license_note,
                    origin=origin,
                    limitations=limitations,
                    extracted_at=now_iso(),
                )
            )
        return True, f"Extracted {len(extracted_files)} file(s) safely.", meta
