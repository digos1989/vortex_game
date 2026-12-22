"""SmartModInstaller: format-aware inspection, FOMOD parsing, dependency checks & safe rollback."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.models import (
    ExternalMod,
    Game,
    ModInstallRecord,
    ModProvenanceRecord,
)
from ..win32.pe_info import compute_file_sha256
from .dependency_manager import DependencyManager
from .mod_manager import ModManager

_BLOCKED_EXEC_EXTS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".sys"}
_DLL_EXTS = {".dll", ".asi"}
MAX_ARCHIVE_BYTES = 250 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
MAX_ZIP_RATIO = 100.0
MAX_ZIP_ENTRIES = 5000


@dataclass
class FomodInfo:
    module_name: str = ""
    steps: List[str] = field(default_factory=list)
    file_mappings: List[Tuple[str, str]] = field(default_factory=list)  # (source, dest)


@dataclass
class InstallPlan:
    source_path: str
    mod_name: str
    version: str
    game_id: str
    source_sha256: str
    detected_format: str  # forger2_patch | dds_texture | forge_archive | anvil_extracted | fomod_archive | config_patch | zip_mod | loose_file | binary_blocked
    target_subdir: str
    target_files: List[str] = field(default_factory=list)
    required_dependencies: List[str] = field(default_factory=list)
    missing_dependencies: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    security_risk: str = "low"  # low | medium | high | blocked
    findings: List[str] = field(default_factory=list)
    readme_excerpt: str = ""
    fomod: Optional[FomodInfo] = None
    external_mod_id: str = ""
    source_label: str = "manual_import"
    can_install: bool = True
    backup_strategy: str = "Full vanilla file backup in ModManager vault before overwriting; byte-for-byte rollback on uninstall."


def _parse_fomod_xml(raw_xml: str) -> Optional[FomodInfo]:
    try:
        root = ET.fromstring(raw_xml)
    except ET.ParseError:
        return None
    info = FomodInfo()
    mn = root.find(".//moduleName")
    if mn is not None and mn.text:
        info.module_name = mn.text.strip()
    for step in root.findall(".//installStep"):
        sname = step.attrib.get("name", "").strip()
        if sname:
            info.steps.append(sname)
    for tag in ("file", "folder"):
        for node in root.findall(f".//requiredInstallFiles/{tag}") + root.findall(f".//files/{tag}"):
            src = node.attrib.get("source", "").strip()
            dst = node.attrib.get("destination", src).strip()
            if src:
                info.file_mappings.append((src.replace("\\", "/"), dst.replace("\\", "/")))
    return info


def _is_aco(game: Game) -> bool:
    return (game.platform.lower() == "steam" and str(game.platform_id) == "812140") or "odyssey" in (game.title or "").lower()


class SmartModInstaller:
    """Inspects packages by format, validates safety, resolves targets & installs reversibly."""

    def __init__(self, db: Database, mod_mgr: ModManager, dep_mgr: DependencyManager) -> None:
        self.db = db
        self.mod_mgr = mod_mgr
        self.dep_mgr = dep_mgr

    def inspect_package(
        self,
        file_path: Path | str,
        game: Game,
        *,
        external_mod: Optional[ExternalMod] = None,
        source_label: str = "manual_import",
    ) -> InstallPlan:
        p = Path(file_path)
        name = external_mod.name if external_mod else p.stem
        version = external_mod.version if external_mod else "1.0.0"
        ext_id = external_mod.id if external_mod else ""

        if not p.is_file():
            return InstallPlan(
                source_path=str(p),
                mod_name=name,
                version=version,
                game_id=game.id,
                source_sha256="",
                detected_format="missing",
                target_subdir="",
                security_risk="blocked",
                findings=["File does not exist."],
                can_install=False,
                external_mod_id=ext_id,
                source_label=source_label,
            )

        size = p.stat().st_size
        ext = p.suffix.lower()
        sha = compute_file_sha256(p) if size <= MAX_ARCHIVE_BYTES else ""
        findings: List[str] = []
        risk = "low"
        target_subdir = ""
        target_files: List[str] = []
        req_deps: List[str] = []
        fomod_info: Optional[FomodInfo] = None
        readme_excerpt = ""
        fmt = "loose_file"

        # Pull declared external requirements if known
        if external_mod and external_mod.requirements_json:
            try:
                for rq in json.loads(external_mod.requirements_json):
                    rn = str(rq.get("modName", "")).strip()
                    if rn:
                        req_deps.append(rn)
            except Exception:
                pass

        # 1. Hard-block direct executable drops (never auto-classify random .exe as trusted trainer)
        if ext in _BLOCKED_EXEC_EXTS:
            return InstallPlan(
                source_path=str(p),
                mod_name=name,
                version=version,
                game_id=game.id,
                source_sha256=sha,
                detected_format="binary_blocked",
                target_subdir="",
                security_risk="blocked",
                findings=[f"Blocked executable extension '{ext}'. Never executed or trusted automatically."],
                can_install=False,
                external_mod_id=ext_id,
                source_label=source_label,
            )

        aco = _is_aco(game)

        # 2. Archive inspection (.zip)
        if ext == ".zip":
            fmt = "zip_mod"
            if size > MAX_ARCHIVE_BYTES:
                return InstallPlan(
                    source_path=str(p), mod_name=name, version=version, game_id=game.id,
                    source_sha256=sha, detected_format="zip_mod", target_subdir="",
                    security_risk="blocked", findings=["ZIP exceeds 250 MB safety limit."],
                    can_install=False, external_mod_id=ext_id, source_label=source_label,
                )
            try:
                with zipfile.ZipFile(p, "r") as zf:
                    infos = zf.infolist()
                    if len(infos) > MAX_ZIP_ENTRIES:
                        risk = "blocked"
                        findings.append(f"ZIP exceeds entry limit ({MAX_ZIP_ENTRIES}).")
                    total_uncomp = sum(i.file_size for i in infos)
                    total_comp = max(1, sum(i.compress_size for i in infos))
                    if total_uncomp > MAX_UNCOMPRESSED_BYTES:
                        risk = "blocked"
                        findings.append("ZIP bomb protection: uncompressed size > 500 MB.")
                    if (total_uncomp / total_comp) > MAX_ZIP_RATIO:
                        risk = "blocked"
                        findings.append(f"ZIP bomb protection: expansion ratio > {MAX_ZIP_RATIO}x.")

                    members_norm: List[str] = []
                    for info in infos:
                        rn = info.filename
                        norm = rn.replace("\\", "/")
                        if norm.startswith("/") or ":" in rn or ".." in Path(norm).parts:
                            risk = "blocked"
                            findings.append(f"Zip-slip traversal blocked: {rn}")
                        mode = (info.external_attr >> 16) & 0o170000
                        if mode == 0o120000:
                            risk = "blocked"
                            findings.append(f"Symlink blocked inside ZIP: {rn}")
                        if not info.is_dir():
                            members_norm.append(norm)
                            mext = Path(norm).suffix.lower()
                            if mext in _BLOCKED_EXEC_EXTS:
                                risk = "high" if risk != "blocked" else "blocked"
                                findings.append(f"Contains executable/script inside archive: {norm}")
                            elif mext in _DLL_EXTS:
                                if risk == "low":
                                    risk = "medium"
                                findings.append(f"Contains native plugin/DLL: {norm}")
                        low_name = Path(norm).name.lower()
                        if low_name == "moduleconfig.xml" and "fomod" in norm.lower():
                            fomod_info = _parse_fomod_xml(zf.read(info).decode("utf-8", errors="ignore"))
                            fmt = "fomod_archive"
                            findings.append("Detected FOMOD installer definition (ModuleConfig.xml).")
                        if low_name in ("readme.txt", "readme.md", "install.txt") and not readme_excerpt:
                            readme_excerpt = zf.read(info).decode("utf-8", errors="ignore")[:800].strip()

                    target_files = list(members_norm)
                    if aco and fmt != "fomod_archive":
                        exts = {Path(m).suffix.lower() for m in members_norm}
                        if any(m.lower().startswith("extracted/") for m in members_norm):
                            fmt = "anvil_extracted"
                            target_subdir = ""
                            if "AnvilToolkit" not in req_deps:
                                req_deps.append("AnvilToolkit")
                        elif any(re.match(r"^dlc_\d+/", m.lower()) for m in members_norm):
                            fmt = "forge_archive"
                            target_subdir = ""
                            findings.append("Targets modular dlc_XX/ directory — vanilla files will be backed up.")
                        elif ".forger2" in exts and not any(m.lower().startswith("forgerpatches/") for m in members_norm):
                            fmt = "forger2_patch"
                            target_subdir = "ForgerPatches"
                            if "Forger Patch Manager" not in req_deps:
                                req_deps.append("Forger Patch Manager")
                        elif ".dds" in exts and not any("resorep/" in m.lower() for m in members_norm):
                            fmt = "dds_texture"
                            target_subdir = "ResoRep/modded"
                            if "Resorep" not in req_deps:
                                req_deps.append("Resorep")
                        elif ".forge" in exts or ".data" in exts:
                            fmt = "forge_archive"
                            target_subdir = ""
                            findings.append("Contains .forge/.data container replacement — mandatory backup enabled.")
                        elif ".asi" in exts:
                            target_subdir = "scripts"
                            if "Ultimate ASI Loader" not in req_deps:
                                req_deps.append("Ultimate ASI Loader")
            except Exception as exc:
                risk = "blocked"
                findings.append(f"Corrupt or unreadable ZIP: {exc}")
        # 3. Single loose file handling
        elif ext == ".forger2":
            fmt = "forger2_patch"
            target_subdir = "ForgerPatches"
            target_files = [p.name]
            req_deps.append("Forger Patch Manager")
            findings.append("Forger v2 patch file routed to ForgerPatches/.")
        elif ext == ".dds":
            fmt = "dds_texture"
            target_subdir = "ResoRep/modded"
            target_files = [p.name]
            req_deps.append("Resorep")
            findings.append("DirectDraw Surface texture routed to ResoRep/modded/.")
        elif ext in (".forge", ".data"):
            fmt = "forge_archive"
            target_subdir = ""
            target_files = [p.name]
            findings.append("Anvil archive replacement — full vanilla backup required before install.")
            if risk == "low":
                risk = "medium"
        elif ext in (".ini", ".xml", ".cfg", ".json"):
            fmt = "config_patch"
            target_subdir = ""
            target_files = [p.name]
            if aco and p.name.lower() == "acodyssey.ini":
                target_subdir = f"@abs:{Path.home() / 'Documents' / 'Assassin\'s Creed Odyssey'}"
                findings.append("Detected ACOdyssey.ini — routed to user Documents config folder.")
        else:
            target_files = [p.name]
            if ext in _DLL_EXTS:
                risk = "medium"
                findings.append("Native DLL/ASI plugin — manual review recommended before enabling.")

        # 4. Dependency check
        _sat, missing = self.dep_mgr.check_requirements(game, req_deps)
        if missing:
            findings.append(f"Missing dependencies: {', '.join(missing)}")

        # 5. Conflict detection against active mod install history
        conflicts = self._detect_path_conflicts(game.id, target_subdir, target_files)
        if conflicts:
            findings.append(f"File conflicts with active mod(s): {', '.join(conflicts)}")

        return InstallPlan(
            source_path=str(p),
            mod_name=name,
            version=version,
            game_id=game.id,
            source_sha256=sha,
            detected_format=fmt,
            target_subdir=target_subdir,
            target_files=target_files,
            required_dependencies=req_deps,
            missing_dependencies=missing,
            conflicts=conflicts,
            security_risk=risk,
            findings=findings,
            readme_excerpt=readme_excerpt,
            fomod=fomod_info,
            external_mod_id=ext_id,
            source_label=source_label,
            can_install=(risk != "blocked"),
        )

    def _detect_path_conflicts(self, game_id: str, target_subdir: str, target_files: List[str]) -> List[str]:
        prefix = target_subdir.strip().replace("\\", "/").lower()
        new_paths = {
            (f"{prefix}/{f.replace(chr(92), '/').lower()}" if prefix else f.replace("\\", "/").lower())
            for f in target_files
        }
        conflicts: set[str] = set()
        for rec in self.db.list_mod_installs(game_id):
            if rec.status != "installed":
                continue
            try:
                files_map = json.loads(rec.installed_files_json or "{}")
            except Exception:
                continue
            existing_prefix = rec.target_root.strip().replace("\\", "/").lower()
            for rel in files_map.keys():
                norm = f"{existing_prefix}/{rel.replace(chr(92), '/').lower()}" if existing_prefix else rel.replace("\\", "/").lower()
                if norm in new_paths:
                    conflicts.add(rec.mod_name)
        return sorted(conflicts)

    def execute_install(self, plan: InstallPlan, *, approved: bool = False) -> Tuple[bool, str, Optional[ModInstallRecord]]:
        if not approved:
            return False, "Installation requires explicit user confirmation.", None
        if not plan.can_install or plan.security_risk == "blocked":
            return False, f"Installation blocked by security inspection: {'; '.join(plan.findings)}", None

        # Compute original hashes before overwriting
        game = self.db.get_game(plan.game_id)
        if not game:
            return False, "Target game not found.", None

        if plan.target_subdir.startswith("@abs:"):
            base_root = Path(plan.target_subdir[5:])
        else:
            base_root = Path(game.install_dir) / plan.target_subdir if plan.target_subdir else Path(game.install_dir)

        orig_hashes: Dict[str, str] = {}
        for rel in plan.target_files:
            fp = base_root / rel
            if fp.is_file():
                orig_hashes[rel] = compute_file_sha256(fp)

        entry, msg = self.mod_mgr.add_mod(plan.game_id, plan.mod_name, plan.source_path, target_subdir=plan.target_subdir)
        if not entry:
            return False, msg, None

        ok_en, en_msg = self.mod_mgr.enable_mod(entry.id)
        if not ok_en:
            self.mod_mgr.remove_mod(entry.id)
            return False, en_msg, None

        # Capture installed hashes for full audit trail
        installed_map: Dict[str, dict] = {}
        try:
            deployed = json.loads(self.db.get_local_mod(entry.id).deployed_files_json or "{}")
        except Exception:
            deployed = {}
        for rel in deployed.keys():
            norm_rel = rel.replace("\\", "/")
            fp = base_root / rel
            installed_map[norm_rel] = {
                "original_sha256": orig_hashes.get(norm_rel, ""),
                "installed_sha256": compute_file_sha256(fp) if fp.is_file() else "",
            }

        rec = ModInstallRecord(
            id=new_id(),
            game_id=plan.game_id,
            local_mod_id=entry.id,
            external_mod_id=plan.external_mod_id,
            mod_name=plan.mod_name,
            version=plan.version,
            source=plan.source_label,
            mod_format=plan.detected_format,
            target_root=plan.target_subdir,
            source_sha256=plan.source_sha256,
            installed_files_json=json.dumps(installed_map, ensure_ascii=False),
            dependencies_json=json.dumps(plan.required_dependencies, ensure_ascii=False),
            status="installed",
            installed_at=now_iso(),
        )
        self.db.upsert_mod_install(rec)

        # Record honest provenance: installation does NOT prove in-game compatibility!
        self.db.insert_mod_provenance(
            ModProvenanceRecord(
                id=new_id(),
                game_id=plan.game_id,
                item_kind="mod",
                item_id=rec.id,
                compat_status="unconfirmed",
                evidence_stage="real_install",
                notes="Installed with backup/rollback; in-game runtime behavior not yet verified.",
                recorded_at=now_iso(),
            )
        )
        return True, f"Installed '{plan.mod_name}' ({len(installed_map)} file(s), backup saved).", rec

    def uninstall_install_record(self, install_id: str) -> Tuple[bool, str]:
        rec = self.db.get_mod_install(install_id)
        if not rec:
            return False, "Install record not found."
        if rec.status == "removed":
            return True, "Mod already removed."

        # LIFO shared-file protection: only block removing if a NEWER active install shares the file.
        # Uninstalling the newest overlapping mod first rolls back safely layer by layer.
        try:
            my_files = set(json.loads(rec.installed_files_json or "{}").keys())
        except Exception:
            my_files = set()
        all_installs = self.db.list_mod_installs(rec.game_id)
        # list_mod_installs returns newest first (ORDER BY installed_at DESC, rowid DESC)
        shared_with: set[str] = set()
        for other in all_installs:
            if other.id == rec.id:
                break  # Reached our position; everything after this is older
            if other.status != "installed":
                continue
            if other.target_root.lower() != rec.target_root.lower():
                continue
            try:
                other_files = set(json.loads(other.installed_files_json or "{}").keys())
            except Exception:
                continue
            if my_files & other_files:
                shared_with.add(other.mod_name)

        if shared_with:
            return (
                False,
                f"Cannot safely remove '{rec.mod_name}': shares installed files with newer active mod(s): {', '.join(sorted(shared_with))}. Remove those first.",
            )

        if rec.local_mod_id:
            ok, msg = self.mod_mgr.remove_mod(rec.local_mod_id)
            if not ok:
                return False, msg
        rec.status = "removed"
        rec.removed_at = now_iso()
        self.db.upsert_mod_install(rec)
        return True, f"Removed '{rec.mod_name}' and restored backed-up files."
