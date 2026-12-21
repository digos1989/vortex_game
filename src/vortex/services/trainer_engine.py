"""TrainerEngine: freeze loop, precision sliders, profiles, Cheat Engine .CT & JSON import/export."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal

from ..core.database import Database, new_id
from ..core.logger import get_logger
from ..core.models import TrainerMod, TrainerProfile
from ..localization import tr
from ..win32.memory import ProcessMemory, format_value

logger = get_logger("services.trainer_engine")

_CE_TYPE_MAP = {
    "byte": "int8",
    "2 bytes": "int16",
    "4 bytes": "int32",
    "8 bytes": "int64",
    "float": "float",
    "double": "double",
    "array of byte": "bytes",
}


class TrainerEngine(QObject):
    attached_changed = Signal(int, str)  # (pid, exe_name); (0, "") when detached
    mods_changed = Signal(str)  # game_id
    mod_updated = Signal(str)  # mod_id
    status_message = Signal(str, str)  # (level, message)

    def __init__(self, db: Database, freeze_interval_ms: int = 150, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.mem = ProcessMemory()
        self.active_game_id: Optional[str] = None
        self.freeze_interval_ms = max(25, int(freeze_interval_ms))
        self._active_mods: Dict[str, TrainerMod] = {}

        self._freeze_timer = QTimer(self)
        self._freeze_timer.setInterval(self.freeze_interval_ms)
        self._freeze_timer.timeout.connect(self._freeze_tick)

    @property
    def attached_pid(self) -> int:
        return self.mem.pid

    @property
    def attached_exe(self) -> str:
        return self.mem.exe_name

    @property
    def is_attached(self) -> bool:
        return self.mem.is_open

    def set_freeze_interval(self, ms: int) -> None:
        self.freeze_interval_ms = max(25, int(ms))
        self._freeze_timer.setInterval(self.freeze_interval_ms)

    def load_game(self, game_id: Optional[str]) -> None:
        self.active_game_id = game_id
        self._active_mods.clear()
        if game_id:
            for mod in self.db.list_trainer_mods(game_id):
                self._active_mods[mod.id] = mod
        self._sync_freeze_timer()
        self.mods_changed.emit(game_id or "")

    def reload_active_game(self) -> None:
        self.load_game(self.active_game_id)

    def attach(self, pid: int, exe_name: str = "") -> Tuple[bool, str]:
        ok, msg = self.mem.open(pid, exe_name)
        if ok:
            self.attached_changed.emit(self.mem.pid, self.mem.exe_name)
            self.status_message.emit("success", msg)
            self._sync_freeze_timer()
        else:
            self.status_message.emit("error", msg)
        return ok, msg

    def detach(self) -> None:
        if self.mem.is_open:
            logger.info("Detached from PID %d", self.mem.pid)
        self.mem.close()
        self._freeze_timer.stop()
        self.attached_changed.emit(0, "")

    def get_active_mods(self) -> List[TrainerMod]:
        if not self.active_game_id:
            return []
        return list(self._active_mods.values())

    def get_enabled_count(self) -> int:
        return sum(1 for m in self._active_mods.values() if m.enabled)

    def _sync_freeze_timer(self) -> None:
        has_frozen = any(
            m.enabled and m.mod_type in ("toggle_freeze", "precision_slider")
            for m in self._active_mods.values()
        )
        if self.mem.is_open and has_frozen:
            if not self._freeze_timer.isActive():
                self._freeze_timer.start()
        else:
            self._freeze_timer.stop()

    def _write_mod_value(self, mod: TrainerMod) -> Tuple[bool, str]:
        if not self.mem.is_open:
            return False, tr("services.no_process_attached")
        addr = self.mem.resolve_address(mod.address_expr)
        if not addr:
            return False, tr("services.addr_resolve_failed", expr=mod.address_expr)
        try:
            ok = self.mem.write_value(addr, mod.value_type, mod.target_value)
            addr_hex = f"0x{addr:X}"
            return (
                (True, tr("services.wrote_value", value=mod.target_value, addr=addr_hex))
                if ok
                else (False, tr("services.write_failed", addr=addr_hex))
            )
        except Exception as exc:
            return False, tr("services.invalid_value", value=mod.target_value, error=exc)

    def read_mod_live_value(self, mod: TrainerMod) -> Optional[str]:
        if not self.mem.is_open:
            return None
        addr = self.mem.resolve_address(mod.address_expr)
        if not addr:
            return None
        byte_len = 4
        if mod.value_type == "bytes":
            try:
                byte_len = len(bytes.fromhex(mod.target_value.replace(" ", "")))
            except Exception:
                byte_len = 4
        val = self.mem.read_value(addr, mod.value_type, byte_len=max(1, byte_len))
        return format_value(mod.value_type, val) if val is not None else None

    def _freeze_tick(self) -> None:
        if not self.mem.is_open:
            self._freeze_timer.stop()
            return
        for mod in list(self._active_mods.values()):
            if mod.enabled and mod.mod_type in ("toggle_freeze", "precision_slider"):
                self._write_mod_value(mod)

    def toggle_mod(self, mod_id: str, force_state: Optional[bool] = None) -> Tuple[bool, str]:
        mod = self._active_mods.get(mod_id) or self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, tr("services.mod_not_found")

        if mod.mod_type == "set_value":
            ok, msg = self._write_mod_value(mod)
            self.mod_updated.emit(mod.id)
            return ok, msg

        if mod.mod_type == "increment":
            if not self.mem.is_open:
                return False, tr("services.no_process_attached")
            addr = self.mem.resolve_address(mod.address_expr)
            if not addr:
                return False, tr("services.addr_resolve_failed", expr=mod.address_expr)
            cur = self.mem.read_value(addr, mod.value_type)
            if not isinstance(cur, (int, float)):
                return False, tr("services.read_value_failed")
            delta = float(mod.step)
            new_val = cur + delta
            ok = self.mem.write_value(addr, mod.value_type, new_val)
            self.mod_updated.emit(mod.id)
            return ok, tr("services.adjusted_mod", name=mod.name, value=format_value(mod.value_type, new_val))

        new_state = (not mod.enabled) if force_state is None else bool(force_state)
        mod.enabled = new_state
        self._active_mods[mod.id] = mod
        self.db.upsert_trainer_mod(mod)

        state_txt = tr("common.on") if new_state else tr("common.off")
        msg = f"{mod.name}: {state_txt}"
        if new_state and self.mem.is_open:
            ok, wmsg = self._write_mod_value(mod)
            if not ok:
                msg = wmsg
        self._sync_freeze_timer()
        self.mod_updated.emit(mod.id)
        return True, msg

    def set_precision_value(self, mod_id: str, value: float | str) -> Tuple[bool, str]:
        mod = self._active_mods.get(mod_id) or self.db.get_trainer_mod(mod_id)
        if not mod:
            return False, tr("services.mod_not_found")
        if mod.value_type in ("int8", "int16", "int32", "int64"):
            mod.target_value = str(int(round(float(value))))
        else:
            mod.target_value = str(value)
        self._active_mods[mod.id] = mod
        self.db.upsert_trainer_mod(mod)
        ok, msg = (True, tr("services.adjusted_mod", name=mod.name, value=mod.target_value))
        if self.mem.is_open:
            ok, msg = self._write_mod_value(mod)
        self.mod_updated.emit(mod.id)
        return ok, msg

    # ---------------- PROFILES ----------------
    def save_current_as_profile(self, game_id: str, name: str, is_default: bool = False) -> TrainerProfile:
        mods = self.db.list_trainer_mods(game_id)
        states = {m.id: {"enabled": m.enabled, "target_value": m.target_value} for m in mods}
        prof = TrainerProfile(
            id=new_id(),
            game_id=game_id,
            name=name.strip() or "Profile",
            mod_states_json=json.dumps(states, indent=2),
            is_default=is_default,
        )
        self.db.upsert_profile(prof)
        if is_default:
            g = self.db.get_game(game_id)
            if g:
                g.auto_apply_profile_id = prof.id
                self.db.upsert_game(g)
        logger.info("Saved profile '%s' for game %s", prof.name, game_id)
        return prof

    def apply_profile(self, profile_id: str) -> Tuple[bool, str]:
        prof = self.db.get_profile(profile_id)
        if not prof:
            return False, tr("services.profile_not_found")
        try:
            states = json.loads(prof.mod_states_json or "{}")
        except Exception as exc:
            return False, tr("services.profile_corrupt", error=exc)

        count = 0
        for mod_id, st in states.items():
            mod = self._active_mods.get(mod_id) or self.db.get_trainer_mod(mod_id)
            if not mod:
                continue
            mod.enabled = bool(st.get("enabled", False))
            if "target_value" in st:
                mod.target_value = str(st["target_value"])
            self.db.upsert_trainer_mod(mod)
            if self.active_game_id == mod.game_id:
                self._active_mods[mod.id] = mod
            if mod.enabled and self.mem.is_open:
                self._write_mod_value(mod)
            count += 1

        self._sync_freeze_timer()
        self.mods_changed.emit(prof.game_id)
        return True, tr("services.profile_applied", name=prof.name, count=count)

    # ---------------- JSON IMPORT / EXPORT ----------------
    def export_trainer_json(self, game_id: str, output_path: Path) -> int:
        game = self.db.get_game(game_id)
        mods = self.db.list_trainer_mods(game_id)
        payload = {
            "format": "vortex-trainer-v1",
            "game_title": game.title if game else "",
            "mods": [
                {
                    "name": m.name,
                    "category": m.category,
                    "mod_type": m.mod_type,
                    "value_type": m.value_type,
                    "address_expr": m.address_expr,
                    "target_value": m.target_value,
                    "min_value": m.min_value,
                    "max_value": m.max_value,
                    "step": m.step,
                    "hotkey": m.hotkey,
                    "description": m.description,
                    "playstyle": m.playstyle,
                    "pinned": m.pinned,
                }
                for m in mods
            ],
        }
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return len(mods)

    def import_trainer_json(self, game_id: str, input_path: Path) -> int:
        data = json.loads(input_path.read_text(encoding="utf-8"))
        # Compatible with both vortex-trainer-v1 and legacy sigil-trainer-v1
        items = data.get("mods", []) if isinstance(data, dict) else []
        count = 0
        for item in items:
            mod = TrainerMod(
                id=new_id(),
                game_id=game_id,
                name=str(item.get("name", "Imported Mod")),
                category=str(item.get("category", "General")),
                mod_type=str(item.get("mod_type", "toggle_freeze")),
                value_type=str(item.get("value_type", "int32")),
                address_expr=str(item.get("address_expr", "0x0")),
                target_value=str(item.get("target_value", "0")),
                min_value=float(item.get("min_value", 0.0)),
                max_value=float(item.get("max_value", 1000.0)),
                step=float(item.get("step", 1.0)),
                hotkey=str(item.get("hotkey", "")),
                enabled=False,
                description=str(item.get("description", "")),
                playstyle=str(item.get("playstyle", "assist")),
                pinned=bool(item.get("pinned", False)),
            )
            self.db.upsert_trainer_mod(mod)
            count += 1
        if self.active_game_id == game_id:
            self.reload_active_game()
        return count

    # ---------------- CHEAT ENGINE .CT IMPORT ----------------
    def import_cheat_table(self, game_id: str, ct_path: Path) -> int:
        """Parse Cheat Engine XML .CT table into native VORTEX TrainerMod entries."""
        tree = ET.parse(str(ct_path))
        root = tree.getroot()
        count = 0

        def _walk_entry(entry: ET.Element, category: str) -> None:
            nonlocal count
            desc_el = entry.find("Description")
            desc = (desc_el.text or "").strip().strip('"') if desc_el is not None else "Unnamed"
            addr_el = entry.find("Address")
            vtype_el = entry.find("VariableType")

            # Nested group header
            sub_entries = entry.find("CheatEntries")
            if addr_el is not None and (addr_el.text or "").strip():
                raw_addr = (addr_el.text or "").strip().replace('"', "")
                if not raw_addr.startswith("0x") and "+" not in raw_addr:
                    try:
                        int(raw_addr, 16)
                        raw_addr = "0x" + raw_addr.upper()
                    except ValueError:
                        pass

                # Cheat Engine stores pointer offsets bottom-to-top!
                offsets_el = entry.find("Offsets")
                if offsets_el is not None:
                    raw_offs = [(o.text or "").strip() for o in offsets_el.findall("Offset") if (o.text or "").strip()]
                    if raw_offs:
                        raw_offs.reverse()
                        norm_offs = [o if o.lower().startswith("0x") else f"0x{o.upper()}" for o in raw_offs]
                        raw_addr = f"{raw_addr} -> {', '.join(norm_offs)}"

                ce_vt = (vtype_el.text or "4 Bytes").strip().lower() if vtype_el is not None else "4 bytes"
                vt = _CE_TYPE_MAP.get(ce_vt, "int32")

                mod = TrainerMod(
                    id=new_id(),
                    game_id=game_id,
                    name=desc,
                    category=category,
                    mod_type="toggle_freeze",
                    value_type=vt,
                    address_expr=raw_addr,
                    target_value="0" if vt != "bytes" else "90",
                    min_value=0.0,
                    max_value=9999.0,
                    step=1.0,
                    enabled=False,
                    description=f"Imported from {ct_path.name}",
                )
                self.db.upsert_trainer_mod(mod)
                count += 1

            if sub_entries is not None:
                next_cat = desc if addr_el is None else category
                for child in sub_entries.findall("CheatEntry"):
                    _walk_entry(child, next_cat)

        top = root.find("CheatEntries")
        if top is not None:
            for entry in top.findall("CheatEntry"):
                _walk_entry(entry, "Imported")

        if self.active_game_id == game_id:
            self.reload_active_game()
        logger.info("Imported %d entries from %s", count, ct_path.name)
        return count

    def shutdown(self) -> None:
        self._freeze_timer.stop()
        self.mem.close()
