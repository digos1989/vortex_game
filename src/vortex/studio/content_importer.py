"""ContentImportInspector: hardened read-only security, license & format auditor for external imports."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

from ..core.crypto import TrustKeyStore
from ..core.database import Database, new_id, now_iso
from ..core.models import Game, ImportAuditRecord
from ..services.catalog_manager import CatalogManager
from ..services.mod_manager import ModManager
from ..services.package_validator import FORBIDDEN_KEYS, validate_package
from ..services.trainer_engine import TrainerEngine
from ..win32.pe_info import compute_file_sha256

_BLOCKED_EXEC_EXTS = {".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".sys"}
MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 250 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024
MAX_ZIP_RATIO = 100.0
MAX_ZIP_ENTRIES = 5000


def _detect_license_text(text: str) -> str:
    low = text.lower()
    for label, token in (
        ("MIT License", "mit license"),
        ("Apache-2.0", "apache license"),
        ("GPL-3.0", "gnu general public license"),
        ("BSD", "redistribution and use in source"),
        ("CC-BY", "creative commons"),
    ):
        if token in low:
            return label
    if "license" in low or "copyright" in low:
        return "Custom License Notice"
    return ""


class ContentImportInspector:
    """Safely inspects external content read-only (never executes) with strict abuse limits."""

    def __init__(self, db: Database, keystore: Optional[TrustKeyStore] = None) -> None:
        self.db = db
        self.keystore = keystore

    def inspect_file(self, file_path: Path, *, game_id: str = "", origin: str = "external_local") -> ImportAuditRecord:
        p = Path(file_path)
        findings: List[str] = []
        detected_format = "unknown"
        license_det = ""
        attribution = ""
        risk = "medium"

        if not p.is_file():
            rec = ImportAuditRecord(
                id=new_id(),
                game_id=game_id,
                source_path=str(p),
                file_name=p.name,
                detected_format="missing",
                risk_level="blocked",
                findings_json=json.dumps(["File does not exist."]),
                status="rejected",
                audited_at=now_iso(),
            )
            self.db.upsert_import_audit(rec)
            return rec

        size = p.stat().st_size
        ext = p.suffix.lower()
        sha = compute_file_sha256(p) if size <= MAX_ZIP_BYTES else ""

        if ext in _BLOCKED_EXEC_EXTS:
            detected_format = "binary"
            risk = "blocked"
            findings.append(f"Blocked executable/binary extension '{ext}'. Never executed automatically.")
        elif ext == ".json":
            if size > MAX_JSON_BYTES:
                detected_format = "oversized"
                risk = "blocked"
                findings.append(f"JSON exceeds max size limit ({MAX_JSON_BYTES // (1024 * 1024)} MB).")
            else:
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and str(raw.get("schema_version", "")) == "2.0":
                        detected_format = "vortex_pkg_v2"
                        attribution = str(raw.get("creator", ""))
                        if raw.get("trust_level") == "official_signed":
                            findings.append("Notice: embedded 'trust_level' metadata is ignored and recomputed cryptographically.")
                        tkeys = self.keystore.get_key_records() if self.keystore else None
                        ok, pkg, errs = validate_package(
                            raw, source_id="external_import", require_hash=True, trusted_keys=tkeys
                        )
                        if ok and pkg:
                            risk = "low" if pkg.trust_level in ("official_signed", "local_signed") else "medium"
                            findings.append(f"Valid v2 trainer package (trust_level={pkg.trust_level}).")
                        else:
                            risk = "blocked"
                            findings.extend(errs)
                    elif isinstance(raw, dict) and "mods" in raw:
                        detected_format = "trainer_json_v1"
                        bad = [k for k in FORBIDDEN_KEYS if k in json.dumps(raw).lower()]
                        if bad:
                            risk = "high"
                            findings.append(f"Suspicious tokens present: {', '.join(bad)}")
                        else:
                            risk = "medium"
                            findings.append("Legacy trainer JSON v1 definition (unsigned).")
                    else:
                        detected_format = "config_file"
                        risk = "low"
                        findings.append("Generic JSON configuration file.")
                except Exception as exc:
                    detected_format = "unknown"
                    risk = "blocked"
                    findings.append(f"Malformed JSON: {exc}")
        elif ext == ".ct":
            if size > MAX_JSON_BYTES:
                risk = "blocked"
                findings.append("Cheat Table exceeds size safety limit.")
            else:
                detected_format = "cheat_table"
                text = p.read_text(encoding="utf-8", errors="ignore")
                if "<LuaScript>" in text or "AutoAssembler" in text:
                    risk = "high"
                    findings.append("Contains Lua/AutoAssembler script blocks (ignored by native .CT parser).")
                else:
                    risk = "medium"
                    findings.append("XML Cheat Table (address entries only, scripts not executed).")
        elif ext == ".zip":
            detected_format = "zip_mod"
            if size > MAX_ZIP_BYTES:
                risk = "blocked"
                findings.append(f"ZIP exceeds max compressed size ({MAX_ZIP_BYTES // (1024 * 1024)} MB).")
            else:
                try:
                    with zipfile.ZipFile(p, "r") as zf:
                        infos = zf.infolist()
                        if len(infos) > MAX_ZIP_ENTRIES:
                            risk = "blocked"
                            findings.append(f"ZIP exceeds max entry count ({MAX_ZIP_ENTRIES}).")
                        total_uncomp = sum(i.file_size for i in infos)
                        total_comp = max(1, sum(i.compress_size for i in infos))
                        if total_uncomp > MAX_ZIP_UNCOMPRESSED:
                            risk = "blocked"
                            findings.append("ZIP bomb protection: uncompressed size exceeds 500 MB limit.")
                        if (total_uncomp / total_comp) > MAX_ZIP_RATIO:
                            risk = "blocked"
                            findings.append(f"ZIP bomb protection: expansion ratio ({total_uncomp / total_comp:.1f}x) exceeds {MAX_ZIP_RATIO}x.")

                        execs: List[str] = []
                        for info in infos:
                            raw_name = info.filename
                            norm = raw_name.replace("\\", "/")
                            if norm.startswith("/") or ":" in raw_name or ".." in Path(norm).parts:
                                risk = "blocked"
                                findings.append(f"Zip-slip traversal path blocked: {raw_name}")
                            mode = (info.external_attr >> 16) & 0o170000
                            if mode == 0o120000:
                                risk = "blocked"
                                findings.append(f"Symlink blocked inside ZIP: {raw_name}")
                            if Path(norm).suffix.lower() in _BLOCKED_EXEC_EXTS:
                                execs.append(norm)
                            nl = Path(norm).name.lower()
                            if nl in ("license", "license.txt", "license.md"):
                                txt = zf.read(info).decode("utf-8", errors="ignore")[:4000]
                                license_det = _detect_license_text(txt)
                                attribution = txt.splitlines()[0][:120] if txt.splitlines() else ""
                            elif nl in ("readme.md", "readme.txt") and not license_det:
                                txt = zf.read(info).decode("utf-8", errors="ignore")[:4000]
                                license_det = _detect_license_text(txt)

                        if execs:
                            risk = "high" if risk != "blocked" else "blocked"
                            findings.append(f"Contains native binaries/scripts: {', '.join(execs[:5])}")
                        if risk != "blocked" and not execs:
                            risk = "low"
                            findings.append(f"Safe archive with {len(infos)} file(s).")
                except Exception as exc:
                    risk = "blocked"
                    findings.append(f"Corrupt or invalid ZIP: {exc}")
        elif ext in (".ini", ".cfg", ".xml", ".yaml", ".toml"):
            if size > MAX_JSON_BYTES:
                risk = "blocked"
                findings.append("Config file exceeds size limit.")
            else:
                detected_format = "config_file"
                risk = "low"
                findings.append(f"Open text configuration ({ext}).")
        else:
            risk = "high"
            findings.append(f"Unrecognized format '{ext}'. Manual review required.")

        rec = ImportAuditRecord(
            id=new_id(),
            game_id=game_id,
            source_path=str(p),
            file_name=p.name,
            detected_format=detected_format,
            sha256=sha,
            size_bytes=size,
            origin=origin,
            license_detected=license_det or "Unspecified",
            attribution=attribution,
            risk_level=risk,
            findings_json=json.dumps(findings, ensure_ascii=False),
            status="rejected" if risk == "blocked" else "pending",
            audited_at=now_iso(),
        )
        self.db.upsert_import_audit(rec)
        return rec

    def approve_and_import(
        self,
        audit_id: str,
        game: Game,
        catalog_mgr: CatalogManager,
        trainer_engine: TrainerEngine,
        mod_mgr: ModManager,
    ) -> Tuple[bool, str]:
        rec = self.db.get_import_audit(audit_id)
        if not rec:
            return False, "Audit record not found."
        if rec.risk_level == "blocked":
            return False, "Import refused: file was blocked by security inspection."

        src = Path(rec.source_path)
        if not src.is_file():
            return False, "Source file is no longer available."

        if rec.detected_format == "vortex_pkg_v2":
            ok, _pkg, msg = catalog_mgr.import_trainer_package(src, source_id="creator_import", require_hash=True)
            rec.status = "imported" if ok else "rejected"
            self.db.upsert_import_audit(rec)
            return ok, msg
        if rec.detected_format == "trainer_json_v1":
            cnt = trainer_engine.import_trainer_json(game.id, src)
            rec.status = "imported"
            self.db.upsert_import_audit(rec)
            return True, f"Imported {cnt} legacy trainer mod(s)."
        if rec.detected_format == "cheat_table":
            cnt = trainer_engine.import_cheat_table(game.id, src)
            rec.status = "imported"
            self.db.upsert_import_audit(rec)
            return True, f"Imported {cnt} entry/entries from .CT table."
        if rec.detected_format in ("zip_mod", "config_file"):
            entry, msg = mod_mgr.add_mod(game.id, src.stem, str(src), target_subdir="")
            rec.status = "imported" if entry else "rejected"
            self.db.upsert_import_audit(rec)
            return bool(entry), msg

        return False, f"Format '{rec.detected_format}' cannot be imported automatically."
