"""Read-only trainer package & executable inspector (never executes inspected files)."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.crypto import TrustKeyStore
from ..core.database import Database
from ..services.package_validator import FORBIDDEN_KEYS, validate_package
from ..win32.pe_info import compute_file_sha256, read_pe_versions
from .protocol import (
    EVIDENCE_ANALYZED,
    MODE_CLASSIFIED_ONLY,
    MODE_MANAGED_EXTERNAL,
    MODE_NATIVE_API,
    MODE_SCRIPT_ADAPTER,
    MODE_TABLE_PARSER,
    TrainerInspectionReport,
)

MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 250 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024
MAX_ZIP_RATIO = 100.0
MAX_ZIP_ENTRIES = 5000

_NETWORK_DLL_MARKERS = ("wininet", "winhttp", "ws2_32", "wsock32", "urlmon", "libcurl")
_EXEC_EXTS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".sys"}


def _inspect_pe_readonly(path: Path) -> Dict[str, Any]:
    """Static read-only PE inspection: arch, version, Authenticode directory, and network imports."""
    info: Dict[str, Any] = {
        "architecture": "",
        "file_version": "",
        "product_version": "",
        "signed_authenticode": False,
        "network_imports": [],
        "dependencies": [],
        "error": "",
    }
    fv, pv = read_pe_versions(path)
    info["file_version"] = fv
    info["product_version"] = pv
    try:
        import pefile

        pe = pefile.PE(str(path), fast_load=True)
        machine = int(pe.FILE_HEADER.Machine)
        arch_map = {0x14C: "x86", 0x8664: "x64", 0xAA64: "ARM64"}
        info["architecture"] = arch_map.get(machine, f"0x{machine:X}")

        # Authenticode security directory presence check (does NOT claim full chain trust)
        sec_idx = pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_SECURITY"]
        if len(pe.OPTIONAL_HEADER.DATA_DIRECTORY) > sec_idx:
            sec_dir = pe.OPTIONAL_HEADER.DATA_DIRECTORY[sec_idx]
            info["signed_authenticode"] = bool(sec_dir.VirtualAddress and sec_dir.Size > 0)

        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
            dlls: List[str] = []
            net: List[str] = []
            for entry in pe.DIRECTORY_ENTRY_IMPORT:
                dname = entry.dll.decode("utf-8", errors="ignore").lower()
                dlls.append(dname)
                if any(m in dname for m in _NETWORK_DLL_MARKERS):
                    net.append(dname)
            info["dependencies"] = sorted(set(dlls))[:25]
            info["network_imports"] = sorted(set(net))
        pe.close()
    except Exception as exc:
        info["error"] = str(exc)
    return info


class TrainerPackageInspector:
    """Safely inspects trainer JSONs, IPC manifests, Cheat Tables, ZIP archives, and standalone EXEs."""

    def __init__(self, db: Optional[Database] = None, keystore: Optional[TrustKeyStore] = None) -> None:
        self.db = db
        self.keystore = keystore

    def inspect_file(self, file_path: Path | str) -> TrainerInspectionReport:
        p = Path(file_path)
        if not p.is_file():
            return TrainerInspectionReport(
                source_path=str(p),
                file_name=p.name,
                detected_format="missing",
                integration_mode=MODE_CLASSIFIED_ONLY,
                name=p.stem,
                security_risk="blocked",
                findings=["File does not exist."],
                can_import=False,
            )

        size = p.stat().st_size
        ext = p.suffix.lower()
        sha = compute_file_sha256(p) if size <= MAX_ZIP_BYTES else ""

        if ext == ".json":
            return self._inspect_json(p, size, sha)
        if ext == ".ct":
            return self._inspect_ct(p, size, sha)
        if ext == ".zip":
            return self._inspect_zip(p, size, sha)
        if ext == ".exe":
            return self._inspect_exe(p, size, sha)

        return TrainerInspectionReport(
            source_path=str(p),
            file_name=p.name,
            detected_format="unknown",
            integration_mode=MODE_CLASSIFIED_ONLY,
            name=p.stem,
            sha256=sha,
            file_size=size,
            security_risk="high",
            findings=[f"Unrecognized trainer file extension '{ext}'. Classified only; no automatic execution."],
            can_import=False,
        )

    def _inspect_json(self, p: Path, size: int, sha: str) -> TrainerInspectionReport:
        if size > MAX_JSON_BYTES:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="unknown",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=["JSON file exceeds 20 MB safety limit."], can_import=False,
            )
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="unknown",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=[f"Malformed JSON: {exc}"], can_import=False,
            )

        if not isinstance(raw, dict):
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="unknown",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=["JSON root must be an object."], can_import=False,
            )

        fmt_tag = str(raw.get("format", "")).strip().lower()
        schema_ver = str(raw.get("schema_version", "")).strip()

        # 1. Isolated IPC worker manifest (vortex-ipc-trainer-v1)
        if fmt_tag == "vortex-ipc-trainer-v1":
            feats = raw.get("features", []) if isinstance(raw.get("features"), list) else []
            findings = ["Isolated IPC worker manifest (runs in dedicated child process via JSON-RPC stdin/stdout)."]
            worker_rel = str(raw.get("worker_script", "")).strip()
            if not worker_rel:
                return TrainerInspectionReport(
                    source_path=str(p), file_name=p.name, detected_format="vortex_ipc_v1",
                    integration_mode=MODE_CLASSIFIED_ONLY, name=str(raw.get("name", p.stem)),
                    sha256=sha, file_size=size, security_risk="blocked",
                    findings=["IPC manifest missing required 'worker_script' field."], can_import=False,
                )
            return TrainerInspectionReport(
                source_path=str(p),
                file_name=p.name,
                detected_format="vortex_ipc_v1",
                integration_mode=MODE_SCRIPT_ADAPTER,
                name=str(raw.get("name", p.stem)),
                author=str(raw.get("author", "Local Creator")),
                version=str(raw.get("version", "1.0.0")),
                game_title=str(raw.get("game_title", "")),
                sha256=sha,
                file_size=size,
                features=[f for f in feats if isinstance(f, dict)],
                findings=findings,
                security_risk="medium",
                compat_level=EVIDENCE_ANALYZED,
                can_import=True,
                can_launch_external=False,
            )

        # 2. VORTEX Trainer Package v2
        if schema_ver == "2.0":
            tkeys = self.keystore.get_key_records() if self.keystore else None
            ok, pkg, errs = validate_package(
                raw, source_id="external_import", require_hash=True, trusted_keys=tkeys
            )
            findings = []
            if raw.get("trust_level") == "official_signed":
                findings.append("Notice: embedded 'trust_level' metadata is ignored and recomputed cryptographically.")
            if ok and pkg:
                risk = "low" if pkg.trust_level in ("official_signed", "local_signed") else "medium"
                findings.append(f"Valid VORTEX v2 package (trust_level={pkg.trust_level}).")
                feats = [
                    {
                        "feature_id": o.id,
                        "name": o.name,
                        "description": o.description,
                        "category": o.category,
                        "control_type": o.control_type,
                        "hotkey": o.hotkey,
                    }
                    for o in pkg.options
                ]
                return TrainerInspectionReport(
                    source_path=str(p),
                    file_name=p.name,
                    detected_format="vortex_pkg_v2",
                    integration_mode=MODE_NATIVE_API,
                    name=pkg.name,
                    author=pkg.creator,
                    version=pkg.trainer_version,
                    game_title=pkg.game_title,
                    sha256=sha,
                    file_size=size,
                    ed25519_trust=pkg.trust_level,
                    dependencies=list(pkg.requirements),
                    features=feats,
                    findings=findings,
                    security_risk=risk,
                    compat_level=EVIDENCE_ANALYZED,
                    can_import=True,
                )
            findings.extend(errs)
            return TrainerInspectionReport(
                source_path=str(p),
                file_name=p.name,
                detected_format="vortex_pkg_v2",
                integration_mode=MODE_CLASSIFIED_ONLY,
                name=str(raw.get("name", p.stem)),
                author=str(raw.get("creator", "")),
                version=str(raw.get("trainer_version", "")),
                sha256=sha,
                file_size=size,
                ed25519_trust="rejected",
                findings=findings,
                security_risk="blocked",
                can_import=False,
            )

        # 3. Legacy trainer JSON v1
        if "mods" in raw and isinstance(raw["mods"], list):
            bad = [k for k in FORBIDDEN_KEYS if k in json.dumps(raw).lower()]
            findings = ["Legacy declarative trainer JSON v1 (unsigned)."]
            risk = "medium"
            if bad:
                risk = "high"
                findings.append(f"Suspicious tokens detected: {', '.join(bad)}")
            feats = [
                {
                    "feature_id": f"v1_{i}",
                    "name": str(m.get("name", f"Option {i+1}")),
                    "description": str(m.get("description", "")),
                    "category": str(m.get("category", "General")),
                    "control_type": "toggle",
                    "hotkey": str(m.get("hotkey", "")),
                }
                for i, m in enumerate(raw["mods"])
                if isinstance(m, dict)
            ]
            return TrainerInspectionReport(
                source_path=str(p),
                file_name=p.name,
                detected_format="trainer_json_v1",
                integration_mode=MODE_TABLE_PARSER,
                name=p.stem,
                game_title=str(raw.get("game_title", "")),
                sha256=sha,
                file_size=size,
                features=feats,
                findings=findings,
                security_risk=risk,
                compat_level=EVIDENCE_ANALYZED,
                can_import=True,
            )

        return TrainerInspectionReport(
            source_path=str(p), file_name=p.name, detected_format="unknown",
            name=p.stem, sha256=sha, file_size=size, security_risk="medium",
            findings=["Generic JSON file without recognized trainer schema."],
            can_import=False,
        )

    def _inspect_ct(self, p: Path, size: int, sha: str) -> TrainerInspectionReport:
        if size > MAX_JSON_BYTES:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="cheat_table",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=["Cheat Table exceeds 20 MB limit."], can_import=False,
            )
        text = p.read_text(encoding="utf-8", errors="ignore")
        has_scripts = ("<LuaScript>" in text and "<LuaScript/>" not in text) or "AutoAssembler" in text
        findings: List[str] = ["XML Cheat Table parsed read-only; scripts are NEVER executed."]
        risk = "medium"
        if has_scripts:
            risk = "high"
            findings.append("Contains Lua/AutoAssembler script blocks (ignored by VORTEX native parser).")
        feats: List[Dict[str, Any]] = []
        try:
            root = ET.fromstring(text)
            for idx, entry in enumerate(root.findall(".//CheatEntry"), start=1):
                addr_el = entry.find("Address")
                if addr_el is None or not (addr_el.text or "").strip():
                    continue
                desc_el = entry.find("Description")
                label = (desc_el.text or f"Entry {idx}").strip().strip('"') if desc_el is not None else f"Entry {idx}"
                feats.append(
                    {
                        "feature_id": f"ct_{idx}",
                        "name": label,
                        "category": "Table",
                        "control_type": "toggle",
                        "address_expr": (addr_el.text or "").strip(),
                    }
                )
            findings.append(f"Extracted {len(feats)} address-based table entry(ies).")
        except ET.ParseError as exc:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="cheat_table",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=[f"Malformed .CT XML: {exc}"], can_import=False,
            )
        return TrainerInspectionReport(
            source_path=str(p),
            file_name=p.name,
            detected_format="cheat_table",
            integration_mode=MODE_TABLE_PARSER,
            name=p.stem,
            sha256=sha,
            file_size=size,
            features=feats,
            findings=findings,
            security_risk=risk,
            compat_level=EVIDENCE_ANALYZED,
            can_import=True,
            has_scripts=has_scripts,
        )

    def _inspect_zip(self, p: Path, size: int, sha: str) -> TrainerInspectionReport:
        if size > MAX_ZIP_BYTES:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="zip_trainer",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=["ZIP exceeds 250 MB safety limit."], can_import=False,
            )
        findings: List[str] = []
        risk = "low"
        execs: List[str] = []
        manifests: List[str] = []
        tables: List[str] = []
        try:
            with zipfile.ZipFile(p, "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_ZIP_ENTRIES:
                    risk = "blocked"
                    findings.append(f"ZIP exceeds entry limit ({MAX_ZIP_ENTRIES}).")
                total_uncomp = sum(i.file_size for i in infos)
                total_comp = max(1, sum(i.compress_size for i in infos))
                if total_uncomp > MAX_ZIP_UNCOMPRESSED:
                    risk = "blocked"
                    findings.append("ZIP bomb protection: uncompressed size > 500 MB.")
                if (total_uncomp / total_comp) > MAX_ZIP_RATIO:
                    risk = "blocked"
                    findings.append(f"ZIP bomb protection: expansion ratio > {MAX_ZIP_RATIO}x.")
                for info in infos:
                    rn = info.filename
                    norm = rn.replace("\\", "/")
                    if norm.startswith("/") or ":" in rn or ".." in Path(norm).parts:
                        risk = "blocked"
                        findings.append(f"Zip-slip traversal blocked: {rn}")
                    mode = (info.external_attr >> 16) & 0o170000
                    if mode == 0o120000:
                        risk = "blocked"
                        findings.append(f"Symlink blocked inside ZIP: {rn}")
                    if info.is_dir():
                        continue
                    mext = Path(norm).suffix.lower()
                    if mext in _EXEC_EXTS:
                        execs.append(norm)
                    elif mext == ".json":
                        manifests.append(norm)
                    elif mext == ".ct":
                        tables.append(norm)
        except Exception as exc:
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="zip_trainer",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=[f"Corrupt ZIP archive: {exc}"], can_import=False,
            )

        if risk == "blocked":
            return TrainerInspectionReport(
                source_path=str(p), file_name=p.name, detected_format="zip_trainer",
                name=p.stem, sha256=sha, file_size=size, security_risk="blocked",
                findings=findings, can_import=False,
            )

        mode = MODE_CLASSIFIED_ONLY
        if execs:
            risk = "high"
            mode = MODE_MANAGED_EXTERNAL
            findings.append(f"Contains standalone executable/script(s): {', '.join(execs[:5])}. Extract manually before managed launch.")
        elif manifests:
            mode = MODE_NATIVE_API
            risk = "medium"
            findings.append(f"Contains JSON manifest(s): {', '.join(manifests[:5])}.")
        elif tables:
            mode = MODE_TABLE_PARSER
            risk = "medium"
            findings.append(f"Contains Cheat Table(s): {', '.join(tables[:5])}.")
        else:
            findings.append("Archive contains no recognized trainer manifests, tables, or executables.")

        return TrainerInspectionReport(
            source_path=str(p),
            file_name=p.name,
            detected_format="zip_trainer",
            integration_mode=mode,
            name=p.stem,
            sha256=sha,
            file_size=size,
            findings=findings,
            security_risk=risk,
            compat_level=EVIDENCE_ANALYZED,
            can_import=bool(manifests or tables),
            can_launch_external=False,
        )

    def _inspect_exe(self, p: Path, size: int, sha: str) -> TrainerInspectionReport:
        pe = _inspect_pe_readonly(p)
        findings: List[str] = [
            "Standalone executable trainer — no native internal API detected.",
            "Can be launched in Managed External Mode only after explicit user approval.",
            "Absence of antivirus alert is NOT proof of safety; VORTEX never disables security tools.",
        ]
        risk = "high"
        if pe["signed_authenticode"]:
            findings.append("PE contains an Authenticode security directory (full certificate chain not verified offline).")
        else:
            findings.append("Executable is unsigned (no Authenticode security directory).")
        if pe["network_imports"]:
            findings.append(f"Network library import(s) detected: {', '.join(pe['network_imports'])}.")
        if pe["error"]:
            findings.append(f"PE analysis note: {pe['error']}")

        return TrainerInspectionReport(
            source_path=str(p),
            file_name=p.name,
            detected_format="standalone_exe",
            integration_mode=MODE_MANAGED_EXTERNAL,
            name=p.stem,
            version=pe["file_version"] or pe["product_version"],
            sha256=sha,
            file_size=size,
            architecture=pe["architecture"],
            signed_authenticode=bool(pe["signed_authenticode"]),
            network_imports=list(pe["network_imports"]),
            dependencies=list(pe["dependencies"]),
            findings=findings,
            security_risk=risk,
            compat_level=EVIDENCE_ANALYZED,
            can_import=True,
            can_launch_external=True,
        )
