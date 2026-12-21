"""Automated repository hygiene audit blocking forbidden names and protected files before push."""
from __future__ import annotations

import base64
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]

# Runtime-decoded blocked terms so the audit script itself contains no literal references
_ENCODED_TERMS = ("d2FuZA==", "d2Vtb2Q=")
_TERMS = [re.escape(base64.b64decode(t).decode("ascii")) for t in _ENCODED_TERMS]
_ALT = "|".join(_TERMS)
FORBIDDEN_TERMS_RE = re.compile(
    rf"\b({_ALT})\b|({_ALT})[-_]|[-_]({_ALT})",
    re.IGNORECASE,
)

# Forbidden tracked file extensions / patterns
FORBIDDEN_FILE_PATTERNS = (
    re.compile(r"\.(exe|msi|zip|7z|rar|bak|db|db-wal|db-shm|log|pem|key)$", re.IGNORECASE),
    re.compile(r"(^|/)_backup_", re.IGNORECASE),
    re.compile(r"(^|/)\.env(\.|$)", re.IGNORECASE),
    re.compile(r"(^|/)(secrets|credentials)\.", re.IGNORECASE),
)

BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".ico", ".gif", ".webp", ".woff", ".ttf", ".pyc"}


def _list_repo_files() -> List[str]:
    """Return tracked + staged files relative to repository root."""
    out = subprocess.check_output(
        ["git", "ls-files", "--cached"],
        cwd=str(ROOT),
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def audit_repository() -> List[Tuple[str, str]]:
    """Return list of (relative_path, reason) violations."""
    violations: List[Tuple[str, str]] = []
    files = _list_repo_files()

    for rel in files:
        norm = rel.replace("\\", "/")

        # Check forbidden filename terms
        if FORBIDDEN_TERMS_RE.search(norm):
            violations.append((norm, "Forbidden reference in filename"))

        # Check forbidden protected file types
        for pat in FORBIDDEN_FILE_PATTERNS:
            if pat.search(norm):
                violations.append((norm, f"Protected file pattern matched: {pat.pattern}"))
                break

        # Skip inspecting binary image blobs
        fpath = ROOT / rel
        if not fpath.exists() or fpath.suffix.lower() in BINARY_SUFFIXES:
            continue

        try:
            content = fpath.read_text(encoding="utf-8", errors="ignore")
        except Exception as exc:
            violations.append((norm, f"Could not read file for audit: {exc}"))
            continue

        for lineno, line in enumerate(content.splitlines(), start=1):
            m = FORBIDDEN_TERMS_RE.search(line)
            if m:
                violations.append((f"{norm}:{lineno}", f"Forbidden term '{m.group(0)}'"))

    return violations


def main() -> int:
    violations = audit_repository()
    if violations:
        print("REPO HYGIENE AUDIT FAILED — Push blocked!", file=sys.stderr)
        print(f"Found {len(violations)} violation(s):", file=sys.stderr)
        for loc, reason in violations:
            print(f"  - {loc}: {reason}", file=sys.stderr)
        return 1
    print("REPO HYGIENE AUDIT PASSED — 0 forbidden references or protected files found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
