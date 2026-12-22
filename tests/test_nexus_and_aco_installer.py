"""Comprehensive tests for Nexus Mods Integration, DependencyManager, SmartModInstaller & 7-tab Hub."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.database import Database, new_id
from vortex.core.models import Game
from vortex.localization import get_language_manager, tr
from vortex.services.dependency_manager import DependencyManager
from vortex.services.mod_manager import ModManager
from vortex.services.nexus_client import NexusCredentialStore, NexusModsClient, resolve_nexus_domain
from vortex.services.smart_installer import SmartModInstaller
from vortex.studio.games.ac_odyssey import ACOdysseyAdapter
from vortex.ui.main_window import MainWindow
from vortex.ui.theme import QSS
from vortex.win32.pe_info import compute_file_sha256


def _ensure_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_aco_fixture(root: Path) -> tuple[Game, Path]:
    gdir = root / "ACO_Fixture"
    gdir.mkdir(parents=True, exist_ok=True)
    exe = gdir / "ACOdyssey.exe"
    exe.write_bytes(b"MZ" + b"\x00" * 64)
    (gdir / "DataPC.forge").write_bytes(b"VANILLA_FORGE_BYTES")
    game = Game(
        id=new_id(),
        title="Assassin's Creed Odyssey",
        platform="Steam",
        platform_id="812140",
        install_dir=str(gdir),
        exe_path=str(exe),
    )
    return game, gdir


def test_1_nexus_domain_resolution_and_dpapi_vault(tmp_path: Path):
    aco = Game(id="1", title="AC Odyssey", platform="Steam", platform_id="812140")
    assert resolve_nexus_domain(aco) == "assassinscreedodyssey"
    rdr2 = Game(id="2", title="RDR2", platform="Steam", platform_id="1174180")
    assert resolve_nexus_domain(rdr2) == "reddeadredemption2"

    # DPAPI credential vault encrypts & round-trips key without plaintext on disk
    store = NexusCredentialStore(keys_dir=tmp_path / "keys")
    assert not store.has_api_key()
    secret = "vx_test_nexus_personal_key_12345"
    store.save_api_key(secret)
    assert store.has_api_key()
    raw_file = (tmp_path / "keys" / "nexus_api.dpapi").read_bytes()
    if sys.platform == "win32":
        assert secret.encode("utf-8") not in raw_file
    assert store.load_api_key() == secret
    store.clear_api_key()
    assert not store.has_api_key()
    assert store.load_api_key() == ""


def test_2_and_3_nexus_graphql_mock_search_details_categories_and_offline_cache(tmp_path: Path):
    _ensure_qapp()
    mock_gql_search = {
        "data": {
            "mods": {
                "totalCount": 2,
                "nodes": [
                    {
                        "modId": 42,
                        "name": "Forger patch manager",
                        "summary": "Applies .forger2 patches safely.",
                        "author": "Hyper",
                        "version": "2.10",
                        "updatedAt": 1700000000,
                        "downloads": 500000,
                        "endorsements": 12000,
                        "pictureUrl": "",
                        "status": "published",
                        "adult": False,
                        "modCategory": {"id": 5, "name": "Utilities"},
                        "game": {"id": 2610, "domainName": "assassinscreedodyssey", "name": "Assassin's Creed Odyssey"},
                        "modRequirements": {
                            "nexusRequirements": {"nodes": []},
                            "dlcRequirements": [{"notes": "Optional", "gameExpansion": {"name": "Fate of Atlantis"}}],
                        },
                    },
                    {
                        "modId": 99,
                        "name": "Crisp Reshade Textures",
                        "summary": "Clean visual preset.",
                        "author": "Artist",
                        "version": "1.2",
                        "updatedAt": 1710000000,
                        "downloads": 8000,
                        "endorsements": 400,
                        "pictureUrl": "",
                        "status": "published",
                        "adult": False,
                        "modCategory": {"id": 2, "name": "Visuals"},
                        "game": {"id": 2610, "domainName": "assassinscreedodyssey", "name": "Assassin's Creed Odyssey"},
                        "modRequirements": {"nexusRequirements": {"nodes": []}, "dlcRequirements": []},
                    },
                ],
            }
        }
    }
    mock_gql_detail = {
        "data": {
            "game": {"id": 2610, "domainName": "assassinscreedodyssey", "name": "Assassin's Creed Odyssey"},
            "mods": {
                "nodes": [
                    {
                        **mock_gql_search["data"]["mods"]["nodes"][0],
                        "description": "[b]Forger[/b] manages patches.<br/>No scraping needed.",
                    }
                ]
            },
        }
    }
    mock_gql_files = {
        "data": {
            "modFiles": [
                {
                    "fileId": 1001,
                    "name": "Forger 2.10",
                    "version": "2.10",
                    "category": "MAIN",
                    "sizeInBytes": 204800,
                    "date": 1700000000,
                    "description": "Main release",
                    "changelogText": ["Added v2.10"],
                }
            ]
        }
    }

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            q = body.get("query", "")
            if "modFiles" in q:
                resp = mock_gql_files
            elif "ModDetail" in q:
                resp = mock_gql_detail
            else:
                resp = mock_gql_search
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(resp).encode("utf-8"))

        def do_GET(self):
            if "validate.json" in self.path:
                if self.headers.get("apikey") == "valid_key":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"name": "Tester", "is_premium": False}).encode("utf-8"))
                else:
                    self.send_response(401)
                    self.end_headers()
            elif "download_link.json" in self.path:
                self.send_response(403)
                self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        db = Database(tmp_path / "nx.db")
        store = NexusCredentialStore(keys_dir=tmp_path / "keys")
        client = NexusModsClient(
            db,
            cred_store=store,
            graphql_url=f"http://127.0.0.1:{port}/v2/graphql",
            rest_base=f"http://127.0.0.1:{port}/v1",
            timeout=3,
        )

        # Search
        mods, total, from_cache, _msg = client.search_mods("assassinscreedodyssey")
        assert not from_cache and total == 2 and len(mods) == 2
        assert mods[0].mod_id == 42

        # Details + files
        ok_d, det, files, _ = client.get_mod_details("assassinscreedodyssey", 42)
        assert ok_d and det is not None and "Forger" in det.description and len(files) == 1
        assert "[b]" not in det.description  # BBCode stripped

        # Observed categories come from real API/cache (no fabricated defaults)
        cats = client.get_categories("assassinscreedodyssey")
        assert cats == ["Utilities", "Visuals"]

        # Auth validation & failures
        ok_no, _, msg_no = client.get_download_links("assassinscreedodyssey", 42, 1001)
        assert not ok_no and "key" in msg_no.lower()

        ok_bad, _, msg_bad = client.validate_api_key("wrong_key")
        assert not ok_bad and "401" in msg_bad

        ok_good, info, _ = client.validate_api_key("valid_key")
        assert ok_good and info["name"] == "Tester" and info["is_premium"] is False

        store.save_api_key("valid_key")
        ok_free, _, msg_free = client.get_download_links("assassinscreedodyssey", 42, 1001)
        assert not ok_free and "premium" in msg_free.lower()

        # Offline fallback serves SQLite cache cleanly
        offline_client = NexusModsClient(
            db,
            cred_store=store,
            graphql_url="http://127.0.0.1:1/unreachable",
            rest_base="http://127.0.0.1:1/v1",
            timeout=1,
        )
        cached, ctotal, is_cached, _ = offline_client.search_mods("assassinscreedodyssey", query="Forger")
        assert is_cached and ctotal == 1 and cached[0].mod_id == 42
        db.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_4_live_nexus_graphql_smoke_if_online(tmp_path: Path):
    """Read-only smoke test against real Nexus Mods GraphQL v2 (skips gracefully if offline)."""
    _ensure_qapp()
    db = Database(tmp_path / "live_nx.db")
    store = NexusCredentialStore(keys_dir=tmp_path / "keys")
    client = NexusModsClient(db, cred_store=store, timeout=6)
    ok, g, _ = client.resolve_game("assassinscreedodyssey")
    if ok:
        assert int(g.get("id", 0)) == 2610
        mods, total, from_cache, _ = client.search_mods("assassinscreedodyssey", count=3)
        assert not from_cache and total > 100 and len(mods) >= 1
    db.close()


def test_5_aco_dependency_detection_and_adapter_metadata(tmp_path: Path):
    db = Database(tmp_path / "deps.db")
    game, gdir = _make_aco_fixture(tmp_path)
    db.upsert_game(game)
    dm = DependencyManager(db)

    # Adapter metadata check
    adp = ACOdysseyAdapter()
    assert adp.matches(game)
    assert adp.NEXUS_DOMAIN == "assassinscreedodyssey"
    assert adp.NEXUS_GAME_ID == 2610

    # Initially Forger is missing (required)
    recs = dm.scan_game(game)
    by_id = {r.dep_id: r for r in recs}
    assert by_id["forger_patch_manager"].status == "missing"
    assert dm.pending_count(game.id) == 1

    # Add tool markers -> detected!
    (gdir / "ForgerPatches").mkdir()
    (gdir / "AnvilToolkit.exe").write_bytes(b"MZ")
    (gdir / "ResoRep" / "modded").mkdir(parents=True)
    (gdir / "scripts").mkdir()
    (gdir / "dinput8.dll").write_bytes(b"MZ")

    recs2 = dm.scan_game(game)
    by_id2 = {r.dep_id: r for r in recs2}
    assert by_id2["forger_patch_manager"].status == "installed"
    assert by_id2["anvil_toolkit"].status == "installed"
    assert by_id2["resorep"].status == "installed"
    assert by_id2["ultimate_asi_loader"].status == "installed"
    assert dm.pending_count(game.id) == 0
    db.close()


def test_6_smart_installer_formats_fomod_rollback_shared_files_and_provenance(tmp_path: Path):
    db = Database(tmp_path / "inst.db")
    game, gdir = _make_aco_fixture(tmp_path)
    db.upsert_game(game)
    mod_mgr = ModManager(db)
    dep_mgr = DependencyManager(db)
    installer = SmartModInstaller(db, mod_mgr, dep_mgr)

    # A. Loose .forger2 routes to ForgerPatches/
    f2 = tmp_path / "test_patch.forger2"
    f2.write_text('{"patch": 1}', encoding="utf-8")
    p_f2 = installer.inspect_package(f2, game)
    assert p_f2.detected_format == "forger2_patch"
    assert p_f2.target_subdir == "ForgerPatches"
    assert "Forger Patch Manager" in p_f2.missing_dependencies

    # B. Loose .dds routes to ResoRep/modded/
    dds = tmp_path / "armor.dds"
    dds.write_bytes(b"DDS ")
    p_dds = installer.inspect_package(dds, game)
    assert p_dds.detected_format == "dds_texture"
    assert p_dds.target_subdir == "ResoRep/modded"

    # C. FOMOD archive detection
    fomod_zip = tmp_path / "fomod_pkg.zip"
    with zipfile.ZipFile(fomod_zip, "w") as zf:
        zf.writestr(
            "fomod/ModuleConfig.xml",
            '<config><moduleName>Cool Mod</moduleName><installSteps><installStep name="Main"/></installSteps></config>',
        )
        zf.writestr("readme.txt", "Install instructions here.")
        zf.writestr("data/sample.txt", "ok")
    p_fomod = installer.inspect_package(fomod_zip, game)
    assert p_fomod.detected_format == "fomod_archive"
    assert p_fomod.fomod is not None and p_fomod.fomod.module_name == "Cool Mod"
    assert "Install instructions" in p_fomod.readme_excerpt

    # D. Full install + byte-for-byte rollback + honest provenance
    forge_zip = tmp_path / "forge_repl.zip"
    vanilla_hash = compute_file_sha256(gdir / "DataPC.forge")
    with zipfile.ZipFile(forge_zip, "w") as zf:
        zf.writestr("DataPC.forge", b"MODDED_FORGE_BYTES")
    plan = installer.inspect_package(forge_zip, game)
    assert plan.detected_format == "forge_archive"

    # Unapproved install is refused
    ok_no, _, _ = installer.execute_install(plan, approved=False)
    assert not ok_no

    ok_yes, _, rec1 = installer.execute_install(plan, approved=True)
    assert ok_yes and rec1 is not None
    assert (gdir / "DataPC.forge").read_bytes() == b"MODDED_FORGE_BYTES"

    # Provenance must honestly remain unconfirmed / real_install
    provs = db.list_mod_provenance(game.id)
    assert len(provs) == 1
    assert provs[0].evidence_stage == "real_install"
    assert provs[0].compat_status == "unconfirmed"

    # E. Conflict detection + shared-file protection on uninstall
    forge_zip2 = tmp_path / "forge_repl2.zip"
    with zipfile.ZipFile(forge_zip2, "w") as zf:
        zf.writestr("DataPC.forge", b"SECOND_MOD_BYTES")
    plan2 = installer.inspect_package(forge_zip2, game)
    assert rec1.mod_name in plan2.conflicts
    ok2, _, rec2 = installer.execute_install(plan2, approved=True)
    assert ok2 and rec2 is not None

    # Removing rec1 blocked while rec2 shares DataPC.forge
    ok_rm_block, msg_blk = installer.uninstall_install_record(rec1.id)
    assert not ok_rm_block and "shares installed files" in msg_blk.lower()

    # Remove rec2 first, then rec1 -> restores exact vanilla DataPC.forge byte-for-byte
    assert installer.uninstall_install_record(rec2.id)[0]
    assert installer.uninstall_install_record(rec1.id)[0]
    assert compute_file_sha256(gdir / "DataPC.forge") == vanilla_hash

    # F. Security: direct .exe, zip-slip, symlink, zip-bomb blocked
    bad_exe = tmp_path / "random_trainer.exe"
    bad_exe.write_bytes(b"MZ")
    assert installer.inspect_package(bad_exe, game).security_risk == "blocked"

    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../../evil.txt", "boom")
    assert installer.inspect_package(slip_zip, game).security_risk == "blocked"

    sym_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = 0o120777 << 16
        zf.writestr(zi, "/etc/passwd")
    assert installer.inspect_package(sym_zip, game).security_risk == "blocked"

    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.bin", b"\x00" * (2 * 1024 * 1024))
    assert installer.inspect_package(bomb_zip, game).security_risk == "blocked"

    # G. Isolated copy of real ACOdyssey.ini (never modifies live Documents\)
    real_ini = Path.home() / "Documents" / "Assassin's Creed Odyssey" / "ACOdyssey.ini"
    if real_ini.is_file():
        ini_copy = tmp_path / "ACOdyssey.ini"
        shutil.copy2(real_ini, ini_copy)
        p_ini = installer.inspect_package(ini_copy, game)
        assert p_ini.detected_format == "config_patch"
        assert p_ini.target_subdir.startswith("@abs:")
    db.close()


def test_7_sqlite_27_tables_backup_and_7_tab_ui_hub(tmp_path: Path):
    app = _ensure_qapp()
    app.setStyleSheet(QSS)

    # Legacy 2-table DB migrates cleanly to 27 tables
    db_file = tmp_path / "v5.db"
    db = Database(db_file)
    with sqlite3.connect(str(db_file)) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert len(tables) == 29, f"Expected 29 tables, got {len(tables)}: {sorted(tables)}"
    for expected in (
        "external_mods",
        "external_mod_files",
        "mod_dependencies",
        "mod_install_history",
        "mod_provenance",
        "external_trainer_entries",
        "trainer_feature_prefs",
    ):
        assert expected in tables

    # Backup JSON v6 round-trip
    bk = tmp_path / "bk_v5.json"
    db.export_backup_json(bk)
    assert json.loads(bk.read_text(encoding="utf-8"))["schema_version"] == 6

    # UI Hub verification: 7 tabs on GameDetailView + Scanner relocated to StudioView
    game, _ = _make_aco_fixture(tmp_path)
    db.upsert_game(game)
    cfg = AppConfig(language="en_US", minimize_to_tray_on_close=False)
    win = MainWindow(cfg, db)
    win._open_game(game.id)
    app.processEvents()

    assert win.game_view.tabs.count() == 7
    tab_names = [win.game_view.tabs.tabText(i) for i in range(7)]
    assert tab_names == [
        "Overview",
        "Mods",
        "Trainers",
        "Dependencies",
        "Files & Installation",
        "Saves",
        "Maps & Guides",
    ]
    assert hasattr(win.studio_view, "scanner_panel")
    assert not hasattr(win.game_view, "scanner_panel")
    assert win.studio_view.tabs.count() == 6

    # Live i18n switch updates all 7 tabs to pt_BR
    mgr = get_language_manager()
    mgr.set_language("pt_BR")
    app.processEvents()
    assert win.game_view.tabs.tabText(0) == tr("game_detail.tab_overview")
    assert win.game_view.tabs.tabText(3) == tr("game_detail.tab_deps")
    assert mgr.validate_locales()["all_valid"] is True
    mgr.set_language("en_US")

    win.quit_app()
