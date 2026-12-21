"""Domain dataclasses for VORTEX."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Game:
    id: str
    title: str
    platform: str = "Custom"  # Steam, Epic, GOG, EA, Ubisoft, Custom
    platform_id: str = ""
    install_dir: str = ""
    exe_path: str = ""
    launch_uri: str = ""
    launch_args: str = ""
    cover_path: str = ""
    hero_path: str = ""
    save_dir: str = ""
    mods_dir: str = ""
    favorite: bool = False
    playtime_seconds: int = 0
    last_played: str = ""
    auto_apply_profile_id: Optional[str] = None


@dataclass
class TrainerMod:
    id: str
    game_id: str
    name: str
    category: str = "General"
    mod_type: str = "toggle_freeze"  # toggle_freeze | precision_slider | set_value | increment
    value_type: str = "int32"  # int8 | int16 | int32 | int64 | float | double | bytes
    address_expr: str = "0x0"
    target_value: str = "0"
    min_value: float = 0.0
    max_value: float = 1000.0
    step: float = 1.0
    hotkey: str = ""
    enabled: bool = False
    description: str = ""


@dataclass
class TrainerProfile:
    id: str
    game_id: str
    name: str
    mod_states_json: str = "{}"
    is_default: bool = False


@dataclass
class SaveSnapshot:
    id: str
    game_id: str
    name: str
    notes: str = ""
    archive_path: str = ""
    size_bytes: int = 0
    created_at: str = ""


@dataclass
class LocalModEntry:
    id: str
    game_id: str
    name: str
    source_path: str = ""
    target_subdir: str = ""
    enabled: bool = False
    deployed_files_json: str = "{}"
    created_at: str = ""


@dataclass
class MapAsset:
    id: str
    game_id: str
    name: str
    image_path: str
    created_at: str = ""


@dataclass
class MapPin:
    id: str
    game_id: str
    map_id: str
    x_norm: float
    y_norm: float
    title: str
    category: str = "Collectible"  # Collectible | Boss | Quest | Waypoint | Secret | Resource
    notes: str = ""
    completed: bool = False


@dataclass
class GuideNote:
    id: str
    game_id: str
    title: str
    content_md: str = ""
    updated_at: str = ""


@dataclass
class TelemetrySample:
    timestamp: float = 0.0
    cpu_percent: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    ram_percent: float = 0.0
    gpu_name: str = ""
    gpu_util: Optional[float] = None
    gpu_vram_used_mb: Optional[float] = None
    gpu_vram_total_mb: Optional[float] = None
    gpu_temp_c: Optional[float] = None
    game_pid: Optional[int] = None
    game_name: str = ""
    game_cpu_percent: float = 0.0
    game_ram_mb: float = 0.0
    game_threads: int = 0
    session_seconds: int = 0
    extra: dict = field(default_factory=dict)
