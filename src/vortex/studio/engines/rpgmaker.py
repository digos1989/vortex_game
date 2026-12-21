"""RPG Maker adapter (MV/MZ)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .base import EngineAdapter, EngineInspectionResult


class RpgMakerAdapter(EngineAdapter):
    engine_type = "rpgmaker"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        mv_core = install_dir / "www" / "js" / "rpg_core.js"
        mz_core = install_dir / "js" / "rmmz_core.js"
        if not (mv_core.is_file() or mz_core.is_file()):
            return None
        variant = "MZ" if mz_core.is_file() else "MV"
        data_dir = (install_dir / "data") if variant == "MZ" else (install_dir / "www" / "data")
        json_cnt = len(list(data_dir.glob("*.json"))) if data_dir.is_dir() else 0
        return EngineInspectionResult(
            engine_type="rpgmaker",
            variant=variant,
            confidence="high",
            evidence=[f"Detected RPG Maker {variant} core runtime", f"JSON data files: {json_cnt}"],
            supported_features=["Open JSON database inspection & reversible config_patch mods"],
            supported_formats=[".json", ".js (read-only audit)"],
            limitations=["Encrypted media assets are not bypassed"],
            tested_versions=[],
            frameworks=[],
            managed_components={"data_json_files": json_cnt},
        )
