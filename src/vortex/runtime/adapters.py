"""Concrete trainer runtime adapters: NativeVortex, IsolatedIpcWorker, and ManagedExternalExe."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psutil

from ..core.database import Database
from ..core.logger import get_logger
from ..core.models import Game, TrainerPackageDef
from ..core.safety import SafetyGuard
from ..services.catalog_manager import CatalogManager
from ..services.compatibility import COMPAT_COMPATIBLE, CompatibilityEngine
from ..services.trainer_engine import TrainerEngine
from ..services.trainer_runtime import TrainerRuntimeController
from ..win32.pe_info import compute_file_sha256
from .protocol import (
    EVIDENCE_ANALYZED,
    EVIDENCE_AUTHOR_DECLARED,
    EVIDENCE_LAB_VALIDATED,
    MODE_MANAGED_EXTERNAL,
    MODE_NATIVE_API,
    MODE_SCRIPT_ADAPTER,
    BaseTrainerAdapter,
    RuntimeStatus,
    TrainerFeature,
    TrainerInspectionReport,
    STATE_AVAILABLE,
    STATE_COMM_FAILED,
    STATE_CONNECTED,
    STATE_DISABLED,
    STATE_ENABLED,
    STATE_INCOMPATIBLE,
    STATE_INIT_FAILED,
    STATE_READY,
    STATE_UNSUPPORTED,
    STATE_WAITING_GAME,
)

logger = get_logger("runtime.adapters")

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class NativeVortexAdapter(BaseTrainerAdapter):
    """Wraps existing TrainerEngine + TrainerRuntimeController + CompatibilityEngine."""

    adapter_name = "native_vortex"
    integration_mode = MODE_NATIVE_API

    def __init__(
        self,
        db: Database,
        engine: TrainerEngine,
        runtime: TrainerRuntimeController,
        compat: CompatibilityEngine,
        catalog: CatalogManager,
    ) -> None:
        self.db = db
        self.engine = engine
        self.runtime = runtime
        self.compat = compat
        self.catalog = catalog
        self._game: Optional[Game] = None
        self._trainer_id: str = ""
        self._trainer_pkg: Optional[TrainerPackageDef] = None
        self._compat_status: str = "unconfirmed"
        self._compat_allow: bool = False
        self._session_playable: bool = False
        self._last_errors: Dict[str, str] = {}
        self._last_msg: str = ""

    def set_session_playable(self, playable: bool) -> None:
        self._session_playable = bool(playable)

    def initialize(self, game: Game, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        self._game = game
        self._last_errors.clear()
        cfg = config or {}
        self._trainer_id = str(cfg.get("trainer_id", "") or "")
        if not self._trainer_id:
            installed = self.catalog.get_installed_for_game(game.id)
            if installed:
                self._trainer_id = installed[0].trainer_id
        self._trainer_pkg = self.catalog.get_trainer(self._trainer_id) if self._trainer_id else None

        if self._trainer_pkg:
            rec = self.compat.evaluate(game, self._trainer_pkg, persist=True)
            self._compat_status = rec.status
            self._compat_allow = bool(rec.allow_execution)
            self._last_msg = rec.reason
        else:
            self._compat_status = "unconfirmed"
            self._compat_allow = True  # Custom user-created mods rely on SafetyGuard + explicit attach
            self._last_msg = "Native trainer engine ready."
        return True, self._last_msg

    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        if not self._game:
            return False, "No active game initialized."
        ok, msg = self.runtime.attach_for_game(
            self._game,
            pid,
            exe_name,
            trainer_id=self._trainer_id,
            require_compatibility=bool(self._trainer_id),
        )
        self._last_msg = msg
        return ok, msg

    def get_status(self) -> RuntimeStatus:
        if not self._game:
            return RuntimeStatus(adapter_name=self.adapter_name, integration_mode=self.integration_mode, state=STATE_WAITING_GAME)
        if self._trainer_pkg and not self._compat_allow and self._compat_status in ("incompatible", "outdated", "under_review"):
            st = STATE_INCOMPATIBLE
        elif self.engine.is_attached:
            st = STATE_CONNECTED
        else:
            st = STATE_WAITING_GAME
        compat_ev = EVIDENCE_LAB_VALIDATED if (
            self._trainer_pkg and self._trainer_pkg.id == "vortex_sandbox_official" and self._compat_status == COMPAT_COMPATIBLE
        ) else EVIDENCE_AUTHOR_DECLARED
        return RuntimeStatus(
            adapter_name=self.adapter_name,
            integration_mode=self.integration_mode,
            state=st,
            trainer_id=self._trainer_id,
            trainer_name=self._trainer_pkg.name if self._trainer_pkg else self._game.title,
            trainer_version=self._trainer_pkg.trainer_version if self._trainer_pkg else "",
            game_id=self._game.id,
            pid=self.engine.attached_pid,
            exe_name=self.engine.attached_exe,
            session_playable=self._session_playable,
            compat_level=compat_ev,
            compat_status=self._compat_status,
            message=self._last_msg,
        )

    def get_features(self) -> List[TrainerFeature]:
        if not self._game:
            return []
        opt_meta = self.catalog.get_option_meta_map(self._game.id)
        prefs = {
            p.feature_id: p
            for p in self.db.list_trainer_feature_prefs(self._game.id)
        }
        mods = self.db.list_trainer_mods(self._game.id)
        out: List[TrainerFeature] = []
        for m in mods:
            om = opt_meta.get(m.id)
            pref = prefs.get(m.id)
            ctrl = om.control_type if om else (
                "action" if m.mod_type in ("set_value", "increment") else
                "numeric" if m.mod_type == "precision_slider" else "toggle"
            )
            avail = STATE_READY if self.engine.is_attached else STATE_WAITING_GAME
            if self._trainer_pkg and not self._compat_allow and self._compat_status in ("incompatible", "outdated", "under_review"):
                avail = STATE_INCOMPATIBLE
            real_state = STATE_ENABLED if (m.enabled and self.engine.is_attached) else (
                STATE_INCOMPATIBLE if avail == STATE_INCOMPATIBLE else STATE_DISABLED
            )
            if m.id in self._last_errors and not m.enabled:
                real_state = STATE_COMM_FAILED
            out.append(
                TrainerFeature(
                    feature_id=m.id,
                    name=m.name,
                    description=m.description,
                    category=m.category or "General",
                    playstyle=m.playstyle or "assist",
                    control_type=ctrl,
                    value_type=m.value_type,
                    target_value=m.target_value,
                    min_value=m.min_value,
                    max_value=m.max_value,
                    step=m.step,
                    choices=list(om.choices) if om else [],
                    hotkey=(pref.custom_hotkey if (pref and pref.custom_hotkey) else m.hotkey),
                    state=real_state,
                    availability=avail,
                    requirements=list(om.dependencies) if om else [],
                    compat_level=EVIDENCE_LAB_VALIDATED if (
                        self._trainer_pkg and self._trainer_pkg.id == "vortex_sandbox_official"
                    ) else EVIDENCE_AUTHOR_DECLARED,
                    origin="vortex_local",
                    adapter_name=self.adapter_name,
                    pinned=pref.pinned if pref else m.pinned,
                    favorite=pref.favorite if pref else False,
                    last_error=self._last_errors.get(m.id, ""),
                    owner_trainer_id=self._trainer_id,
                )
            )
        return out

    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if not self._game:
            return False, "No active game."
        if not self.engine.is_attached:
            msg = "Waiting for game process — attach before enabling runtime features."
            self._last_errors[feature_id] = msg
            return False, msg
        ok, msg = self.runtime.activate_option(self._game, feature_id, trainer_id=self._trainer_id, enforce_compat=True)
        if ok:
            self._last_errors.pop(feature_id, None)
        else:
            self._last_errors[feature_id] = msg
        self._last_msg = msg
        return ok, msg

    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if not self._game:
            return False, "No active game."
        ok, msg = self.runtime.deactivate_option(self._game, feature_id, restore_original=True)
        if ok:
            self._last_errors.pop(feature_id, None)
        else:
            self._last_errors[feature_id] = msg
        self._last_msg = msg
        return ok, msg

    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        if not self._game:
            return False, "No active game."
        ok, msg = self.runtime.set_option_value(
            self._game, feature_id, value, trainer_id=self._trainer_id, enforce_compat=True
        )
        if ok:
            self._last_errors.pop(feature_id, None)
        else:
            self._last_errors[feature_id] = msg
        return ok, msg

    def get_feature_state(self, feature_id: str) -> str:
        mod = self.db.get_trainer_mod(feature_id)
        if not mod:
            return STATE_UNSUPPORTED
        if feature_id in self._last_errors and not mod.enabled:
            return STATE_COMM_FAILED
        if self._trainer_pkg and not self._compat_allow and self._compat_status in ("incompatible", "outdated", "under_review"):
            return STATE_INCOMPATIBLE
        if not self.engine.is_attached:
            return STATE_WAITING_GAME
        return STATE_ENABLED if mod.enabled else STATE_DISABLED

    def shutdown(self) -> None:
        self.runtime.detach_and_restore(self._game)


class IsolatedIpcWorkerAdapter(BaseTrainerAdapter):
    """Runs an authorized JSON-RPC trainer worker in an isolated subprocess with timeout & crash recovery."""

    adapter_name = "isolated_ipc"
    integration_mode = MODE_SCRIPT_ADAPTER

    def __init__(self, rpc_timeout_s: float = 2.0) -> None:
        self.rpc_timeout_s = float(rpc_timeout_s)
        self._proc: Optional[subprocess.Popen[str]] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._resp_q: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._req_counter = 0
        self._game: Optional[Game] = None
        self._script_path: str = ""
        self._extra_args: List[str] = []
        self._trainer_name: str = "Isolated IPC Trainer"
        self._trainer_id: str = ""
        self._state: str = STATE_WAITING_GAME
        self._pid: int = 0
        self._exe_name: str = ""
        self._last_msg: str = ""
        self._features: List[TrainerFeature] = []
        self._feature_states: Dict[str, str] = {}
        self._stderr_buf: List[str] = []

    def _start_reader(self) -> None:
        self._resp_q = queue.Queue()
        proc = self._proc

        def _read_stdout() -> None:
            try:
                assert proc and proc.stdout
                for line in proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        self._resp_q.put(json.loads(line))
                    except json.JSONDecodeError:
                        logger.warning("IPC worker emitted invalid JSON: %s", line[:120])
            finally:
                self._resp_q.put(None)

        def _read_stderr() -> None:
            try:
                assert proc and proc.stderr
                for line in proc.stderr:
                    txt = line.strip()
                    if txt:
                        self._stderr_buf.append(txt)
                        logger.warning("IPC worker stderr: %s", txt)
            except Exception:
                pass

        self._reader_thread = threading.Thread(target=_read_stdout, daemon=True)
        self._reader_thread.start()
        threading.Thread(target=_read_stderr, daemon=True).start()

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Tuple[bool, Any, str]:
        if not self._proc or self._proc.poll() is not None:
            self._state = STATE_COMM_FAILED
            return False, None, "IPC worker process is not running (terminated or crashed)."
        self._req_counter += 1
        req_id = self._req_counter
        payload = {"id": req_id, "method": method, "params": params or {}}
        try:
            assert self._proc.stdin
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()
        except Exception as exc:
            self._state = STATE_COMM_FAILED
            return False, None, f"IPC write failed: {exc}"

        deadline = time.monotonic() + self.rpc_timeout_s
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                self._state = STATE_COMM_FAILED
                return False, None, f"IPC command '{method}' timed out after {self.rpc_timeout_s:.1f}s."
            try:
                msg = self._resp_q.get(timeout=rem)
            except queue.Empty:
                self._state = STATE_COMM_FAILED
                return False, None, f"IPC command '{method}' timed out after {self.rpc_timeout_s:.1f}s."
            if msg is None:
                rc = self._proc.poll()
                self._state = STATE_COMM_FAILED
                return False, None, f"IPC worker crashed/closed stdout unexpectedly (exit code={rc})."
            if msg.get("id") == req_id:
                if msg.get("ok"):
                    return True, msg.get("result"), ""
                return False, None, str(msg.get("error") or "Worker returned error.")

    def initialize(self, game: Game, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        cfg = config or {}
        if self._proc and self._proc.poll() is None:
            return False, "IPC worker is already running (duplicate execution prevented)."

        script = str(cfg.get("worker_script", "")).strip()
        if not script or not Path(script).is_file():
            self._state = STATE_INIT_FAILED
            return False, f"Worker script not found: {script}"

        self._game = game
        self._script_path = script
        self._extra_args = [str(a) for a in cfg.get("worker_args", [])]
        self._trainer_name = str(cfg.get("trainer_name", Path(script).stem))
        self._trainer_id = str(cfg.get("trainer_id", f"ipc:{Path(script).stem}"))

        # Resolve Python executable (safe even when frozen via PyInstaller only when python_exe provided)
        py_exe = str(cfg.get("python_exe") or sys.executable)
        cmd = [py_exe, self._script_path, *self._extra_args]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=_CREATE_NO_WINDOW,
            )
            self._start_reader()
        except Exception as exc:
            self._state = STATE_INIT_FAILED
            self._last_msg = f"Failed to start IPC worker: {exc}"
            return False, self._last_msg

        ok, res, err = self._rpc("initialize", {"game_id": game.id, "game_title": game.title})
        if not ok:
            self._state = STATE_INIT_FAILED
            self._last_msg = err
            self.shutdown()
            return False, err

        self._state = STATE_WAITING_GAME
        self._last_msg = str((res or {}).get("message", "IPC worker initialized."))
        # Populate declared features from worker
        f_ok, f_res, _ = self._rpc("get_features")
        if f_ok and isinstance(f_res, dict):
            self._features = []
            for fd in f_res.get("features", []) or []:
                fid = str(fd.get("feature_id", ""))
                st = str(fd.get("state", STATE_DISABLED))
                self._feature_states[fid] = st
                self._features.append(
                    TrainerFeature(
                        feature_id=fid,
                        name=str(fd.get("name", fid)),
                        description=str(fd.get("description", "")),
                        category=str(fd.get("category", "General")),
                        control_type=str(fd.get("control_type", "toggle")),
                        hotkey=str(fd.get("hotkey", "")),
                        target_value=str(fd.get("target_value", "0")),
                        min_value=float(fd.get("min_value", 0.0)),
                        max_value=float(fd.get("max_value", 1000.0)),
                        step=float(fd.get("step", 1.0)),
                        state=st,
                        availability=STATE_WAITING_GAME,
                        compat_level=EVIDENCE_LAB_VALIDATED,
                        origin="isolated_ipc",
                        adapter_name=self.adapter_name,
                        owner_trainer_id=self._trainer_id,
                    )
                )
        return True, self._last_msg

    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        safe, smsg = SafetyGuard.check_process(exe_name, pid)
        if not safe:
            return False, smsg
        ok, res, err = self._rpc("attach_game", {"pid": int(pid), "exe_name": exe_name})
        if not ok:
            return False, err
        self._pid = int(pid)
        self._exe_name = exe_name
        self._state = STATE_CONNECTED
        self._last_msg = str((res or {}).get("message", f"Attached {exe_name} ({pid})."))
        for f in self._features:
            f.availability = STATE_READY
        return True, self._last_msg

    def get_status(self) -> RuntimeStatus:
        if self._proc and self._proc.poll() is not None and self._state in (STATE_WAITING_GAME, STATE_CONNECTED):
            self._state = STATE_COMM_FAILED
        return RuntimeStatus(
            adapter_name=self.adapter_name,
            integration_mode=self.integration_mode,
            state=self._state,
            trainer_id=self._trainer_id,
            trainer_name=self._trainer_name,
            game_id=self._game.id if self._game else "",
            pid=self._pid,
            exe_name=self._exe_name,
            external_pid=self._proc.pid if (self._proc and self._proc.poll() is None) else 0,
            compat_level=EVIDENCE_LAB_VALIDATED,
            compat_status="compatible" if self._state == STATE_CONNECTED else "unconfirmed",
            message=self._last_msg,
        )

    def get_features(self) -> List[TrainerFeature]:
        for f in self._features:
            f.state = self._feature_states.get(f.feature_id, STATE_DISABLED)
        return list(self._features)

    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if self._state != STATE_CONNECTED:
            return False, "Worker is not connected to target game."
        ok, res, err = self._rpc("enable_feature", {"feature_id": feature_id})
        if not ok:
            self._feature_states[feature_id] = STATE_COMM_FAILED
            return False, err
        confirmed = str((res or {}).get("state", ""))
        if confirmed == STATE_ENABLED:
            self._feature_states[feature_id] = STATE_ENABLED
            return True, f"Enabled '{feature_id}' via isolated IPC worker."
        self._feature_states[feature_id] = STATE_DISABLED
        return False, "Worker did not confirm feature activation."

    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        ok, res, err = self._rpc("disable_feature", {"feature_id": feature_id})
        if not ok:
            self._feature_states[feature_id] = STATE_COMM_FAILED
            return False, err
        confirmed = str((res or {}).get("state", ""))
        self._feature_states[feature_id] = STATE_DISABLED if confirmed == STATE_DISABLED else confirmed
        return True, f"Disabled '{feature_id}'."

    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        ok, _res, err = self._rpc("set_parameter", {"feature_id": feature_id, "value": value})
        if ok:
            for f in self._features:
                if f.feature_id == feature_id:
                    f.target_value = str(value)
        return ok, (f"Updated '{feature_id}' -> {value}" if ok else err)

    def get_feature_state(self, feature_id: str) -> str:
        if not self._proc or self._proc.poll() is not None:
            return STATE_COMM_FAILED
        ok, res, _err = self._rpc("get_feature_state", {"feature_id": feature_id})
        if not ok:
            return STATE_COMM_FAILED
        st = str((res or {}).get("state", STATE_UNSUPPORTED))
        self._feature_states[feature_id] = st
        return st

    def shutdown(self) -> None:
        proc = self._proc
        self._proc = None
        if not proc:
            return
        try:
            if proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.write(json.dumps({"id": 99999, "method": "shutdown", "params": {}}) + "\n")
                        proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self._state = STATE_WAITING_GAME


class ManagedExternalExeAdapter(BaseTrainerAdapter):
    """Manages standalone external trainer executables without faking internal toggle control."""

    adapter_name = "managed_external_exe"
    integration_mode = MODE_MANAGED_EXTERNAL

    def __init__(self) -> None:
        self._game: Optional[Game] = None
        self._exe_path: Optional[Path] = None
        self._expected_sha256: str = ""
        self._trainer_name: str = ""
        self._proc: Optional[subprocess.Popen] = None
        self._state: str = STATE_WAITING_GAME
        self._last_msg: str = ""
        self._extra_args: List[str] = []
        self._hotkey_profile: List[Dict[str, Any]] = []

    def initialize(self, game: Game, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        cfg = config or {}
        if not cfg.get("approved", False):
            self._state = STATE_INIT_FAILED
            return False, "Explicit user approval is required before launching an external trainer executable."

        raw_path = str(cfg.get("exe_path", "")).strip()
        p = Path(raw_path)
        if not p.is_file():
            self._state = STATE_INIT_FAILED
            return False, f"External trainer executable not found: {raw_path}"

        expected_sha = str(cfg.get("expected_sha256", "")).strip().lower()
        actual_sha = compute_file_sha256(p).lower()
        if expected_sha and actual_sha != expected_sha:
            self._state = STATE_INIT_FAILED
            return False, "SHA-256 integrity mismatch — executable changed since inspection."

        safe, smsg = SafetyGuard.check_process(p.name, 0)
        if not safe:
            self._state = STATE_INIT_FAILED
            return False, smsg

        # Duplicate launch prevention
        if self._proc and self._proc.poll() is None:
            return False, f"External trainer '{p.name}' is already running (PID {self._proc.pid})."
        target_l = p.name.lower()
        for pr in psutil.process_iter(["pid", "name"]):
            try:
                if cfg.get("allow_duplicate_name"):
                    break
                if (pr.info.get("name") or "").lower() == target_l:
                    return False, f"Process '{p.name}' is already running externally (PID {pr.info['pid']})."
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        self._game = game
        self._exe_path = p
        self._expected_sha256 = actual_sha
        self._trainer_name = str(cfg.get("trainer_name", p.stem))
        self._extra_args = [str(a) for a in cfg.get("launch_args", [])]
        raw_hk = cfg.get("hotkey_profile", [])
        self._hotkey_profile = [h for h in raw_hk if isinstance(h, dict)] if isinstance(raw_hk, list) else []

        try:
            self._proc = subprocess.Popen(
                [str(p), *self._extra_args],
                cwd=str(p.parent),
                creationflags=_CREATE_NO_WINDOW if cfg.get("no_window") else 0,
            )
            self._state = STATE_READY
            self._last_msg = f"Managed external trainer running (PID {self._proc.pid})."
            return True, self._last_msg
        except Exception as exc:
            self._state = STATE_INIT_FAILED
            self._last_msg = f"Failed to launch external trainer: {exc}"
            return False, self._last_msg

    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        return False, "Managed external trainers handle their own game hook; VORTEX monitors the external process lifecycle."

    def is_running(self) -> bool:
        return bool(self._proc and self._proc.poll() is None)

    def get_status(self) -> RuntimeStatus:
        if self._proc:
            rc = self._proc.poll()
            if rc is not None:
                self._state = STATE_DISABLED
                self._last_msg = f"External trainer exited (code {rc})."
        return RuntimeStatus(
            adapter_name=self.adapter_name,
            integration_mode=self.integration_mode,
            state=self._state,
            trainer_id=f"ext:{self._expected_sha256[:12]}" if self._expected_sha256 else "ext",
            trainer_name=self._trainer_name or (self._exe_path.name if self._exe_path else "External Trainer"),
            game_id=self._game.id if self._game else "",
            external_pid=self._proc.pid if self.is_running() else 0,
            compat_level=EVIDENCE_ANALYZED,
            compat_status="unconfirmed",
            message=self._last_msg,
        )

    def get_features(self) -> List[TrainerFeature]:
        # Honest: closed external EXEs do NOT expose verifiable internal feature states.
        # Declared hotkeys from an optional profile are shown strictly as readonly reference metadata.
        feats: List[TrainerFeature] = [
            TrainerFeature(
                feature_id="ext_process_info",
                name=self._trainer_name or "External Trainer Process",
                description="Closed standalone executable without documented API. Use its own window/hotkeys; VORTEX manages launch & safe termination.",
                category="General",
                control_type="readonly",
                state=STATE_UNSUPPORTED,
                availability=STATE_AVAILABLE if self.is_running() else STATE_WAITING_GAME,
                compat_level=EVIDENCE_ANALYZED,
                origin="managed_external",
                adapter_name=self.adapter_name,
            )
        ]
        for idx, hk in enumerate(self._hotkey_profile, start=1):
            feats.append(
                TrainerFeature(
                    feature_id=f"ext_hk_{idx}",
                    name=str(hk.get("name", f"Hotkey {idx}")),
                    description=str(hk.get("description", "Declared external trainer hotkey (state not readable from closed EXE).")),
                    category=str(hk.get("category", "General")),
                    control_type="readonly",
                    hotkey=str(hk.get("hotkey", "")),
                    state=STATE_UNSUPPORTED,
                    availability=STATE_AVAILABLE if self.is_running() else STATE_WAITING_GAME,
                    compat_level=EVIDENCE_AUTHOR_DECLARED,
                    origin="managed_external_profile",
                    adapter_name=self.adapter_name,
                )
            )
        return feats

    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        return False, "Native toggle control is not supported for closed external executables."

    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        return False, "Native toggle control is not supported for closed external executables."

    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        return False, "Parameter control is not supported for closed external executables."

    def get_feature_state(self, feature_id: str) -> str:
        return STATE_UNSUPPORTED

    def shutdown(self) -> None:
        proc = self._proc
        self._proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            except Exception:
                pass
        self._state = STATE_DISABLED
