"""Pluggable game-specific adapters for VORTEX Engineering Studio."""
from .ac_odyssey import ACOdysseyAdapter
from .base import ConfigModPreset, GameAdapter, GameAdapterSpec
from .rdr2 import RDR2Adapter
from .registry import GameAdapterRegistry

__all__ = [
    "ACOdysseyAdapter",
    "ConfigModPreset",
    "GameAdapter",
    "GameAdapterRegistry",
    "GameAdapterSpec",
    "RDR2Adapter",
]
