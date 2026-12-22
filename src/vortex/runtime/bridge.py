"""VortexTrainerBridge: connects UI controls -> Adapter -> Runtime -> Game with strict state confirmation."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal

from ..core.database import Database, new_id, now_iso
from ..core.models import ExecutionRecord, Game, TrainerFeaturePref
from ..services.catalog_manager import CatalogManager
from ..services.compatibility import CompatibilityEngine
from ..services.trainer_engine import TrainerEngine
from ..services.trainer_runtime import TrainerRuntimeController
from ..win32.process import find_process_for_game
from .aco_adapter import ACOdysseyTrainerAdapter
from .adapters import IsolatedIpcWorkerAdapter, ManagedExternalExeAdapter, NativeVortexAdapter
from .protocol import (
    BaseTrainerAdapter,
    RuntimeStatus,
    TrainerFeature,
    TrainerInspectionReport,
    STATE_COMM_FAILED,
    STATE_DISABLED,
    STATE_ENABLED,
    STATE_WAITING_GAME,
)


class VortexTrainerBridge(QObject):
    """Single orchestration boundary between VORTEX UI and active trainer runtime adapter."""

    status_changed = Signal(object)  # RuntimeStatus
    features_changed = Signal(list)  # List[TrainerFeature]
    feature_state_changed = Signal(str, str, str)  # (feature_id, state, message)
    runtime_log = Signal(str, str)  # (level, message)
    process_detected = Signal(int, str)  # (pid, exe_name) or (0, "") when exited

    def __init__(
        self,
        db: Database,
        engine: TrainerEngine,
        runtime: TrainerRuntimeController,
        compat: CompatibilityEngine,
        catalog: CatalogManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = engine
        self.runtime = runtime
        self.compat = compat
        self.catalog = catalog
        self._native_adapter = NativeVortexAdapter(db, engine, runtime, compat, catalog)
        self._adapter: BaseTrainerAdapter = self._native_adapter
        self._game: Optional[Game] = None
        self._closing: bool = False
        self._last_mon_pid: int = 0
        self._proc_timer = QTimer(self)
        self._proc_timer.timeout.connect(self._poll_game_process)

    @property
    def active_adapter(self) -> BaseTrainerAdapter:
        return self._adapter

    def set_window_closing(self, closing: bool) -> None:
        """Prevents accidental feature triggers while the window is closing."""
        self._closing = bool(closing)

    def _emit_sync(self) -> None:
        self.status_changed.emit(self._adapter.get_status())
        self.features_changed.emit(self._adapter.get_features())

    def _audit(self, action: str, ok: bool, message: str, feature_id: str = "") -> None:
        if not self._game:
            return
        st = self._adapter.get_status()
        self.db.add_execution_record(
            ExecutionRecord(
                id=new_id(),
                game_id=self._game.id,
                trainer_id=st.trainer_id,
                option_id=feature_id,
                action=f"bridge:{action}",
                pid=st.pid or st.external_pid,
                success=ok,
                message=message,
                timestamp=now_iso(),
            )
        )

    def load_native_game(self, game: Game, trainer_id: str = "") -> Tuple[bool, str]:
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
        self._game = game
        self._adapter = self._native_adapter
        ok, msg = self._native_adapter.initialize(game, {"trainer_id": trainer_id})
        self._emit_sync()
        return ok, msg

    def load_aco_adapter(self, game: Game, ini_path: Optional[Path] = None) -> Tuple[bool, str]:
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
        self._game = game
        aco = ACOdysseyTrainerAdapter(ini_path=ini_path)
        ok, msg = aco.initialize(game, {"ini_path": str(ini_path)} if ini_path else None)
        self._adapter = aco
        self._audit("aco_init", ok, msg)
        self._emit_sync()
        return ok, msg

    def start_process_monitor(self, interval_ms: int = 2000) -> None:
        self._proc_timer.setInterval(max(500, int(interval_ms)))
        if not self._proc_timer.isActive():
            self._proc_timer.start()

    def stop_process_monitor(self) -> None:
        self._proc_timer.stop()

    def _poll_game_process(self) -> None:
        if not self._game or self._closing:
            return
        found = find_process_for_game(self._game)
        new_pid = found.pid if found else 0
        new_exe = found.name if found else ""
        if new_pid != self._last_mon_pid:
            self._last_mon_pid = new_pid
            self.process_detected.emit(new_pid, new_exe)

    def get_active_trainer_info(self) -> Dict[str, object]:
        st = self._adapter.get_status()
        author = "VORTEX"
        origin = "local"
        if isinstance(self._adapter, NativeVortexAdapter) and self._adapter._trainer_pkg:
            author = self._adapter._trainer_pkg.creator
            origin = self._adapter._trainer_pkg.source_id
        elif isinstance(self._adapter, ACOdysseyTrainerAdapter):
            author = "VORTEX ACO Adapter"
            origin = "Anvil / ACOdyssey.ini"
        elif isinstance(self._adapter, IsolatedIpcWorkerAdapter):
            author = "Isolated IPC Worker"
            origin = "Local Subprocess"
        elif isinstance(self._adapter, ManagedExternalExeAdapter):
            author = "External Executable"
            origin = "Managed External"
        return {
            "name": st.trainer_name,
            "author": author,
            "version": st.trainer_version or "—",
            "origin": origin,
            "integration_mode": st.integration_mode,
            "compat_status": st.compat_status,
            "compat_level": st.compat_level,
            "state": st.state,
            "pid": st.pid,
            "external_pid": st.external_pid,
            "exe_name": st.exe_name,
            "message": st.message,
        }

    def load_ipc_trainer(
        self,
        game: Game,
        worker_script: Path | str,
        *,
        approved: bool = False,
        trainer_name: str = "",
        python_exe: str = "",
        worker_args: Optional[List[str]] = None,
        rpc_timeout_s: float = 2.0,
    ) -> Tuple[bool, str]:
        if not approved:
            return False, "Explicit user confirmation is required to start an isolated IPC worker."
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
        self._game = game
        ipc = IsolatedIpcWorkerAdapter(rpc_timeout_s=rpc_timeout_s)
        ok, msg = ipc.initialize(
            game,
            {
                "worker_script": str(worker_script),
                "trainer_name": trainer_name or Path(worker_script).stem,
                "python_exe": python_exe,
                "worker_args": worker_args or [],
            },
        )
        if not ok:
            self.runtime_log.emit("error", msg)
            self._audit("ipc_init", False, msg)
            return False, msg
        self._adapter = ipc
        self._audit("ipc_init", True, msg)
        self._emit_sync()
        return True, msg

    def load_external_exe_trainer(
        self,
        game: Game,
        exe_path: Path | str,
        inspection: Optional[TrainerInspectionReport] = None,
        *,
        approved: bool = False,
        launch_args: Optional[List[str]] = None,
        allow_duplicate_name: bool = False,
        no_window: bool = False,
    ) -> Tuple[bool, str]:
        if not approved:
            return False, "Explicit user confirmation is required to launch an external trainer executable."
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
        self._game = game
        ext = ManagedExternalExeAdapter()
        ok, msg = ext.initialize(
            game,
            {
                "approved": True,
                "exe_path": str(exe_path),
                "expected_sha256": inspection.sha256 if inspection else "",
                "trainer_name": inspection.name if inspection else Path(exe_path).stem,
                "launch_args": launch_args or [],
                "allow_duplicate_name": allow_duplicate_name,
                "no_window": no_window,
            },
        )
        if not ok:
            self.runtime_log.emit("error", msg)
            self._audit("ext_launch", False, msg)
            return False, msg
        self._adapter = ext
        self._audit("ext_launch", True, msg)
        self._emit_sync()
        return True, msg

    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        if self._closing:
            return False, "Ignored while closing."
        ok, msg = self._adapter.attach_game(pid, exe_name)
        self.runtime_log.emit("success" if ok else "warning", msg)
        self._emit_sync()
        return ok, msg

    def set_session_playable(self, playable: bool) -> None:
        if isinstance(self._adapter, NativeVortexAdapter):
            self._adapter.set_session_playable(playable)
            self._emit_sync()

    def get_status(self) -> RuntimeStatus:
        return self._adapter.get_status()

    def get_features(self) -> List[TrainerFeature]:
        return self._adapter.get_features()

    def get_feature_state(self, feature_id: str) -> str:
        return self._adapter.get_feature_state(feature_id)

    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if self._closing:
            return False, "Ignored while window is closing."
        ok, msg = self._adapter.enable_feature(feature_id)
        real_state = self._adapter.get_feature_state(feature_id)
        # Iron rule: never report ENABLED unless runtime truly confirms it
        confirmed_ok = ok and (real_state == STATE_ENABLED)
        if not confirmed_ok and real_state == STATE_ENABLED:
            real_state = STATE_COMM_FAILED
        self.feature_state_changed.emit(feature_id, real_state, msg)
        self.runtime_log.emit("success" if confirmed_ok else "warning", msg)
        self._emit_sync()
        return confirmed_ok, msg

    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        ok, msg = self._adapter.disable_feature(feature_id)
        real_state = self._adapter.get_feature_state(feature_id)
        self.feature_state_changed.emit(feature_id, real_state if real_state else STATE_DISABLED, msg)
        self.runtime_log.emit("info" if ok else "warning", msg)
        self._emit_sync()
        return ok, msg

    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        if self._closing:
            return False, "Ignored while window is closing."
        ok, msg = self._adapter.set_parameter(feature_id, value)
        self.runtime_log.emit("success" if ok else "warning", msg)
        self._emit_sync()
        return ok, msg

    def set_feature_pref(
        self,
        game_id: str,
        trainer_id: str,
        feature_id: str,
        *,
        pinned: Optional[bool] = None,
        favorite: Optional[bool] = None,
        custom_hotkey: Optional[str] = None,
    ) -> TrainerFeaturePref:
        existing = {
            p.feature_id: p
            for p in self.db.list_trainer_feature_prefs(game_id)
        }.get(feature_id)
        pref = TrainerFeaturePref(
            id=existing.id if existing else new_id(),
            game_id=game_id,
            trainer_id=trainer_id or (existing.trainer_id if existing else ""),
            feature_id=feature_id,
            pinned=existing.pinned if (existing and pinned is None) else bool(pinned),
            favorite=existing.favorite if (existing and favorite is None) else bool(favorite),
            custom_hotkey=existing.custom_hotkey if (existing and custom_hotkey is None) else str(custom_hotkey or ""),
            updated_at=now_iso(),
        )
        self.db.upsert_trainer_feature_pref(pref)
        self.features_changed.emit(self._adapter.get_features())
        return pref

    def detect_hotkey_conflicts(self, extra_hotkeys: Optional[Dict[str, str]] = None) -> Dict[str, List[str]]:
        """Return {NORMALIZED_HOTKEY: [label1, label2, ...]} for every duplicate hotkey binding."""
        by_key: Dict[str, List[str]] = {}
        for label, hk in (extra_hotkeys or {}).items():
            norm = (hk or "").strip().upper()
            if norm:
                by_key.setdefault(norm, []).append(label)
        for f in self._adapter.get_features():
            norm = (f.hotkey or "").strip().upper()
            if norm:
                by_key.setdefault(norm, []).append(f.name)
        return {k: v for k, v in by_key.items() if len(v) > 1}

    def stop_external_or_worker(self) -> None:
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
            self._adapter = self._native_adapter
            if self._game:
                self._native_adapter.initialize(self._game)
            self._emit_sync()

    def shutdown(self) -> None:
        self._closing = True
        self._proc_timer.stop()
        if self._adapter is not self._native_adapter:
            self._adapter.shutdown()
            self._adapter = self._native_adapter
        self._native_adapter.shutdown()
        self.status_changed.emit(
            RuntimeStatus(adapter_name="none", state=STATE_WAITING_GAME, message="Shutdown complete.")
        )
