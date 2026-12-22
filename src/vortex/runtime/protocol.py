"""Canonical protocol, states, integration modes, and base adapter contract for VORTEX Trainer Runtime."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..core.models import Game

# ---------------- 10 Canonical Feature / Runtime States ----------------
STATE_AVAILABLE = "available"
STATE_READY = "ready"
STATE_WAITING_GAME = "waiting_game"
STATE_CONNECTED = "connected"
STATE_ENABLED = "enabled"
STATE_DISABLED = "disabled"
STATE_INCOMPATIBLE = "incompatible"
STATE_INIT_FAILED = "init_failed"
STATE_COMM_FAILED = "comm_failed"
STATE_UNSUPPORTED = "unsupported"

ALL_RUNTIME_STATES = (
    STATE_AVAILABLE,
    STATE_READY,
    STATE_WAITING_GAME,
    STATE_CONNECTED,
    STATE_ENABLED,
    STATE_DISABLED,
    STATE_INCOMPATIBLE,
    STATE_INIT_FAILED,
    STATE_COMM_FAILED,
    STATE_UNSUPPORTED,
)

# ---------------- 5 Canonical Integration Modes ----------------
MODE_NATIVE_API = "native_api"
MODE_SCRIPT_ADAPTER = "script_adapter"
MODE_TABLE_PARSER = "table_parser"
MODE_MANAGED_EXTERNAL = "managed_external"
MODE_CLASSIFIED_ONLY = "classified_only"

# ---------------- 4 Compatibility Evidence Tiers ----------------
EVIDENCE_AUTHOR_DECLARED = "author_declared"
EVIDENCE_ANALYZED = "analyzed"
EVIDENCE_LAB_VALIDATED = "lab_validated"
EVIDENCE_REAL_GAME_VALIDATED = "real_game_validated"


@dataclass
class TrainerFeature:
    """Represents a single controllable or informational feature exposed by a trainer adapter."""

    feature_id: str
    name: str
    description: str = ""
    category: str = "General"
    playstyle: str = "assist"  # assist | easier | sandbox
    control_type: str = "toggle"  # toggle | numeric | multiplier | quantity | choice | action | readonly
    value_type: str = "int32"
    target_value: str = "0"
    min_value: float = 0.0
    max_value: float = 1000.0
    step: float = 1.0
    choices: List[Dict[str, str]] = field(default_factory=list)
    hotkey: str = ""
    state: str = STATE_DISABLED
    availability: str = STATE_WAITING_GAME  # ready | waiting_game | incompatible | unsupported | available
    requirements: List[str] = field(default_factory=list)
    requires_playable_session: bool = False
    compat_level: str = EVIDENCE_AUTHOR_DECLARED
    origin: str = "local_catalog"
    adapter_name: str = ""
    pinned: bool = False
    favorite: bool = False
    last_error: str = ""
    owner_trainer_id: str = ""


@dataclass
class RuntimeStatus:
    """Snapshot of the active trainer runtime adapter state."""

    adapter_name: str = "none"
    integration_mode: str = MODE_CLASSIFIED_ONLY
    state: str = STATE_WAITING_GAME
    trainer_id: str = ""
    trainer_name: str = ""
    trainer_version: str = ""
    game_id: str = ""
    pid: int = 0
    exe_name: str = ""
    external_pid: int = 0
    session_playable: bool = False
    compat_level: str = EVIDENCE_AUTHOR_DECLARED
    compat_status: str = "unconfirmed"
    message: str = ""


@dataclass
class TrainerInspectionReport:
    """Read-only security, structure & integration classification report for any trainer file."""

    source_path: str
    file_name: str
    detected_format: str  # vortex_pkg_v2 | vortex_ipc_v1 | trainer_json_v1 | cheat_table | zip_trainer | standalone_exe | unknown | missing
    integration_mode: str = MODE_CLASSIFIED_ONLY
    name: str = ""
    author: str = ""
    version: str = ""
    game_title: str = ""
    sha256: str = ""
    file_size: int = 0
    architecture: str = ""
    signed_authenticode: bool = False
    ed25519_trust: str = ""  # official_signed | local_signed | local_verified | unverified_creator | rejected | ""
    network_imports: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    features: List[Dict[str, Any]] = field(default_factory=list)
    findings: List[str] = field(default_factory=list)
    security_risk: str = "medium"  # low | medium | high | blocked
    compat_level: str = EVIDENCE_ANALYZED
    can_import: bool = True
    can_launch_external: bool = False
    has_scripts: bool = False


class BaseTrainerAdapter(ABC):
    """Standardized lifecycle & control contract implemented by all VORTEX trainer runtime adapters."""

    adapter_name: str = "base"
    integration_mode: str = MODE_CLASSIFIED_ONLY

    @abstractmethod
    def initialize(self, game: Game, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        """Prepare the adapter/runtime for the target game without modifying the game."""

    @abstractmethod
    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        """Verify and attach to the target game process."""

    @abstractmethod
    def get_status(self) -> RuntimeStatus:
        """Return an honest real-time snapshot of runtime state."""

    @abstractmethod
    def get_features(self) -> List[TrainerFeature]:
        """Return the list of features currently exposed by this adapter."""

    @abstractmethod
    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        """Request enabling a feature. Must return False if runtime cannot confirm activation."""

    @abstractmethod
    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        """Request disabling a feature and restoring original state when supported."""

    @abstractmethod
    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        """Update a numeric, multiplier, quantity, or choice parameter."""

    @abstractmethod
    def get_feature_state(self, feature_id: str) -> str:
        """Return the real current state constant for a single feature."""

    @abstractmethod
    def shutdown(self) -> None:
        """Safely tear down adapter resources, stop child processes, and restore original values."""
