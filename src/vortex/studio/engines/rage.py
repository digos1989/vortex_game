"""RAGE Engine adapter (read-only .rpf header inspection + external XML config support)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .base import EngineAdapter, EngineInspectionResult


class RageAdapter(EngineAdapter):
    engine_type = "rage"

    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        if not install_dir.is_dir():
            return None
        rpfs = [p for p in install_dir.iterdir() if p.is_file() and p.suffix.lower() == ".rpf"]
        if not rpfs:
            return None

        evidence: List[str] = [f"Found {len(rpfs)} .rpf archive(s) in root"]
        rpf_magic = ""
        try:
            with rpfs[0].open("rb") as fh:
                head = fh.read(4)
            if head.startswith(b"RPF"):
                rpf_magic = head.decode("ascii", errors="ignore").strip("\x00")
                evidence.append(f"Header magic detected: {rpf_magic}")
        except OSError:
            pass

        frameworks: List[str] = []
        if any(install_dir.glob("ScriptHook*.dll")):
            frameworks.append("ScriptHook")
            evidence.append("ScriptHook DLL present")
        if (install_dir / "mods").is_dir():
            frameworks.append("mods_folder")

        return EngineInspectionResult(
            engine_type="rage",
            variant=rpf_magic or "RPF",
            confidence="high",
            evidence=evidence,
            supported_features=[
                "Read-only RPF archive cataloging",
                "Declarative XML settings patching with vanilla rollback",
            ],
            supported_formats=[".rpf (read-only metadata)", ".xml"],
            limitations=[
                "Proprietary encrypted .rpf archives are NOT extracted or bypassed",
                "High-entropy executables are flagged; no runtime bypass attempted",
            ],
            tested_versions=["RDR2 1.0.1491.50 (read-only + system.xml copy)"],
            frameworks=frameworks,
            managed_components={"rpf_files": len(rpfs)},
        )
