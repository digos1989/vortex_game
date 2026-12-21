"""Unit & local integration tests for game_scanner."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.database import Database
from vortex.services.game_scanner import (
    find_best_executable,
    parse_epic_manifest,
    parse_vdf,
    scan_and_merge_library,
)


def test_parse_vdf_nested():
    sample = '''
    "libraryfolders"
    {
        "0"
        {
            "path" "C:\\\\Program Files (x86)\\\\Steam"
            "apps"
            {
                "812140" "85826301586"
            }
        }
    }
    '''
    data = parse_vdf(sample)
    assert data["libraryfolders"]["0"]["apps"]["812140"] == "85826301586"


def test_parse_epic_manifest(tmp_path: Path):
    game_dir = tmp_path / "MyEpicGame"
    game_dir.mkdir()
    exe = game_dir / "MyGame.exe"
    exe.write_bytes(b"MZ" + b"\x00" * 1024)

    item = tmp_path / "test.item"
    item.write_text(
        json.dumps(
            {
                "DisplayName": "Test Epic Game",
                "AppName": "TestEpic",
                "InstallLocation": str(game_dir),
                "LaunchExecutable": "MyGame.exe",
            }
        ),
        encoding="utf-8",
    )
    g = parse_epic_manifest(item)
    assert g is not None
    assert g.platform == "Epic"
    assert g.title == "Test Epic Game"
    assert g.exe_path == str(exe)


def test_find_best_executable_skips_uninstaller(tmp_path: Path):
    (tmp_path / "unins000.exe").write_bytes(b"\x00" * 5_000_000)
    (tmp_path / "CrashReportClient.exe").write_bytes(b"\x00" * 4_000_000)
    main_exe = tmp_path / "StarQuest.exe"
    main_exe.write_bytes(b"\x00" * 1_000_000)
    assert find_best_executable(str(tmp_path), "Star Quest") == str(main_exe)


def test_scan_and_merge_local_steam_without_crashing(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    cfg = AppConfig()
    added, updated = scan_and_merge_library(db, cfg)
    assert added >= 0
    assert updated >= 0
    db.close()
