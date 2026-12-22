"""DependencyManager: detects ecosystem frameworks/tools per game without redistributing third-party binaries."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.models import Game, ModDependencyRecord
from ..win32.pe_info import read_pe_versions


@dataclass(frozen=True)
class DependencySpec:
    dep_id: str
    name: str
    official_url: str
    description: str
    optional: bool = False
    exe_names: Tuple[str, ...] = ()
    dir_markers: Tuple[str, ...] = ()
    file_markers: Tuple[str, ...] = ()
    external_paths: Tuple[Path, ...] = ()


_ACO_SPECS: List[DependencySpec] = [
    DependencySpec(
        dep_id="forger_patch_manager",
        name="Forger Patch Manager",
        official_url="https://www.nexusmods.com/assassinscreedodyssey/mods/42",
        description="Required to apply .forger2 patch collections inside ForgerPatches/.",
        optional=False,
        exe_names=("Forger.exe",),
        dir_markers=("ForgerPatches",),
        file_markers=("Forger.exe",),
    ),
    DependencySpec(
        dep_id="anvil_toolkit",
        name="AnvilToolkit",
        official_url="https://www.nexusmods.com/assassinscreedodyssey/mods/236",
        description="Tooling for unpacking/repacking Anvil .forge and .data archives into Extracted/.",
        optional=True,
        exe_names=("AnvilToolkit.exe",),
        dir_markers=("Extracted",),
        file_markers=("AnvilToolkit.exe",),
    ),
    DependencySpec(
        dep_id="resorep",
        name="Resorep",
        official_url="https://www.nexusmods.com/assassinscreedodyssey/mods/1",
        description="Legacy DirectX 11 texture loader for loose .dds replacements in ResoRep/modded/.",
        optional=True,
        exe_names=("resorep.jar",),
        dir_markers=("ResoRep/modded", "ResoRep"),
        file_markers=("ori_d3d11.dll", "dx11proxy64.dll"),
    ),
    DependencySpec(
        dep_id="ultimate_asi_loader",
        name="Ultimate ASI Loader",
        official_url="https://github.com/ThirteenAG/Ultimate-ASI-Loader/releases",
        description="Generic ASI plugin loader for scripts/ and *.asi community utilities.",
        optional=True,
        dir_markers=("scripts",),
        file_markers=("dinput8.dll", "version.dll"),
    ),
    DependencySpec(
        dep_id="aco_config_ini",
        name="ACOdyssey.ini",
        official_url="",
        description="User graphics & language configuration file managed with byte-for-byte rollback.",
        optional=True,
        external_paths=(Path.home() / "Documents" / "Assassin's Creed Odyssey" / "ACOdyssey.ini",),
    ),
]

_RDR2_SPECS: List[DependencySpec] = [
    DependencySpec(
        dep_id="scripthook_rdr2",
        name="ScriptHookRDR2",
        official_url="http://www.dev-c.com/rdr2/scripthookrdr2/",
        description="Single-player Story Mode script plugin loader.",
        optional=True,
        file_markers=("ScriptHookRDR2.dll",),
    ),
    DependencySpec(
        dep_id="rdr2_system_xml",
        name="system.xml",
        official_url="",
        description="User graphics configuration file managed with byte-for-byte rollback.",
        optional=True,
        external_paths=(Path.home() / "Documents" / "Rockstar Games" / "Red Dead Redemption 2" / "Settings" / "system.xml",),
    ),
]


class DependencyManager:
    """Detects installed modding tools/frameworks and checks mod requirements per game."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def get_specs_for_game(game: Game) -> List[DependencySpec]:
        pid = str(game.platform_id or "")
        title_l = (game.title or "").lower()
        if (game.platform.lower() == "steam" and pid == "812140") or "odyssey" in title_l:
            return list(_ACO_SPECS)
        if (game.platform.lower() == "steam" and pid == "1174180") or "red dead redemption 2" in title_l:
            return list(_RDR2_SPECS)
        return []

    def scan_game(self, game: Game) -> List[ModDependencyRecord]:
        specs = self.get_specs_for_game(game)
        root = Path(game.install_dir) if game.install_dir else None
        results: List[ModDependencyRecord] = []
        for spec in specs:
            detected_path = ""
            detected_ver = ""
            status = "optional" if spec.optional else "missing"

            if root and root.is_dir():
                for dm in spec.dir_markers:
                    p = root / dm
                    if p.is_dir():
                        detected_path = str(p)
                        status = "installed"
                        break
                if not detected_path:
                    for fm in spec.file_markers:
                        p = root / fm
                        if p.is_file():
                            detected_path = str(p)
                            status = "installed"
                            if p.suffix.lower() in (".exe", ".dll"):
                                fv, pv = read_pe_versions(p)
                                detected_ver = fv or pv
                            break
                if not detected_path and spec.exe_names:
                    # Check 1 level deep inside game dir
                    for en in spec.exe_names:
                        hits = list(root.glob(f"*/{en}"))
                        if hits:
                            detected_path = str(hits[0])
                            status = "installed"
                            fv, pv = read_pe_versions(hits[0])
                            detected_ver = fv or pv
                            break
                # Special check for ASI files inside scripts/
                if spec.dep_id == "ultimate_asi_loader" and not detected_path:
                    asis = list(root.glob("scripts/*.asi"))
                    if asis:
                        detected_path = str(asis[0].parent)
                        status = "installed"

            if not detected_path and spec.external_paths:
                for ep in spec.external_paths:
                    if ep.exists():
                        detected_path = str(ep)
                        status = "installed"
                        break

            rec = ModDependencyRecord(
                id=new_id(),
                game_id=game.id,
                dep_id=spec.dep_id,
                name=spec.name,
                status=status,
                detected_version=detected_ver,
                detected_path=detected_path,
                official_url=spec.official_url,
                notes=spec.description,
                checked_at=now_iso(),
            )
            self.db.upsert_mod_dependency(rec)
            results.append(rec)
        return results

    def check_requirements(self, game: Game, required_names: List[str]) -> Tuple[List[str], List[str]]:
        """Return (satisfied, missing) dependency names for a given mod."""
        if not required_names:
            return [], []
        current = self.scan_game(game)
        installed_l = {d.name.lower() for d in current if d.status == "installed"}
        installed_ids = {d.dep_id.lower() for d in current if d.status == "installed"}
        satisfied: List[str] = []
        missing: List[str] = []
        for req in required_names:
            rl = req.strip().lower()
            if not rl:
                continue
            if rl in installed_l or rl in installed_ids or any(rl in nm for nm in installed_l):
                satisfied.append(req)
            else:
                missing.append(req)
        return satisfied, missing

    def pending_count(self, game_id: str) -> int:
        return sum(1 for d in self.db.list_mod_dependencies(game_id) if d.status == "missing")
