"""EngineAdapterRegistry: runs pluggable engine adapters and returns evidence-backed match."""
from __future__ import annotations

from pathlib import Path
from typing import List

from .anvil import AnvilAdapter
from .base import EngineAdapter, EngineInspectionResult
from .godot import GodotAdapter
from .rage import RageAdapter
from .rpgmaker import RpgMakerAdapter
from .source import SourceAdapter
from .unity import UnityAdapter
from .unreal import UnrealAdapter

_CONF_RANK = {"high": 3, "medium": 2, "low": 1}


class EngineRegistry:
    def __init__(self, adapters: List[EngineAdapter] | None = None) -> None:
        self.adapters: List[EngineAdapter] = adapters or [
            UnityAdapter(),
            UnrealAdapter(),
            GodotAdapter(),
            RpgMakerAdapter(),
            RageAdapter(),
            AnvilAdapter(),
            SourceAdapter(),
        ]

    def inspect(self, install_dir: str | Path) -> EngineInspectionResult:
        root = Path(install_dir) if install_dir else None
        if not root or not root.is_dir():
            return EngineInspectionResult(engine_type="", variant="", confidence="low", evidence=["Directory unavailable"])

        hits: List[EngineInspectionResult] = []
        for adapter in self.adapters:
            res = adapter.inspect(root)
            if res is not None:
                hits.append(res)

        if hits:
            hits.sort(key=lambda r: (_CONF_RANK.get(r.confidence, 0), len(r.evidence)), reverse=True)
            return hits[0]

        # Generic native fallback
        frameworks: List[str] = []
        if (root / "mods").is_dir() or (root / "Mods").is_dir():
            frameworks.append("mods_folder")
        if (root / "REFramework").is_dir() or (root / "reframework").is_dir():
            frameworks.append("REFramework")
        return EngineInspectionResult(
            engine_type="native",
            variant="",
            confidence="low",
            evidence=["No specialized engine signature matched; treating as generic native executable"],
            supported_features=["PE static metadata", "Open config file discovery"],
            supported_formats=[".json", ".ini", ".cfg", ".xml", ".zip"],
            limitations=["Engine-specific archive parsers unavailable"],
            frameworks=frameworks,
        )
