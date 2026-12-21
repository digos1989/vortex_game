"""ModGenerator: declarative reversible mod packages (JSON/INI/CFG/XML + external config roots)."""
from __future__ import annotations

import configparser
import hashlib
import json
import shutil
import tempfile
import xml.etree.ElementTree as ET
from io import StringIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.models import Game, GeneratedModRecord, LocalModEntry
from ..services.mod_manager import ModManager
from ..win32.pe_info import compute_file_sha256


def _apply_json_overrides(src_text: str, overrides: Dict[str, object]) -> str:
    data = json.loads(src_text)
    if not isinstance(data, dict):
        raise ValueError("Target JSON root must be an object.")
    for key_path, val in overrides.items():
        parts = [p for p in str(key_path).split(".") if p]
        cur = data
        for p in parts[:-1]:
            if p not in cur or not isinstance(cur[p], dict):
                cur[p] = {}
            cur = cur[p]
        if parts:
            cur[parts[-1]] = val
    return json.dumps(data, indent=2, ensure_ascii=False)


def _apply_ini_overrides(src_text: str, overrides: Dict[str, object]) -> str:
    parser = configparser.RawConfigParser()
    parser.optionxform = str  # preserve exact key case
    parser.read_string(src_text)
    for key_path, val in overrides.items():
        if "." in str(key_path):
            sec, opt = str(key_path).split(".", 1)
        else:
            sec, opt = "DEFAULT", str(key_path)
        if sec != "DEFAULT" and not parser.has_section(sec):
            parser.add_section(sec)
        parser.set(sec, opt, str(val))
    buf = StringIO()
    parser.write(buf)
    return buf.getvalue()


def _apply_xml_overrides(src_text: str, overrides: Dict[str, object]) -> str:
    """Apply overrides to XML elements or attributes.

    Path syntax:
      - 'graphics/shadowQuality' -> sets element.text
      - 'advancedGraphics/motionBlur@value' -> sets element.attrib['value']
    """
    root = ET.fromstring(src_text)
    for raw_key, val in overrides.items():
        key = str(raw_key).strip()
        attr_name: Optional[str] = None
        if "@" in key:
            key, attr_name = key.split("@", 1)
            attr_name = attr_name.strip()
        el = root.find(key.strip("/"))
        if el is None:
            # Create missing intermediate tags cleanly
            cur = root
            for part in [p for p in key.split("/") if p]:
                nxt = cur.find(part)
                if nxt is None:
                    nxt = ET.SubElement(cur, part)
                cur = nxt
            el = cur
        if attr_name:
            el.set(attr_name, str(val))
        else:
            el.text = str(val)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


class ModGenerator:
    """Transforms validated mod opportunities into reversible, manifest-backed LocalModEntry packages."""

    def __init__(self, db: Database, mod_mgr: ModManager) -> None:
        self.db = db
        self.mod_mgr = mod_mgr

    def check_dependencies(self, game: Game, dependencies: List[str]) -> Tuple[bool, List[str]]:
        """Verify whether declared framework/file dependencies exist locally."""
        missing: List[str] = []
        root = Path(game.install_dir) if game.install_dir else None
        for dep in dependencies:
            d = str(dep).strip()
            if not d:
                continue
            dl = d.lower()
            if dl in ("bepinex", "melonloader", "ue4ss"):
                if not root or not (root / d).is_dir():
                    missing.append(d)
            elif "/" in d or "\\" in d:
                if not Path(d).exists() and (not root or not (root / d).exists()):
                    missing.append(d)
        return len(missing) == 0, missing

    def _build_manifest(
        self,
        game: Game,
        name: str,
        mod_kind: str,
        files_info: Dict[str, dict],
        *,
        game_version: str = "",
        dependencies: Optional[List[str]] = None,
        origin: str = "vortex_studio",
        license_name: str = "User Local",
        target_root_note: str = "game_install_dir",
    ) -> dict:
        inst = self.db.get_game_installation(game.id)
        return {
            "manifest_version": "2.0",
            "name": name,
            "mod_kind": mod_kind,
            "game_id": game.id,
            "game_title": game.title,
            "compatibility": {
                "game_version": game_version or ((inst.file_version or inst.product_version) if inst else ""),
                "engine_type": inst.engine_type if inst else "",
                "dependencies": dependencies or [],
            },
            "dependencies": dependencies or [],
            "target_root": target_root_note,
            "files": files_info,
            "origin": origin,
            "license": license_name,
            "install_steps": [
                "Backup original target file(s) inside ModManager vault",
                "Copy patched declarative file(s) into target directory",
            ],
            "remove_steps": ["Disable mod in ModManager to invoke rollback"],
            "rollback_procedure": "ModManager restores exact original bytes from backup vault or removes newly added files.",
            "created_at": now_iso(),
        }

    @staticmethod
    def _patch_by_ext(ext: str, orig_text: str, overrides: Dict[str, object]) -> str:
        if ext == ".json":
            return _apply_json_overrides(orig_text, overrides)
        if ext in (".ini", ".cfg"):
            return _apply_ini_overrides(orig_text, overrides)
        if ext == ".xml":
            return _apply_xml_overrides(orig_text, overrides)
        raise ValueError(f"Unsupported config format '{ext}' (expected .json, .ini, .cfg, or .xml).")

    def generate_config_patch_mod(
        self,
        game: Game,
        name: str,
        target_rel_path: str,
        overrides: Dict[str, object],
        *,
        game_version: str = "",
        origin: str = "vortex_studio",
        license_name: str = "User Local",
    ) -> Tuple[bool, str, Optional[LocalModEntry], Optional[GeneratedModRecord]]:
        if not game.install_dir:
            return False, "Game install directory is not configured.", None, None
        if not overrides:
            return False, "At least one key/value override is required.", None, None

        root = Path(game.install_dir).resolve()
        src = (root / target_rel_path).resolve()
        try:
            src.relative_to(root)
        except ValueError:
            return False, "Path traversal blocked.", None, None
        if not src.is_file():
            return False, f"Config file not found: {target_rel_path}", None, None

        return self._create_config_mod_from_paths(
            game=game,
            name=name,
            src_file=src,
            base_dir=root,
            target_subdir="",
            overrides=overrides,
            game_version=game_version,
            origin=origin,
            license_name=license_name,
            target_root_note="game_install_dir",
        )

    def generate_external_config_mod(
        self,
        game: Game,
        name: str,
        config_file_path: Path | str,
        overrides: Dict[str, object],
        *,
        game_version: str = "",
        origin: str = "vortex_studio",
        license_name: str = "User Local",
    ) -> Tuple[bool, str, Optional[LocalModEntry], Optional[GeneratedModRecord]]:
        """Create a reversible mod targeting an external user config file (e.g. Documents/.../system.xml)."""
        src = Path(config_file_path).resolve()
        if not src.is_file():
            return False, f"External config file not found: {src}", None, None
        if not overrides:
            return False, "At least one key/value override is required.", None, None

        return self._create_config_mod_from_paths(
            game=game,
            name=name,
            src_file=src,
            base_dir=src.parent,
            target_subdir=f"@abs:{src.parent}",
            overrides=overrides,
            game_version=game_version,
            origin=origin,
            license_name=license_name,
            target_root_note=str(src.parent),
        )

    def _create_config_mod_from_paths(
        self,
        *,
        game: Game,
        name: str,
        src_file: Path,
        base_dir: Path,
        target_subdir: str,
        overrides: Dict[str, object],
        game_version: str,
        origin: str,
        license_name: str,
        target_root_note: str,
    ) -> Tuple[bool, str, Optional[LocalModEntry], Optional[GeneratedModRecord]]:
        ext = src_file.suffix.lower()
        orig_sha = compute_file_sha256(src_file)
        orig_text = src_file.read_text(encoding="utf-8")
        try:
            patched = self._patch_by_ext(ext, orig_text, overrides)
        except Exception as exc:
            return False, f"Failed applying config overrides: {exc}", None, None

        rel_norm = str(src_file.relative_to(base_dir)).replace("\\", "/")
        tmp_dir = Path(tempfile.mkdtemp(prefix="vortex_modgen_"))
        try:
            out_file = tmp_dir / rel_norm
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(patched, encoding="utf-8")
            patched_sha = compute_file_sha256(out_file)

            inst = self.db.get_game_installation(game.id)
            gv = game_version or ((inst.file_version or inst.product_version) if inst else "")
            manifest = self._build_manifest(
                game,
                name,
                "config_patch",
                {rel_norm: {"original_sha256": orig_sha, "patched_sha256": patched_sha}},
                game_version=gv,
                origin=origin,
                license_name=license_name,
                target_root_note=target_root_note,
            )
            manifest_str = json.dumps(manifest, indent=2, ensure_ascii=False)
            (tmp_dir / "vortex-mod-manifest.json").write_text(manifest_str, encoding="utf-8")
            pkg_sha = hashlib.sha256(manifest_str.encode("utf-8")).hexdigest()

            entry, msg = self.mod_mgr.add_mod(game.id, name, str(tmp_dir), target_subdir=target_subdir)
            if not entry:
                return False, msg, None, None

            rec = GeneratedModRecord(
                id=new_id(),
                game_id=game.id,
                local_mod_id=entry.id,
                name=name,
                mod_kind="config_patch",
                game_version=gv,
                manifest_json=manifest_str,
                origin=origin,
                license_name=license_name,
                package_sha256=pkg_sha,
                created_at=now_iso(),
            )
            self.db.insert_generated_mod(rec)
            return True, f"Generated reversible config mod '{name}' ({rel_norm}).", entry, rec
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def generate_framework_config_mod(
        self,
        game: Game,
        name: str,
        framework: str,
        config_filename: str,
        content: str,
        *,
        origin: str = "vortex_studio",
        license_name: str = "User Local",
    ) -> Tuple[bool, str, Optional[LocalModEntry], Optional[GeneratedModRecord]]:
        fw_subdirs = {
            "BepInEx": "BepInEx/config",
            "MelonLoader": "UserData",
            "UE4SS": "ue4ss/Mods",
        }
        subdir = fw_subdirs.get(framework)
        if not subdir:
            return False, f"Unsupported framework '{framework}'.", None, None

        deps_ok, missing = self.check_dependencies(game, [framework])
        if not deps_ok:
            return False, f"Missing required framework dependency: {', '.join(missing)}.", None, None

        safe_name = Path(config_filename).name
        if not safe_name:
            return False, "Invalid config filename.", None, None

        tmp_dir = Path(tempfile.mkdtemp(prefix="vortex_fwmod_"))
        try:
            out_file = tmp_dir / safe_name
            out_file.write_text(content, encoding="utf-8")
            file_sha = compute_file_sha256(out_file)
            inst = self.db.get_game_installation(game.id)
            gv = (inst.file_version or inst.product_version) if inst else ""
            manifest = self._build_manifest(
                game,
                name,
                "framework_config",
                {f"{subdir}/{safe_name}": {"original_sha256": "", "patched_sha256": file_sha}},
                game_version=gv,
                dependencies=[framework],
                origin=origin,
                license_name=license_name,
                target_root_note=subdir,
            )
            manifest_str = json.dumps(manifest, indent=2, ensure_ascii=False)
            (tmp_dir / "vortex-mod-manifest.json").write_text(manifest_str, encoding="utf-8")
            pkg_sha = hashlib.sha256(manifest_str.encode("utf-8")).hexdigest()

            entry, msg = self.mod_mgr.add_mod(game.id, name, str(tmp_dir), target_subdir=subdir)
            if not entry:
                return False, msg, None, None

            rec = GeneratedModRecord(
                id=new_id(),
                game_id=game.id,
                local_mod_id=entry.id,
                name=name,
                mod_kind="framework_config",
                game_version=gv,
                manifest_json=manifest_str,
                origin=origin,
                license_name=license_name,
                package_sha256=pkg_sha,
                created_at=now_iso(),
            )
            self.db.insert_generated_mod(rec)
            return True, f"Generated {framework} config mod '{name}'.", entry, rec
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
