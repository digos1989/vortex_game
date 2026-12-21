"""Pluggable game engine adapters for VORTEX Engineering Studio."""
from .anvil import AnvilAdapter
from .base import EngineAdapter, EngineInspectionResult
from .godot import GodotAdapter
from .rage import RageAdapter
from .registry import EngineRegistry
from .rpgmaker import RpgMakerAdapter
from .source import SourceAdapter
from .unity import UnityAdapter
from .unreal import UnrealAdapter

__all__ = [
    "AnvilAdapter",
    "EngineAdapter",
    "EngineInspectionResult",
    "EngineRegistry",
    "GodotAdapter",
    "RageAdapter",
    "RpgMakerAdapter",
    "SourceAdapter",
    "UnityAdapter",
    "UnrealAdapter",
]
