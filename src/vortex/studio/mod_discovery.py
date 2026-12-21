"""ModDiscoveryService: evidence-backed identification of real modding opportunities."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import List

from ..core.models import EngineeringReport
from .file_analyzer import FileAnalysisSummary


@dataclass
class ModOpportunity:
    id: str
    title: str
    discipline: str  # mod_creation | trainer_creation | file_modification | resource_extraction | memory_modification
    method: str
    confidence: str  # high | medium | low
    evidence: List[str] = field(default_factory=list)
    requirements: List[str] = field(default_factory=list)
    install_method: str = ""
    rollback_method: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class ModDiscoveryService:
    """Derives concrete modding opportunities strictly from observed binary/file evidence."""

    def discover(
        self,
        report: EngineeringReport,
        file_summary: FileAnalysisSummary,
    ) -> List[ModOpportunity]:
        opps: List[ModOpportunity] = []
        frameworks = json.loads(report.mod_frameworks_json or "[]")

        # 1. Existing modding frameworks
        if "BepInEx" in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_bepinex",
                    title="BepInEx Plugin & Config Modding",
                    discipline="mod_creation",
                    method="framework_config",
                    confidence="high",
                    evidence=["Detected BepInEx/ directory in game install"],
                    requirements=["Single-player game session", "Compatible Unity runtime"],
                    install_method="Deploy config/plugin into BepInEx/config via ModManager",
                    rollback_method="Disable in ModManager to restore original files cleanly",
                )
            )
        if "MelonLoader" in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_melonloader",
                    title="MelonLoader Mod Support",
                    discipline="mod_creation",
                    method="framework_config",
                    confidence="high",
                    evidence=["Detected MelonLoader/ directory in game install"],
                    requirements=["Single-player Unity runtime"],
                    install_method="Deploy into Mods/ via ModManager",
                    rollback_method="Disable in ModManager for full vanilla rollback",
                )
            )
        if "UE4SS" in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_ue4ss",
                    title="UE4SS Unreal Configuration & Scripts",
                    discipline="mod_creation",
                    method="framework_config",
                    confidence="high",
                    evidence=["Detected UE4SS framework directory/proxy DLL"],
                    requirements=["Compatible Unreal Engine build"],
                    install_method="Deploy config overrides via ModManager",
                    rollback_method="Disable in ModManager",
                )
            )
        if "ScriptHook" in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_scripthook",
                    title="ScriptHook Offline Modding Detected",
                    discipline="file_modification",
                    method="loose_file",
                    confidence="medium",
                    evidence=["Detected ScriptHook*.dll in installation root"],
                    requirements=["Strictly offline Story Mode"],
                    install_method="Manage local mod files via ModManager",
                    rollback_method="Automatic vanilla backup rollback",
                )
            )
        if "mods_folder" in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_mods_dir",
                    title="Native Local Mods Directory",
                    discipline="file_modification",
                    method="loose_file",
                    confidence="high",
                    evidence=["Detected existing mods/ folder"],
                    requirements=["Match mod version to detected PE build"],
                    install_method="Deploy into mods/ with backup tracking",
                    rollback_method="Disable in ModManager",
                )
            )

        # 2. Editable open config files (.json / .ini / .cfg)
        cfg_files = [f for f in file_summary.open_configs if f.ext in (".json", ".ini", ".cfg", ".xml", ".toml")]
        if cfg_files:
            sample = [f.rel_path for f in cfg_files[:4]]
            opps.append(
                ModOpportunity(
                    id="opp_open_configs",
                    title=f"Declarative Config Patching ({len(cfg_files)} file(s))",
                    discipline="mod_creation",
                    method="config_patch",
                    confidence="high",
                    evidence=[f"Open config: {p}" for p in sample],
                    requirements=["Create manifest + SHA-256 backup before enabling"],
                    install_method="ModGenerator config_patch -> ModManager vault",
                    rollback_method="ModManager.disable_mod restores exact original bytes",
                )
            )

        # 3. Extractable open ZIP archives
        if file_summary.open_archives:
            sample = [f.rel_path for f in file_summary.open_archives[:3]]
            opps.append(
                ModOpportunity(
                    id="opp_open_archives",
                    title=f"Open Archive Inspection ({len(file_summary.open_archives)} ZIP)",
                    discipline="resource_extraction",
                    method="resource_extract",
                    confidence="medium",
                    evidence=[f"ZIP archive: {p}" for p in sample],
                    requirements=["Authorized local inspection only"],
                    install_method="Read-only safe extraction to cache/extracted",
                    rollback_method="No game files modified",
                )
            )

        # 4. Engine-specific honest notes when no direct framework is installed yet
        if report.engine_type == "unity" and "BepInEx" not in frameworks and "MelonLoader" not in frameworks:
            opps.append(
                ModOpportunity(
                    id="opp_unity_candidate",
                    title=f"Unity ({report.engine_variant or 'Unknown'}) Ecosystem Compatible",
                    discipline="mod_creation",
                    method="framework_config",
                    confidence="medium",
                    evidence=[f"Detected Unity runtime ({report.engine_variant or 'UnityPlayer.dll'})"],
                    requirements=["User must install compatible BepInEx/MelonLoader separately"],
                    install_method="Not yet installed — informational only",
                    rollback_method="N/A",
                )
            )

        # 5. Proprietary packed containers — explicitly flag read-only limitation
        if file_summary.containers:
            exts = sorted({f.ext for f in file_summary.containers})
            opps.append(
                ModOpportunity(
                    id="opp_containers_readonly",
                    title=f"Packed Game Containers ({', '.join(exts)})",
                    discipline="resource_extraction",
                    method="metadata_only",
                    confidence="low",
                    evidence=[f"Detected {len(file_summary.containers)} container file(s): {', '.join(exts)}"],
                    requirements=["Requires dedicated external format-authorized toolchain"],
                    install_method="Read-only header/metadata catalog only (no DRM bypass)",
                    rollback_method="N/A",
                )
            )

        # 6. Controlled Memory Research opportunity (always honest about packed/protected binaries)
        if report.exe_path and report.architecture == "x64":
            conf = "low" if report.packed_hint else "medium"
            ev = [f"PE architecture: {report.architecture}"]
            if report.packed_hint:
                ev.append("High section entropy detected — binary may be packed or protected")
            if report.file_version or report.product_version:
                ev.append(f"PE version: {report.file_version or report.product_version}")
            opps.append(
                ModOpportunity(
                    id="opp_memory_research",
                    title="Controlled Single-Player Memory Research",
                    discipline="trainer_creation",
                    method="memory_validation",
                    confidence=conf,
                    evidence=ev,
                    requirements=[
                        "Must pass SafetyGuard (single-player offline only)",
                        "Requires live write-verify-restore validation before trainer generation",
                    ],
                    install_method="TrainerGenerator -> signed vortex-trainer-pkg-v2 -> CatalogManager",
                    rollback_method="Original value restored on deactivate/detach",
                )
            )

        return opps
