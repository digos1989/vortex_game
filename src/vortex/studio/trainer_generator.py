"""TrainerGenerator: compiles strictly verified MemoryDiscoveries into signed v2 trainer packages."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional, Tuple

from ..core.config import get_data_dir
from ..core.crypto import TrustKeyStore
from ..core.database import Database, now_iso
from ..core.models import Game, MemoryDiscovery, TrainerPackageDef
from ..services.catalog_manager import CatalogManager
from ..services.package_validator import compute_package_sha256, validate_package


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s or "item"


def _has_real_evidence(disc: MemoryDiscovery) -> bool:
    try:
        ev = json.loads(disc.evidence_json or "{}")
        return bool(ev.get("write_verified") and ev.get("restore_verified"))
    except Exception:
        return False


class TrainerGenerator:
    """Produces SHA-256 + local Ed25519-signed vortex-trainer-pkg-v2 strictly from verified discoveries."""

    def __init__(
        self,
        db: Database,
        catalog_mgr: CatalogManager,
        keystore: TrustKeyStore,
        output_dir: Optional[Path] = None,
    ) -> None:
        self.db = db
        self.catalog_mgr = catalog_mgr
        self.keystore = keystore
        self.output_dir = output_dir or (get_data_dir() / "generated_trainers")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_from_discoveries(
        self,
        game: Game,
        discoveries: List[MemoryDiscovery],
        *,
        package_name: str = "",
        creator: str = "VORTEX Engineering Studio",
        trainer_version: str = "1.0.0",
        sign_package: bool = True,
        publish_to_catalog: bool = True,
    ) -> Tuple[bool, str, Optional[TrainerPackageDef], Optional[Path]]:
        # Strictly reject candidate, observed, stale, rejected, zero-address, or evidence-free entries
        verified = [
            d for d in discoveries
            if d.game_id == game.id
            and d.validation_state == "verified"
            and d.address_expr.strip()
            and d.address_expr.strip() != "0x0"
            and _has_real_evidence(d)
        ]
        if not verified:
            return (
                False,
                "Refused: no live-verified memory discoveries with write/restore evidence found for this game.",
                None,
                None,
            )

        inst = self.db.get_game_installation(game.id)
        detected_ver = (inst.file_version or inst.product_version) if inst else ""
        detected_hash = (inst.exe_sha256 or "").lower() if inst else ""
        engine_type = inst.engine_type if inst else ""

        compat_versions: List[str] = []
        compat_hashes: List[str] = []
        if detected_ver:
            compat_versions.append(detected_ver)
        if detected_hash:
            compat_hashes.append(detected_hash)
        for d in verified:
            if d.build_version and d.build_version not in compat_versions:
                compat_versions.append(d.build_version)
            if d.build_hash and d.build_hash.lower() not in compat_hashes:
                compat_hashes.append(d.build_hash.lower())

        exe_names: List[str] = []
        if game.exe_path:
            exe_names.append(Path(game.exe_path).name)
        elif inst and inst.exe_path:
            exe_names.append(Path(inst.exe_path).name)

        game_match: dict = {
            "steam_appid": game.platform_id if game.platform.lower() == "steam" else "",
            "epic_id": game.platform_id if game.platform.lower() == "epic" else "",
            "gog_id": game.platform_id if game.platform.lower() == "gog" else "",
            "ubisoft_id": game.platform_id if game.platform.lower() == "ubisoft" else "",
            "exe_names": exe_names,
            "title_aliases": [game.title],
        }

        options = []
        for idx, d in enumerate(verified, start=1):
            ev = json.loads(d.evidence_json or "{}")
            options.append(
                {
                    "id": f"opt_{_slug(d.label)}_{idx}",
                    "name": d.label,
                    "description": f"Live-verified memory discovery ({d.value_type} @ {d.address_expr}).",
                    "category": d.category or "Player",
                    "playstyle": d.playstyle or "assist",
                    "control_type": d.control_type or "toggle",
                    "value_type": d.value_type or "int32",
                    "address_expr": d.address_expr,
                    "target_value": str(d.target_value),
                    "min_value": float(d.min_value),
                    "max_value": float(d.max_value),
                    "step": float(d.step),
                    "hotkey": f"Num{idx}" if idx <= 9 else "",
                    "pinned": idx <= 2,
                    "source_discovery_id": d.id,
                    "initial_state": "off",
                    "deactivation_behavior": "restore_original",
                    "validation_rules": {
                        "min": float(d.min_value),
                        "max": float(d.max_value),
                        "build_version": d.build_version,
                        "build_hash": d.build_hash,
                        "write_verified": bool(ev.get("write_verified")),
                        "restore_verified": bool(ev.get("restore_verified")),
                    },
                }
            )

        pkg_id = f"studio_{_slug(game.title)}_{game.id[:6]}"
        raw = {
            "id": pkg_id,
            "schema_version": "2.0",
            "game_title": game.title,
            "game_match": game_match,
            "name": package_name.strip() or f"{game.title} — Studio Verified Pack",
            "creator": creator,
            "trainer_version": trainer_version,
            "updated_at": now_iso()[:10],
            "engine_type": engine_type,
            "platforms": [game.platform or "Custom"],
            "compatible_versions": compat_versions,
            "compatible_hashes": compat_hashes,
            "requirements": ["Generated from live-verified single-player discoveries"],
            "startup_notes": "Validated via write-verify-restore in VORTEX Engineering Studio.",
            "shutdown_notes": "Original memory values are restored automatically when deactivated or detached.",
            "changelog": [
                {
                    "version": trainer_version,
                    "date": now_iso()[:10],
                    "notes": f"Generated {len(options)} verified option(s).",
                }
            ],
            "options": options,
            "deprecated": False,
            "deprecation_reason": "",
        }
        raw["integrity_sha256"] = compute_package_sha256(raw)

        if sign_package:
            canonical = json.dumps(
                {k: v for k, v in raw.items() if k not in {"integrity_sha256", "signature", "trust_level", "source_id"}},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            raw["signature"] = self.keystore.sign_canonical_bytes(canonical)

        ok, pkg, errs = validate_package(
            raw,
            source_id="studio_generated",
            require_hash=True,
            trusted_keys=self.keystore.get_key_records(),
            require_signature=sign_package,
        )
        if not ok or not pkg:
            return False, f"Generated package failed validation: {'; '.join(errs)}", None, None

        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.output_dir / f"{pkg_id}_v{trainer_version}.json"
        out_path.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")

        if publish_to_catalog:
            pub_ok, _pub_pkg, pub_msg = self.catalog_mgr.register_generated_package(raw, source_id="studio_generated")
            if not pub_ok:
                return False, f"Saved to {out_path.name}, but catalog publish failed: {pub_msg}", pkg, out_path

        return (
            True,
            f"Generated {'locally signed ' if sign_package else ''}trainer '{pkg.name}' v{trainer_version} ({len(options)} options, trust={pkg.trust_level}).",
            pkg,
            out_path,
        )
