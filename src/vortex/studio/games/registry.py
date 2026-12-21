"""GameAdapterRegistry: resolves optional game-specific adapters without coupling core modules."""
from __future__ import annotations

from typing import List, Optional

from ...core.models import Game
from .ac_odyssey import ACOdysseyAdapter
from .base import GameAdapter
from .rdr2 import RDR2Adapter


class GameAdapterRegistry:
    def __init__(self, adapters: List[GameAdapter] | None = None) -> None:
        self.adapters: List[GameAdapter] = adapters or [
            RDR2Adapter(),
            ACOdysseyAdapter(),
        ]

    def find_adapter(self, game: Game) -> Optional[GameAdapter]:
        for adapter in self.adapters:
            if adapter.matches(game):
                return adapter
        return None
