"""Source Engine adapter."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .base import EngineAdapter, EngineInspectionResult


class SourceAdapter(EngineAdapter):
    engine_type = "source"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        has_tier0 = (install_dir / "bin" / "tier0.dll").is_file()
        vpks = list(install_dir.glob("**/*.vpk"))[:50]
        if not (has_tier0 or (install_dir / "hl2").is_dir()):
            return None
        evidence = []
        if has_tier0:
            evidence.append("bin/tier0.dll present")
        if vpks:
            evidence.append(f"Found {len(vpks)}+ .vpk package(s)")
        return EngineInspectionResult(
            engine_type="source",
            variant="Source",
            confidence="high" if has_tier0 else "medium",
            evidence=evidence,
            supported_features=["CFG/TXT config patching", "VPK cataloging"],
            supported_formats=[".cfg", ".txt", ".vpk (read-only metadata)"],
            limitations=["VPK repacking not bundled"],
            tested_versions=[],
            frameworks=["mods_folder"] if (install_dir / "custom").is_dir() else [],
            managed_components={"vpk_files": len(vpks)},
        )
