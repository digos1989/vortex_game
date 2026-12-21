"""Strict validator and canonical integrity verifier for VORTEX v2 trainer packages."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

from ..core.crypto import parse_signature_detailed, verify_bytes
from ..core.models import TrainerOptionDef, TrainerPackageDef, TrustedKey

SUPPORTED_SCHEMA_VERSIONS = {"2.0"}
VALID_CONTROL_TYPES = {"toggle", "numeric", "multiplier", "quantity", "choice", "action"}
VALID_VALUE_TYPES = {"int8", "int16", "int32", "int64", "float", "double", "bytes"}
VALID_PLAYSTYLES = {"assist", "easier", "sandbox"}
FORBIDDEN_KEYS = {
    "exec",
    "script",
    "code",
    "eval",
    "dll",
    "shellcode",
    "auto_inject",
    "payload_b64",
    "command",
    "subprocess",
}
_INTEGRITY_STRIP_FIELDS = {"integrity_sha256", "signature", "trust_level", "source_id"}


def _canonical_bytes(payload: Dict[str, Any]) -> bytes:
    cleaned = {k: v for k, v in payload.items() if k not in _INTEGRITY_STRIP_FIELDS}
    return json.dumps(cleaned, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compute_package_sha256(payload: Dict[str, Any]) -> str:
    """Compute canonical SHA-256 integrity hash for a trainer package dictionary."""
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _find_forbidden_key(obj: Any, path: str = "") -> Optional[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            cur = f"{path}.{k}" if path else str(k)
            if kl in FORBIDDEN_KEYS:
                return cur
            hit = _find_forbidden_key(v, cur)
            if hit:
                return hit
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hit = _find_forbidden_key(item, f"{path}[{idx}]")
            if hit:
                return hit
    return None


def validate_package(
    raw: Any,
    *,
    source_id: str = "official_local",
    require_hash: bool = True,
    trusted_keys: Optional[Dict[str, str]] = None,
    require_signature: bool = False,
) -> Tuple[bool, Optional[TrainerPackageDef], List[str]]:
    """Validate a raw trainer package dict and return (ok, TrainerPackageDef | None, errors)."""
    errors: List[str] = []
    if not isinstance(raw, dict):
        return False, None, ["Package root must be a JSON object."]

    forbidden = _find_forbidden_key(raw)
    if forbidden:
        return False, None, [f"Forbidden executable/script field rejected: '{forbidden}'."]

    schema_version = str(raw.get("schema_version", "")).strip()
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        errors.append(f"Unsupported schema_version '{schema_version}' (expected '2.0').")

    pkg_id = str(raw.get("id", "")).strip()
    if not pkg_id:
        errors.append("Missing required field 'id'.")

    game_title = str(raw.get("game_title", "")).strip()
    if not game_title:
        errors.append("Missing required field 'game_title'.")

    name = str(raw.get("name", "")).strip()
    if not name:
        errors.append("Missing required field 'name'.")

    creator = str(raw.get("creator", "")).strip()
    if not creator:
        errors.append("Missing required field 'creator'.")

    trainer_version = str(raw.get("trainer_version", "")).strip()
    if not trainer_version:
        errors.append("Missing required field 'trainer_version'.")

    game_match = raw.get("game_match")
    if not isinstance(game_match, dict):
        errors.append("Field 'game_match' must be an object.")
        game_match = {}

    raw_options = raw.get("options")
    if not isinstance(raw_options, list) or not raw_options:
        errors.append("Field 'options' must be a non-empty list.")
        raw_options = []

    options: List[TrainerOptionDef] = []
    seen_opt_ids: set[str] = set()
    for idx, opt in enumerate(raw_options):
        if not isinstance(opt, dict):
            errors.append(f"options[{idx}] must be an object.")
            continue
        oid = str(opt.get("id", "")).strip()
        if not oid:
            errors.append(f"options[{idx}] missing required 'id'.")
            continue
        if oid in seen_opt_ids:
            errors.append(f"Duplicate option id '{oid}'.")
            continue
        seen_opt_ids.add(oid)

        oname = str(opt.get("name", "")).strip()
        if not oname:
            errors.append(f"options[{idx}] ('{oid}') missing required 'name'.")
            continue

        ctype = str(opt.get("control_type", "toggle")).strip().lower()
        if ctype not in VALID_CONTROL_TYPES:
            errors.append(f"options[{idx}] ('{oid}') invalid control_type '{ctype}'.")
            continue

        vtype = str(opt.get("value_type", "int32")).strip().lower()
        if vtype not in VALID_VALUE_TYPES:
            errors.append(f"options[{idx}] ('{oid}') invalid value_type '{vtype}'.")
            continue

        playstyle = str(opt.get("playstyle", "assist")).strip().lower()
        if playstyle not in VALID_PLAYSTYLES:
            playstyle = "assist"

        choices_raw = opt.get("choices", [])
        choices: List[Dict[str, str]] = []
        if ctype == "choice":
            if not isinstance(choices_raw, list) or not choices_raw:
                errors.append(f"options[{idx}] ('{oid}') with control_type 'choice' requires non-empty 'choices'.")
                continue
            for c in choices_raw:
                if isinstance(c, dict) and "label" in c and "value" in c:
                    choices.append({"label": str(c["label"]), "value": str(c["value"])})
                else:
                    errors.append(f"options[{idx}] ('{oid}') choice entries must have 'label' and 'value'.")
        elif isinstance(choices_raw, list):
            for c in choices_raw:
                if isinstance(c, dict) and "label" in c and "value" in c:
                    choices.append({"label": str(c["label"]), "value": str(c["value"])})

        try:
            min_val = float(opt.get("min_value", 0.0))
            max_val = float(opt.get("max_value", 1000.0))
            step_val = float(opt.get("step", 1.0))
        except (TypeError, ValueError):
            errors.append(f"options[{idx}] ('{oid}') numeric range fields must be numbers.")
            continue

        if step_val <= 0:
            step_val = 1.0

        options.append(
            TrainerOptionDef(
                id=oid,
                name=oname,
                description=str(opt.get("description", "")),
                category=str(opt.get("category", "Player")),
                playstyle=playstyle,
                control_type=ctype,
                value_type=vtype,
                address_expr=str(opt.get("address_expr", "0x0")),
                target_value=str(opt.get("target_value", "0")),
                min_value=min_val,
                max_value=max_val,
                step=step_val,
                choices=choices,
                hotkey=str(opt.get("hotkey", "")),
                pinned=bool(opt.get("pinned", False)),
                dependencies=[str(d) for d in opt.get("dependencies", []) if isinstance(d, str)],
            )
        )

    expected_hash = str(raw.get("integrity_sha256", "")).strip().lower()
    canonical = _canonical_bytes(raw)
    computed_hash = hashlib.sha256(canonical).hexdigest()
    sig_str = str(raw.get("signature", "")).strip()
    trust_level = "unverified_creator"

    if expected_hash:
        if expected_hash != computed_hash:
            errors.append(
                f"Integrity SHA-256 mismatch (expected {expected_hash[:12]}..., got {computed_hash[:12]}...)."
            )
            trust_level = "rejected"
        else:
            if source_id in ("official_local", "official_bundled"):
                trust_level = "local_verified"
            else:
                trust_level = "unverified_creator"
    elif require_hash:
        errors.append("Missing required 'integrity_sha256' hash.")
        trust_level = "rejected"

    # Cryptographic authenticity verification (RFC 8032 Ed25519 via cryptography)
    if sig_str:
        alg, sig_key_id, sig_raw = parse_signature_detailed(sig_str)
        if alg != "ed25519":
            errors.append(f"Incompatible signature algorithm '{alg or 'unknown'}' (expected 'ed25519').")
            trust_level = "rejected"
        elif not sig_key_id or sig_raw is None or len(sig_raw) != 64:
            errors.append("Malformed signature format (expected 'ed25519:<key_id>:<128-hex-sig>').")
            trust_level = "rejected"
        elif trusted_keys is not None:
            key_entry = trusted_keys.get(sig_key_id)
            if key_entry is None:
                if require_signature:
                    errors.append(f"Unknown or untrusted signing key '{sig_key_id}'.")
                    trust_level = "rejected"
                else:
                    trust_level = "unverified_creator"
            else:
                if isinstance(key_entry, TrustedKey):
                    pub_hex = key_entry.public_key_hex
                    key_origin = key_entry.origin
                    is_revoked = bool(key_entry.revoked or not key_entry.enabled)
                    rev_reason = key_entry.revoked_reason
                else:
                    # Legacy {key_id: pub_hex} map never grants 'official_signed'
                    pub_hex = str(key_entry)
                    key_origin = "local_studio"
                    is_revoked = False
                    rev_reason = ""

                if is_revoked:
                    errors.append(f"Signing key '{sig_key_id}' is revoked ({rev_reason or 'disabled'}).")
                    trust_level = "rejected"
                else:
                    try:
                        pub_bytes = bytes.fromhex(pub_hex)
                        if verify_bytes(pub_bytes, canonical, sig_raw):
                            if trust_level != "rejected":
                                # Strict trust tier separation: ONLY embedded official keys yield official_signed
                                trust_level = "official_signed" if key_origin == "official" else "local_signed"
                        else:
                            errors.append(f"Invalid Ed25519 signature for key '{sig_key_id}'.")
                            trust_level = "rejected"
                    except ValueError:
                        errors.append(f"Corrupt trusted public key for '{sig_key_id}'.")
                        trust_level = "rejected"
    elif require_signature:
        errors.append("Missing required Ed25519 digital signature.")
        trust_level = "rejected"

    if errors:
        return False, None, errors

    pkg = TrainerPackageDef(
        id=pkg_id,
        schema_version=schema_version,
        game_title=game_title,
        game_match=dict(game_match),
        name=name,
        creator=creator,
        trainer_version=trainer_version,
        updated_at=str(raw.get("updated_at", "")),
        platforms=[str(p) for p in raw.get("platforms", []) if isinstance(p, str)],
        compatible_versions=[str(v) for v in raw.get("compatible_versions", []) if isinstance(v, str)],
        compatible_hashes=[str(h).lower() for h in raw.get("compatible_hashes", []) if isinstance(h, str)],
        requirements=[str(r) for r in raw.get("requirements", []) if isinstance(r, str)],
        startup_notes=str(raw.get("startup_notes", "")),
        shutdown_notes=str(raw.get("shutdown_notes", "")),
        changelog=[
            {"version": str(c.get("version", "")), "date": str(c.get("date", "")), "notes": str(c.get("notes", ""))}
            for c in raw.get("changelog", [])
            if isinstance(c, dict)
        ],
        options=options,
        integrity_sha256=expected_hash or computed_hash,
        signature=str(raw.get("signature", "")),
        source_id=source_id,
        deprecated=bool(raw.get("deprecated", False)),
        deprecation_reason=str(raw.get("deprecation_reason", "")),
        trust_level=trust_level,
    )
    return True, pkg, []


def package_to_dict(pkg: TrainerPackageDef) -> Dict[str, Any]:
    """Serialize a TrainerPackageDef cleanly for JSON storage."""
    return asdict(pkg)


def option_control_to_mod_type(control_type: str) -> str:
    """Map v2 option control_type to legacy TrainerMod.mod_type for engine compatibility."""
    ct = (control_type or "toggle").lower()
    if ct in ("numeric", "multiplier", "quantity", "choice"):
        return "precision_slider"
    if ct == "action":
        return "set_value"
    return "toggle_freeze"
