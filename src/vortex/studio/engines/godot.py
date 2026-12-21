"""Godot Engine adapter."""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Optional

from .base import EngineAdapter, EngineInspectionResult


class GodotAdapter(EngineAdapter):
    engine_type = "godot"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        pcks = list(install_dir.glob("*.pck"))
        if not pcks:
            return None

        evidence = [f"Found {len(pcks)} .pck package(s): {pcks[0].name}"]
        variant = ""
        try:
            with pcks[0].open("rb") as fh:
                head = fh.read(16)
            if head[:4] == b"GDPC" and len(head) >= 16:
                _fmt, maj, min_v, patch = struct.unpack("<IIII", head[4:20]) if len(head) >= 20 else (0, 0, 0, 0)
                if len(head) >= 16:
                    maj, min_v, patch = struct.unpack("<III", head[4:16])
                variant = f"PCK hdr {maj}.{min_v}.{patch}"
                evidence.append(f"GDPC magic header verified ({variant})")
        except OSError:
            pass

        frameworks = ["mods_folder"] if (install_dir / "mods").is_dir() else []
        return EngineInspectionResult(
            engine_type="godot",
            variant=variant,
            confidence="high",
            evidence=evidence,
            supported_features=["PCK header/magic inspection", "External config patching"],
            supported_formats=[".pck", ".cfg", ".json"],
            limitations=["PCK extraction/repacking not built in; metadata inspection only"],
            tested_versions=[],
            frameworks=frameworks,
            managed_components={"pck_files": len(pcks)},
        )
