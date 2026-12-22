"""Domain dataclasses for VORTEX."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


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
    category: str = "Player"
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
    playstyle: str = "assist"  # assist | easier | sandbox
    pinned: bool = False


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


@dataclass
class GameInstallation:
    id: str
    game_id: str
    exe_path: str = ""
    file_version: str = ""
    product_version: str = ""
    exe_sha256: str = ""
    exe_size: int = 0
    exe_mtime: float = 0.0
    engine_type: str = ""  # unity | unreal | native | ""
    mod_framework: str = ""  # BepInEx | MelonLoader | ""
    detected_at: str = ""


@dataclass
class TrainerOptionDef:
    id: str
    name: str
    description: str = ""
    category: str = "Player"
    playstyle: str = "assist"  # assist | easier | sandbox
    control_type: str = "toggle"  # toggle | numeric | multiplier | quantity | choice | action
    value_type: str = "int32"
    address_expr: str = "0x0"
    target_value: str = "0"
    min_value: float = 0.0
    max_value: float = 1000.0
    step: float = 1.0
    choices: List[Dict[str, str]] = field(default_factory=list)
    hotkey: str = ""
    pinned: bool = False
    dependencies: List[str] = field(default_factory=list)


@dataclass
class TrainerPackageDef:
    id: str
    schema_version: str = "2.0"
    game_title: str = ""
    game_match: Dict[str, Any] = field(default_factory=dict)
    name: str = ""
    creator: str = ""
    trainer_version: str = "1.0.0"
    updated_at: str = ""
    platforms: List[str] = field(default_factory=list)
    compatible_versions: List[str] = field(default_factory=list)
    compatible_hashes: List[str] = field(default_factory=list)
    requirements: List[str] = field(default_factory=list)
    startup_notes: str = ""
    shutdown_notes: str = ""
    changelog: List[Dict[str, str]] = field(default_factory=list)
    options: List[TrainerOptionDef] = field(default_factory=list)
    integrity_sha256: str = ""
    signature: str = ""
    source_id: str = "official_local"
    deprecated: bool = False
    deprecation_reason: str = ""
    trust_level: str = "local_verified"  # official_signed | local_verified | unverified_creator | rejected


@dataclass
class CompatibilityResult:
    id: str = ""
    game_id: str = ""
    trainer_id: str = ""
    trainer_version: str = ""
    detected_version: str = ""
    detected_hash: str = ""
    status: str = "unconfirmed"  # compatible | unconfirmed | update_available | outdated | incompatible | under_review
    reason: str = ""
    allow_execution: bool = False
    checked_at: str = ""


@dataclass
class ContentSource:
    id: str
    name: str
    source_type: str = "local_file"  # bundled | local_file | remote_url
    location: str = ""
    enabled: bool = True
    last_sync_at: str = ""
    last_status: str = ""


@dataclass
class InstalledContent:
    id: str
    game_id: str
    trainer_id: str
    trainer_version: str
    installed_at: str = ""
    package_hash: str = ""
    active: bool = True
    mod_ids_json: str = "[]"


@dataclass
class DownloadRecord:
    id: str
    source_id: str
    trainer_id: str
    trainer_version: str = ""
    status: str = "ok"
    message: str = ""
    timestamp: str = ""


@dataclass
class ExecutionRecord:
    id: str
    game_id: str
    trainer_id: str = ""
    option_id: str = ""
    option_name: str = ""
    action: str = ""  # attach | detach | activate | deactivate | set_value | restore | blocked
    pid: int = 0
    success: bool = False
    message: str = ""
    timestamp: str = ""


@dataclass
class EngineeringReport:
    id: str
    game_id: str
    exe_path: str = ""
    exe_sha256: str = ""
    file_version: str = ""
    product_version: str = ""
    architecture: str = ""  # x64 | x86 | ""
    subsystem: str = ""
    engine_type: str = ""  # unity | unreal | godot | rpgmaker | rage | anvil | source | native
    engine_variant: str = ""  # Mono | IL2CPP | ""
    mod_frameworks_json: str = "[]"
    imports_summary_json: str = "{}"
    sections_summary_json: str = "[]"
    packed_hint: bool = False
    opportunities_json: str = "[]"
    version_diff_json: str = "{}"
    analyzed_at: str = ""


@dataclass
class MemoryDiscovery:
    id: str
    game_id: str
    label: str
    category: str = "Player"
    playstyle: str = "assist"
    control_type: str = "toggle"  # toggle | numeric | multiplier | quantity | choice | action
    value_type: str = "int32"
    address_expr: str = ""
    original_value: str = ""
    target_value: str = ""
    min_value: float = 0.0
    max_value: float = 1000.0
    step: float = 1.0
    validation_state: str = "candidate"  # candidate | verified | stale | rejected
    evidence_json: str = "{}"
    build_version: str = ""
    build_hash: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class GeneratedModRecord:
    id: str
    game_id: str
    local_mod_id: str = ""
    name: str = ""
    mod_kind: str = "config_patch"  # config_patch | framework_config | loose_file
    game_version: str = ""
    manifest_json: str = "{}"
    origin: str = "vortex_studio"
    license_name: str = "User Local"
    package_sha256: str = ""
    created_at: str = ""


@dataclass
class ImportAuditRecord:
    id: str
    game_id: str = ""
    source_path: str = ""
    file_name: str = ""
    detected_format: str = "unknown"  # vortex_pkg_v2 | trainer_json_v1 | cheat_table | zip_mod | config_file | binary | unknown
    sha256: str = ""
    size_bytes: int = 0
    origin: str = "external_local"
    license_detected: str = ""
    attribution: str = ""
    risk_level: str = "medium"  # low | medium | high | blocked
    findings_json: str = "[]"
    status: str = "pending"  # pending | approved | rejected | imported
    audited_at: str = ""


@dataclass
class TrustedKey:
    key_id: str
    label: str
    public_key_hex: str
    algorithm: str = "ed25519"
    origin: str = "local_studio"  # local_studio | imported | official
    enabled: bool = True
    revoked: bool = False
    revoked_reason: str = ""
    created_at: str = ""


@dataclass
class ExtractionRecord:
    id: str
    game_id: str = ""
    source_path: str = ""
    source_sha256: str = ""
    format_detected: str = ""
    tool_used: str = "GameFileAnalyzer"
    result_status: str = "ok"
    output_sha256: str = ""
    license_note: str = ""
    origin: str = "local_game_install"
    limitations: str = ""
    extracted_at: str = ""


@dataclass
class ExternalMod:
    id: str  # "{provider}:{game_domain}:{mod_id}"
    provider: str = "nexus"
    game_domain: str = ""
    game_numeric_id: int = 0
    mod_id: int = 0
    name: str = ""
    summary: str = ""
    description: str = ""
    author: str = ""
    version: str = ""
    category_name: str = ""
    category_id: int = 0
    downloads: int = 0
    endorsements: int = 0
    picture_url: str = ""
    page_url: str = ""
    status: str = "published"
    adult: bool = False
    requirements_json: str = "[]"
    dlc_requirements_json: str = "[]"
    updated_at: str = ""
    fetched_at: str = ""


@dataclass
class ExternalModFile:
    id: str  # "{external_mod_id}:{file_id}"
    external_mod_id: str = ""
    file_id: int = 0
    name: str = ""
    version: str = ""
    category: str = ""
    size_bytes: int = 0
    uploaded_at: str = ""
    description: str = ""
    changelog_json: str = "[]"


@dataclass
class ModDependencyRecord:
    id: str
    game_id: str
    dep_id: str
    name: str
    status: str = "missing"  # installed | missing | outdated | optional
    detected_version: str = ""
    detected_path: str = ""
    official_url: str = ""
    notes: str = ""
    checked_at: str = ""


@dataclass
class ModInstallRecord:
    id: str
    game_id: str
    local_mod_id: str = ""
    external_mod_id: str = ""
    mod_name: str = ""
    version: str = ""
    source: str = "manual_import"  # nexus | manual_import | studio_generated
    mod_format: str = "zip_mod"
    target_root: str = ""
    source_sha256: str = ""
    installed_files_json: str = "{}"  # rel_path -> {"original_sha256": ..., "installed_sha256": ...}
    dependencies_json: str = "[]"
    status: str = "installed"  # installed | removed | failed
    installed_at: str = ""
    removed_at: str = ""


@dataclass
class ModProvenanceRecord:
    id: str
    game_id: str
    item_kind: str = "mod"  # mod | trainer
    item_id: str = ""
    compat_status: str = "unconfirmed"
    evidence_stage: str = "static_analysis"  # static_analysis | fixture_test | isolated_env | real_install | in_game_verified
    notes: str = ""
    recorded_at: str = ""


@dataclass
class ExternalTrainerEntry:
    id: str
    canonical_key: str
    game_title: str = ""
    game_appid: str = ""
    name: str = ""
    author: str = ""
    version: str = ""
    integration_mode: str = "classified_only"  # native_api | script_adapter | table_parser | managed_external | classified_only
    file_size: int = 0
    file_sha256: str = ""
    sources_json: str = "[]"  # list of {"source": ..., "url": ...}
    page_url: str = ""
    local_path: str = ""
    compat_level: str = "author_declared"  # author_declared | analyzed | lab_validated | real_game_validated
    security_risk: str = "medium"  # low | medium | high | blocked
    inspection_json: str = "{}"
    features_json: str = "[]"
    created_at: str = ""
    updated_at: str = ""


@dataclass
class TrainerFeaturePref:
    id: str
    game_id: str
    trainer_id: str
    feature_id: str
    pinned: bool = False
    favorite: bool = False
    custom_hotkey: str = ""
    updated_at: str = ""
