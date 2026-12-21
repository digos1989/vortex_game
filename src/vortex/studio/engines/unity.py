"""Unity Engine adapter (Mono & IL2CPP)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .base import EngineAdapter, EngineInspectionResult


class UnityAdapter(EngineAdapter):
    engine_type = "unity"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        has_player = (install_dir / "UnityPlayer.dll").is_file()
        managed_dirs = list(install_dir.glob("*_Data/Managed"))
        il2cpp_dirs = list(install_dir.glob("*_Data/il2cpp_data"))
        has_game_asm = (install_dir / "GameAssembly.dll").is_file()
        if not (has_player or managed_dirs or il2cpp_dirs or has_game_asm):
            return None

        evidence: List[str] = []
        if has_player:
            evidence.append("UnityPlayer.dll present")
        variant = ""
        managed_components: dict[str, int] = {}
        if has_game_asm or il2cpp_dirs:
            variant = "IL2CPP"
            if has_game_asm:
                evidence.append("GameAssembly.dll present (IL2CPP)")
            if il2cpp_dirs:
                meta = list(il2cpp_dirs[0].rglob("global-metadata.dat"))
                if meta:
                    evidence.append("global-metadata.dat detected")
                    managed_components["il2cpp_metadata"] = len(meta)
        elif managed_dirs:
            variant = "Mono"
            dlls = list(managed_dirs[0].glob("*.dll"))
            managed_components["managed_dlls"] = len(dlls)
            evidence.append(f"{managed_dirs[0].parent.name}/Managed ({len(dlls)} DLLs)")

        frameworks: List[str] = []
        if (install_dir / "BepInEx").is_dir():
            frameworks.append("BepInEx")
            evidence.append("BepInEx directory present")
        if (install_dir / "MelonLoader").is_dir():
            frameworks.append("MelonLoader")
            evidence.append("MelonLoader directory present")
        if (install_dir / "mods").is_dir() or (install_dir / "Mods").is_dir():
            frameworks.append("mods_folder")

        assets_cnt = len(list(install_dir.glob("*_Data/*.assets")))
        if assets_cnt:
            managed_components["assets_files"] = assets_cnt

        return EngineInspectionResult(
            engine_type="unity",
            variant=variant,
            confidence="high",
            evidence=evidence,
            supported_features=["Framework config generation (BepInEx/MelonLoader)", "Asset/config discovery"],
            supported_formats=[".assets", ".bundle", ".json", ".ini", ".cfg"],
            limitations=[
                "No automatic IL2CPP/Mono decompilation bundled",
                "Unity AssetBundle repacking requires authorized external tooling",
            ],
            tested_versions=["Lab Unity Mono fixture"],
            frameworks=frameworks,
            managed_components=managed_components,
        )
