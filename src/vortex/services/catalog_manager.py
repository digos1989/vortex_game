"""Two-tier offline-first automatic trainer catalog, multi-factor matcher, and background sync."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QThread, Signal

from ..core.config import get_resource_path
from ..core.crypto import TrustKeyStore
from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import (
    ContentSource,
    DownloadRecord,
    Game,
    InstalledContent,
    TrainerMod,
    TrainerOptionDef,
    TrainerPackageDef,
)
from .package_validator import (
    option_control_to_mod_type,
    package_to_dict,
    validate_package,
)

logger = get_logger("services.catalog_manager")


def _norm_title(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _parse_stored_package(row: dict, trusted_keys: Optional[Dict[str, object]] = None) -> Optional[TrainerPackageDef]:
    try:
        raw = json.loads(row.get("payload_json") or "{}")
    except Exception:
        return None
    ok, pkg, errs = validate_package(
        raw,
        source_id=str(row.get("source_id", "official_local")),
        require_hash=bool(raw.get("integrity_sha256")),
        trusted_keys=trusted_keys,
    )
    if not ok or not pkg:
        logger.debug("Stored trainer %s failed validation: %s", row.get("id"), errs)
        return None
    pkg.deprecated = bool(row.get("deprecated", pkg.deprecated))
    pkg.deprecation_reason = str(row.get("deprecation_reason", pkg.deprecation_reason))
    return pkg


class _SyncWorker(QThread):
    finished_sync = Signal(bool, str, int)

    def __init__(self, sources: List[ContentSource], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.sources = sources
        self.payloads: List[Tuple[ContentSource, List[dict]]] = []
        self.errors: List[str] = []

    def run(self) -> None:
        fetched = 0
        for src in self.sources:
            if not src.enabled or src.source_type == "bundled":
                continue
            try:
                if src.source_type == "local_file":
                    p = Path(src.location)
                    if not p.is_file():
                        self.errors.append(f"{src.name}: file not found")
                        continue
                    data = json.loads(p.read_text(encoding="utf-8"))
                elif src.source_type == "remote_url":
                    req = urllib.request.Request(
                        src.location,
                        headers={"User-Agent": "VORTEX-Catalog/2.0"},
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                else:
                    continue

                trainers = data.get("trainers", []) if isinstance(data, dict) else []
                if isinstance(trainers, list):
                    self.payloads.append((src, trainers))
                    fetched += len(trainers)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                self.errors.append(f"{src.name}: {exc}")
        ok = len(self.errors) == 0 or fetched > 0
        msg = (
            f"Synced {fetched} catalog package(s)."
            if not self.errors
            else f"Synced {fetched} package(s) with {len(self.errors)} warning(s): {'; '.join(self.errors)}"
        )
        self.finished_sync.emit(ok, msg, fetched)


class CatalogManager(QObject):
    catalog_updated = Signal(int)
    sync_finished = Signal(bool, str)
    installed_changed = Signal(str)

    OFFICIAL_SOURCE_ID = "official_bundled"

    def __init__(
        self,
        db: Database,
        bundled_path: Optional[Path] = None,
        keystore: Optional[TrustKeyStore] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self._bundled_path = bundled_path
        self.keystore = keystore or TrustKeyStore(db)
        self._sync_thread: Optional[_SyncWorker] = None
        self._seed_bundled_catalog()

    def _resolve_bundled_path(self) -> Path:
        if self._bundled_path is not None:
            return self._bundled_path
        bundled = get_resource_path("data", "official_catalog.json")
        if bundled.exists():
            return bundled
        return Path(__file__).resolve().parents[1] / "data" / "official_catalog.json"

    def _seed_bundled_catalog(self) -> int:
        path = self._resolve_bundled_path()
        src = ContentSource(
            id=self.OFFICIAL_SOURCE_ID,
            name="VORTEX Official Local Catalog",
            source_type="bundled",
            location=str(path),
            enabled=True,
            last_sync_at=now_iso(),
            last_status="ready",
        )
        self.db.upsert_content_source(src)
        if not path.is_file():
            logger.warning("Bundled official_catalog.json not found at %s", path)
            return 0
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to read official_catalog.json: %s", exc)
            return 0
        count, _ = self._ingest_trainer_list(raw.get("trainers", []), source_id=self.OFFICIAL_SOURCE_ID)
        src.last_status = f"{count} packages loaded"
        self.db.upsert_content_source(src)
        return count

    def _ingest_trainer_list(self, trainers: list, source_id: str) -> Tuple[int, List[str]]:
        imported = 0
        errors: List[str] = []
        tkeys = self.keystore.get_key_records()
        for entry in trainers:
            ok, pkg, errs = validate_package(entry, source_id=source_id, require_hash=True, trusted_keys=tkeys)
            if not ok or not pkg:
                errors.append(f"{entry.get('id', '?')}: {'; '.join(errs)}")
                logger.warning("Rejected catalog entry %s from %s: %s", entry.get("id", "?"), source_id, errs)
                continue
            self._persist_package(pkg, entry)
            self.db.add_download_record(
                DownloadRecord(
                    id=new_id(),
                    source_id=source_id,
                    trainer_id=pkg.id,
                    trainer_version=pkg.trainer_version,
                    status="ok",
                    message="Loaded into local catalog",
                    timestamp=now_iso(),
                )
            )
            imported += 1
        if imported:
            self.catalog_updated.emit(len(self.db.list_catalog_trainers()))
        return imported, errors

    def _persist_package(self, pkg: TrainerPackageDef, raw_payload: dict) -> None:
        self.db.upsert_catalog_trainer(
            {
                "id": pkg.id,
                "source_id": pkg.source_id,
                "game_title": pkg.game_title,
                "game_match_json": json.dumps(pkg.game_match, ensure_ascii=False),
                "name": pkg.name,
                "creator": pkg.creator,
                "latest_version": pkg.trainer_version,
                "updated_at": pkg.updated_at or now_iso(),
                "platforms_json": json.dumps(pkg.platforms, ensure_ascii=False),
                "deprecated": int(pkg.deprecated),
                "deprecation_reason": pkg.deprecation_reason,
                "trust_level": pkg.trust_level,
                "payload_json": json.dumps(raw_payload, ensure_ascii=False),
            }
        )
        self.db.upsert_trainer_version(
            {
                "id": f"{pkg.id}@{pkg.trainer_version}",
                "trainer_id": pkg.id,
                "version": pkg.trainer_version,
                "updated_at": pkg.updated_at or now_iso(),
                "compatible_versions_json": json.dumps(pkg.compatible_versions, ensure_ascii=False),
                "compatible_hashes_json": json.dumps(pkg.compatible_hashes, ensure_ascii=False),
                "integrity_sha256": pkg.integrity_sha256,
                "changelog_json": json.dumps(pkg.changelog, ensure_ascii=False),
                "deprecated": int(pkg.deprecated),
                "payload_json": json.dumps(raw_payload, ensure_ascii=False),
            }
        )

    # ---------------- QUERYING & MULTI-FACTOR MATCHING ----------------
    def list_all_trainers(self) -> List[TrainerPackageDef]:
        tkeys = self.keystore.get_key_records()
        pkgs: List[TrainerPackageDef] = []
        for row in self.db.list_catalog_trainers():
            pkg = _parse_stored_package(row, trusted_keys=tkeys)
            if pkg:
                pkgs.append(pkg)
        return pkgs

    def get_trainer(self, trainer_id: str) -> Optional[TrainerPackageDef]:
        row = self.db.get_catalog_trainer(trainer_id)
        if not row:
            return None
        return _parse_stored_package(row, trusted_keys=self.keystore.get_key_records())

    @staticmethod
    def _matches_game(game: Game, pkg: TrainerPackageDef) -> int:
        """Return match confidence score (0 = no match, higher = stronger).

        Never matches solely on executable name.
        """
        gm = pkg.game_match or {}
        platform_l = (game.platform or "").strip().lower()
        pid = str(game.platform_id or "").strip()

        # Tier 1: Official launcher ID match
        if pid:
            id_map = {
                "steam": str(gm.get("steam_appid", "")).strip(),
                "epic": str(gm.get("epic_id", "")).strip(),
                "gog": str(gm.get("gog_id", "")).strip(),
                "ubisoft": str(gm.get("ubisoft_id", "")).strip(),
            }
            if id_map.get(platform_l) and id_map[platform_l] == pid:
                return 100

        norm_game = _norm_title(game.title)
        norm_dir = _norm_title(Path(game.install_dir).name if game.install_dir else "")
        aliases = {_norm_title(pkg.game_title)}
        for a in gm.get("title_aliases", []) or []:
            na = _norm_title(str(a))
            if na:
                aliases.add(na)
        aliases.discard("")

        title_match = bool(norm_game) and (norm_game in aliases)
        dir_match = bool(norm_dir) and (norm_dir in aliases)

        # Tier 2: Composite (exe_name + title or directory) — never exe_name alone
        exe_names = {str(e).strip().lower() for e in (gm.get("exe_names", []) or []) if e}
        game_exe = Path(game.exe_path).name.lower() if game.exe_path else ""
        if game_exe and game_exe in exe_names and (title_match or dir_match):
            return 85

        # Tier 3: Exact normalized title / alias match
        if title_match:
            return 70

        return 0

    def find_trainers_for_game(self, game: Game) -> List[TrainerPackageDef]:
        scored: List[Tuple[int, TrainerPackageDef]] = []
        for pkg in self.list_all_trainers():
            score = self._matches_game(game, pkg)
            if score > 0:
                scored.append((score, pkg))
        scored.sort(key=lambda x: (-x[0], x[1].deprecated, x[1].name.lower()))
        return [p for _, p in scored]

    def get_installed_for_game(self, game_id: str) -> List[InstalledContent]:
        return self.db.list_installed_content(game_id)

    def get_option_meta_map(self, game_id: str) -> Dict[str, TrainerOptionDef]:
        """Map TrainerMod.id -> TrainerOptionDef for installed catalog trainers of a game."""
        result: Dict[str, TrainerOptionDef] = {}
        for inst in self.db.list_installed_content(game_id):
            pkg = self.get_trainer(inst.trainer_id)
            if not pkg:
                continue
            for opt in pkg.options:
                mod_id = self._deterministic_mod_id(game_id, pkg.id, opt.id)
                result[mod_id] = opt
        return result

    @staticmethod
    def _deterministic_mod_id(game_id: str, trainer_id: str, option_id: str) -> str:
        import hashlib

        return hashlib.sha1(f"{game_id}:{trainer_id}:{option_id}".encode("utf-8")).hexdigest()[:16]

    # ---------------- INSTALL / UNINSTALL / CREATOR IMPORT ----------------
    def install_trainer(self, game: Game, trainer_id: str) -> Tuple[bool, str, int]:
        pkg = self.get_trainer(trainer_id)
        if not pkg:
            return False, f"Trainer '{trainer_id}' not found in catalog.", 0
        if pkg.trust_level == "rejected":
            return False, "Trainer package failed integrity verification.", 0

        existing_mods = {m.id: m for m in self.db.list_trainer_mods(game.id)}
        mod_ids: List[str] = []
        for opt in pkg.options:
            mid = self._deterministic_mod_id(game.id, pkg.id, opt.id)
            prev = existing_mods.get(mid)
            mod = TrainerMod(
                id=mid,
                game_id=game.id,
                name=opt.name,
                category=opt.category,
                mod_type=option_control_to_mod_type(opt.control_type),
                value_type=opt.value_type,
                address_expr=opt.address_expr,
                target_value=prev.target_value if prev else opt.target_value,
                min_value=opt.min_value,
                max_value=opt.max_value,
                step=opt.step,
                hotkey=prev.hotkey if (prev and prev.hotkey) else opt.hotkey,
                enabled=False,
                description=opt.description,
                playstyle=opt.playstyle,
                pinned=prev.pinned if prev else opt.pinned,
            )
            self.db.upsert_trainer_mod(mod)
            mod_ids.append(mid)

        self.db.upsert_installed_content(
            InstalledContent(
                id=new_id(),
                game_id=game.id,
                trainer_id=pkg.id,
                trainer_version=pkg.trainer_version,
                installed_at=now_iso(),
                package_hash=pkg.integrity_sha256,
                active=True,
                mod_ids_json=json.dumps(mod_ids),
            )
        )
        self.installed_changed.emit(game.id)
        return True, f"Installed '{pkg.name}' v{pkg.trainer_version} ({len(mod_ids)} options).", len(mod_ids)

    def uninstall_trainer(self, game_id: str, trainer_id: str) -> Tuple[bool, str]:
        inst = self.db.get_installed_content(game_id, trainer_id)
        if not inst:
            return False, "Trainer is not installed for this game."
        try:
            mod_ids = json.loads(inst.mod_ids_json or "[]")
        except Exception:
            mod_ids = []
        for mid in mod_ids:
            self.db.delete_trainer_mod(str(mid))
        self.db.delete_installed_content(game_id, trainer_id)
        self.installed_changed.emit(game_id)
        return True, f"Removed {len(mod_ids)} option(s) from trainer."

    def import_trainer_package(
        self, file_path: Path, *, source_id: str = "creator_import", require_hash: bool = True
    ) -> Tuple[bool, Optional[TrainerPackageDef], str]:
        try:
            raw = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return False, None, f"Invalid JSON file: {exc}"
        ok, pkg, errs = validate_package(
            raw,
            source_id=source_id,
            require_hash=require_hash,
            trusted_keys=self.keystore.get_key_records(),
        )
        if not ok or not pkg:
            return False, None, "; ".join(errs)
        self._persist_package(pkg, raw)
        self.db.add_download_record(
            DownloadRecord(
                id=new_id(),
                source_id=source_id,
                trainer_id=pkg.id,
                trainer_version=pkg.trainer_version,
                status="ok",
                message=f"Imported from {file_path.name}",
                timestamp=now_iso(),
            )
        )
        self.catalog_updated.emit(len(self.db.list_catalog_trainers()))
        return True, pkg, f"Imported '{pkg.name}' v{pkg.trainer_version}."

    def register_generated_package(
        self,
        raw: dict,
        *,
        source_id: str = "studio_generated",
    ) -> Tuple[bool, Optional[TrainerPackageDef], str]:
        """Validate and publish a Studio-generated trainer package directly into the local catalog."""
        ok, pkg, errs = validate_package(
            raw,
            source_id=source_id,
            require_hash=True,
            trusted_keys=self.keystore.get_key_records(),
        )
        if not ok or not pkg:
            return False, None, "; ".join(errs)
        self._persist_package(pkg, raw)
        self.db.add_download_record(
            DownloadRecord(
                id=new_id(),
                source_id=source_id,
                trainer_id=pkg.id,
                trainer_version=pkg.trainer_version,
                status="ok",
                message="Published from VORTEX Engineering Studio",
                timestamp=now_iso(),
            )
        )
        self.catalog_updated.emit(len(self.db.list_catalog_trainers()))
        return True, pkg, f"Published '{pkg.name}' v{pkg.trainer_version}."

    # ---------------- SOURCES & SYNC ----------------
    def list_sources(self) -> List[ContentSource]:
        return self.db.list_content_sources()

    def add_source(self, name: str, source_type: str, location: str) -> ContentSource:
        src = ContentSource(
            id=new_id(),
            name=name.strip() or "Custom Source",
            source_type=source_type,
            location=location.strip(),
            enabled=True,
            last_sync_at="",
            last_status="pending",
        )
        self.db.upsert_content_source(src)
        return src

    def remove_source(self, source_id: str) -> bool:
        if source_id == self.OFFICIAL_SOURCE_ID:
            return False
        self.db.delete_content_source(source_id)
        return True

    def toggle_source(self, source_id: str, enabled: bool) -> None:
        src = self.db.get_content_source(source_id)
        if src:
            src.enabled = bool(enabled)
            self.db.upsert_content_source(src)

    def sync_all_sources(self) -> Tuple[bool, str, int]:
        """Synchronously sync enabled local_file and remote_url sources (offline-safe)."""
        total = 0
        warnings: List[str] = []
        for src in self.db.list_content_sources():
            if not src.enabled or src.source_type == "bundled":
                continue
            try:
                if src.source_type == "local_file":
                    p = Path(src.location)
                    if not p.is_file():
                        src.last_sync_at = now_iso()
                        src.last_status = "file not found"
                        self.db.upsert_content_source(src)
                        warnings.append(f"{src.name}: file not found")
                        continue
                    data = json.loads(p.read_text(encoding="utf-8"))
                elif src.source_type == "remote_url":
                    req = urllib.request.Request(
                        src.location,
                        headers={"User-Agent": "VORTEX-Catalog/2.0"},
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                else:
                    continue

                trainers = data.get("trainers", []) if isinstance(data, dict) else []
                ingested, errs = self._ingest_trainer_list(trainers, source_id=src.id)
                total += ingested
                src.last_sync_at = now_iso()
                src.last_status = f"ok ({ingested})" if not errs else f"ok ({ingested}), {len(errs)} rejected"
                self.db.upsert_content_source(src)
                if errs:
                    warnings.extend(errs)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                src.last_sync_at = now_iso()
                src.last_status = f"offline/error: {exc}"
                self.db.upsert_content_source(src)
                warnings.append(f"{src.name}: {exc}")

        ok = len(warnings) == 0 or total > 0
        msg = (
            f"Synced {total} trainer package(s)."
            if not warnings
            else f"Synced {total} package(s) ({len(warnings)} warning(s))."
        )
        self.sync_finished.emit(ok, msg)
        return ok, msg, total

    def sync_sources_async(self) -> None:
        if self._sync_thread is not None and self._sync_thread.isRunning():
            return
        sources = self.db.list_content_sources()
        worker = _SyncWorker(sources, self)
        worker.finished_sync.connect(self._on_async_sync_done)
        self._sync_thread = worker
        worker.start()

    def _on_async_sync_done(self, ok: bool, msg: str, _fetched: int) -> None:
        worker = self._sync_thread
        if worker is not None:
            total = 0
            for src, trainers in worker.payloads:
                ingested, errs = self._ingest_trainer_list(trainers, source_id=src.id)
                total += ingested
                src.last_sync_at = now_iso()
                src.last_status = f"ok ({ingested})" if not errs else f"ok ({ingested}), {len(errs)} rejected"
                self.db.upsert_content_source(src)
            if worker.errors:
                for src in worker.sources:
                    for e in worker.errors:
                        if e.startswith(f"{src.name}:"):
                            src.last_sync_at = now_iso()
                            src.last_status = e.split(":", 1)[1].strip()
                            self.db.upsert_content_source(src)
            msg = (
                f"Synced {total} trainer package(s)."
                if not worker.errors
                else f"Synced {total} package(s) ({len(worker.errors)} warning(s))."
            )
            ok = len(worker.errors) == 0 or total > 0
            worker.deleteLater()
            self._sync_thread = None
        self.sync_finished.emit(ok, msg)
