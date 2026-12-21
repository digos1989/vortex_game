"""Local save-game snapshot manager with automatic pre-restore safety backups."""
from __future__ import annotations

import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from ..core.config import get_data_dir
from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import Game, SaveSnapshot
from ..localization import tr

logger = get_logger("services.save_manager")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip())
    return s.strip("_")[:40] or "snapshot"


def detect_save_directory(game: Game) -> str:
    """Heuristically locate common Windows save directories for a game."""
    if game.save_dir and Path(game.save_dir).exists():
        return game.save_dir

    candidates: List[Path] = []
    home = Path.home()
    docs = home / "Documents"
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    saved_games = home / "Saved Games"

    clean_title = re.sub(r"[^a-zA-Z0-9 ]+", "", game.title).strip()
    compact_title = clean_title.replace(" ", "")

    for base in (docs / "My Games", docs, saved_games, appdata, local):
        if not base.exists():
            continue
        for variant in {game.title, clean_title, compact_title}:
            if variant:
                p = base / variant
                if p.exists() and p.is_dir():
                    candidates.append(p)

    # Steam userdata check
    if game.platform == "Steam" and game.platform_id:
        for steam_root in (Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")):
            ud = steam_root / "userdata"
            if ud.exists():
                for user_dir in ud.iterdir():
                    remote = user_dir / game.platform_id / "remote"
                    if remote.exists():
                        candidates.append(remote)

    return str(candidates[0]) if candidates else ""


class SaveManager:
    def __init__(self, db: Database, base_dir: Optional[Path] = None) -> None:
        self.db = db
        self.base_dir = base_dir or (get_data_dir() / "saves")
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create_snapshot(self, game: Game, name: str, notes: str = "") -> Tuple[Optional[SaveSnapshot], str]:
        save_dir = Path(game.save_dir) if game.save_dir else Path()
        if not game.save_dir or not save_dir.exists() or not save_dir.is_dir():
            return None, tr("services.save_dir_missing")

        game_vault = self.base_dir / game.id
        game_vault.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_path = game_vault / f"{ts}_{_slugify(name)}.zip"

        try:
            file_count = 0
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(save_dir):
                    for fname in files:
                        fpath = Path(root) / fname
                        arcname = str(fpath.relative_to(save_dir))
                        zf.write(fpath, arcname)
                        file_count += 1
            size_bytes = archive_path.stat().st_size
            snap = SaveSnapshot(
                id=new_id(),
                game_id=game.id,
                name=name.strip() or f"Snapshot {ts}",
                notes=notes.strip(),
                archive_path=str(archive_path),
                size_bytes=size_bytes,
                created_at=now_iso(),
            )
            self.db.insert_save_snapshot(snap)
            logger.info("Created save snapshot '%s' (%d files, %d bytes)", snap.name, file_count, size_bytes)
            return snap, tr("services.snapshot_saved", name=snap.name, count=file_count)
        except Exception as exc:
            if archive_path.exists():
                archive_path.unlink(missing_ok=True)
            logger.exception("Failed creating snapshot for %s", game.title)
            return None, tr("services.snapshot_failed", error=exc)

    def restore_snapshot(self, snapshot_id: str) -> Tuple[bool, str]:
        snap = self.db.get_save_snapshot(snapshot_id)
        if not snap:
            return False, tr("services.snapshot_not_found")
        game = self.db.get_game(snap.game_id)
        if not game or not game.save_dir:
            return False, tr("services.save_dir_missing")
        archive = Path(snap.archive_path)
        if not archive.exists():
            return False, tr("services.snapshot_archive_missing")

        # Safety net: always create an automatic backup before overwriting!
        target_dir = Path(game.save_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        if any(target_dir.iterdir()):
            self.create_snapshot(game, "Pre-Restore Auto Backup", f"Auto backup before restoring '{snap.name}'")

        try:
            with zipfile.ZipFile(archive, "r") as zf:
                zf.extractall(target_dir)
            logger.info("Restored snapshot '%s' to %s", snap.name, target_dir)
            return True, tr("services.snapshot_restored", name=snap.name)
        except Exception as exc:
            logger.exception("Failed restoring snapshot %s", snapshot_id)
            return False, tr("services.snapshot_restore_failed", error=exc)

    def delete_snapshot(self, snapshot_id: str) -> Tuple[bool, str]:
        snap = self.db.get_save_snapshot(snapshot_id)
        if not snap:
            return False, tr("services.snapshot_not_found")
        p = Path(snap.archive_path)
        if p.exists():
            p.unlink(missing_ok=True)
        self.db.delete_save_snapshot(snapshot_id)
        return True, tr("services.snapshot_deleted", name=snap.name)
