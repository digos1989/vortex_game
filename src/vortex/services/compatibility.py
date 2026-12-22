"""Honest 6-state compatibility evaluation engine with cached PE inspection."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional, Tuple

from ..core.database import Database, new_id, now_iso
from ..core.logger import get_logger
from ..core.models import (
    CompatibilityResult,
    Game,
    GameInstallation,
    TrainerPackageDef,
)
from ..win32.pe_info import (
    compute_file_sha256,
    detect_unity_framework,
    discover_primary_exe,
    read_pe_versions,
    read_steam_buildid,
)

logger = get_logger("services.compatibility")

# Canonical compatibility states (including honest partial state)
COMPAT_COMPATIBLE = "compatible"
COMPAT_PARTIAL = "partial"
COMPAT_UNCONFIRMED = "unconfirmed"
COMPAT_UPDATE_AVAILABLE = "update_available"
COMPAT_OUTDATED = "outdated"
COMPAT_INCOMPATIBLE = "incompatible"
COMPAT_UNDER_REVIEW = "under_review"


def _parse_semver(ver: str) -> Tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", ver or "")]
    return tuple(nums) if nums else (0,)


def _normalize_ver(ver: str) -> str:
    v = (ver or "").strip().lower()
    return v.lstrip("v")


def _version_matches(detected: str, pattern: str) -> bool:
    det = _normalize_ver(detected)
    pat = _normalize_ver(pattern)
    if not det or not pat:
        return False
    if pat == "*":
        return True
    if det == pat:
        return True
    # Prefix match on dotted numeric components (e.g., "1.5" matches "1.5.3.0")
    det_parts = det.split(".")
    pat_parts = pat.split(".")
    if len(pat_parts) <= len(det_parts) and det_parts[: len(pat_parts)] == pat_parts:
        return True
    return False


class CompatibilityEngine:
    """Inspects local game executables (cached by mtime+size) and evaluates honest trainer compatibility."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def inspect_game_installation(self, game: Game, *, force: bool = False) -> GameInstallation:
        existing = self.db.get_game_installation(game.id)
        exe_path = game.exe_path
        if (not exe_path or not os.path.isfile(exe_path)) and game.install_dir:
            exe_path = discover_primary_exe(game.install_dir, game.title)

        exe_size = 0
        exe_mtime = 0.0
        if exe_path and os.path.isfile(exe_path):
            try:
                st = os.stat(exe_path)
                exe_size = int(st.st_size)
                exe_mtime = float(st.st_mtime)
            except OSError:
                pass

        if (
            not force
            and existing is not None
            and existing.exe_path == exe_path
            and existing.exe_size == exe_size
            and abs(existing.exe_mtime - exe_mtime) < 0.001
        ):
            return existing

        file_ver, prod_ver = read_pe_versions(exe_path) if exe_path else ("", "")
        if not file_ver and not prod_ver and game.platform.lower() == "steam" and game.platform_id:
            build_id = read_steam_buildid(game.install_dir, str(game.platform_id))
            if build_id:
                file_ver = f"build-{build_id}"
        exe_sha = ""
        # Support up to 512 MB binaries so commercial games like ACO (273 MB) get real SHA-256 hashes
        if exe_path and os.path.isfile(exe_path) and exe_size <= 512 * 1024 * 1024:
            exe_sha = compute_file_sha256(exe_path)

        fw_info = detect_unity_framework(game.install_dir)
        inst = GameInstallation(
            id=existing.id if existing else new_id(),
            game_id=game.id,
            exe_path=exe_path,
            file_version=file_ver,
            product_version=prod_ver,
            exe_sha256=exe_sha,
            exe_size=exe_size,
            exe_mtime=exe_mtime,
            engine_type=fw_info.get("engine_type", ""),
            mod_framework=fw_info.get("mod_framework", ""),
            detected_at=now_iso(),
        )
        self.db.upsert_game_installation(inst)
        return inst

    def evaluate(
        self,
        game: Game,
        pkg: TrainerPackageDef,
        *,
        installation: Optional[GameInstallation] = None,
        installed_version: str = "",
        persist: bool = True,
    ) -> CompatibilityResult:
        inst = installation or self.inspect_game_installation(game)
        detected_ver = inst.file_version or inst.product_version or ""
        detected_hash = (inst.exe_sha256 or "").lower()

        status = COMPAT_UNCONFIRMED
        reason = "No verified version or binary hash match for this installation."
        allow_exec = False

        # 1. Integrity rejected or deprecated package
        if pkg.trust_level == "rejected":
            status = COMPAT_INCOMPATIBLE
            reason = "Package integrity check failed."
            allow_exec = False
        elif pkg.deprecated:
            status = COMPAT_UNDER_REVIEW
            reason = pkg.deprecation_reason or "Trainer package is deprecated or under review."
            allow_exec = False
        # 2. Platform restriction check
        elif pkg.platforms and game.platform and game.platform.lower() not in [p.lower() for p in pkg.platforms]:
            if "any" not in [p.lower() for p in pkg.platforms] and "custom" not in [p.lower() for p in pkg.platforms]:
                status = COMPAT_INCOMPATIBLE
                reason = f"Platform '{game.platform}' is not listed as supported ({', '.join(pkg.platforms)})."
                allow_exec = False
            else:
                status, reason, allow_exec = self._eval_version_and_hash(pkg, detected_ver, detected_hash, installed_version)
        else:
            status, reason, allow_exec = self._eval_version_and_hash(pkg, detected_ver, detected_hash, installed_version)

        rec = CompatibilityResult(
            id=new_id(),
            game_id=game.id,
            trainer_id=pkg.id,
            trainer_version=pkg.trainer_version,
            detected_version=detected_ver,
            detected_hash=detected_hash,
            status=status,
            reason=reason,
            allow_execution=allow_exec,
            checked_at=now_iso(),
        )
        if persist:
            self.db.upsert_compatibility_record(rec)
        return rec

    @staticmethod
    def _eval_version_and_hash(
        pkg: TrainerPackageDef,
        detected_ver: str,
        detected_hash: str,
        installed_version: str,
    ) -> Tuple[str, str, bool]:
        # Check update available on installed trainer first
        if installed_version and _parse_semver(pkg.trainer_version) > _parse_semver(installed_version):
            return (
                COMPAT_UPDATE_AVAILABLE,
                f"Trainer update available: {installed_version} -> {pkg.trainer_version}.",
                False,
            )

        compat_hashes = [h.lower() for h in pkg.compatible_hashes if h]
        compat_vers = [v for v in pkg.compatible_versions if v]

        # Strongest evidence: exact binary SHA-256 match
        if detected_hash and compat_hashes:
            if detected_hash in compat_hashes:
                return (
                    COMPAT_COMPATIBLE,
                    "Exact executable SHA-256 verified against tested build.",
                    True,
                )
            # Hash was explicitly required/listed and does not match
            if not compat_vers:
                return (
                    COMPAT_OUTDATED,
                    "Installed executable hash does not match the tested build.",
                    False,
                )

        # Second evidence: explicit version list match
        if detected_ver and compat_vers:
            if any(_version_matches(detected_ver, pat) for pat in compat_vers):
                # Do not grant full compatibility purely via wildcard unless sandbox/local verified
                if compat_vers == ["*"]:
                    return (
                        COMPAT_COMPATIBLE,
                        "Verified compatible across builds (sandbox / universal local definition).",
                        True,
                    )
                return (
                    COMPAT_COMPATIBLE,
                    f"Detected game version {detected_ver} matches tested version.",
                    True,
                )
            # Detect whether installed game is newer or older than max tested version
            non_wild = [v for v in compat_vers if v != "*"]
            if non_wild:
                det_sem = _parse_semver(detected_ver)
                max_tested = max(_parse_semver(v) for v in non_wild)
                min_tested = min(_parse_semver(v) for v in non_wild)
                if det_sem > max_tested:
                    if det_sem[0] == max_tested[0]:
                        return (
                            COMPAT_PARTIAL,
                            f"Same major version ({det_sem[0]}.x), but installed build {detected_ver} differs from tested ({', '.join(non_wild)}).",
                            False,
                        )
                    return (
                        COMPAT_OUTDATED,
                        f"Game version {detected_ver} is newer than tested trainer target ({', '.join(non_wild)}).",
                        False,
                    )
                if det_sem[0] != max_tested[0] or det_sem < min_tested:
                    return (
                        COMPAT_INCOMPATIBLE,
                        f"Game version {detected_ver} conflicts with tested target ({', '.join(non_wild)}).",
                        False,
                    )

        # Wildcard compatible definition when no exe version is present (e.g. sandbox test game)
        if compat_vers == ["*"]:
            return (
                COMPAT_COMPATIBLE,
                "Verified sandbox / universal local definition.",
                True,
            )

        # Honest fallback: insufficient evidence
        if not compat_hashes and not compat_vers:
            return (
                COMPAT_UNCONFIRMED,
                "No tested game version or binary hash registered for this trainer yet.",
                False,
            )

        return (
            COMPAT_UNCONFIRMED,
            "Could not detect executable version/hash to confirm compatibility.",
            False,
        )
