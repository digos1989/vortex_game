"""Application paths, persistent JSON configuration, and legacy SIGIL auto-migration."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional


def get_app_root() -> Path:
    """Return directory containing Vortex.exe (frozen) or project root (source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def get_resource_path(*parts: str) -> Path:
    """Locate bundled read-only assets whether running frozen or from source."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        candidate = base.joinpath(*parts)
        if candidate.exists():
            return candidate
    return get_app_root().joinpath(*parts)


def is_portable_mode() -> bool:
    return (get_app_root() / "portable.flag").exists()


def _copy_tree_missing(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (target_dir / d).mkdir(parents=True, exist_ok=True)
        for f in files:
            sf = Path(root) / f
            df = target_dir / f
            if not df.exists():
                shutil.copy2(sf, df)


def migrate_legacy_sigil_data(target_dir: Path, legacy_dir: Optional[Path] = None) -> bool:
    """Safely migrate existing %LOCALAPPDATA%\\Sigil data into %LOCALAPPDATA%\\Vortex once.

    Leaves the legacy Sigil directory completely intact as a safety fallback.
    """
    target_db = target_dir / "vortex.db"
    if target_db.exists():
        return False

    if legacy_dir is None:
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        legacy_dir = Path(local_app_data) / "Sigil"

    legacy_db = legacy_dir / "sigil.db"
    if not legacy_dir.exists() or not legacy_db.exists():
        return False

    target_dir.mkdir(parents=True, exist_ok=True)

    # 1. Safe WAL-aware SQLite backup copy
    src_conn = sqlite3.connect(str(legacy_db))
    dst_conn = sqlite3.connect(str(target_db))
    try:
        src_conn.backup(dst_conn)
        # Update absolute paths inside migrated DB if pointing at legacy_dir
        old_prefix = str(legacy_dir)
        new_prefix = str(target_dir)
        for table, col in (("save_snapshots", "archive_path"), ("map_assets", "image_path")):
            try:
                rows = dst_conn.execute(f"SELECT id, {col} FROM {table}").fetchall()
                for rid, val in rows:
                    if isinstance(val, str) and val.lower().startswith(old_prefix.lower()):
                        updated = new_prefix + val[len(old_prefix):]
                        dst_conn.execute(f"UPDATE {table} SET {col} = ? WHERE id = ?", (updated, rid))
            except sqlite3.Error:
                pass
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()

    # 2. Copy config.json (upgrade default cyan accent to electric purple)
    legacy_cfg = legacy_dir / "config.json"
    target_cfg = target_dir / "config.json"
    if legacy_cfg.exists() and not target_cfg.exists():
        try:
            raw = json.loads(legacy_cfg.read_text(encoding="utf-8"))
            if str(raw.get("theme_accent", "")).upper() == "#22D3EE":
                raw["theme_accent"] = "#A855F7"
            target_cfg.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            shutil.copy2(legacy_cfg, target_cfg)

    # 3. Copy user data folders
    for sub in ("saves", "mods", "maps", "cache"):
        _copy_tree_missing(legacy_dir / sub, target_dir / sub)

    return True


def get_data_dir() -> Path:
    """Return writable local data directory (portable ./data or %LOCALAPPDATA%\\Vortex)."""
    if is_portable_mode():
        d = get_app_root() / "data"
    else:
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        d = Path(local_app_data) / "Vortex"
        try:
            migrate_legacy_sigil_data(d)
        except Exception:
            pass
    d.mkdir(parents=True, exist_ok=True)
    for sub in ("logs", "saves", "mods", "maps", "cache"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class AppConfig:
    language: str = ""  # Empty triggers Windows UI language auto-detection on first run
    theme_accent: str = "#A855F7"
    overlay_hotkey: str = "Alt+W"
    hud_hotkey: str = "Alt+H"
    overlay_opacity: float = 0.92
    hud_position: str = "Top-Right"  # Top-Left, Top-Right, Bottom-Left, Bottom-Right
    freeze_interval_ms: int = 150
    max_scan_results: int = 250000
    scan_chunk_mb: int = 32
    auto_attach_on_launch: bool = True
    start_minimized_to_tray: bool = False
    minimize_to_tray_on_close: bool = True
    lan_remote_enabled: bool = False
    lan_remote_port: int = 54321
    telemetry_refresh_ms: int = 1000
    custom_game_dirs: List[str] = field(default_factory=list)
    excluded_steam_app_ids: List[str] = field(default_factory=lambda: [
        "228980",   # Steamworks Common Redistributables
        "1070560",  # Steam Linux Runtime
        "1391110",  # Steam Linux Runtime - Soldier
        "1628350",  # Steam Linux Runtime - Sniper
        "1493710",  # Proton Experimental
        "1887720",  # Proton 7
        "2348590",  # Proton 8
        "2805730",  # Proton 9
        "2180100",  # Proton Hotfix
        "3658110",  # Proton 10 / runtime
        "4183110",  # Steam runtime
    ])
    last_selected_game_id: str | None = None

    @classmethod
    def config_path(cls) -> Path:
        return get_data_dir() / "config.json"

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        target = path or cls.config_path()
        if not target.exists():
            cfg = cls()
            cfg.save(target)
            return cfg
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in raw.items() if k in valid_keys}
            return cls(**filtered)
        except Exception:
            cfg = cls()
            cfg.save(target)
            return cfg

    def save(self, path: Path | None = None) -> None:
        target = path or self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
