"""Decoupled runtime controller enforcing process, integrity, compatibility, and safe-restore guards."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import ExecutionRecord, Game, TrainerMod
from ..core.safety import SafetyGuard
from .catalog_manager import CatalogManager
from .compatibility import CompatibilityEngine
from .trainer_engine import TrainerEngine

logger = get_logger("services.trainer_runtime")


class TrainerRuntimeController(QObject):
    execution_event = Signal(str, str)  # (level, message)
    runtime_state_changed = Signal()

    def __init__(
        self,
        db: Database,
        engine: TrainerEngine,
        compat: CompatibilityEngine,
        catalog: CatalogManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = engine
        self.compat = compat
        self.catalog = catalog
        # mod_id -> (address_expr, value_type, original_value_str)
        self._original_values: Dict[str, Tuple[str, str, str]] = {}

    def _log_exec(
        self,
        game_id: str,
        action: str,
        success: bool,
        message: str,
        *,
        trainer_id: str = "",
        option_id: str = "",
        option_name: str = "",
        pid: int = 0,
    ) -> None:
        self.db.add_execution_record(
            ExecutionRecord(
                id=new_id(),
                game_id=game_id,
                trainer_id=trainer_id,
                option_id=option_id,
                option_name=option_name,
                action=action,
                pid=pid or self.engine.attached_pid,
                success=success,
                message=message,
                timestamp=now_iso(),
            )
        )

    def _find_owner_trainer_id(self, game_id: str, mod_id: str) -> str:
        for inst in self.db.list_installed_content(game_id):
            try:
                ids = json.loads(inst.mod_ids_json or "[]")
            except Exception:
                ids = []
            if mod_id in ids:
                return inst.trainer_id
        return ""

    def _verify_target_process(self, game: Game, exe_name: str) -> Tuple[bool, str]:
        actual = Path(exe_name or "").name.lower()
        if not actual:
            return False, "Missing target executable name."

        allowed_exes: set[str] = set()
        if game.exe_path:
            allowed_exes.add(Path(game.exe_path).name.lower())

        for pkg in self.catalog.find_trainers_for_game(game):
            for e in pkg.game_match.get("exe_names", []) or []:
                if e:
                    allowed_exes.add(str(e).strip().lower())

        if allowed_exes and actual not in allowed_exes:
            return (
                False,
                f"Process mismatch: '{actual}' does not match expected executable(s) for '{game.title}' "
                f"({', '.join(sorted(allowed_exes))}).",
            )
        return True, "Target executable matches game."

    def _check_compat_gate(self, game: Game, trainer_id: str) -> Tuple[bool, str]:
        if not trainer_id:
            return True, ""
        pkg = self.catalog.get_trainer(trainer_id)
        if not pkg:
            return False, f"Trainer package '{trainer_id}' is missing from local catalog."
        if pkg.trust_level == "rejected":
            return False, f"Trainer '{pkg.name}' failed integrity verification."
        inst = self.db.get_installed_content(game.id, trainer_id)
        rec = self.compat.evaluate(
            game,
            pkg,
            installed_version=inst.trainer_version if inst else "",
            persist=True,
        )
        if not rec.allow_execution:
            return False, f"Execution blocked ({rec.status}): {rec.reason}"
        return True, ""

    def _capture_original(self, mod: TrainerMod) -> None:
        if mod.id in self._original_values or not self.engine.is_attached:
            return
        live = self.engine.read_mod_live_value(mod)
        if live is not None:
            self._original_values[mod.id] = (mod.address_expr, mod.value_type, live)

    def _restore_original(self, game_id: str, mod: TrainerMod, trainer_id: str = "") -> bool:
        saved = self._original_values.pop(mod.id, None)
        if not saved or not self.engine.is_attached:
            return False
        addr_expr, value_type, orig_val = saved
        addr = self.engine.mem.resolve_address(addr_expr)
        if not addr:
            return False
        ok = self.engine.mem.write_value(addr, value_type, orig_val)
        self._log_exec(
            game_id,
            "restore",
            ok,
            f"Restored original value '{orig_val}' at {addr_expr}" if ok else f"Failed to restore '{orig_val}'",
            trainer_id=trainer_id,
            option_id=mod.id,
            option_name=mod.name,
        )
        return ok

    # ---------------- PUBLIC LIFECYCLE ----------------
    def attach_for_game(
        self,
        game: Game,
        pid: int,
        exe_name: str,
        *,
        trainer_id: str = "",
        require_compatibility: bool = True,
    ) -> Tuple[bool, str]:
        safe, safe_msg = SafetyGuard.check_process(exe_name, pid)
        if not safe:
            self._log_exec(game.id, "blocked", False, safe_msg, trainer_id=trainer_id, pid=pid)
            self.execution_event.emit("error", safe_msg)
            return False, safe_msg

        match_ok, match_msg = self._verify_target_process(game, exe_name)
        if not match_ok:
            self._log_exec(game.id, "blocked", False, match_msg, trainer_id=trainer_id, pid=pid)
            self.execution_event.emit("error", match_msg)
            return False, match_msg

        if require_compatibility and trainer_id:
            compat_ok, compat_msg = self._check_compat_gate(game, trainer_id)
            if not compat_ok:
                self._log_exec(game.id, "blocked", False, compat_msg, trainer_id=trainer_id, pid=pid)
                self.execution_event.emit("warning", compat_msg)
                return False, compat_msg

        ok, msg = self.engine.attach(pid, exe_name)
        self._log_exec(game.id, "attach", ok, msg, trainer_id=trainer_id, pid=pid)
        self.execution_event.emit("success" if ok else "error", msg)
        self.runtime_state_changed.emit()
        return ok, msg

    def activate_option(
        self,
        game: Game,
        mod_id: str,
        *,
        trainer_id: str = "",
        enforce_compat: bool = True,
    ) -> Tuple[bool, str]:
        mod = self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, "Mod option not found."
        owner_tid = trainer_id or self._find_owner_trainer_id(game.id, mod_id)
        if enforce_compat and owner_tid and self.engine.is_attached:
            ok_c, msg_c = self._check_compat_gate(game, owner_tid)
            if not ok_c:
                self._log_exec(
                    game.id, "blocked", False, msg_c, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
                )
                self.execution_event.emit("warning", msg_c)
                return False, msg_c

        self._capture_original(mod)
        ok, msg = self.engine.toggle_mod(mod.id, True)
        self._log_exec(
            game.id, "activate", ok, msg, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
        )
        self.runtime_state_changed.emit()
        return ok, msg

    def deactivate_option(
        self,
        game: Game,
        mod_id: str,
        *,
        restore_original: bool = True,
    ) -> Tuple[bool, str]:
        mod = self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, "Mod option not found."
        owner_tid = self._find_owner_trainer_id(game.id, mod_id)
        ok, msg = self.engine.toggle_mod(mod.id, False)
        restored = False
        if restore_original:
            restored = self._restore_original(game.id, mod, trainer_id=owner_tid)
        suffix = " (original restored)" if restored else ""
        self._log_exec(
            game.id,
            "deactivate",
            ok,
            f"{msg}{suffix}",
            trainer_id=owner_tid,
            option_id=mod.id,
            option_name=mod.name,
        )
        self.runtime_state_changed.emit()
        return ok, f"{msg}{suffix}"

    def set_option_value(
        self,
        game: Game,
        mod_id: str,
        value: float | str,
        *,
        trainer_id: str = "",
        enforce_compat: bool = True,
    ) -> Tuple[bool, str]:
        mod = self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, "Mod option not found."
        owner_tid = trainer_id or self._find_owner_trainer_id(game.id, mod_id)
        if enforce_compat and owner_tid and self.engine.is_attached:
            ok_c, msg_c = self._check_compat_gate(game, owner_tid)
            if not ok_c:
                self._log_exec(
                    game.id, "blocked", False, msg_c, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
                )
                self.execution_event.emit("warning", msg_c)
                return False, msg_c

        self._capture_original(mod)
        ok, msg = self.engine.set_precision_value(mod.id, value)
        self._log_exec(
            game.id, "set_value", ok, msg, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
        )
        self.runtime_state_changed.emit()
        return ok, msg

    def trigger_action_option(
        self,
        game: Game,
        mod_id: str,
        *,
        trainer_id: str = "",
        enforce_compat: bool = True,
    ) -> Tuple[bool, str]:
        mod = self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, "Mod option not found."
        owner_tid = trainer_id or self._find_owner_trainer_id(game.id, mod_id)
        if enforce_compat and owner_tid and self.engine.is_attached:
            ok_c, msg_c = self._check_compat_gate(game, owner_tid)
            if not ok_c:
                self._log_exec(
                    game.id, "blocked", False, msg_c, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
                )
                self.execution_event.emit("warning", msg_c)
                return False, msg_c

        self._capture_original(mod)
        ok, msg = self.engine.toggle_mod(mod.id, None)
        self._log_exec(
            game.id, "activate", ok, msg, trainer_id=owner_tid, option_id=mod.id, option_name=mod.name
        )
        self.runtime_state_changed.emit()
        return ok, msg

    def detach_and_restore(self, game: Optional[Game] = None) -> int:
        gid = game.id if game else (self.engine.active_game_id or "")
        pid = self.engine.attached_pid
        restored = 0
        # Stop freeze loop before writing originals
        self.engine._freeze_timer.stop()
        for mod_id in list(self._original_values.keys()):
            mod = self.db.get_trainer_mod(mod_id)
            if mod and self._restore_original(gid or mod.game_id, mod):
                restored += 1
        self._original_values.clear()
        self.engine.detach()
        if gid:
            self._log_exec(gid, "detach", True, f"Detached PID {pid}; restored {restored} value(s).", pid=pid)
        self.runtime_state_changed.emit()
        return restored
