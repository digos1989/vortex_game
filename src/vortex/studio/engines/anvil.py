"""Anvil Engine adapter (read-only .forge/DLC layout + external INI config support)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .base import EngineAdapter, EngineInspectionResult


class AnvilAdapter(EngineAdapter):
    engine_type = "anvil"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        forges = [p for p in install_dir.iterdir() if p.is_file() and p.suffix.lower() == ".forge"]
        dlcs = [p for p in install_dir.iterdir() if p.is_dir() and p.name.lower().startswith("dlc_")]
        has_streaming = (install_dir / "streaminginstall.ini").is_file()
        if not (forges or (dlcs and has_streaming)):
            return None

        evidence: List[str] = []
        if forges:
            evidence.append(f"Found {len(forges)} .forge archive(s)")
        if dlcs:
            evidence.append(f"Found {len(dlcs)} modular dlc_* folder(s)")
        if has_streaming:
            evidence.append("streaminginstall.ini present")

        frameworks = ["mods_folder"] if (install_dir / "mods").is_dir() else []
        return EngineInspectionResult(
            engine_type="anvil",
            variant="AnvilNext",
            confidence="high" if forges else "medium",
            evidence=evidence,
            supported_features=[
                "Modular DLC layout cataloging",
                "Declarative INI configuration patching with vanilla rollback",
            ],
            supported_formats=[".forge (read-only metadata)", ".ini", ".json"],
            limitations=[
                ".forge archives are proprietary packed containers (metadata only)",
                "Protected high-entropy binaries are flagged honestly without unpacking",
            ],
            tested_versions=["Assassin's Creed Odyssey (read-only + ACOdyssey.ini copy)"],
            frameworks=frameworks,
            managed_components={"forge_files": len(forges), "dlc_dirs": len(dlcs)},
        )
