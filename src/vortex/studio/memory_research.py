"""MemoryResearchService: 5-state discovery lifecycle, read-only observation & explicit validation."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.models import Game, MemoryDiscovery
from ..core.safety import SafetyGuard
from ..win32.memory import ProcessMemory, format_value

DISCOVERY_STATES = ("candidate", "observed", "verified", "stale", "rejected")


def _load_evidence(disc: MemoryDiscovery) -> Dict[str, Any]:
    try:
        data = json.loads(disc.evidence_json or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _append_history(ev: Dict[str, Any], event: str, detail: str) -> None:
    hist = ev.get("validation_history")
    if not isinstance(hist, list):
        hist = []
    hist.append({"event": event, "detail": detail, "timestamp": now_iso()})
    ev["validation_history"] = hist[-25:]


class MemoryResearchService:
    """Manages candidate memory discoveries safely (read-only by default, explicit write opt-in)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def record_discovery(
        self,
        game: Game,
        label: str,
        address_expr: str,
        value_type: str = "int32",
        target_value: str = "100",
        *,
        category: str = "Player",
        playstyle: str = "assist",
        control_type: str = "toggle",
        min_value: float = 0.0,
        max_value: float = 1000.0,
        step: float = 1.0,
        build_version: str = "",
        build_hash: str = "",
        notes: str = "",
    ) -> MemoryDiscovery:
        inst = self.db.get_game_installation(game.id)
        ev: Dict[str, Any] = {"notes": notes, "source": "memory_research", "validation_history": []}
        _append_history(ev, "recorded", f"Candidate recorded at {address_expr}")
        disc = MemoryDiscovery(
            id=new_id(),
            game_id=game.id,
            label=label.strip() or "Unnamed Discovery",
            category=category,
            playstyle=playstyle,
            control_type=control_type,
            value_type=value_type,
            address_expr=address_expr.strip(),
            original_value="",
            target_value=str(target_value),
            min_value=float(min_value),
            max_value=float(max_value),
            step=float(step),
            validation_state="candidate",
            evidence_json=json.dumps(ev, ensure_ascii=False),
            build_version=build_version or ((inst.file_version or inst.product_version) if inst else ""),
            build_hash=(build_hash or (inst.exe_sha256 if inst else "")).lower(),
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        self.db.upsert_memory_discovery(disc)
        return disc

    @staticmethod
    def compare_snapshots(
        before: Dict[int, float | int],
        after: Dict[int, float | int],
        mode: str = "changed",
        target: Optional[float | int] = None,
    ) -> List[int]:
        """Compare two {address: value} snapshots and return matching candidate addresses."""
        m = (mode or "changed").lower()
        hits: List[int] = []
        for addr, cur in after.items():
            if addr not in before:
                continue
            prev = before[addr]
            if m == "changed" and cur != prev:
                hits.append(addr)
            elif m == "unchanged" and cur == prev:
                hits.append(addr)
            elif m == "increased" and cur > prev:
                hits.append(addr)
            elif m == "decreased" and cur < prev:
                hits.append(addr)
            elif m == "exact" and target is not None and cur == target:
                hits.append(addr)
        return hits

    def group_discoveries(self, game_id: str) -> Dict[str, Dict[str, List[MemoryDiscovery]]]:
        """Group discoveries by category and validation_state for structured studio inspection."""
        by_cat: Dict[str, List[MemoryDiscovery]] = {}
        by_state: Dict[str, List[MemoryDiscovery]] = {s: [] for s in DISCOVERY_STATES}
        for d in self.db.list_memory_discoveries(game_id):
            by_cat.setdefault(d.category or "Player", []).append(d)
            by_state.setdefault(d.validation_state, []).append(d)
        return {"by_category": by_cat, "by_state": by_state}

    def observe_discovery(
        self,
        discovery_id: str,
        mem: ProcessMemory,
    ) -> Tuple[bool, str, Optional[MemoryDiscovery]]:
        """Read-only observation: resolves and reads live value WITHOUT modifying process memory."""
        disc = self.db.get_memory_discovery(discovery_id)
        if not disc:
            return False, "Discovery not found.", None
        if not mem.is_open:
            return False, "No process attached for read-only observation.", disc

        safe, safe_msg = SafetyGuard.check_process(mem.exe_name, mem.pid)
        if not safe:
            ev = _load_evidence(disc)
            ev["error"] = safe_msg
            _append_history(ev, "blocked", safe_msg)
            disc.validation_state = "rejected"
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, safe_msg, disc

        addr = mem.resolve_address(disc.address_expr)
        if not addr:
            ev = _load_evidence(disc)
            _append_history(ev, "observe_failed", f"Unresolved {disc.address_expr}")
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, f"Could not resolve address '{disc.address_expr}'.", disc

        cur = mem.read_value(addr, disc.value_type)
        if cur is None:
            ev = _load_evidence(disc)
            _append_history(ev, "observe_failed", f"Read failed at 0x{addr:X}")
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, f"Failed reading memory at 0x{addr:X}.", disc

        val_str = format_value(disc.value_type, cur)
        ev = _load_evidence(disc)
        ev.update(
            {
                "resolved_addr": f"0x{addr:X}",
                "pid": mem.pid,
                "exe_name": mem.exe_name,
                "observed_value": val_str,
                "observed_at": now_iso(),
            }
        )
        _append_history(ev, "observed", f"Read-only value={val_str} at 0x{addr:X}")
        disc.original_value = disc.original_value or val_str
        # Never downgrade an already verified discovery just from passive reading
        if disc.validation_state in ("candidate", "stale"):
            disc.validation_state = "observed"
        disc.evidence_json = json.dumps(ev, ensure_ascii=False)
        self.db.upsert_memory_discovery(disc)
        return True, f"Observed '{disc.label}' = {val_str} at 0x{addr:X} (read-only).", disc

    def validate_discovery(
        self,
        discovery_id: str,
        mem: ProcessMemory,
        *,
        probe_value: Optional[str] = None,
        allow_write: bool = False,
    ) -> Tuple[bool, str, Optional[MemoryDiscovery]]:
        """Validate a discovery. Safe read-only by default (`allow_write=False`).

        Only when `allow_write=True` is explicitly passed will it run write-verify-restore.
        """
        if not allow_write:
            return self.observe_discovery(discovery_id, mem)

        disc = self.db.get_memory_discovery(discovery_id)
        if not disc:
            return False, "Discovery not found.", None
        if not mem.is_open:
            return False, "No process attached for live validation.", disc

        safe, safe_msg = SafetyGuard.check_process(mem.exe_name, mem.pid)
        if not safe:
            ev = _load_evidence(disc)
            ev["error"] = safe_msg
            _append_history(ev, "blocked", safe_msg)
            disc.validation_state = "rejected"
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, safe_msg, disc

        addr = mem.resolve_address(disc.address_expr)
        if not addr:
            ev = _load_evidence(disc)
            _append_history(ev, "rejected", f"Unresolved {disc.address_expr}")
            disc.validation_state = "rejected"
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, f"Could not resolve address '{disc.address_expr}'.", disc

        orig = mem.read_value(addr, disc.value_type)
        if orig is None:
            ev = _load_evidence(disc)
            _append_history(ev, "rejected", f"Failed read at 0x{addr:X}")
            disc.validation_state = "rejected"
            disc.evidence_json = json.dumps(ev, ensure_ascii=False)
            self.db.upsert_memory_discovery(disc)
            return False, f"Failed reading memory at 0x{addr:X}.", disc

        orig_str = format_value(disc.value_type, orig)
        if probe_value is not None:
            probe_str = str(probe_value)
        elif disc.value_type in ("float", "double"):
            probe_str = str(round(float(orig) + 1.0, 2))
        else:
            probe_str = str(int(orig) + 1)

        wrote = mem.write_value(addr, disc.value_type, probe_str)
        read_after_write = mem.read_value(addr, disc.value_type) if wrote else None
        restored = mem.write_value(addr, disc.value_type, orig_str)
        read_after_restore = mem.read_value(addr, disc.value_type) if restored else None

        after_write_str = format_value(disc.value_type, read_after_write) if read_after_write is not None else ""
        after_restore_str = format_value(disc.value_type, read_after_restore) if read_after_restore is not None else ""

        write_verified = wrote and (read_after_write is not None) and (after_write_str != orig_str)
        restore_verified = restored and (read_after_restore is not None) and (after_restore_str == orig_str)

        ev = _load_evidence(disc)
        ev.update(
            {
                "resolved_addr": f"0x{addr:X}",
                "pid": mem.pid,
                "exe_name": mem.exe_name,
                "original_value": orig_str,
                "probe_value": probe_str,
                "after_write": after_write_str,
                "after_restore": after_restore_str,
                "write_verified": write_verified,
                "restore_verified": restore_verified,
                "checked_at": now_iso(),
            }
        )
        ok = write_verified and restore_verified
        _append_history(
            ev,
            "verified" if ok else "rejected",
            f"orig={orig_str}, probe={probe_str}, after_write={after_write_str}, restored={after_restore_str}",
        )
        disc.original_value = orig_str
        disc.evidence_json = json.dumps(ev, ensure_ascii=False)
        disc.validation_state = "verified" if ok else "rejected"
        self.db.upsert_memory_discovery(disc)

        if ok:
            return True, f"Verified '{disc.label}' at 0x{addr:X} (orig={orig_str}, restored={after_restore_str}).", disc
        return False, f"Validation failed for '{disc.label}' (write_ok={write_verified}, restore_ok={restore_verified}).", disc

    def mark_stale(self, discovery_id: str, reason: str = "Marked stale manually") -> bool:
        disc = self.db.get_memory_discovery(discovery_id)
        if not disc:
            return False
        ev = _load_evidence(disc)
        ev["stale_reason"] = reason
        ev["stale_at"] = now_iso()
        _append_history(ev, "stale", reason)
        disc.validation_state = "stale"
        disc.evidence_json = json.dumps(ev, ensure_ascii=False)
        self.db.upsert_memory_discovery(disc)
        return True

    def invalidate_on_build_change(self, game_id: str, build_version: str, build_hash: str) -> int:
        bh = (build_hash or "").lower()
        count = 0
        for d in self.db.list_memory_discoveries(game_id):
            if d.validation_state not in ("verified", "observed"):
                continue
            ver_changed = bool(build_version and d.build_version and d.build_version != build_version)
            hash_changed = bool(bh and d.build_hash and d.build_hash != bh)
            if ver_changed or hash_changed:
                self.mark_stale(
                    d.id,
                    reason=f"Build changed ({d.build_version}->{build_version}, {d.build_hash[:8]}->{bh[:8]})",
                )
                count += 1
        return count

    def revalidate_stale_discoveries(
        self,
        game_id: str,
        mem: ProcessMemory,
        *,
        allow_write: bool = False,
    ) -> Tuple[int, int]:
        """Re-check stale discoveries after a game update; return (checked, passed)."""
        checked = 0
        passed = 0
        for d in self.db.list_memory_discoveries(game_id):
            if d.validation_state != "stale":
                continue
            checked += 1
            ok, _msg, _ = self.validate_discovery(d.id, mem, allow_write=allow_write)
            if ok:
                passed += 1
        return checked, passed
