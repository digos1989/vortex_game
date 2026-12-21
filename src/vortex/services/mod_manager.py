"""Local mod manager with hardened staging vault, atomic deploy, vanilla backup, and clean rollback."""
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

MAX_MOD_ZIP_ENTRIES = 5000
MAX_MOD_ZIP_UNCOMPRESSED = 500 * 1024 * 1024
MAX_MOD_ZIP_RATIO = 100.0


def _resolve_target_root(game_install_dir: str, target_subdir: str) -> Path:
    sub = (target_subdir or "").strip()
    if sub.startswith("@abs:"):
        return Path(sub[5:]).resolve()
    root = Path(game_install_dir)
    if sub:
        root = root / sub.strip("/\\")
    return root


def _safe_extract_zip(zf: zipfile.ZipFile, dest: Path) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_MOD_ZIP_ENTRIES:
        raise ValueError(f"ZIP exceeds max entry count ({MAX_MOD_ZIP_ENTRIES}).")
    total_uncomp = sum(i.file_size for i in infos)
    total_comp = max(1, sum(i.compress_size for i in infos))
    if total_uncomp > MAX_MOD_ZIP_UNCOMPRESSED:
        raise ValueError("ZIP exceeds max uncompressed size limit (500 MB).")
    if (total_uncomp / total_comp) > MAX_MOD_ZIP_RATIO:
        raise ValueError(f"ZIP expansion ratio exceeds safety limit ({MAX_MOD_ZIP_RATIO}x).")

    dest_resolved = dest.resolve()
    for member in infos:
        raw_name = member.filename
        norm = raw_name.replace("\\", "/")
        if norm.startswith("/") or ":" in raw_name or ".." in Path(norm).parts:
            raise ValueError(f"Unsafe ZIP path blocked: {raw_name}")
        mode = (member.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError(f"Symlink blocked inside ZIP: {raw_name}")
        target = (dest_resolved / norm).resolve()
        target.relative_to(dest_resolved)
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src_f, target.open("wb") as out_f:
                shutil.copyfileobj(src_f, out_f)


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
                    _safe_extract_zip(zf, stage)
            elif src.is_dir():
                shutil.copytree(src, stage, dirs_exist_ok=True, symlinks=False)
            else:
                shutil.copy2(src, stage / src.name)
        except Exception as exc:
            shutil.rmtree(self._mod_dir(game_id, mod_id), ignore_errors=True)
            return None, tr("services.mod_stage_failed", error=exc)

        clean_sub = target_subdir.strip()
        if not clean_sub.startswith("@abs:"):
            clean_sub = clean_sub.strip("/\\")

        entry = LocalModEntry(
            id=mod_id,
            game_id=game_id,
            name=name.strip() or src.stem,
            source_path=str(src),
            target_subdir=clean_sub,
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
        if not game or (not game.install_dir and not entry.target_subdir.startswith("@abs:")):
            return False, tr("services.game_dir_missing")

        target_root = _resolve_target_root(game.install_dir, entry.target_subdir)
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
            # Transactional atomic rollback: undo every file already written in this attempt
            logger.exception("Deploy failed for '%s'; rolling back %d file(s)", entry.name, len(deployed))
            for rel_str, had_backup in deployed.items():
                dst_file = target_root / rel_str
                bk_file = backup / rel_str
                try:
                    if had_backup and bk_file.exists():
                        shutil.copy2(bk_file, dst_file)
                    elif dst_file.exists():
                        dst_file.unlink(missing_ok=True)
                except OSError:
                    pass
            shutil.rmtree(backup, ignore_errors=True)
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
        if not game or (not game.install_dir and not entry.target_subdir.startswith("@abs:")):
            return False, tr("services.game_dir_missing")

        target_root = _resolve_target_root(game.install_dir, entry.target_subdir)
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
            prefix = entry.target_subdir.strip().replace("\\", "/").lower()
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
