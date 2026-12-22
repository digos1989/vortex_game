"""Thread-safe SQLite database layer (WAL mode, foreign keys ON)."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .config import get_data_dir
from .models import (
    CompatibilityResult,
    ContentSource,
    DownloadRecord,
    EngineeringReport,
    ExecutionRecord,
    ExternalMod,
    ExternalModFile,
    ExternalTrainerEntry,
    ExtractionRecord,
    Game,
    GameInstallation,
    GeneratedModRecord,
    GuideNote,
    ImportAuditRecord,
    InstalledContent,
    LocalModEntry,
    MapAsset,
    MapPin,
    MemoryDiscovery,
    ModDependencyRecord,
    ModInstallRecord,
    ModProvenanceRecord,
    SaveSnapshot,
    TrainerFeaturePref,
    TrainerMod,
    TrainerProfile,
    TrustedKey,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'Custom',
    platform_id TEXT NOT NULL DEFAULT '',
    install_dir TEXT NOT NULL DEFAULT '',
    exe_path TEXT NOT NULL DEFAULT '',
    launch_uri TEXT NOT NULL DEFAULT '',
    launch_args TEXT NOT NULL DEFAULT '',
    cover_path TEXT NOT NULL DEFAULT '',
    hero_path TEXT NOT NULL DEFAULT '',
    save_dir TEXT NOT NULL DEFAULT '',
    mods_dir TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    playtime_seconds INTEGER NOT NULL DEFAULT 0,
    last_played TEXT NOT NULL DEFAULT '',
    auto_apply_profile_id TEXT
);

CREATE TABLE IF NOT EXISTS trainer_mods (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Player',
    mod_type TEXT NOT NULL DEFAULT 'toggle_freeze',
    value_type TEXT NOT NULL DEFAULT 'int32',
    address_expr TEXT NOT NULL DEFAULT '0x0',
    target_value TEXT NOT NULL DEFAULT '0',
    min_value REAL NOT NULL DEFAULT 0.0,
    max_value REAL NOT NULL DEFAULT 1000.0,
    step REAL NOT NULL DEFAULT 1.0,
    hotkey TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    playstyle TEXT NOT NULL DEFAULT 'assist',
    pinned INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS trainer_profiles (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    name TEXT NOT NULL,
    mod_states_json TEXT NOT NULL DEFAULT '{}',
    is_default INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS save_snapshots (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    archive_path TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS local_mods (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    name TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    target_subdir TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 0,
    deployed_files_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS map_assets (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    name TEXT NOT NULL,
    image_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS map_pins (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    map_id TEXT NOT NULL,
    x_norm REAL NOT NULL,
    y_norm REAL NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Collectible',
    notes TEXT NOT NULL DEFAULT '',
    completed INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE,
    FOREIGN KEY (map_id) REFERENCES map_assets(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS guide_notes (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content_md TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS game_installations (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL UNIQUE,
    exe_path TEXT NOT NULL DEFAULT '',
    file_version TEXT NOT NULL DEFAULT '',
    product_version TEXT NOT NULL DEFAULT '',
    exe_sha256 TEXT NOT NULL DEFAULT '',
    exe_size INTEGER NOT NULL DEFAULT 0,
    exe_mtime REAL NOT NULL DEFAULT 0.0,
    engine_type TEXT NOT NULL DEFAULT '',
    mod_framework TEXT NOT NULL DEFAULT '',
    detected_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS content_sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'local_file',
    location TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_sync_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS catalog_trainers (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL DEFAULT 'official_local',
    game_title TEXT NOT NULL DEFAULT '',
    game_match_json TEXT NOT NULL DEFAULT '{}',
    name TEXT NOT NULL DEFAULT '',
    creator TEXT NOT NULL DEFAULT '',
    latest_version TEXT NOT NULL DEFAULT '1.0.0',
    updated_at TEXT NOT NULL DEFAULT '',
    platforms_json TEXT NOT NULL DEFAULT '[]',
    deprecated INTEGER NOT NULL DEFAULT 0,
    deprecation_reason TEXT NOT NULL DEFAULT '',
    trust_level TEXT NOT NULL DEFAULT 'local_verified',
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS trainer_versions (
    id TEXT PRIMARY KEY,
    trainer_id TEXT NOT NULL,
    version TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT '',
    compatible_versions_json TEXT NOT NULL DEFAULT '[]',
    compatible_hashes_json TEXT NOT NULL DEFAULT '[]',
    integrity_sha256 TEXT NOT NULL DEFAULT '',
    changelog_json TEXT NOT NULL DEFAULT '[]',
    deprecated INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(trainer_id, version),
    FOREIGN KEY (trainer_id) REFERENCES catalog_trainers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS compatibility_records (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    trainer_id TEXT NOT NULL,
    trainer_version TEXT NOT NULL DEFAULT '',
    detected_version TEXT NOT NULL DEFAULT '',
    detected_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unconfirmed',
    reason TEXT NOT NULL DEFAULT '',
    allow_execution INTEGER NOT NULL DEFAULT 0,
    checked_at TEXT NOT NULL DEFAULT '',
    UNIQUE(game_id, trainer_id),
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS installed_content (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    trainer_id TEXT NOT NULL,
    trainer_version TEXT NOT NULL,
    installed_at TEXT NOT NULL DEFAULT '',
    package_hash TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    mod_ids_json TEXT NOT NULL DEFAULT '[]',
    UNIQUE(game_id, trainer_id),
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS download_history (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL DEFAULT '',
    trainer_id TEXT NOT NULL DEFAULT '',
    trainer_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok',
    message TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS execution_history (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL DEFAULT '',
    trainer_id TEXT NOT NULL DEFAULT '',
    option_id TEXT NOT NULL DEFAULT '',
    option_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    pid INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS engineering_reports (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    exe_path TEXT NOT NULL DEFAULT '',
    exe_sha256 TEXT NOT NULL DEFAULT '',
    file_version TEXT NOT NULL DEFAULT '',
    product_version TEXT NOT NULL DEFAULT '',
    architecture TEXT NOT NULL DEFAULT '',
    subsystem TEXT NOT NULL DEFAULT '',
    engine_type TEXT NOT NULL DEFAULT '',
    engine_variant TEXT NOT NULL DEFAULT '',
    mod_frameworks_json TEXT NOT NULL DEFAULT '[]',
    imports_summary_json TEXT NOT NULL DEFAULT '{}',
    sections_summary_json TEXT NOT NULL DEFAULT '[]',
    packed_hint INTEGER NOT NULL DEFAULT 0,
    opportunities_json TEXT NOT NULL DEFAULT '[]',
    version_diff_json TEXT NOT NULL DEFAULT '{}',
    analyzed_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS memory_discoveries (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    label TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Player',
    playstyle TEXT NOT NULL DEFAULT 'assist',
    control_type TEXT NOT NULL DEFAULT 'toggle',
    value_type TEXT NOT NULL DEFAULT 'int32',
    address_expr TEXT NOT NULL DEFAULT '',
    original_value TEXT NOT NULL DEFAULT '',
    target_value TEXT NOT NULL DEFAULT '',
    min_value REAL NOT NULL DEFAULT 0.0,
    max_value REAL NOT NULL DEFAULT 1000.0,
    step REAL NOT NULL DEFAULT 1.0,
    validation_state TEXT NOT NULL DEFAULT 'candidate',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    build_version TEXT NOT NULL DEFAULT '',
    build_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS generated_mods (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    local_mod_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    mod_kind TEXT NOT NULL DEFAULT 'config_patch',
    game_version TEXT NOT NULL DEFAULT '',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL DEFAULT 'vortex_studio',
    license_name TEXT NOT NULL DEFAULT 'User Local',
    package_sha256 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS import_audits (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    detected_format TEXT NOT NULL DEFAULT 'unknown',
    sha256 TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    origin TEXT NOT NULL DEFAULT 'external_local',
    license_detected TEXT NOT NULL DEFAULT '',
    attribution TEXT NOT NULL DEFAULT '',
    risk_level TEXT NOT NULL DEFAULT 'medium',
    findings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    audited_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS trusted_keys (
    key_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    public_key_hex TEXT NOT NULL,
    algorithm TEXT NOT NULL DEFAULT 'ed25519',
    origin TEXT NOT NULL DEFAULT 'local_studio',
    enabled INTEGER NOT NULL DEFAULT 1,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoked_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS extraction_records (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    source_sha256 TEXT NOT NULL DEFAULT '',
    format_detected TEXT NOT NULL DEFAULT '',
    tool_used TEXT NOT NULL DEFAULT 'GameFileAnalyzer',
    result_status TEXT NOT NULL DEFAULT 'ok',
    output_sha256 TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'local_game_install',
    limitations TEXT NOT NULL DEFAULT '',
    extracted_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS external_mods (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'nexus',
    game_domain TEXT NOT NULL DEFAULT '',
    game_numeric_id INTEGER NOT NULL DEFAULT 0,
    mod_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    category_name TEXT NOT NULL DEFAULT '',
    category_id INTEGER NOT NULL DEFAULT 0,
    downloads INTEGER NOT NULL DEFAULT 0,
    endorsements INTEGER NOT NULL DEFAULT 0,
    picture_url TEXT NOT NULL DEFAULT '',
    page_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'published',
    adult INTEGER NOT NULL DEFAULT 0,
    requirements_json TEXT NOT NULL DEFAULT '[]',
    dlc_requirements_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT '',
    fetched_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS external_mod_files (
    id TEXT PRIMARY KEY,
    external_mod_id TEXT NOT NULL,
    file_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    uploaded_at TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    changelog_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (external_mod_id) REFERENCES external_mods(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mod_dependencies (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    dep_id TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'missing',
    detected_version TEXT NOT NULL DEFAULT '',
    detected_path TEXT NOT NULL DEFAULT '',
    official_url TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL DEFAULT '',
    UNIQUE(game_id, dep_id),
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mod_install_history (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    local_mod_id TEXT NOT NULL DEFAULT '',
    external_mod_id TEXT NOT NULL DEFAULT '',
    mod_name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual_import',
    mod_format TEXT NOT NULL DEFAULT 'zip_mod',
    target_root TEXT NOT NULL DEFAULT '',
    source_sha256 TEXT NOT NULL DEFAULT '',
    installed_files_json TEXT NOT NULL DEFAULT '{}',
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'installed',
    installed_at TEXT NOT NULL DEFAULT '',
    removed_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mod_provenance (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    item_kind TEXT NOT NULL DEFAULT 'mod',
    item_id TEXT NOT NULL DEFAULT '',
    compat_status TEXT NOT NULL DEFAULT 'unconfirmed',
    evidence_stage TEXT NOT NULL DEFAULT 'static_analysis',
    notes TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS external_trainer_entries (
    id TEXT PRIMARY KEY,
    canonical_key TEXT NOT NULL UNIQUE,
    game_title TEXT NOT NULL DEFAULT '',
    game_appid TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    integration_mode TEXT NOT NULL DEFAULT 'classified_only',
    file_size INTEGER NOT NULL DEFAULT 0,
    file_sha256 TEXT NOT NULL DEFAULT '',
    sources_json TEXT NOT NULL DEFAULT '[]',
    page_url TEXT NOT NULL DEFAULT '',
    local_path TEXT NOT NULL DEFAULT '',
    compat_level TEXT NOT NULL DEFAULT 'author_declared',
    security_risk TEXT NOT NULL DEFAULT 'medium',
    inspection_json TEXT NOT NULL DEFAULT '{}',
    features_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS trainer_feature_prefs (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL,
    trainer_id TEXT NOT NULL,
    feature_id TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    favorite INTEGER NOT NULL DEFAULT 0,
    custom_hotkey TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    UNIQUE(game_id, trainer_id, feature_id),
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_data_dir() / "vortex.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(SCHEMA)
            self._ensure_columns()
            self._conn.commit()

    def _ensure_columns(self) -> None:
        """Idempotently migrate existing SQLite schemas without losing user data."""
        cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(trainer_mods)").fetchall()
        }
        if "playstyle" not in cols:
            self._conn.execute("ALTER TABLE trainer_mods ADD COLUMN playstyle TEXT NOT NULL DEFAULT 'assist'")
        if "pinned" not in cols:
            self._conn.execute("ALTER TABLE trainer_mods ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        tk_cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(trusted_keys)").fetchall()
        }
        if "revoked" not in tk_cols:
            self._conn.execute("ALTER TABLE trusted_keys ADD COLUMN revoked INTEGER NOT NULL DEFAULT 0")
        if "revoked_reason" not in tk_cols:
            self._conn.execute("ALTER TABLE trusted_keys ADD COLUMN revoked_reason TEXT NOT NULL DEFAULT ''")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------- GAMES ----------------
    @staticmethod
    def _row_to_game(row: sqlite3.Row) -> Game:
        return Game(
            id=row["id"],
            title=row["title"],
            platform=row["platform"],
            platform_id=row["platform_id"],
            install_dir=row["install_dir"],
            exe_path=row["exe_path"],
            launch_uri=row["launch_uri"],
            launch_args=row["launch_args"],
            cover_path=row["cover_path"],
            hero_path=row["hero_path"],
            save_dir=row["save_dir"],
            mods_dir=row["mods_dir"],
            favorite=bool(row["favorite"]),
            playtime_seconds=int(row["playtime_seconds"]),
            last_played=row["last_played"],
            auto_apply_profile_id=row["auto_apply_profile_id"],
        )

    def list_games(self) -> List[Game]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM games ORDER BY favorite DESC, title COLLATE NOCASE ASC"
            ).fetchall()
            return [self._row_to_game(r) for r in rows]

    def get_game(self, game_id: str) -> Optional[Game]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
            return self._row_to_game(row) if row else None

    def find_game_by_platform(self, platform: str, platform_id: str) -> Optional[Game]:
        if not platform_id:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM games WHERE platform = ? AND platform_id = ?",
                (platform, platform_id),
            ).fetchone()
            return self._row_to_game(row) if row else None

    def upsert_game(self, game: Game) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO games (
                    id, title, platform, platform_id, install_dir, exe_path, launch_uri,
                    launch_args, cover_path, hero_path, save_dir, mods_dir, favorite,
                    playtime_seconds, last_played, auto_apply_profile_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    platform=excluded.platform,
                    platform_id=excluded.platform_id,
                    install_dir=excluded.install_dir,
                    exe_path=excluded.exe_path,
                    launch_uri=excluded.launch_uri,
                    launch_args=excluded.launch_args,
                    cover_path=excluded.cover_path,
                    hero_path=excluded.hero_path,
                    save_dir=excluded.save_dir,
                    mods_dir=excluded.mods_dir,
                    favorite=excluded.favorite,
                    playtime_seconds=excluded.playtime_seconds,
                    last_played=excluded.last_played,
                    auto_apply_profile_id=excluded.auto_apply_profile_id
                """,
                (
                    game.id,
                    game.title,
                    game.platform,
                    game.platform_id,
                    game.install_dir,
                    game.exe_path,
                    game.launch_uri,
                    game.launch_args,
                    game.cover_path,
                    game.hero_path,
                    game.save_dir,
                    game.mods_dir,
                    int(game.favorite),
                    int(game.playtime_seconds),
                    game.last_played,
                    game.auto_apply_profile_id,
                ),
            )
            self._conn.commit()

    def delete_game(self, game_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
            self._conn.commit()

    def add_playtime(self, game_id: str, seconds: int) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self._conn.execute(
                "UPDATE games SET playtime_seconds = playtime_seconds + ?, last_played = ? WHERE id = ?",
                (int(seconds), now_iso(), game_id),
            )
            self._conn.commit()

    # ---------------- TRAINER MODS ----------------
    @staticmethod
    def _row_to_mod(row: sqlite3.Row) -> TrainerMod:
        keys = row.keys()
        return TrainerMod(
            id=row["id"],
            game_id=row["game_id"],
            name=row["name"],
            category=row["category"],
            mod_type=row["mod_type"],
            value_type=row["value_type"],
            address_expr=row["address_expr"],
            target_value=row["target_value"],
            min_value=float(row["min_value"]),
            max_value=float(row["max_value"]),
            step=float(row["step"]),
            hotkey=row["hotkey"],
            enabled=bool(row["enabled"]),
            description=row["description"],
            playstyle=row["playstyle"] if "playstyle" in keys and row["playstyle"] else "assist",
            pinned=bool(row["pinned"]) if "pinned" in keys else False,
        )

    def list_trainer_mods(self, game_id: str) -> List[TrainerMod]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trainer_mods WHERE game_id = ? ORDER BY category, name COLLATE NOCASE",
                (game_id,),
            ).fetchall()
            return [self._row_to_mod(r) for r in rows]

    def get_trainer_mod(self, mod_id: str) -> Optional[TrainerMod]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM trainer_mods WHERE id = ?", (mod_id,)).fetchone()
            return self._row_to_mod(row) if row else None

    def upsert_trainer_mod(self, mod: TrainerMod) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trainer_mods (
                    id, game_id, name, category, mod_type, value_type, address_expr,
                    target_value, min_value, max_value, step, hotkey, enabled, description,
                    playstyle, pinned
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    category=excluded.category,
                    mod_type=excluded.mod_type,
                    value_type=excluded.value_type,
                    address_expr=excluded.address_expr,
                    target_value=excluded.target_value,
                    min_value=excluded.min_value,
                    max_value=excluded.max_value,
                    step=excluded.step,
                    hotkey=excluded.hotkey,
                    enabled=excluded.enabled,
                    description=excluded.description,
                    playstyle=excluded.playstyle,
                    pinned=excluded.pinned
                """,
                (
                    mod.id,
                    mod.game_id,
                    mod.name,
                    mod.category,
                    mod.mod_type,
                    mod.value_type,
                    mod.address_expr,
                    str(mod.target_value),
                    float(mod.min_value),
                    float(mod.max_value),
                    float(mod.step),
                    mod.hotkey,
                    int(mod.enabled),
                    mod.description,
                    mod.playstyle or "assist",
                    int(mod.pinned),
                ),
            )
            self._conn.commit()

    def delete_trainer_mod(self, mod_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM trainer_mods WHERE id = ?", (mod_id,))
            self._conn.commit()

    # ---------------- PROFILES ----------------
    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> TrainerProfile:
        return TrainerProfile(
            id=row["id"],
            game_id=row["game_id"],
            name=row["name"],
            mod_states_json=row["mod_states_json"],
            is_default=bool(row["is_default"]),
        )

    def list_profiles(self, game_id: str) -> List[TrainerProfile]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trainer_profiles WHERE game_id = ? ORDER BY name COLLATE NOCASE",
                (game_id,),
            ).fetchall()
            return [self._row_to_profile(r) for r in rows]

    def get_profile(self, profile_id: str) -> Optional[TrainerProfile]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM trainer_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            return self._row_to_profile(row) if row else None

    def upsert_profile(self, profile: TrainerProfile) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trainer_profiles (id, game_id, name, mod_states_json, is_default)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    mod_states_json=excluded.mod_states_json,
                    is_default=excluded.is_default
                """,
                (
                    profile.id,
                    profile.game_id,
                    profile.name,
                    profile.mod_states_json,
                    int(profile.is_default),
                ),
            )
            self._conn.commit()

    def delete_profile(self, profile_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM trainer_profiles WHERE id = ?", (profile_id,))
            self._conn.commit()

    # ---------------- SAVE SNAPSHOTS ----------------
    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> SaveSnapshot:
        return SaveSnapshot(
            id=row["id"],
            game_id=row["game_id"],
            name=row["name"],
            notes=row["notes"],
            archive_path=row["archive_path"],
            size_bytes=int(row["size_bytes"]),
            created_at=row["created_at"],
        )

    def list_save_snapshots(self, game_id: str) -> List[SaveSnapshot]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM save_snapshots WHERE game_id = ? ORDER BY created_at DESC",
                (game_id,),
            ).fetchall()
            return [self._row_to_snapshot(r) for r in rows]

    def get_save_snapshot(self, snap_id: str) -> Optional[SaveSnapshot]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM save_snapshots WHERE id = ?", (snap_id,)
            ).fetchone()
            return self._row_to_snapshot(row) if row else None

    def insert_save_snapshot(self, snap: SaveSnapshot) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO save_snapshots (id, game_id, name, notes, archive_path, size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap.id,
                    snap.game_id,
                    snap.name,
                    snap.notes,
                    snap.archive_path,
                    int(snap.size_bytes),
                    snap.created_at or now_iso(),
                ),
            )
            self._conn.commit()

    def delete_save_snapshot(self, snap_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM save_snapshots WHERE id = ?", (snap_id,))
            self._conn.commit()

    # ---------------- LOCAL MODS ----------------
    @staticmethod
    def _row_to_local_mod(row: sqlite3.Row) -> LocalModEntry:
        return LocalModEntry(
            id=row["id"],
            game_id=row["game_id"],
            name=row["name"],
            source_path=row["source_path"],
            target_subdir=row["target_subdir"],
            enabled=bool(row["enabled"]),
            deployed_files_json=row["deployed_files_json"],
            created_at=row["created_at"],
        )

    def list_local_mods(self, game_id: str) -> List[LocalModEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM local_mods WHERE game_id = ? ORDER BY name COLLATE NOCASE",
                (game_id,),
            ).fetchall()
            return [self._row_to_local_mod(r) for r in rows]

    def get_local_mod(self, mod_id: str) -> Optional[LocalModEntry]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM local_mods WHERE id = ?", (mod_id,)).fetchone()
            return self._row_to_local_mod(row) if row else None

    def upsert_local_mod(self, entry: LocalModEntry) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO local_mods (
                    id, game_id, name, source_path, target_subdir, enabled, deployed_files_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    source_path=excluded.source_path,
                    target_subdir=excluded.target_subdir,
                    enabled=excluded.enabled,
                    deployed_files_json=excluded.deployed_files_json
                """,
                (
                    entry.id,
                    entry.game_id,
                    entry.name,
                    entry.source_path,
                    entry.target_subdir,
                    int(entry.enabled),
                    entry.deployed_files_json,
                    entry.created_at or now_iso(),
                ),
            )
            self._conn.commit()

    def delete_local_mod(self, mod_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM local_mods WHERE id = ?", (mod_id,))
            self._conn.commit()

    # ---------------- MAPS & PINS ----------------
    def list_maps(self, game_id: str) -> List[MapAsset]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM map_assets WHERE game_id = ? ORDER BY created_at DESC",
                (game_id,),
            ).fetchall()
            return [
                MapAsset(
                    id=r["id"],
                    game_id=r["game_id"],
                    name=r["name"],
                    image_path=r["image_path"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def insert_map(self, asset: MapAsset) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO map_assets (id, game_id, name, image_path, created_at) VALUES (?, ?, ?, ?, ?)",
                (asset.id, asset.game_id, asset.name, asset.image_path, asset.created_at or now_iso()),
            )
            self._conn.commit()

    def delete_map(self, map_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM map_assets WHERE id = ?", (map_id,))
            self._conn.commit()

    def list_map_pins(self, map_id: str) -> List[MapPin]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM map_pins WHERE map_id = ? ORDER BY title COLLATE NOCASE",
                (map_id,),
            ).fetchall()
            return [
                MapPin(
                    id=r["id"],
                    game_id=r["game_id"],
                    map_id=r["map_id"],
                    x_norm=float(r["x_norm"]),
                    y_norm=float(r["y_norm"]),
                    title=r["title"],
                    category=r["category"],
                    notes=r["notes"],
                    completed=bool(r["completed"]),
                )
                for r in rows
            ]

    def upsert_map_pin(self, pin: MapPin) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO map_pins (id, game_id, map_id, x_norm, y_norm, title, category, notes, completed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    x_norm=excluded.x_norm,
                    y_norm=excluded.y_norm,
                    title=excluded.title,
                    category=excluded.category,
                    notes=excluded.notes,
                    completed=excluded.completed
                """,
                (
                    pin.id,
                    pin.game_id,
                    pin.map_id,
                    float(pin.x_norm),
                    float(pin.y_norm),
                    pin.title,
                    pin.category,
                    pin.notes,
                    int(pin.completed),
                ),
            )
            self._conn.commit()

    def delete_map_pin(self, pin_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM map_pins WHERE id = ?", (pin_id,))
            self._conn.commit()

    # ---------------- GUIDES ----------------
    def list_guides(self, game_id: str) -> List[GuideNote]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM guide_notes WHERE game_id = ? ORDER BY updated_at DESC",
                (game_id,),
            ).fetchall()
            return [
                GuideNote(
                    id=r["id"],
                    game_id=r["game_id"],
                    title=r["title"],
                    content_md=r["content_md"],
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]

    def upsert_guide(self, note: GuideNote) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO guide_notes (id, game_id, title, content_md, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    content_md=excluded.content_md,
                    updated_at=excluded.updated_at
                """,
                (note.id, note.game_id, note.title, note.content_md, note.updated_at or now_iso()),
            )
            self._conn.commit()

    def delete_guide(self, note_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM guide_notes WHERE id = ?", (note_id,))
            self._conn.commit()

    # ---------------- GAME INSTALLATIONS ----------------
    def get_game_installation(self, game_id: str) -> Optional[GameInstallation]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM game_installations WHERE game_id = ?", (game_id,)
            ).fetchone()
            if not row:
                return None
            return GameInstallation(
                id=row["id"],
                game_id=row["game_id"],
                exe_path=row["exe_path"],
                file_version=row["file_version"],
                product_version=row["product_version"],
                exe_sha256=row["exe_sha256"],
                exe_size=int(row["exe_size"]),
                exe_mtime=float(row["exe_mtime"]),
                engine_type=row["engine_type"],
                mod_framework=row["mod_framework"],
                detected_at=row["detected_at"],
            )

    def upsert_game_installation(self, inst: GameInstallation) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO game_installations (
                    id, game_id, exe_path, file_version, product_version, exe_sha256,
                    exe_size, exe_mtime, engine_type, mod_framework, detected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id) DO UPDATE SET
                    exe_path=excluded.exe_path,
                    file_version=excluded.file_version,
                    product_version=excluded.product_version,
                    exe_sha256=excluded.exe_sha256,
                    exe_size=excluded.exe_size,
                    exe_mtime=excluded.exe_mtime,
                    engine_type=excluded.engine_type,
                    mod_framework=excluded.mod_framework,
                    detected_at=excluded.detected_at
                """,
                (
                    inst.id or new_id(),
                    inst.game_id,
                    inst.exe_path,
                    inst.file_version,
                    inst.product_version,
                    inst.exe_sha256,
                    int(inst.exe_size),
                    float(inst.exe_mtime),
                    inst.engine_type,
                    inst.mod_framework,
                    inst.detected_at or now_iso(),
                ),
            )
            self._conn.commit()

    # ---------------- CONTENT SOURCES ----------------
    def list_content_sources(self) -> List[ContentSource]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM content_sources ORDER BY source_type, name COLLATE NOCASE"
            ).fetchall()
            return [
                ContentSource(
                    id=r["id"],
                    name=r["name"],
                    source_type=r["source_type"],
                    location=r["location"],
                    enabled=bool(r["enabled"]),
                    last_sync_at=r["last_sync_at"],
                    last_status=r["last_status"],
                )
                for r in rows
            ]

    def get_content_source(self, source_id: str) -> Optional[ContentSource]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM content_sources WHERE id = ?", (source_id,)
            ).fetchone()
            if not r:
                return None
            return ContentSource(
                id=r["id"],
                name=r["name"],
                source_type=r["source_type"],
                location=r["location"],
                enabled=bool(r["enabled"]),
                last_sync_at=r["last_sync_at"],
                last_status=r["last_status"],
            )

    def upsert_content_source(self, src: ContentSource) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO content_sources (id, name, source_type, location, enabled, last_sync_at, last_status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    source_type=excluded.source_type,
                    location=excluded.location,
                    enabled=excluded.enabled,
                    last_sync_at=excluded.last_sync_at,
                    last_status=excluded.last_status
                """,
                (
                    src.id,
                    src.name,
                    src.source_type,
                    src.location,
                    int(src.enabled),
                    src.last_sync_at,
                    src.last_status,
                ),
            )
            self._conn.commit()

    def delete_content_source(self, source_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM content_sources WHERE id = ?", (source_id,))
            self._conn.commit()

    # ---------------- CATALOG TRAINERS & VERSIONS ----------------
    def upsert_catalog_trainer(self, row_dict: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO catalog_trainers (
                    id, source_id, game_title, game_match_json, name, creator,
                    latest_version, updated_at, platforms_json, deprecated,
                    deprecation_reason, trust_level, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    source_id=excluded.source_id,
                    game_title=excluded.game_title,
                    game_match_json=excluded.game_match_json,
                    name=excluded.name,
                    creator=excluded.creator,
                    latest_version=excluded.latest_version,
                    updated_at=excluded.updated_at,
                    platforms_json=excluded.platforms_json,
                    deprecated=excluded.deprecated,
                    deprecation_reason=excluded.deprecation_reason,
                    trust_level=excluded.trust_level,
                    payload_json=excluded.payload_json
                """,
                (
                    row_dict["id"],
                    row_dict.get("source_id", "official_local"),
                    row_dict.get("game_title", ""),
                    row_dict.get("game_match_json", "{}"),
                    row_dict.get("name", ""),
                    row_dict.get("creator", ""),
                    row_dict.get("latest_version", "1.0.0"),
                    row_dict.get("updated_at", ""),
                    row_dict.get("platforms_json", "[]"),
                    int(bool(row_dict.get("deprecated", False))),
                    row_dict.get("deprecation_reason", ""),
                    row_dict.get("trust_level", "local_verified"),
                    row_dict.get("payload_json", "{}"),
                ),
            )
            self._conn.commit()

    def list_catalog_trainers(self) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM catalog_trainers ORDER BY game_title COLLATE NOCASE, name COLLATE NOCASE"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_catalog_trainer(self, trainer_id: str) -> Optional[dict]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM catalog_trainers WHERE id = ?", (trainer_id,)
            ).fetchone()
            return dict(r) if r else None

    def upsert_trainer_version(self, row_dict: dict) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trainer_versions (
                    id, trainer_id, version, updated_at, compatible_versions_json,
                    compatible_hashes_json, integrity_sha256, changelog_json,
                    deprecated, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trainer_id, version) DO UPDATE SET
                    updated_at=excluded.updated_at,
                    compatible_versions_json=excluded.compatible_versions_json,
                    compatible_hashes_json=excluded.compatible_hashes_json,
                    integrity_sha256=excluded.integrity_sha256,
                    changelog_json=excluded.changelog_json,
                    deprecated=excluded.deprecated,
                    payload_json=excluded.payload_json
                """,
                (
                    row_dict.get("id") or new_id(),
                    row_dict["trainer_id"],
                    row_dict["version"],
                    row_dict.get("updated_at", ""),
                    row_dict.get("compatible_versions_json", "[]"),
                    row_dict.get("compatible_hashes_json", "[]"),
                    row_dict.get("integrity_sha256", ""),
                    row_dict.get("changelog_json", "[]"),
                    int(bool(row_dict.get("deprecated", False))),
                    row_dict.get("payload_json", "{}"),
                ),
            )
            self._conn.commit()

    def list_trainer_versions(self, trainer_id: str) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trainer_versions WHERE trainer_id = ? ORDER BY updated_at DESC, version DESC",
                (trainer_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- COMPATIBILITY RECORDS ----------------
    def get_compatibility_record(self, game_id: str, trainer_id: str) -> Optional[CompatibilityResult]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM compatibility_records WHERE game_id = ? AND trainer_id = ?",
                (game_id, trainer_id),
            ).fetchone()
            if not r:
                return None
            return CompatibilityResult(
                id=r["id"],
                game_id=r["game_id"],
                trainer_id=r["trainer_id"],
                trainer_version=r["trainer_version"],
                detected_version=r["detected_version"],
                detected_hash=r["detected_hash"],
                status=r["status"],
                reason=r["reason"],
                allow_execution=bool(r["allow_execution"]),
                checked_at=r["checked_at"],
            )

    def upsert_compatibility_record(self, rec: CompatibilityResult) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO compatibility_records (
                    id, game_id, trainer_id, trainer_version, detected_version,
                    detected_hash, status, reason, allow_execution, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, trainer_id) DO UPDATE SET
                    trainer_version=excluded.trainer_version,
                    detected_version=excluded.detected_version,
                    detected_hash=excluded.detected_hash,
                    status=excluded.status,
                    reason=excluded.reason,
                    allow_execution=excluded.allow_execution,
                    checked_at=excluded.checked_at
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.trainer_id,
                    rec.trainer_version,
                    rec.detected_version,
                    rec.detected_hash,
                    rec.status,
                    rec.reason,
                    int(rec.allow_execution),
                    rec.checked_at or now_iso(),
                ),
            )
            self._conn.commit()

    # ---------------- INSTALLED CONTENT ----------------
    def list_installed_content(self, game_id: Optional[str] = None) -> List[InstalledContent]:
        with self._lock:
            if game_id:
                rows = self._conn.execute(
                    "SELECT * FROM installed_content WHERE game_id = ? ORDER BY installed_at DESC",
                    (game_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM installed_content ORDER BY installed_at DESC"
                ).fetchall()
            return [
                InstalledContent(
                    id=r["id"],
                    game_id=r["game_id"],
                    trainer_id=r["trainer_id"],
                    trainer_version=r["trainer_version"],
                    installed_at=r["installed_at"],
                    package_hash=r["package_hash"],
                    active=bool(r["active"]),
                    mod_ids_json=r["mod_ids_json"],
                )
                for r in rows
            ]

    def get_installed_content(self, game_id: str, trainer_id: str) -> Optional[InstalledContent]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM installed_content WHERE game_id = ? AND trainer_id = ?",
                (game_id, trainer_id),
            ).fetchone()
            if not r:
                return None
            return InstalledContent(
                id=r["id"],
                game_id=r["game_id"],
                trainer_id=r["trainer_id"],
                trainer_version=r["trainer_version"],
                installed_at=r["installed_at"],
                package_hash=r["package_hash"],
                active=bool(r["active"]),
                mod_ids_json=r["mod_ids_json"],
            )

    def upsert_installed_content(self, entry: InstalledContent) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO installed_content (
                    id, game_id, trainer_id, trainer_version, installed_at,
                    package_hash, active, mod_ids_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, trainer_id) DO UPDATE SET
                    trainer_version=excluded.trainer_version,
                    installed_at=excluded.installed_at,
                    package_hash=excluded.package_hash,
                    active=excluded.active,
                    mod_ids_json=excluded.mod_ids_json
                """,
                (
                    entry.id or new_id(),
                    entry.game_id,
                    entry.trainer_id,
                    entry.trainer_version,
                    entry.installed_at or now_iso(),
                    entry.package_hash,
                    int(entry.active),
                    entry.mod_ids_json,
                ),
            )
            self._conn.commit()

    def delete_installed_content(self, game_id: str, trainer_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM installed_content WHERE game_id = ? AND trainer_id = ?",
                (game_id, trainer_id),
            )
            self._conn.commit()

    # ---------------- DOWNLOAD & EXECUTION HISTORY ----------------
    def add_download_record(self, rec: DownloadRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO download_history (id, source_id, trainer_id, trainer_version, status, message, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id or new_id(),
                    rec.source_id,
                    rec.trainer_id,
                    rec.trainer_version,
                    rec.status,
                    rec.message,
                    rec.timestamp or now_iso(),
                ),
            )
            self._conn.commit()

    def list_download_history(self, limit: int = 50) -> List[DownloadRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM download_history ORDER BY timestamp DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [
                DownloadRecord(
                    id=r["id"],
                    source_id=r["source_id"],
                    trainer_id=r["trainer_id"],
                    trainer_version=r["trainer_version"],
                    status=r["status"],
                    message=r["message"],
                    timestamp=r["timestamp"],
                )
                for r in rows
            ]

    def add_execution_record(self, rec: ExecutionRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO execution_history (
                    id, game_id, trainer_id, option_id, option_name, action, pid, success, message, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.trainer_id,
                    rec.option_id,
                    rec.option_name,
                    rec.action,
                    int(rec.pid),
                    int(rec.success),
                    rec.message,
                    rec.timestamp or now_iso(),
                ),
            )
            self._conn.commit()

    def list_execution_history(self, game_id: Optional[str] = None, limit: int = 100) -> List[ExecutionRecord]:
        with self._lock:
            if game_id:
                rows = self._conn.execute(
                    "SELECT * FROM execution_history WHERE game_id = ? ORDER BY timestamp DESC LIMIT ?",
                    (game_id, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM execution_history ORDER BY timestamp DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [
                ExecutionRecord(
                    id=r["id"],
                    game_id=r["game_id"],
                    trainer_id=r["trainer_id"],
                    option_id=r["option_id"],
                    option_name=r["option_name"],
                    action=r["action"],
                    pid=int(r["pid"]),
                    success=bool(r["success"]),
                    message=r["message"],
                    timestamp=r["timestamp"],
                )
                for r in rows
            ]

    # ---------------- ENGINEERING REPORTS ----------------
    @staticmethod
    def _row_to_report(r: sqlite3.Row) -> EngineeringReport:
        return EngineeringReport(
            id=r["id"],
            game_id=r["game_id"],
            exe_path=r["exe_path"],
            exe_sha256=r["exe_sha256"],
            file_version=r["file_version"],
            product_version=r["product_version"],
            architecture=r["architecture"],
            subsystem=r["subsystem"],
            engine_type=r["engine_type"],
            engine_variant=r["engine_variant"],
            mod_frameworks_json=r["mod_frameworks_json"],
            imports_summary_json=r["imports_summary_json"],
            sections_summary_json=r["sections_summary_json"],
            packed_hint=bool(r["packed_hint"]),
            opportunities_json=r["opportunities_json"],
            version_diff_json=r["version_diff_json"],
            analyzed_at=r["analyzed_at"],
        )

    def insert_engineering_report(self, rep: EngineeringReport) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO engineering_reports (
                    id, game_id, exe_path, exe_sha256, file_version, product_version,
                    architecture, subsystem, engine_type, engine_variant,
                    mod_frameworks_json, imports_summary_json, sections_summary_json,
                    packed_hint, opportunities_json, version_diff_json, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rep.id or new_id(),
                    rep.game_id,
                    rep.exe_path,
                    rep.exe_sha256,
                    rep.file_version,
                    rep.product_version,
                    rep.architecture,
                    rep.subsystem,
                    rep.engine_type,
                    rep.engine_variant,
                    rep.mod_frameworks_json,
                    rep.imports_summary_json,
                    rep.sections_summary_json,
                    int(rep.packed_hint),
                    rep.opportunities_json,
                    rep.version_diff_json,
                    rep.analyzed_at or now_iso(),
                ),
            )
            self._conn.commit()

    def get_latest_engineering_report(self, game_id: str) -> Optional[EngineeringReport]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM engineering_reports WHERE game_id = ? ORDER BY analyzed_at DESC, rowid DESC LIMIT 1",
                (game_id,),
            ).fetchone()
            return self._row_to_report(r) if r else None

    def list_engineering_reports(self, game_id: Optional[str] = None, limit: int = 50) -> List[EngineeringReport]:
        with self._lock:
            if game_id:
                rows = self._conn.execute(
                    "SELECT * FROM engineering_reports WHERE game_id = ? ORDER BY analyzed_at DESC, rowid DESC LIMIT ?",
                    (game_id, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM engineering_reports ORDER BY analyzed_at DESC, rowid DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._row_to_report(r) for r in rows]

    # ---------------- MEMORY DISCOVERIES ----------------
    @staticmethod
    def _row_to_discovery(r: sqlite3.Row) -> MemoryDiscovery:
        return MemoryDiscovery(
            id=r["id"],
            game_id=r["game_id"],
            label=r["label"],
            category=r["category"],
            playstyle=r["playstyle"],
            control_type=r["control_type"],
            value_type=r["value_type"],
            address_expr=r["address_expr"],
            original_value=r["original_value"],
            target_value=r["target_value"],
            min_value=float(r["min_value"]),
            max_value=float(r["max_value"]),
            step=float(r["step"]),
            validation_state=r["validation_state"],
            evidence_json=r["evidence_json"],
            build_version=r["build_version"],
            build_hash=r["build_hash"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def upsert_memory_discovery(self, d: MemoryDiscovery) -> None:
        now = now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memory_discoveries (
                    id, game_id, label, category, playstyle, control_type, value_type,
                    address_expr, original_value, target_value, min_value, max_value, step,
                    validation_state, evidence_json, build_version, build_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    label=excluded.label,
                    category=excluded.category,
                    playstyle=excluded.playstyle,
                    control_type=excluded.control_type,
                    value_type=excluded.value_type,
                    address_expr=excluded.address_expr,
                    original_value=excluded.original_value,
                    target_value=excluded.target_value,
                    min_value=excluded.min_value,
                    max_value=excluded.max_value,
                    step=excluded.step,
                    validation_state=excluded.validation_state,
                    evidence_json=excluded.evidence_json,
                    build_version=excluded.build_version,
                    build_hash=excluded.build_hash,
                    updated_at=excluded.updated_at
                """,
                (
                    d.id or new_id(),
                    d.game_id,
                    d.label,
                    d.category,
                    d.playstyle,
                    d.control_type,
                    d.value_type,
                    d.address_expr,
                    str(d.original_value),
                    str(d.target_value),
                    float(d.min_value),
                    float(d.max_value),
                    float(d.step),
                    d.validation_state,
                    d.evidence_json,
                    d.build_version,
                    d.build_hash,
                    d.created_at or now,
                    now,
                ),
            )
            self._conn.commit()

    def get_memory_discovery(self, discovery_id: str) -> Optional[MemoryDiscovery]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM memory_discoveries WHERE id = ?", (discovery_id,)
            ).fetchone()
            return self._row_to_discovery(r) if r else None

    def list_memory_discoveries(self, game_id: str) -> List[MemoryDiscovery]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memory_discoveries WHERE game_id = ? ORDER BY updated_at DESC, label COLLATE NOCASE",
                (game_id,),
            ).fetchall()
            return [self._row_to_discovery(r) for r in rows]

    def delete_memory_discovery(self, discovery_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM memory_discoveries WHERE id = ?", (discovery_id,))
            self._conn.commit()

    # ---------------- GENERATED MODS ----------------
    def insert_generated_mod(self, rec: GeneratedModRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO generated_mods (
                    id, game_id, local_mod_id, name, mod_kind, game_version,
                    manifest_json, origin, license_name, package_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.local_mod_id,
                    rec.name,
                    rec.mod_kind,
                    rec.game_version,
                    rec.manifest_json,
                    rec.origin,
                    rec.license_name,
                    rec.package_sha256,
                    rec.created_at or now_iso(),
                ),
            )
            self._conn.commit()

    def list_generated_mods(self, game_id: Optional[str] = None) -> List[GeneratedModRecord]:
        with self._lock:
            if game_id:
                rows = self._conn.execute(
                    "SELECT * FROM generated_mods WHERE game_id = ? ORDER BY created_at DESC",
                    (game_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM generated_mods ORDER BY created_at DESC"
                ).fetchall()
            return [
                GeneratedModRecord(
                    id=r["id"],
                    game_id=r["game_id"],
                    local_mod_id=r["local_mod_id"],
                    name=r["name"],
                    mod_kind=r["mod_kind"],
                    game_version=r["game_version"],
                    manifest_json=r["manifest_json"],
                    origin=r["origin"],
                    license_name=r["license_name"],
                    package_sha256=r["package_sha256"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    # ---------------- IMPORT AUDITS ----------------
    @staticmethod
    def _row_to_audit(r: sqlite3.Row) -> ImportAuditRecord:
        return ImportAuditRecord(
            id=r["id"],
            game_id=r["game_id"],
            source_path=r["source_path"],
            file_name=r["file_name"],
            detected_format=r["detected_format"],
            sha256=r["sha256"],
            size_bytes=int(r["size_bytes"]),
            origin=r["origin"],
            license_detected=r["license_detected"],
            attribution=r["attribution"],
            risk_level=r["risk_level"],
            findings_json=r["findings_json"],
            status=r["status"],
            audited_at=r["audited_at"],
        )

    def upsert_import_audit(self, rec: ImportAuditRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO import_audits (
                    id, game_id, source_path, file_name, detected_format, sha256,
                    size_bytes, origin, license_detected, attribution, risk_level,
                    findings_json, status, audited_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    findings_json=excluded.findings_json,
                    risk_level=excluded.risk_level,
                    license_detected=excluded.license_detected,
                    attribution=excluded.attribution
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.source_path,
                    rec.file_name,
                    rec.detected_format,
                    rec.sha256,
                    int(rec.size_bytes),
                    rec.origin,
                    rec.license_detected,
                    rec.attribution,
                    rec.risk_level,
                    rec.findings_json,
                    rec.status,
                    rec.audited_at or now_iso(),
                ),
            )
            self._conn.commit()

    def get_import_audit(self, audit_id: str) -> Optional[ImportAuditRecord]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM import_audits WHERE id = ?", (audit_id,)
            ).fetchone()
            return self._row_to_audit(r) if r else None

    def list_import_audits(self, limit: int = 100) -> List[ImportAuditRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM import_audits ORDER BY audited_at DESC, rowid DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [self._row_to_audit(r) for r in rows]

    # ---------------- TRUSTED KEYS ----------------
    def upsert_trusted_key(self, tk: TrustedKey) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trusted_keys (
                    key_id, label, public_key_hex, algorithm, origin, enabled, revoked, revoked_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key_id) DO UPDATE SET
                    label=excluded.label,
                    public_key_hex=excluded.public_key_hex,
                    algorithm=excluded.algorithm,
                    origin=excluded.origin,
                    enabled=excluded.enabled,
                    revoked=excluded.revoked,
                    revoked_reason=excluded.revoked_reason
                """,
                (
                    tk.key_id,
                    tk.label,
                    tk.public_key_hex,
                    tk.algorithm,
                    tk.origin,
                    int(tk.enabled),
                    int(tk.revoked),
                    tk.revoked_reason,
                    tk.created_at or now_iso(),
                ),
            )
            self._conn.commit()

    def get_trusted_key(self, key_id: str) -> Optional[TrustedKey]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM trusted_keys WHERE key_id = ?", (key_id,)
            ).fetchone()
            if not r:
                return None
            keys = r.keys()
            return TrustedKey(
                key_id=r["key_id"],
                label=r["label"],
                public_key_hex=r["public_key_hex"],
                algorithm=r["algorithm"],
                origin=r["origin"],
                enabled=bool(r["enabled"]),
                revoked=bool(r["revoked"]) if "revoked" in keys else False,
                revoked_reason=r["revoked_reason"] if "revoked_reason" in keys else "",
                created_at=r["created_at"],
            )

    def list_trusted_keys(self) -> List[TrustedKey]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trusted_keys ORDER BY created_at DESC, label COLLATE NOCASE"
            ).fetchall()
            out: List[TrustedKey] = []
            for r in rows:
                keys = r.keys()
                out.append(
                    TrustedKey(
                        key_id=r["key_id"],
                        label=r["label"],
                        public_key_hex=r["public_key_hex"],
                        algorithm=r["algorithm"],
                        origin=r["origin"],
                        enabled=bool(r["enabled"]),
                        revoked=bool(r["revoked"]) if "revoked" in keys else False,
                        revoked_reason=r["revoked_reason"] if "revoked_reason" in keys else "",
                        created_at=r["created_at"],
                    )
                )
            return out

    def delete_trusted_key(self, key_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM trusted_keys WHERE key_id = ?", (key_id,))
            self._conn.commit()

    # ---------------- EXTRACTION RECORDS ----------------
    def insert_extraction_record(self, rec: ExtractionRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO extraction_records (
                    id, game_id, source_path, source_sha256, format_detected,
                    tool_used, result_status, output_sha256, license_note,
                    origin, limitations, extracted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.source_path,
                    rec.source_sha256,
                    rec.format_detected,
                    rec.tool_used,
                    rec.result_status,
                    rec.output_sha256,
                    rec.license_note,
                    rec.origin,
                    rec.limitations,
                    rec.extracted_at or now_iso(),
                ),
            )
            self._conn.commit()

    def list_extraction_records(self, game_id: Optional[str] = None, limit: int = 100) -> List[ExtractionRecord]:
        with self._lock:
            if game_id:
                rows = self._conn.execute(
                    "SELECT * FROM extraction_records WHERE game_id = ? ORDER BY extracted_at DESC LIMIT ?",
                    (game_id, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM extraction_records ORDER BY extracted_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [
                ExtractionRecord(
                    id=r["id"],
                    game_id=r["game_id"],
                    source_path=r["source_path"],
                    source_sha256=r["source_sha256"],
                    format_detected=r["format_detected"],
                    tool_used=r["tool_used"],
                    result_status=r["result_status"],
                    output_sha256=r["output_sha256"],
                    license_note=r["license_note"],
                    origin=r["origin"],
                    limitations=r["limitations"],
                    extracted_at=r["extracted_at"],
                )
                for r in rows
            ]

    # ---------------- EXTERNAL MODS (NEXUS CACHE) ----------------
    @staticmethod
    def _row_to_ext_mod(r: sqlite3.Row) -> ExternalMod:
        return ExternalMod(
            id=r["id"],
            provider=r["provider"],
            game_domain=r["game_domain"],
            game_numeric_id=int(r["game_numeric_id"]),
            mod_id=int(r["mod_id"]),
            name=r["name"],
            summary=r["summary"],
            description=r["description"],
            author=r["author"],
            version=r["version"],
            category_name=r["category_name"],
            category_id=int(r["category_id"]),
            downloads=int(r["downloads"]),
            endorsements=int(r["endorsements"]),
            picture_url=r["picture_url"],
            page_url=r["page_url"],
            status=r["status"],
            adult=bool(r["adult"]),
            requirements_json=r["requirements_json"],
            dlc_requirements_json=r["dlc_requirements_json"],
            updated_at=r["updated_at"],
            fetched_at=r["fetched_at"],
        )

    def upsert_external_mod(self, m: ExternalMod) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO external_mods (
                    id, provider, game_domain, game_numeric_id, mod_id, name, summary,
                    description, author, version, category_name, category_id, downloads,
                    endorsements, picture_url, page_url, status, adult, requirements_json,
                    dlc_requirements_json, updated_at, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    game_numeric_id=excluded.game_numeric_id,
                    name=excluded.name,
                    summary=excluded.summary,
                    description=excluded.description,
                    author=excluded.author,
                    version=excluded.version,
                    category_name=excluded.category_name,
                    category_id=excluded.category_id,
                    downloads=excluded.downloads,
                    endorsements=excluded.endorsements,
                    picture_url=excluded.picture_url,
                    page_url=excluded.page_url,
                    status=excluded.status,
                    adult=excluded.adult,
                    requirements_json=excluded.requirements_json,
                    dlc_requirements_json=excluded.dlc_requirements_json,
                    updated_at=excluded.updated_at,
                    fetched_at=excluded.fetched_at
                """,
                (
                    m.id,
                    m.provider,
                    m.game_domain,
                    int(m.game_numeric_id),
                    int(m.mod_id),
                    m.name,
                    m.summary,
                    m.description,
                    m.author,
                    m.version,
                    m.category_name,
                    int(m.category_id),
                    int(m.downloads),
                    int(m.endorsements),
                    m.picture_url,
                    m.page_url,
                    m.status,
                    int(m.adult),
                    m.requirements_json,
                    m.dlc_requirements_json,
                    m.updated_at,
                    m.fetched_at or now_iso(),
                ),
            )
            self._conn.commit()

    def get_external_mod(self, ext_mod_id: str) -> Optional[ExternalMod]:
        with self._lock:
            r = self._conn.execute("SELECT * FROM external_mods WHERE id = ?", (ext_mod_id,)).fetchone()
            return self._row_to_ext_mod(r) if r else None

    def list_external_mods(
        self,
        game_domain: str = "",
        query: str = "",
        category: str = "",
        sort_by: str = "endorsements",
    ) -> List[ExternalMod]:
        clauses: List[str] = []
        params: List[object] = []
        if game_domain:
            clauses.append("game_domain = ?")
            params.append(game_domain.lower())
        if query:
            clauses.append("(name LIKE ? OR summary LIKE ? OR author LIKE ?)")
            like = f"%{query.strip()}%"
            params.extend([like, like, like])
        if category and category.lower() != "all":
            clauses.append("category_name = ?")
            params.append(category)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = {
            "endorsements": "endorsements DESC, downloads DESC",
            "downloads": "downloads DESC, endorsements DESC",
            "updated": "updated_at DESC",
            "name": "name COLLATE NOCASE ASC",
        }.get(sort_by, "endorsements DESC")
        with self._lock:
            rows = self._conn.execute(f"SELECT * FROM external_mods {where} ORDER BY {order}", params).fetchall()
            return [self._row_to_ext_mod(r) for r in rows]

    def upsert_external_mod_file(self, f: ExternalModFile) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO external_mod_files (
                    id, external_mod_id, file_id, name, version, category,
                    size_bytes, uploaded_at, description, changelog_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    version=excluded.version,
                    category=excluded.category,
                    size_bytes=excluded.size_bytes,
                    uploaded_at=excluded.uploaded_at,
                    description=excluded.description,
                    changelog_json=excluded.changelog_json
                """,
                (
                    f.id,
                    f.external_mod_id,
                    int(f.file_id),
                    f.name,
                    f.version,
                    f.category,
                    int(f.size_bytes),
                    f.uploaded_at,
                    f.description,
                    f.changelog_json,
                ),
            )
            self._conn.commit()

    def list_external_mod_files(self, external_mod_id: str) -> List[ExternalModFile]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM external_mod_files WHERE external_mod_id = ? ORDER BY uploaded_at DESC, file_id DESC",
                (external_mod_id,),
            ).fetchall()
            return [
                ExternalModFile(
                    id=r["id"],
                    external_mod_id=r["external_mod_id"],
                    file_id=int(r["file_id"]),
                    name=r["name"],
                    version=r["version"],
                    category=r["category"],
                    size_bytes=int(r["size_bytes"]),
                    uploaded_at=r["uploaded_at"],
                    description=r["description"],
                    changelog_json=r["changelog_json"],
                )
                for r in rows
            ]

    # ---------------- MOD DEPENDENCIES ----------------
    def upsert_mod_dependency(self, dep: ModDependencyRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO mod_dependencies (
                    id, game_id, dep_id, name, status, detected_version,
                    detected_path, official_url, notes, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, dep_id) DO UPDATE SET
                    name=excluded.name,
                    status=excluded.status,
                    detected_version=excluded.detected_version,
                    detected_path=excluded.detected_path,
                    official_url=excluded.official_url,
                    notes=excluded.notes,
                    checked_at=excluded.checked_at
                """,
                (
                    dep.id or new_id(),
                    dep.game_id,
                    dep.dep_id,
                    dep.name,
                    dep.status,
                    dep.detected_version,
                    dep.detected_path,
                    dep.official_url,
                    dep.notes,
                    dep.checked_at or now_iso(),
                ),
            )
            self._conn.commit()

    def list_mod_dependencies(self, game_id: str) -> List[ModDependencyRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM mod_dependencies WHERE game_id = ? ORDER BY name COLLATE NOCASE",
                (game_id,),
            ).fetchall()
            return [
                ModDependencyRecord(
                    id=r["id"],
                    game_id=r["game_id"],
                    dep_id=r["dep_id"],
                    name=r["name"],
                    status=r["status"],
                    detected_version=r["detected_version"],
                    detected_path=r["detected_path"],
                    official_url=r["official_url"],
                    notes=r["notes"],
                    checked_at=r["checked_at"],
                )
                for r in rows
            ]

    # ---------------- MOD INSTALL HISTORY ----------------
    @staticmethod
    def _row_to_install(r: sqlite3.Row) -> ModInstallRecord:
        return ModInstallRecord(
            id=r["id"],
            game_id=r["game_id"],
            local_mod_id=r["local_mod_id"],
            external_mod_id=r["external_mod_id"],
            mod_name=r["mod_name"],
            version=r["version"],
            source=r["source"],
            mod_format=r["mod_format"],
            target_root=r["target_root"],
            source_sha256=r["source_sha256"],
            installed_files_json=r["installed_files_json"],
            dependencies_json=r["dependencies_json"],
            status=r["status"],
            installed_at=r["installed_at"],
            removed_at=r["removed_at"],
        )

    def upsert_mod_install(self, rec: ModInstallRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO mod_install_history (
                    id, game_id, local_mod_id, external_mod_id, mod_name, version,
                    source, mod_format, target_root, source_sha256,
                    installed_files_json, dependencies_json, status, installed_at, removed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    removed_at=excluded.removed_at,
                    installed_files_json=excluded.installed_files_json
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.local_mod_id,
                    rec.external_mod_id,
                    rec.mod_name,
                    rec.version,
                    rec.source,
                    rec.mod_format,
                    rec.target_root,
                    rec.source_sha256,
                    rec.installed_files_json,
                    rec.dependencies_json,
                    rec.status,
                    rec.installed_at or now_iso(),
                    rec.removed_at,
                ),
            )
            self._conn.commit()

    def get_mod_install(self, install_id: str) -> Optional[ModInstallRecord]:
        with self._lock:
            r = self._conn.execute("SELECT * FROM mod_install_history WHERE id = ?", (install_id,)).fetchone()
            return self._row_to_install(r) if r else None

    def list_mod_installs(self, game_id: str) -> List[ModInstallRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM mod_install_history WHERE game_id = ? ORDER BY installed_at DESC, rowid DESC",
                (game_id,),
            ).fetchall()
            return [self._row_to_install(r) for r in rows]

    # ---------------- MOD PROVENANCE ----------------
    def insert_mod_provenance(self, rec: ModProvenanceRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO mod_provenance (
                    id, game_id, item_kind, item_id, compat_status, evidence_stage, notes, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id or new_id(),
                    rec.game_id,
                    rec.item_kind,
                    rec.item_id,
                    rec.compat_status,
                    rec.evidence_stage,
                    rec.notes,
                    rec.recorded_at or now_iso(),
                ),
            )
            self._conn.commit()

    def list_mod_provenance(self, game_id: str, item_id: Optional[str] = None) -> List[ModProvenanceRecord]:
        with self._lock:
            if item_id:
                rows = self._conn.execute(
                    "SELECT * FROM mod_provenance WHERE game_id = ? AND item_id = ? ORDER BY recorded_at DESC",
                    (game_id, item_id),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM mod_provenance WHERE game_id = ? ORDER BY recorded_at DESC",
                    (game_id,),
                ).fetchall()
            return [
                ModProvenanceRecord(
                    id=r["id"],
                    game_id=r["game_id"],
                    item_kind=r["item_kind"],
                    item_id=r["item_id"],
                    compat_status=r["compat_status"],
                    evidence_stage=r["evidence_stage"],
                    notes=r["notes"],
                    recorded_at=r["recorded_at"],
                )
                for r in rows
            ]

    # ---------------- EXTERNAL TRAINER ENTRIES ----------------
    @staticmethod
    def _row_to_ext_trainer(r: sqlite3.Row) -> ExternalTrainerEntry:
        return ExternalTrainerEntry(
            id=r["id"],
            canonical_key=r["canonical_key"],
            game_title=r["game_title"],
            game_appid=r["game_appid"],
            name=r["name"],
            author=r["author"],
            version=r["version"],
            integration_mode=r["integration_mode"],
            file_size=int(r["file_size"]),
            file_sha256=r["file_sha256"],
            sources_json=r["sources_json"],
            page_url=r["page_url"],
            local_path=r["local_path"],
            compat_level=r["compat_level"],
            security_risk=r["security_risk"],
            inspection_json=r["inspection_json"],
            features_json=r["features_json"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def upsert_external_trainer(self, entry: ExternalTrainerEntry) -> None:
        ts = now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO external_trainer_entries (
                    id, canonical_key, game_title, game_appid, name, author, version,
                    integration_mode, file_size, file_sha256, sources_json, page_url,
                    local_path, compat_level, security_risk, inspection_json,
                    features_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_key) DO UPDATE SET
                    game_title=excluded.game_title,
                    game_appid=excluded.game_appid,
                    name=excluded.name,
                    author=excluded.author,
                    version=excluded.version,
                    integration_mode=excluded.integration_mode,
                    file_size=excluded.file_size,
                    file_sha256=CASE WHEN excluded.file_sha256 != '' THEN excluded.file_sha256 ELSE external_trainer_entries.file_sha256 END,
                    sources_json=excluded.sources_json,
                    page_url=CASE WHEN excluded.page_url != '' THEN excluded.page_url ELSE external_trainer_entries.page_url END,
                    local_path=CASE WHEN excluded.local_path != '' THEN excluded.local_path ELSE external_trainer_entries.local_path END,
                    compat_level=excluded.compat_level,
                    security_risk=excluded.security_risk,
                    inspection_json=excluded.inspection_json,
                    features_json=excluded.features_json,
                    updated_at=excluded.updated_at
                """,
                (
                    entry.id or new_id(),
                    entry.canonical_key,
                    entry.game_title,
                    entry.game_appid,
                    entry.name,
                    entry.author,
                    entry.version,
                    entry.integration_mode,
                    int(entry.file_size),
                    entry.file_sha256,
                    entry.sources_json,
                    entry.page_url,
                    entry.local_path,
                    entry.compat_level,
                    entry.security_risk,
                    entry.inspection_json,
                    entry.features_json,
                    entry.created_at or ts,
                    entry.updated_at or ts,
                ),
            )
            self._conn.commit()

    def get_external_trainer(self, entry_id: str) -> Optional[ExternalTrainerEntry]:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM external_trainer_entries WHERE id = ? OR canonical_key = ?",
                (entry_id, entry_id),
            ).fetchone()
            return self._row_to_ext_trainer(r) if r else None

    def list_external_trainers(self, game_appid: str = "", game_title: str = "") -> List[ExternalTrainerEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM external_trainer_entries ORDER BY updated_at DESC, name COLLATE NOCASE"
            ).fetchall()
            items = [self._row_to_ext_trainer(r) for r in rows]
        if game_appid or game_title:
            aid = str(game_appid or "").strip()
            tl = (game_title or "").strip().lower()
            items = [
                e for e in items
                if (aid and e.game_appid == aid)
                or (tl and (tl in (e.game_title or "").lower() or tl in (e.name or "").lower()))
            ]
        return items

    def delete_external_trainer(self, entry_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM external_trainer_entries WHERE id = ?", (entry_id,))
            self._conn.commit()

    # ---------------- TRAINER FEATURE PREFS ----------------
    def upsert_trainer_feature_pref(self, pref: TrainerFeaturePref) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trainer_feature_prefs (
                    id, game_id, trainer_id, feature_id, pinned, favorite, custom_hotkey, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, trainer_id, feature_id) DO UPDATE SET
                    pinned=excluded.pinned,
                    favorite=excluded.favorite,
                    custom_hotkey=excluded.custom_hotkey,
                    updated_at=excluded.updated_at
                """,
                (
                    pref.id or new_id(),
                    pref.game_id,
                    pref.trainer_id,
                    pref.feature_id,
                    int(bool(pref.pinned)),
                    int(bool(pref.favorite)),
                    pref.custom_hotkey,
                    pref.updated_at or now_iso(),
                ),
            )
            self._conn.commit()

    def list_trainer_feature_prefs(self, game_id: str, trainer_id: str = "") -> List[TrainerFeaturePref]:
        with self._lock:
            if trainer_id:
                rows = self._conn.execute(
                    "SELECT * FROM trainer_feature_prefs WHERE game_id = ? AND trainer_id = ?",
                    (game_id, trainer_id),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM trainer_feature_prefs WHERE game_id = ?",
                    (game_id,),
                ).fetchall()
            return [
                TrainerFeaturePref(
                    id=r["id"],
                    game_id=r["game_id"],
                    trainer_id=r["trainer_id"],
                    feature_id=r["feature_id"],
                    pinned=bool(r["pinned"]),
                    favorite=bool(r["favorite"]),
                    custom_hotkey=r["custom_hotkey"],
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]

    # ---------------- JSON BACKUP / RESTORE ----------------
    def export_backup_json(self, output_path: Path) -> None:
        tables = [
            "games",
            "trainer_mods",
            "trainer_profiles",
            "save_snapshots",
            "local_mods",
            "map_assets",
            "map_pins",
            "guide_notes",
            "game_installations",
            "content_sources",
            "catalog_trainers",
            "trainer_versions",
            "compatibility_records",
            "installed_content",
            "download_history",
            "execution_history",
            "engineering_reports",
            "memory_discoveries",
            "generated_mods",
            "import_audits",
            "trusted_keys",
            "extraction_records",
            "external_mods",
            "external_mod_files",
            "mod_dependencies",
            "mod_install_history",
            "mod_provenance",
            "external_trainer_entries",
            "trainer_feature_prefs",
        ]
        dump: dict = {"schema_version": 6, "exported_at": now_iso(), "tables": {}}
        with self._lock:
            for t in tables:
                rows = self._conn.execute(f"SELECT * FROM {t}").fetchall()
                dump["tables"][t] = [dict(r) for r in rows]
        output_path.write_text(json.dumps(dump, indent=2, ensure_ascii=False), encoding="utf-8")

    def import_backup_json(self, input_path: Path) -> int:
        dump = json.loads(input_path.read_text(encoding="utf-8"))
        tables_data = dump.get("tables", {})
        ordered_tables = [
            "games",
            "trainer_mods",
            "trainer_profiles",
            "save_snapshots",
            "local_mods",
            "map_assets",
            "map_pins",
            "guide_notes",
            "game_installations",
            "content_sources",
            "catalog_trainers",
            "trainer_versions",
            "compatibility_records",
            "installed_content",
            "download_history",
            "execution_history",
            "engineering_reports",
            "memory_discoveries",
            "generated_mods",
            "import_audits",
            "trusted_keys",
            "extraction_records",
            "external_mods",
            "external_mod_files",
            "mod_dependencies",
            "mod_install_history",
            "mod_provenance",
            "external_trainer_entries",
            "trainer_feature_prefs",
        ]
        total = 0
        with self._lock:
            for t in ordered_tables:
                rows = tables_data.get(t, [])
                for row in rows:
                    cols = list(row.keys())
                    placeholders = ", ".join("?" for _ in cols)
                    col_sql = ", ".join(cols)
                    self._conn.execute(
                        f"INSERT OR REPLACE INTO {t} ({col_sql}) VALUES ({placeholders})",
                        [row[c] for c in cols],
                    )
                    total += 1
            self._conn.commit()
        return total
