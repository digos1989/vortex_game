"""Local mod manager with staging vault, vanilla backup, and clean rollback."""
from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.config import get_data_dir
from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import LocalModEntry
from ..localization import tr

logger = get_logger("services.mod_manager")


class ModManager:
    def __init__(self, db: Database, vault_dir: Optional[Path] = None) -> None:
        self.db = db
        self.vault_dir = vault_dir or (get_data_dir() / "mods")
        self.vault_dir.mkdir(parents=True, exist_ok=True)

    def _mod_dir(self, game_id: str, mod_id: str) -> Path:
        return self.vault_dir / game_id / mod_id

    def _stage_dir(self, game_id: str, mod_id: str) -> Path:
        return self._mod_dir(game_id, mod_id) / "payload"

    def _backup_dir(self, game_id: str, mod_id: str) -> Path:
        return self._mod_dir(game_id, mod_id) / "backup"

    def add_mod(
        self, game_id: str, name: str, source_path: str, target_subdir: str = ""
    ) -> Tuple[Optional[LocalModEntry], str]:
        src = Path(source_path)
        if not src.exists():
            return None, tr("services.mod_src_missing", path=source_path)

        mod_id = new_id()
        stage = self._stage_dir(game_id, mod_id)
        stage.mkdir(parents=True, exist_ok=True)

        try:
            if src.is_file() and src.suffix.lower() == ".zip":
                with zipfile.ZipFile(src, "r") as zf:
                    zf.extractall(stage)
            elif src.is_dir():
                shutil.copytree(src, stage, dirs_exist_ok=True)
            else:
                shutil.copy2(src, stage / src.name)
        except Exception as exc:
            shutil.rmtree(self._mod_dir(game_id, mod_id), ignore_errors=True)
            return None, tr("services.mod_stage_failed", error=exc)

        entry = LocalModEntry(
            id=mod_id,
            game_id=game_id,
            name=name.strip() or src.stem,
            source_path=str(src),
            target_subdir=target_subdir.strip().strip("/\\"),
            enabled=False,
            deployed_files_json="{}",
            created_at=now_iso(),
        )
        self.db.upsert_local_mod(entry)
        logger.info("Staged local mod '%s' for game %s", entry.name, game_id)
        return entry, tr("services.mod_added", name=entry.name)

    def enable_mod(self, mod_id: str) -> Tuple[bool, str]:
        entry = self.db.get_local_mod(mod_id)
        if not entry:
            return False, tr("services.mod_entry_missing")
        if entry.enabled:
            return True, tr("services.mod_already_enabled", name=entry.name)
        game = self.db.get_game(entry.game_id)
        if not game or not game.install_dir:
            return False, tr("services.game_dir_missing")

        target_root = Path(game.install_dir)
        if entry.target_subdir:
            target_root = target_root / entry.target_subdir
        target_root.mkdir(parents=True, exist_ok=True)

        stage = self._stage_dir(entry.game_id, entry.id)
        backup = self._backup_dir(entry.game_id, entry.id)
        if not stage.exists():
            return False, tr("services.mod_payload_missing")

        deployed: Dict[str, bool] = {}  # rel_path -> had_vanilla_backup
        try:
            for root, _, files in os.walk(stage):
                for fname in files:
                    src_file = Path(root) / fname
                    rel = src_file.relative_to(stage)
                    dst_file = target_root / rel
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    had_backup = False
                    if dst_file.exists():
                        bk_file = backup / rel
                        bk_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dst_file, bk_file)
                        had_backup = True
                    shutil.copy2(src_file, dst_file)
                    deployed[str(rel)] = had_backup
        except Exception as exc:
            logger.exception("Failed deploying mod %s", entry.name)
            return False, tr("services.mod_deploy_failed", error=exc)

        entry.enabled = True
        entry.deployed_files_json = json.dumps(deployed)
        self.db.upsert_local_mod(entry)
        return True, tr("services.mod_enabled", name=entry.name, count=len(deployed))

    def disable_mod(self, mod_id: str) -> Tuple[bool, str]:
        entry = self.db.get_local_mod(mod_id)
        if not entry:
            return False, tr("services.mod_entry_missing")
        if not entry.enabled:
            return True, tr("services.mod_already_disabled", name=entry.name)
        game = self.db.get_game(entry.game_id)
        if not game or not game.install_dir:
            return False, tr("services.game_dir_missing")

        target_root = Path(game.install_dir)
        if entry.target_subdir:
            target_root = target_root / entry.target_subdir
        backup = self._backup_dir(entry.game_id, entry.id)

        try:
            deployed: Dict[str, bool] = json.loads(entry.deployed_files_json or "{}")
            restored = 0
            removed = 0
            for rel_str, had_backup in deployed.items():
                dst_file = target_root / rel_str
                bk_file = backup / rel_str
                if had_backup and bk_file.exists():
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bk_file, dst_file)
                    restored += 1
                elif dst_file.exists():
                    dst_file.unlink(missing_ok=True)
                    removed += 1
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
        except Exception as exc:
            logger.exception("Failed rolling back mod %s", entry.name)
            return False, tr("services.mod_rollback_failed", error=exc)

        entry.enabled = False
        entry.deployed_files_json = "{}"
        self.db.upsert_local_mod(entry)
        return True, tr("services.mod_disabled", name=entry.name, removed=removed, restored=restored)

    def detect_conflicts(self, game_id: str) -> Dict[str, List[str]]:
        """Return {mod_id: [conflicting_mod_names]} for staged mods sharing target file paths."""
        entries = self.db.list_local_mods(game_id)
        file_owners: Dict[str, List[Tuple[str, str]]] = {}
        for entry in entries:
            stage = self._stage_dir(game_id, entry.id)
            if not stage.exists():
                continue
            prefix = entry.target_subdir.strip().strip("/\\").lower()
            for root, _, files in os.walk(stage):
                for fname in files:
                    rel = str((Path(root) / fname).relative_to(stage)).replace("\\", "/").lower()
                    key = f"{prefix}/{rel}" if prefix else rel
                    file_owners.setdefault(key, []).append((entry.id, entry.name))

        conflicts: Dict[str, set[str]] = {}
        for owners in file_owners.values():
            if len(owners) > 1:
                for mid, _mname in owners:
                    others = [oname for oid, oname in owners if oid != mid]
                    conflicts.setdefault(mid, set()).update(others)
        return {mid: sorted(names) for mid, names in conflicts.items()}

    def remove_mod(self, mod_id: str) -> Tuple[bool, str]:
        entry = self.db.get_local_mod(mod_id)
        if not entry:
            return False, tr("services.mod_entry_missing")
        if entry.enabled:
            self.disable_mod(mod_id)
        shutil.rmtree(self._mod_dir(entry.game_id, entry.id), ignore_errors=True)
        self.db.delete_local_mod(mod_id)
        return True, tr("services.mod_removed", name=entry.name)
