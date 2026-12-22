"""Real Assassin's Creed Odyssey engine & process adapter (Anvil / ACOdyssey.ini + Win32 priority).

Only exposes REAL, verifiable, byte-for-byte reversible controls:
- Process CPU Priority Boost (requires attached live game process; verified via psutil.nice()).
- Atomic INI Graphics/Performance/World patches on ACOdyssey.ini with read-back verification and backup/restore.

Never fabricates commercial memory offsets or unverified in-game cheats.
"""
from __future__ import annotations

import configparser
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psutil

from ..core.models import Game
from ..core.safety import SafetyGuard
from ..win32.pe_info import read_steam_buildid
from .protocol import (
    EVIDENCE_ANALYZED,
    MODE_NATIVE_API,
    STATE_COMM_FAILED,
    STATE_CONNECTED,
    STATE_DISABLED,
    STATE_ENABLED,
    STATE_READY,
    STATE_UNSUPPORTED,
    STATE_WAITING_GAME,
    BaseTrainerAdapter,
    RuntimeStatus,
    TrainerFeature,
)

_DEFAULT_ACO_INI = Path.home() / "Documents" / "Assassin's Creed Odyssey" / "ACOdyssey.ini"

_HIGH_PRIO = getattr(psutil, "HIGH_PRIORITY_CLASS", -10)
_NORMAL_PRIO = getattr(psutil, "NORMAL_PRIORITY_CLASS", 0)

# Mapping feature_id -> (section, key, enabled_value) for boolean toggles
_INI_BOOL_MAP: Dict[str, Tuple[str, str, str]] = {
    "aco_disable_bloom": ("Graphics", "Bloom", "0"),
    "aco_disable_dof": ("Graphics", "DOF", "0"),
    "aco_disable_vsync": ("Graphics", "VSyncMode", "0"),
}


class ACOdysseyTrainerAdapter(BaseTrainerAdapter):
    """Real adapter for Assassin's Creed Odyssey (Steam AppID 812140)."""

    adapter_name = "aco_engine_adapter"
    integration_mode = MODE_NATIVE_API

    def __init__(self, ini_path: Optional[Path] = None) -> None:
        self._ini_override = Path(ini_path) if ini_path is not None else None
        self._ini_path: Path = self._ini_override or _DEFAULT_ACO_INI
        self._game: Optional[Game] = None
        self._build_id: str = ""
        self._pid: int = 0
        self._exe_name: str = ""
        self._orig_nice: Optional[int] = None
        self._orig_ini_bytes: Optional[bytes] = None
        self._orig_ini_keys: Dict[Tuple[str, str], Optional[str]] = {}
        self._backup_path: Optional[Path] = None
        self._states: Dict[str, str] = {}
        self._errors: Dict[str, str] = {}
        self._params: Dict[str, str] = {
            "aco_fps_cap": "60",
            "aco_crowd_density": "1",
        }
        self._last_msg: str = ""
        self._compat_level: str = EVIDENCE_ANALYZED

    @property
    def build_id(self) -> str:
        return self._build_id

    @property
    def ini_path(self) -> Path:
        return self._ini_path

    def initialize(self, game: Game, config: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        self._game = game
        cfg = config or {}
        if cfg.get("ini_path"):
            self._ini_path = Path(str(cfg["ini_path"]))
        elif self._ini_override is not None:
            self._ini_path = self._ini_override
        else:
            self._ini_path = _DEFAULT_ACO_INI

        self._build_id = read_steam_buildid(game.install_dir, str(game.platform_id or "812140"))
        self._errors.clear()
        self._states = {
            "aco_proc_high_prio": STATE_WAITING_GAME if self._pid <= 0 else STATE_DISABLED,
            "aco_disable_bloom": STATE_DISABLED,
            "aco_disable_dof": STATE_DISABLED,
            "aco_disable_vsync": STATE_DISABLED,
            "aco_fps_cap": STATE_DISABLED,
            "aco_crowd_density": STATE_DISABLED,
        }

        if self._ini_path.is_file():
            self._sync_states_from_ini()
            self._last_msg = f"ACO ready (build-{self._build_id or 'unknown'}, ACOdyssey.ini detected)."
        else:
            self._last_msg = f"ACOdyssey.ini not found at {self._ini_path}. Process boost still available when game runs."
        return True, self._last_msg

    # ---------------- INI READ / WRITE / BACKUP ----------------
    def _read_ini_key(self, section: str, key: str) -> Optional[str]:
        if not self._ini_path.is_file():
            return None
        lines = self._ini_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        in_sec = False
        for ln in lines:
            st = ln.strip()
            if st.startswith("[") and st.endswith("]"):
                in_sec = st[1:-1].strip().lower() == section.lower()
                continue
            if in_sec and "=" in st:
                k, v = st.split("=", 1)
                if k.strip().lower() == key.lower():
                    return v.strip()
        return None

    def _ensure_ini_backup(self) -> None:
        if self._orig_ini_bytes is None and self._ini_path.is_file():
            self._orig_ini_bytes = self._ini_path.read_bytes()
            bak = self._ini_path.with_name(self._ini_path.name + ".vortex.bak")
            if not bak.exists():
                shutil.copy2(self._ini_path, bak)
                self._backup_path = bak

    def _write_ini_keys(self, updates: Dict[Tuple[str, str], str]) -> Tuple[bool, str]:
        if not self._ini_path.is_file():
            return False, f"ACOdyssey.ini not found: {self._ini_path}"
        try:
            self._ensure_ini_backup()
            raw_text = self._ini_path.read_text(encoding="utf-8", errors="ignore")
            newline = "\r\n" if "\r\n" in raw_text else "\n"
            lines = raw_text.splitlines()

            for (section, key), new_val in updates.items():
                if (section, key) not in self._orig_ini_keys:
                    self._orig_ini_keys[(section, key)] = self._read_ini_key(section, key)
                in_sec = False
                sec_idx = -1
                found_idx = -1
                for i, ln in enumerate(lines):
                    st = ln.strip()
                    if st.startswith("[") and st.endswith("]"):
                        in_sec = st[1:-1].strip().lower() == section.lower()
                        if in_sec:
                            sec_idx = i
                        continue
                    if in_sec and "=" in st:
                        k, _v = st.split("=", 1)
                        if k.strip().lower() == key.lower():
                            found_idx = i
                            break
                if found_idx >= 0:
                    orig_key = lines[found_idx].split("=", 1)[0].strip()
                    lines[found_idx] = f"{orig_key}={new_val}"
                elif sec_idx >= 0:
                    lines.insert(sec_idx + 1, f"{key}={new_val}")
                else:
                    if lines and lines[-1].strip():
                        lines.append("")
                    lines.append(f"[{section}]")
                    lines.append(f"{key}={new_val}")

            out_text = newline.join(lines) + (newline if raw_text.endswith(("\n", "\r")) else "")
            tmp = self._ini_path.with_suffix(self._ini_path.suffix + ".vortex.tmp")
            tmp.write_text(out_text, encoding="utf-8")
            tmp.replace(self._ini_path)

            # Read-back verification (iron rule: verify before reporting ENABLED)
            for (section, key), expected in updates.items():
                actual = self._read_ini_key(section, key)
                if actual != str(expected):
                    return False, f"Read-back verification failed for [{section}] {key} (expected {expected}, got {actual})."
            return True, "OK"
        except Exception as exc:
            return False, f"INI write failed: {exc}"

    def _restore_ini_keys(self, pairs: List[Tuple[str, str]]) -> Tuple[bool, str]:
        if not self._ini_path.is_file():
            return False, f"ACOdyssey.ini not found: {self._ini_path}"
        try:
            raw_text = self._ini_path.read_text(encoding="utf-8", errors="ignore")
            newline = "\r\n" if "\r\n" in raw_text else "\n"
            lines = raw_text.splitlines()
            changed = False

            for (section, key) in pairs:
                orig_val = self._orig_ini_keys.pop((section, key), None)
                if orig_val is None:
                    # Remove inserted key if it didn't exist originally
                    in_sec = False
                    for i in range(len(lines) - 1, -1, -1):
                        st = lines[i].strip()
                        if st.startswith("[") and st.endswith("]"):
                            in_sec = False
                            continue
                        if "=" in st:
                            # Determine section by scanning backward
                            sec_name = ""
                            for j in range(i - 1, -1, -1):
                                sj = lines[j].strip()
                                if sj.startswith("[") and sj.endswith("]"):
                                    sec_name = sj[1:-1].strip()
                                    break
                            k, _v = st.split("=", 1)
                            if sec_name.lower() == section.lower() and k.strip().lower() == key.lower():
                                lines.pop(i)
                                changed = True
                else:
                    in_sec = False
                    for i, ln in enumerate(lines):
                        st = ln.strip()
                        if st.startswith("[") and st.endswith("]"):
                            in_sec = st[1:-1].strip().lower() == section.lower()
                            continue
                        if in_sec and "=" in st:
                            k, _v = st.split("=", 1)
                            if k.strip().lower() == key.lower():
                                lines[i] = f"{k.strip()}={orig_val}"
                                changed = True
                                break

            if changed:
                out_text = newline.join(lines) + (newline if raw_text.endswith(("\n", "\r")) else "")
                tmp = self._ini_path.with_suffix(self._ini_path.suffix + ".vortex.tmp")
                tmp.write_text(out_text, encoding="utf-8")
                tmp.replace(self._ini_path)

            # If no keys remain patched and we captured exact original bytes, restore byte-for-byte
            if not self._orig_ini_keys and self._orig_ini_bytes is not None:
                self._ini_path.write_bytes(self._orig_ini_bytes)
                self._orig_ini_bytes = None
                if self._backup_path and self._backup_path.is_file():
                    self._backup_path.unlink(missing_ok=True)
                    self._backup_path = None
            return True, "Restored original INI configuration."
        except Exception as exc:
            return False, f"INI restore failed: {exc}"

    def _sync_states_from_ini(self) -> None:
        if not self._ini_path.is_file():
            return
        max_fps = self._read_ini_key("Graphics", "MaxFPS")
        if max_fps and max_fps.isdigit():
            self._params["aco_fps_cap"] = max_fps
        cd = self._read_ini_key("Graphics", "CrowdDensity")
        if cd is not None and cd.isdigit():
            self._params["aco_crowd_density"] = cd

    # ---------------- BaseTrainerAdapter CONTRACT ----------------
    def attach_game(self, pid: int, exe_name: str) -> Tuple[bool, str]:
        safe, smsg = SafetyGuard.check_process(exe_name, pid)
        if not safe:
            return False, smsg
        if not psutil.pid_exists(pid):
            return False, f"Process PID {pid} is no longer running."
        self._pid = int(pid)
        self._exe_name = exe_name
        self._states["aco_proc_high_prio"] = STATE_DISABLED
        self._last_msg = f"Connected to {exe_name} (PID {pid})."
        return True, self._last_msg

    def get_status(self) -> RuntimeStatus:
        if self._pid > 0 and not psutil.pid_exists(self._pid):
            self._pid = 0
            self._exe_name = ""
            self._orig_nice = None
            self._states["aco_proc_high_prio"] = STATE_WAITING_GAME
        ini_ok = self._ini_path.is_file()
        st = STATE_CONNECTED if self._pid > 0 else (STATE_READY if ini_ok else STATE_WAITING_GAME)
        return RuntimeStatus(
            adapter_name=self.adapter_name,
            integration_mode=self.integration_mode,
            state=st,
            trainer_id="aco_engine_adapter",
            trainer_name="ACO Engine & Process Adapter",
            trainer_version=f"build-{self._build_id}" if self._build_id else "1.0.0",
            game_id=self._game.id if self._game else "",
            pid=self._pid,
            exe_name=self._exe_name,
            compat_level=self._compat_level,
            compat_status="compatible" if ini_ok else "unconfirmed",
            message=self._last_msg,
        )

    def get_features(self) -> List[TrainerFeature]:
        ini_avail = STATE_READY if self._ini_path.is_file() else STATE_COMM_FAILED
        proc_avail = STATE_READY if (self._pid > 0 and psutil.pid_exists(self._pid)) else STATE_WAITING_GAME
        return [
            TrainerFeature(
                feature_id="aco_proc_high_prio",
                name="High CPU Priority Boost",
                description="Raises the running game process priority class to HIGH and restores original priority on disable.",
                category="Performance",
                playstyle="assist",
                control_type="toggle",
                hotkey="F1",
                state=self._states.get("aco_proc_high_prio", STATE_WAITING_GAME),
                availability=proc_avail,
                requirements=["Live game process"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                pinned=True,
                last_error=self._errors.get("aco_proc_high_prio", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
            TrainerFeature(
                feature_id="aco_disable_bloom",
                name="Disable Bloom",
                description="Sets [Graphics] Bloom=0 in ACOdyssey.ini with automatic backup & exact byte-for-byte restore.",
                category="Graphics",
                playstyle="easier",
                control_type="toggle",
                hotkey="F2",
                state=self._states.get("aco_disable_bloom", STATE_DISABLED),
                availability=ini_avail,
                requirements=["ACOdyssey.ini"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                last_error=self._errors.get("aco_disable_bloom", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
            TrainerFeature(
                feature_id="aco_disable_dof",
                name="Disable Depth of Field",
                description="Sets [Graphics] DOF=0 in ACOdyssey.ini for sharper distant visuals.",
                category="Graphics",
                playstyle="easier",
                control_type="toggle",
                hotkey="F3",
                state=self._states.get("aco_disable_dof", STATE_DISABLED),
                availability=ini_avail,
                requirements=["ACOdyssey.ini"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                last_error=self._errors.get("aco_disable_dof", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
            TrainerFeature(
                feature_id="aco_disable_vsync",
                name="Disable VSync",
                description="Sets [Graphics] VSyncMode=0 in ACOdyssey.ini to reduce input latency.",
                category="Graphics",
                playstyle="assist",
                control_type="toggle",
                hotkey="F4",
                state=self._states.get("aco_disable_vsync", STATE_DISABLED),
                availability=ini_avail,
                requirements=["ACOdyssey.ini"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                last_error=self._errors.get("aco_disable_vsync", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
            TrainerFeature(
                feature_id="aco_fps_cap",
                name="FPS Limit Target",
                description="Enables [Graphics] IsFpsLimitEnabled=1 and applies target MaxFPS in ACOdyssey.ini.",
                category="Performance",
                playstyle="sandbox",
                control_type="numeric",
                value_type="int32",
                target_value=self._params.get("aco_fps_cap", "60"),
                min_value=30.0,
                max_value=240.0,
                step=5.0,
                hotkey="F5",
                state=self._states.get("aco_fps_cap", STATE_DISABLED),
                availability=ini_avail,
                requirements=["ACOdyssey.ini"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                last_error=self._errors.get("aco_fps_cap", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
            TrainerFeature(
                feature_id="aco_crowd_density",
                name="Crowd Density",
                description="Adjusts [Graphics] CrowdDensity (0–4) in ACOdyssey.ini to tune CPU load in cities.",
                category="World",
                playstyle="sandbox",
                control_type="choice",
                value_type="int32",
                target_value=self._params.get("aco_crowd_density", "1"),
                min_value=0.0,
                max_value=4.0,
                step=1.0,
                choices=[
                    {"label": "Very Low (0)", "value": "0"},
                    {"label": "Low (1)", "value": "1"},
                    {"label": "Medium (2)", "value": "2"},
                    {"label": "High (3)", "value": "3"},
                    {"label": "Ultra (4)", "value": "4"},
                ],
                hotkey="F6",
                state=self._states.get("aco_crowd_density", STATE_DISABLED),
                availability=ini_avail,
                requirements=["ACOdyssey.ini"],
                compat_level=self._compat_level,
                origin="vortex_aco_adapter",
                adapter_name=self.adapter_name,
                last_error=self._errors.get("aco_crowd_density", ""),
                owner_trainer_id="aco_engine_adapter",
            ),
        ]

    def enable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if feature_id == "aco_proc_high_prio":
            if self._pid <= 0 or not psutil.pid_exists(self._pid):
                msg = "Waiting for live game process before applying CPU priority boost."
                self._states[feature_id] = STATE_WAITING_GAME
                self._errors[feature_id] = msg
                return False, msg
            try:
                proc = psutil.Process(self._pid)
                if self._orig_nice is None:
                    self._orig_nice = int(proc.nice())
                proc.nice(_HIGH_PRIO)
                actual = int(proc.nice())
                if actual != int(_HIGH_PRIO):
                    msg = f"Priority change not confirmed (expected {_HIGH_PRIO}, got {actual})."
                    self._states[feature_id] = STATE_COMM_FAILED
                    self._errors[feature_id] = msg
                    return False, msg
                self._states[feature_id] = STATE_ENABLED
                self._errors.pop(feature_id, None)
                return True, f"Process PID {self._pid} priority raised to HIGH (verified)."
            except Exception as exc:
                msg = f"Failed to raise process priority: {exc}"
                self._states[feature_id] = STATE_COMM_FAILED
                self._errors[feature_id] = msg
                return False, msg

        if feature_id in _INI_BOOL_MAP:
            sec, key, val = _INI_BOOL_MAP[feature_id]
            ok, msg = self._write_ini_keys({(sec, key): val})
            if ok:
                self._states[feature_id] = STATE_ENABLED
                self._errors.pop(feature_id, None)
                return True, f"Applied [{sec}] {key}={val} (verified)."
            self._states[feature_id] = STATE_COMM_FAILED
            self._errors[feature_id] = msg
            return False, msg

        if feature_id == "aco_fps_cap":
            fps = self._params.get("aco_fps_cap", "60")
            ok, msg = self._write_ini_keys({("Graphics", "IsFpsLimitEnabled"): "1", ("Graphics", "MaxFPS"): fps})
            if ok:
                self._states[feature_id] = STATE_ENABLED
                self._errors.pop(feature_id, None)
                return True, f"Enabled FPS limit target: {fps} FPS (verified)."
            self._states[feature_id] = STATE_COMM_FAILED
            self._errors[feature_id] = msg
            return False, msg

        if feature_id == "aco_crowd_density":
            cd = self._params.get("aco_crowd_density", "1")
            ok, msg = self._write_ini_keys({("Graphics", "CrowdDensity"): cd})
            if ok:
                self._states[feature_id] = STATE_ENABLED
                self._errors.pop(feature_id, None)
                return True, f"Applied CrowdDensity={cd} (verified)."
            self._states[feature_id] = STATE_COMM_FAILED
            self._errors[feature_id] = msg
            return False, msg

        return False, f"Unsupported ACO feature '{feature_id}'."

    def disable_feature(self, feature_id: str) -> Tuple[bool, str]:
        if feature_id == "aco_proc_high_prio":
            if self._pid > 0 and psutil.pid_exists(self._pid) and self._orig_nice is not None:
                try:
                    proc = psutil.Process(self._pid)
                    proc.nice(self._orig_nice)
                    self._orig_nice = None
                except Exception as exc:
                    return False, f"Failed to restore process priority: {exc}"
            self._states[feature_id] = STATE_DISABLED if self._pid > 0 else STATE_WAITING_GAME
            self._errors.pop(feature_id, None)
            return True, "Restored original process CPU priority."

        if feature_id in _INI_BOOL_MAP:
            sec, key, _ = _INI_BOOL_MAP[feature_id]
            ok, msg = self._restore_ini_keys([(sec, key)])
            self._states[feature_id] = STATE_DISABLED if ok else STATE_COMM_FAILED
            return ok, msg

        if feature_id == "aco_fps_cap":
            ok, msg = self._restore_ini_keys([("Graphics", "IsFpsLimitEnabled"), ("Graphics", "MaxFPS")])
            self._states[feature_id] = STATE_DISABLED if ok else STATE_COMM_FAILED
            return ok, msg

        if feature_id == "aco_crowd_density":
            ok, msg = self._restore_ini_keys([("Graphics", "CrowdDensity")])
            self._states[feature_id] = STATE_DISABLED if ok else STATE_COMM_FAILED
            return ok, msg

        return False, f"Unsupported ACO feature '{feature_id}'."

    def set_parameter(self, feature_id: str, value: float | str) -> Tuple[bool, str]:
        if feature_id == "aco_fps_cap":
            fps = str(max(30, min(240, int(round(float(value))))))
            self._params["aco_fps_cap"] = fps
            if self._states.get(feature_id) == STATE_ENABLED:
                return self.enable_feature(feature_id)
            return True, f"Target FPS set to {fps}."
        if feature_id == "aco_crowd_density":
            cd = str(max(0, min(4, int(round(float(value))))))
            self._params["aco_crowd_density"] = cd
            if self._states.get(feature_id) == STATE_ENABLED:
                return self.enable_feature(feature_id)
            return True, f"CrowdDensity preset set to {cd}."
        return False, f"Feature '{feature_id}' has no configurable parameter."

    def get_feature_state(self, feature_id: str) -> str:
        return self._states.get(feature_id, STATE_UNSUPPORTED)

    def shutdown(self) -> None:
        if self._pid > 0 and psutil.pid_exists(self._pid) and self._orig_nice is not None:
            try:
                psutil.Process(self._pid).nice(self._orig_nice)
            except Exception:
                pass
        self._orig_nice = None
        if self._orig_ini_keys:
            self._restore_ini_keys(list(self._orig_ini_keys.keys()))
        self._pid = 0
        self._exe_name = ""
