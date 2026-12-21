"""Base contracts for game-specific engineering adapters."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

from ...core.models import Game


@dataclass
class ConfigModPreset:
    id: str
    name: str
    description: str
    target_filename: str
    overrides: Dict[str, object] = field(default_factory=dict)


@dataclass
class GameAdapterSpec:
    adapter_id: str
    game_title: str
    steam_appid: str = ""
    engine_type: str = ""
    supported_formats: List[str] = field(default_factory=list)
    supported_features: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    config_paths_found: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class GameAdapter(ABC):
    """Encapsulates game-specific discovery, external config roots, presets, and limitations."""

    @abstractmethod
    def matches(self, game: Game) -> bool:
        """Return True if this adapter applies to the given Game."""

    @abstractmethod
    def discover_config_paths(self, game: Game) -> List[Path]:
        """Return existing user/game configuration file paths (read-only lookup)."""

    @abstractmethod
    def describe(self, game: Game) -> GameAdapterSpec:
        """Return structured specification including honest limitations."""

    @abstractmethod
    def get_supported_config_mods(self, game: Game) -> List[ConfigModPreset]:
        """Return safe declarative configuration presets applicable to discovered config files."""
