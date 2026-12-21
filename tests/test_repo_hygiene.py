"""Automated repository hygiene test ensuring zero forbidden references or protected files."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT_SCRIPT = ROOT / "scripts" / "audit_repo.py"


def test_repo_hygiene_audit_passes():
    res = subprocess.run(
        [sys.executable, str(AUDIT_SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Audit failed:\n{res.stdout}\n{res.stderr}"
