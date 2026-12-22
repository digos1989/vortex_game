"""Build standalone portable Vortex.exe via PyInstaller (--onedir --windowed)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ENTRY = SRC / "vortex" / "main.py"
ICON = ROOT / "assets" / "vortex.ico"
LOCALES = SRC / "vortex" / "localization" / "locales"
DATA_DIR = SRC / "vortex" / "data"


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--name",
        "Vortex",
        "--icon",
        str(ICON),
        "--paths",
        str(SRC),
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--add-data",
        f"{ROOT / 'tests' / 'test_target_dummy.py'};diagnostics",
        "--add-data",
        f"{LOCALES};localization/locales",
        "--add-data",
        f"{DATA_DIR};data",
        "--add-data",
        f"{SRC / 'vortex' / 'runtime' / 'ipc_worker_sample.py'};runtime",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "unittest",
        "--exclude-module",
        "pydoc",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build"),
        "--specpath",
        str(ROOT),
        str(ENTRY),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        return res.returncode
    exe = ROOT / "dist" / "Vortex" / "Vortex.exe"
    if not exe.exists():
        print(f"ERROR: Expected output missing: {exe}", file=sys.stderr)
        return 1
    size_mb = exe.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Built {exe} ({size_mb:.2f} MB launcher)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
