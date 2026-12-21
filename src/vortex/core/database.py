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
    Game,
    GuideNote,
    LocalModEntry,
    MapAsset,
    MapPin,
    SaveSnapshot,
    TrainerMod,
    TrainerProfile,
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
    category TEXT NOT NULL DEFAULT 'General',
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
            self._conn.commit()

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
                    target_value, min_value, max_value, step, hotkey, enabled, description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    description=excluded.description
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
        ]
        dump: dict = {"schema_version": 1, "exported_at": now_iso(), "tables": {}}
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
