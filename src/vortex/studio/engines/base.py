"""Base contracts for pluggable game engine adapters."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class EngineInspectionResult:
    engine_type: str
    variant: str = ""
    confidence: str = "high"  # high | medium | low
    evidence: List[str] = field(default_factory=list)
    supported_features: List[str] = field(default_factory=list)
    supported_formats: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    tested_versions: List[str] = field(default_factory=list)
    frameworks: List[str] = field(default_factory=list)
    managed_components: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class EngineAdapter(ABC):
    """Contract implemented by every game-engine detector/inspector."""

    engine_type: str = "native"

    @abstractmethod
    def inspect(self, install_dir: Path) -> Optional[EngineInspectionResult]:
        """Return structured EngineInspectionResult if install_dir matches, else None."""
