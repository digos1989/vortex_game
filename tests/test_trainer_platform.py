"""Comprehensive automated tests for the VORTEX Automatic Trainer & Mod Platform (17 areas)."""
from __future__ import annotations

import copy
import json
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QPushButton

from vortex.core.config import AppConfig
from vortex.core.database import Database, new_id
from vortex.core.models import (
    ExecutionRecord,
    Game,
    GameInstallation,
    TrainerMod,
)
from vortex.localization import get_language_manager, tr
from vortex.services.catalog_manager import CatalogManager
from vortex.services.compatibility import (
    COMPAT_COMPATIBLE,
    COMPAT_INCOMPATIBLE,
    COMPAT_OUTDATED,
    COMPAT_PARTIAL,
    COMPAT_UNCONFIRMED,
    COMPAT_UNDER_REVIEW,
    COMPAT_UPDATE_AVAILABLE,
    CompatibilityEngine,
)
from vortex.services.mod_manager import ModManager
from vortex.services.package_validator import compute_package_sha256, validate_package
from vortex.services.save_manager import SaveManager
from vortex.services.trainer_engine import TrainerEngine
from vortex.services.trainer_runtime import TrainerRuntimeController
from vortex.ui.views.game_detail_view import GameDetailView
from vortex.ui.views.settings_view import SettingsView
from vortex.win32.pe_info import compute_file_sha256, detect_unity_framework


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_valid_pkg(
    pkg_id: str = "demo_pack",
    game_title: str = "Demo Quest",
    steam_appid: str = "999001",
    exe_names: list[str] | None = None,
    compat_versions: list[str] | None = None,
    compat_hashes: list[str] | None = None,
    version: str = "1.0.0",
    deprecated: bool = False,
) -> dict:
    raw = {
        "id": pkg_id,
        "schema_version": "2.0",
        "game_title": game_title,
        "game_match": {
            "steam_appid": steam_appid,
            "exe_names": exe_names or ["DemoQuest.exe"],
            "title_aliases": [game_title],
        },
        "name": f"{game_title} Trainer",
        "creator": "Test Creator",
        "trainer_version": version,
        "updated_at": "2026-12-21",
        "platforms": ["Steam", "Custom"],
        "compatible_versions": compat_versions if compat_versions is not None else [],
        "compatible_hashes": compat_hashes if compat_hashes is not None else [],
        "requirements": [],
        "startup_notes": "",
        "shutdown_notes": "",
        "changelog": [{"version": version, "date": "2026-12-21", "notes": "Init"}],
        "options": [
            {
                "id": "opt_hp",
                "name": "Freeze HP",
                "description": "Locks HP",
                "category": "Player",
                "playstyle": "assist",
                "control_type": "toggle",
                "value_type": "int32",
                "address_expr": "0x1000",
                "target_value": "100",
                "min_value": 0,
                "max_value": 999,
                "step": 1,
                "hotkey": "Num1",
                "pinned": True,
            },
            {
                "id": "opt_mult",
                "name": "XP Mult",
                "description": "Multiplier",
                "category": "Stats",
                "playstyle": "easier",
                "control_type": "multiplier",
                "value_type": "float",
                "address_expr": "0x2000",
                "target_value": "2.0",
                "min_value": 0.5,
                "max_value": 10.0,
                "step": 0.5,
                "hotkey": "",
                "pinned": False,
            },
        ],
        "deprecated": deprecated,
        "deprecation_reason": "Under review" if deprecated else "",
    }
    raw["integrity_sha256"] = compute_package_sha256(raw)
    return raw


def test_1_and_2_multi_factor_game_matching_and_auto_association(tmp_path: Path):
    _ensure_qapp()
    db = Database(tmp_path / "vortex.db")
    cat = CatalogManager(db)

    # Exact Steam AppID match for Assassin's Creed Odyssey
    aco = Game(
        id=new_id(),
        title="AC Odyssey Custom Label",
        platform="Steam",
        platform_id="812140",
        install_dir=r"C:\Games\ACOdyssey",
        exe_path=r"C:\Games\ACOdyssey\ACOdyssey.exe",
    )
    db.upsert_game(aco)
    matches = cat.find_trainers_for_game(aco)
    assert any(p.id == "aco_singleplayer_pack" for p in matches)

    # NEVER match solely on executable name when title/dir/platform_id all differ
    unrelated = Game(
        id=new_id(),
        title="Completely Different Game",
        platform="Custom",
        platform_id="",
        install_dir=r"C:\Games\TotallyOther",
        exe_path=r"C:\Games\TotallyOther\ACOdyssey.exe",
    )
    assert cat.find_trainers_for_game(unrelated) == []

    # Composite exe + dir match succeeds
    composite = Game(
        id=new_id(),
        title="Other Display Name",
        platform="Custom",
        platform_id="",
        install_dir=r"C:\Games\Assassins Creed Odyssey",
        exe_path=r"C:\Games\Assassins Creed Odyssey\ACOdyssey.exe",
    )
    assert any(p.id == "aco_singleplayer_pack" for p in cat.find_trainers_for_game(composite))
    db.close()


def test_3_local_catalog_loading_and_unity_detection(tmp_path: Path):
    _ensure_qapp()
    db = Database(tmp_path / "vortex.db")
    cat = CatalogManager(db)
    trainers = cat.list_all_trainers()
    ids = {p.id for p in trainers}
    assert "vortex_sandbox_official" in ids
    assert "aco_singleplayer_pack" in ids
    assert "rdr2_story_pack" in ids
    assert len(trainers) >= 6

    # Unity + BepInEx detection
    gdir = tmp_path / "UnityGame"
    gdir.mkdir()
    (gdir / "UnityPlayer.dll").write_bytes(b"MZ")
    (gdir / "BepInEx").mkdir()
    info = detect_unity_framework(gdir)
    assert info["engine_type"] == "unity"
    assert info["mod_framework"] == "BepInEx"
    db.close()


def test_4_and_5_remote_sync_mock_http_and_offline_fallback(tmp_path: Path):
    _ensure_qapp()
    pkg = _make_valid_pkg(pkg_id="remote_synced_pack", game_title="Remote Title", steam_appid="777888")
    payload = json.dumps({"catalog_version": "2.0.0", "trainers": [pkg]}).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        db = Database(tmp_path / "vortex.db")
        cat = CatalogManager(db)
        cat.add_source("Local Mock HTTP", "remote_url", f"http://127.0.0.1:{port}/catalog.json")
        # Also add unreachable source to prove offline resilience
        cat.add_source("Offline Source", "local_file", str(tmp_path / "does_not_exist.json"))
        ok, msg, total = cat.sync_all_sources()
        assert ok is True
        assert total == 1
        assert cat.get_trainer("remote_synced_pack") is not None
        assert len(db.list_download_history()) >= 1
        db.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_6_and_7_package_validation_forbidden_keys_and_tamper_detection():
    valid = _make_valid_pkg()
    ok, pkg, errs = validate_package(valid, source_id="official_bundled", require_hash=True)
    assert ok and pkg is not None and not errs
    assert pkg.trust_level == "local_verified"

    # Tampered value breaks SHA-256 integrity
    tampered = copy.deepcopy(valid)
    tampered["options"][0]["target_value"] = "999999"
    ok2, pkg2, errs2 = validate_package(tampered, source_id="creator_import", require_hash=True)
    assert not ok2 and pkg2 is None
    assert any("SHA-256" in e for e in errs2)

    # Forbidden executable keys are always rejected
    for bad_key in ("exec", "script", "code", "eval", "dll", "shellcode"):
        bad = copy.deepcopy(valid)
        bad[bad_key] = "rm -rf /"
        bad["integrity_sha256"] = compute_package_sha256(bad)
        ok3, _p3, errs3 = validate_package(bad, source_id="creator_import", require_hash=True)
        assert not ok3
        assert any("Forbidden" in e for e in errs3)


def test_8_all_six_compatibility_states(tmp_path: Path):
    db = Database(tmp_path / "vortex.db")
    compat = CompatibilityEngine(db)
    fake_exe = tmp_path / "DemoQuest.exe"
    fake_exe.write_bytes(b"fake-binary-content")
    exe_sha = compute_file_sha256(fake_exe)

    game = Game(
        id=new_id(),
        title="Demo Quest",
        platform="Steam",
        platform_id="999001",
        install_dir=str(tmp_path),
        exe_path=str(fake_exe),
    )
    db.upsert_game(game)

    inst = GameInstallation(
        id=new_id(),
        game_id=game.id,
        exe_path=str(fake_exe),
        file_version="1.5.0.0",
        product_version="1.5.0.0",
        exe_sha256=exe_sha,
        exe_size=fake_exe.stat().st_size,
        exe_mtime=fake_exe.stat().st_mtime,
    )

    def _eval(raw: dict, installed_version: str = ""):
        ok, pkg, errs = validate_package(raw, require_hash=True)
        assert ok, errs
        return compat.evaluate(game, pkg, installation=inst, installed_version=installed_version)

    # 1. Compatible (exact hash)
    r_ok = _eval(_make_valid_pkg(compat_hashes=[exe_sha]))
    assert r_ok.status == COMPAT_COMPATIBLE and r_ok.allow_execution is True

    # 2. Unconfirmed (no version/hash evidence)
    r_unc = _eval(_make_valid_pkg(compat_versions=[], compat_hashes=[]))
    assert r_unc.status == COMPAT_UNCONFIRMED and r_unc.allow_execution is False

    # 3. Update available
    r_upd = _eval(_make_valid_pkg(version="2.0.0", compat_hashes=[exe_sha]), installed_version="1.0.0")
    assert r_upd.status == COMPAT_UPDATE_AVAILABLE and r_upd.allow_execution is False

    # 4. Partial match (same major 1.x, newer minor build than tested)
    r_part = _eval(_make_valid_pkg(compat_versions=["1.2.0.0"]))
    assert r_part.status == COMPAT_PARTIAL and r_part.allow_execution is False

    # 5. Outdated (installed game has newer major version than tested trainer)
    r_out = _eval(_make_valid_pkg(compat_versions=["0.9.0.0"]))
    assert r_out.status == COMPAT_OUTDATED and r_out.allow_execution is False

    # 5. Incompatible (major version conflict)
    r_inc = _eval(_make_valid_pkg(compat_versions=["3.0.0.0"]))
    assert r_inc.status == COMPAT_INCOMPATIBLE and r_inc.allow_execution is False

    # 6. Under review (deprecated package)
    r_rev = _eval(_make_valid_pkg(deprecated=True))
    assert r_rev.status == COMPAT_UNDER_REVIEW and r_rev.allow_execution is False

    db.close()


def test_9_dynamic_ui_controls_for_all_6_control_types(tmp_path: Path):
    _ensure_qapp()
    db = Database(tmp_path / "vortex.db")
    engine = TrainerEngine(db)
    save_mgr = SaveManager(db)
    mod_mgr = ModManager(db)
    compat = CompatibilityEngine(db)
    cat = CatalogManager(db)
    runtime = TrainerRuntimeController(db, engine, compat, cat)

    game = Game(id=new_id(), title="VORTEX Sandbox Target", platform="Custom")
    db.upsert_game(game)
    ok, _msg, cnt = cat.install_trainer(game, "vortex_sandbox_official")
    assert ok and cnt == 6

    view = GameDetailView(db, engine, save_mgr, mod_mgr, catalog_mgr=cat, compat_engine=compat, runtime=runtime)
    view.load_game(game.id)

    # Confirm choice combo box, multiplier spinbox with 'x' suffix, and action button were dynamically built
    combos = view.mods_host.findChildren(QComboBox)
    assert any(c.count() == 4 for c in combos), "Expected dynamic 'choice' QComboBox with 4 items"
    spins = view.mods_host.findChildren(QDoubleSpinBox)
    assert any(sp.suffix().strip() == "x" for sp in spins), "Expected dynamic 'multiplier' QDoubleSpinBox"
    btns = view.mods_host.findChildren(QPushButton)
    assert any("100" in b.text() for b in btns), "Expected dynamic 'action' button"

    # Confirm Advanced/Creator Tools section starts collapsed
    assert not view.adv_tools_sec.is_expanded()

    view.deleteLater()
    engine.shutdown()
    db.close()


def test_10_11_12_runtime_activation_restore_and_guards(tmp_path: Path):
    _ensure_qapp()
    db = Database(tmp_path / "vortex.db")
    engine = TrainerEngine(db)
    compat = CompatibilityEngine(db)
    cat = CatalogManager(db)
    runtime = TrainerRuntimeController(db, engine, compat, cat)

    game = Game(id=new_id(), title="VORTEX Sandbox Target", platform="Custom", exe_path=r"C:\Test\vortex_sandbox.exe")
    db.upsert_game(game)
    cat.install_trainer(game, "vortex_sandbox_official")
    mods = db.list_trainer_mods(game.id)
    toggle_mod = next(m for m in mods if m.name == "Freeze Health")
    toggle_mod.address_expr = "0x1234"
    db.upsert_trainer_mod(toggle_mod)

    # Wrong process guard refuses attach
    ok_bad, msg_bad = runtime.attach_for_game(game, 9999, "notepad.exe")
    assert not ok_bad and "mismatch" in msg_bad.lower()

    # Anti-cheat guard refuses attach
    ok_ac, _msg_ac = runtime.attach_for_game(game, 8888, "EasyAntiCheat.exe")
    assert not ok_ac

    # Mock open memory process for safe original-value capture & restore test
    mem_state = {"val": 50}
    engine.mem.handle = 12345
    engine.mem.pid = 4242
    engine.mem.exe_name = "vortex_sandbox.exe"
    engine.mem.resolve_address = MagicMock(return_value=0x1234)
    engine.mem.read_value = MagicMock(side_effect=lambda *a, **kw: mem_state["val"])
    engine.mem.write_value = MagicMock(side_effect=lambda addr, vt, v: (mem_state.__setitem__("val", int(float(v))) or True))

    engine.load_game(game.id)
    ok_act, _ = runtime.activate_option(game, toggle_mod.id)
    assert ok_act
    assert mem_state["val"] == 100

    # Deactivate restores original value (50)
    ok_deact, msg_deact = runtime.deactivate_option(game, toggle_mod.id, restore_original=True)
    assert ok_deact
    assert mem_state["val"] == 50
    assert "restored" in msg_deact.lower()

    # Missing process / nonexistent mod failure handling
    ok_miss, _ = runtime.activate_option(game, "nonexistent_mod_id")
    assert not ok_miss

    # Verify execution_history logged events
    hist = db.list_execution_history(game.id)
    actions = {h.action for h in hist}
    assert {"blocked", "activate", "deactivate", "restore"}.issubset(actions)

    engine.mem.handle = None
    engine.shutdown()
    db.close()


def test_13_and_14_persistence_and_legacy_sqlite_migration(tmp_path: Path):
    # Create an old v1 schema DB (without playstyle/pinned or platform tables)
    db_path = tmp_path / "legacy.db"
    con = sqlite3.connect(str(db_path))
    con.executescript(
        """
        CREATE TABLE games (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, platform TEXT NOT NULL DEFAULT 'Custom',
            platform_id TEXT NOT NULL DEFAULT '', install_dir TEXT NOT NULL DEFAULT '',
            exe_path TEXT NOT NULL DEFAULT '', launch_uri TEXT NOT NULL DEFAULT '',
            launch_args TEXT NOT NULL DEFAULT '', cover_path TEXT NOT NULL DEFAULT '',
            hero_path TEXT NOT NULL DEFAULT '', save_dir TEXT NOT NULL DEFAULT '',
            mods_dir TEXT NOT NULL DEFAULT '', favorite INTEGER NOT NULL DEFAULT 0,
            playtime_seconds INTEGER NOT NULL DEFAULT 0, last_played TEXT NOT NULL DEFAULT '',
            auto_apply_profile_id TEXT
        );
        CREATE TABLE trainer_mods (
            id TEXT PRIMARY KEY, game_id TEXT NOT NULL, name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Player', mod_type TEXT NOT NULL DEFAULT 'toggle_freeze',
            value_type TEXT NOT NULL DEFAULT 'int32', address_expr TEXT NOT NULL DEFAULT '0x0',
            target_value TEXT NOT NULL DEFAULT '0', min_value REAL NOT NULL DEFAULT 0.0,
            max_value REAL NOT NULL DEFAULT 1000.0, step REAL NOT NULL DEFAULT 1.0,
            hotkey TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO games (id, title, platform, platform_id) VALUES ('g1', 'Legacy Game', 'Steam', '812140');
        INSERT INTO trainer_mods (id, game_id, name) VALUES ('m1', 'g1', 'Legacy Mod');
        """
    )
    con.commit()
    con.close()

    # Open with new Database class: migrates seamlessly preserving rows
    db = Database(db_path)
    assert db.get_game("g1") is not None
    assert db.get_trainer_mod("m1") is not None

    # Export / import backup v2 round-trip
    backup = tmp_path / "backup_v2.json"
    db.add_execution_record(
        ExecutionRecord(id=new_id(), game_id="g1", action="activate", success=True, message="ok")
    )
    db.export_backup_json(backup)
    assert backup.is_file()
    restored = Database(tmp_path / "restored.db")
    cnt = restored.import_backup_json(backup)
    assert cnt >= 3
    assert restored.get_game("g1") is not None
    assert len(restored.list_execution_history("g1")) == 1
    db.close()
    restored.close()


def test_15_and_16_i18n_parity_and_offline_startup(tmp_path: Path):
    _ensure_qapp()
    mgr = get_language_manager()
    report = mgr.validate_locales()
    assert report["all_valid"] is True, f"Locale issues found: {report}"

    mgr.set_language("pt_BR")
    assert tr("compat.compatible") == "Compatível"
    assert tr("catalog.install_btn") == "Instalar Trainer"

    mgr.set_language("en_US")
    assert tr("compat.compatible") == "Compatible"
    assert tr("catalog.install_btn") == "Install Trainer"

    # SettingsView loads cleanly with CatalogManager offline
    db = Database(tmp_path / "vortex.db")
    cat = CatalogManager(db)
    cfg = AppConfig()
    sv = SettingsView(cfg, db, catalog_mgr=cat)
    assert sv.sources_table.rowCount() >= 1
    sv.deleteLater()
    db.close()
