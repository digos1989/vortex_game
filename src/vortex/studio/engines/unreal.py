"""Unreal Engine adapter."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .base import EngineAdapter, EngineInspectionResult


class UnrealAdapter(EngineAdapter):
    engine_type = "unreal"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        has_eng_bin = (install_dir / "Engine" / "Binaries").is_dir()
        shipping_exes = list(install_dir.glob("**/Binaries/Win64/*-Win64-Shipping.exe"))
        if not (has_eng_bin or shipping_exes):
            return None

        evidence: List[str] = []
        if has_eng_bin:
            evidence.append("Engine/Binaries directory present")
        if shipping_exes:
            evidence.append(f"Shipping executable: {shipping_exes[0].name}")

        paks = list(install_dir.glob("**/Content/Paks/*.pak"))
        frameworks: List[str] = []
        if (install_dir / "ue4ss").is_dir() or (install_dir / "UE4SS").is_dir() or (install_dir / "dwmapi.dll").is_file():
            frameworks.append("UE4SS")
            evidence.append("UE4SS framework hint detected")
        if (install_dir / "mods").is_dir() or (install_dir / "Mods").is_dir():
            frameworks.append("mods_folder")

        return EngineInspectionResult(
            engine_type="unreal",
            variant="UE4/UE5",
            confidence="high",
            evidence=evidence,
            supported_features=["Config INI patching", "UE4SS config deployment", "PAK header cataloging"],
            supported_formats=[".ini", ".cfg", ".pak"],
            limitations=["Encrypted/IoStore (.ucas/.utoc) containers are read-only metadata only (no key bypass)"],
            tested_versions=[],
            frameworks=frameworks,
            managed_components={"pak_files": len(paks)},
        )
