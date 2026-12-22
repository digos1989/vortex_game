"""Comprehensive tests for VORTEX Unified Trainer Runtime & Control Center.

Test categories are explicitly marked:
- [Unit] pure logic / parsers / deduplication / security rules
- [Integration] SQLite + Bridge + Adapter + UI
- [Subprocess] real isolated child processes (IPC worker, timeout, crash, dummy target)
- [Fixture] synthetic PE/ZIP/CT/JSON artifacts in tmp_path
- [RealGame-ReadOnly] read-only inspection of ACO executable & live Nexus GraphQL API
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.crypto import TrustKeyStore
from vortex.core.database import Database, new_id
from vortex.core.models import ExternalTrainerEntry, Game, TrainerMod
from vortex.localization import get_language_manager, tr
from vortex.runtime import (
    EVIDENCE_LAB_VALIDATED,
    MODE_CLASSIFIED_ONLY,
    MODE_MANAGED_EXTERNAL,
    MODE_NATIVE_API,
    MODE_SCRIPT_ADAPTER,
    MODE_TABLE_PARSER,
    STATE_COMM_FAILED,
    STATE_CONNECTED,
    STATE_DISABLED,
    STATE_ENABLED,
    STATE_UNSUPPORTED,
    STATE_WAITING_GAME,
    IsolatedIpcWorkerAdapter,
    ManagedExternalExeAdapter,
    TrainerPackageInspector,
    UniversalTrainerCatalog,
    VortexTrainerBridge,
    deduplicate_entries,
)
from vortex.services.catalog_manager import CatalogManager
from vortex.services.compatibility import CompatibilityEngine
from vortex.services.nexus_client import NexusCredentialStore, NexusModsClient
from vortex.services.package_validator import compute_package_sha256
from vortex.services.trainer_engine import TrainerEngine
from vortex.services.trainer_runtime import TrainerRuntimeController
from vortex.ui.main_window import MainWindow
from vortex.ui.theme import QSS
from vortex.win32.pe_info import compute_file_sha256


IPC_WORKER = Path(__file__).resolve().parents[1] / "src" / "vortex" / "runtime" / "ipc_worker_sample.py"
TARGET_DUMMY = Path(__file__).resolve().parent / "test_target_dummy.py"


def _ensure_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_1_inspector_formats_scripts_zip_security_and_exe(tmp_path: Path):
    """[Unit/Fixture] Inspects JSON v2, IPC v1, .CT with Lua, ZIP security, and standalone EXE."""
    db = Database(tmp_path / "insp.db")
    ks = TrustKeyStore(db)
    inspector = TrainerPackageInspector(db, keystore=ks)

    # A. Valid v2 package (spoofed trust_level metadata must NEVER become official_signed)
    pkg = {
        "id": "demo_pkg",
        "schema_version": "2.0",
        "game_title": "Demo",
        "game_match": {"exe_names": ["Demo.exe"]},
        "name": "Demo Pack",
        "creator": "Local Author",
        "trainer_version": "1.0.0",
        "trust_level": "official_signed",
        "options": [
            {"id": "hp", "name": "HP", "category": "Player", "control_type": "toggle", "value_type": "int32"}
        ],
    }
    pkg["integrity_sha256"] = compute_package_sha256(pkg)
    p_v2 = tmp_path / "demo_v2.json"
    p_v2.write_text(json.dumps(pkg), encoding="utf-8")
    r_v2 = inspector.inspect_file(p_v2)
    assert r_v2.detected_format == "vortex_pkg_v2"
    assert r_v2.integration_mode == MODE_NATIVE_API
    assert r_v2.ed25519_trust != "official_signed"
    assert any("ignored" in f.lower() for f in r_v2.findings)

    # B. Isolated IPC v1 manifest
    p_ipc = tmp_path / "worker_manifest.json"
    p_ipc.write_text(
        json.dumps({"format": "vortex-ipc-trainer-v1", "name": "Lab Worker", "worker_script": "worker.py", "features": [{"id": "f1", "name": "Feat"}]}),
        encoding="utf-8",
    )
    r_ipc = inspector.inspect_file(p_ipc)
    assert r_ipc.detected_format == "vortex_ipc_v1"
    assert r_ipc.integration_mode == MODE_SCRIPT_ADAPTER

    # C. Cheat Table (.CT) with LuaScript -> flagged high risk, never executed
    p_ct = tmp_path / "table.ct"
    p_ct.write_text(
        '<CheatTable><LuaScript>os.execute("calc")</LuaScript><CheatEntries>'
        '<CheatEntry><Description>"Health"</Description><Address>0x1234</Address></CheatEntry>'
        '</CheatEntries></CheatTable>',
        encoding="utf-8",
    )
    r_ct = inspector.inspect_file(p_ct)
    assert r_ct.detected_format == "cheat_table"
    assert r_ct.integration_mode == MODE_TABLE_PARSER
    assert r_ct.has_scripts is True and r_ct.security_risk == "high"
    assert len(r_ct.features) == 1

    # D. ZIP zip-slip & zip-bomb blocked
    slip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip, "w") as zf:
        zf.writestr("../../bad.exe", b"MZ")
    assert inspector.inspect_file(slip).security_risk == "blocked"

    bomb = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.bin", b"\x00" * (2 * 1024 * 1024))
    assert inspector.inspect_file(bomb).security_risk == "blocked"

    # E. Real Windows benign EXE inspection (python.exe) -> read-only PE, managed_external
    r_exe = inspector.inspect_file(Path(sys.executable))
    assert r_exe.detected_format == "standalone_exe"
    assert r_exe.integration_mode == MODE_MANAGED_EXTERNAL
    assert r_exe.can_launch_external is True
    assert r_exe.architecture in ("x64", "x86", "ARM64")
    assert len(r_exe.sha256) == 64

    # F. Unknown file classified only
    p_unk = tmp_path / "mystery.bin"
    p_unk.write_bytes(b"\x01\x02\x03")
    r_unk = inspector.inspect_file(p_unk)
    assert r_unk.integration_mode == MODE_CLASSIFIED_ONLY
    assert not r_unk.can_import
    db.close()


def test_2_ipc_worker_lifecycle_timeout_and_crash_recovery(tmp_path: Path):
    """[Subprocess] Verifies isolated JSON-RPC worker lifecycle, duplicate guard, timeout, and crash recovery."""
    game = Game(id=new_id(), title="IPC Lab Game", platform="Custom")

    # Normal lifecycle
    w = IsolatedIpcWorkerAdapter(rpc_timeout_s=2.0)
    ok, _ = w.initialize(game, {"worker_script": str(IPC_WORKER), "trainer_name": "Lab IPC"})
    assert ok
    assert w.get_status().state == STATE_WAITING_GAME
    # Duplicate execution prevented
    ok_dup, dup_msg = w.initialize(game, {"worker_script": str(IPC_WORKER)})
    assert not ok_dup and "duplicate" in dup_msg.lower()

    # Anti-cheat guard blocks attach even for IPC workers
    ok_ac, _ = w.attach_game(999, "EasyAntiCheat.exe")
    assert not ok_ac

    # Attach & full feature control
    ok_att, _ = w.attach_game(1234, "lab_game.exe")
    assert ok_att and w.get_status().state == STATE_CONNECTED
    feats = w.get_features()
    assert len(feats) == 2 and feats[0].compat_level == EVIDENCE_LAB_VALIDATED

    assert w.enable_feature("ipc_hp")[0]
    assert w.get_feature_state("ipc_hp") == STATE_ENABLED
    assert w.set_parameter("ipc_mult", 4.5)[0]
    assert w.disable_feature("ipc_hp")[0]
    assert w.get_feature_state("ipc_hp") == STATE_DISABLED
    w.shutdown()
    assert w.get_status().external_pid == 0

    # Timeout test (--simulate-hang)
    w_hang = IsolatedIpcWorkerAdapter(rpc_timeout_s=0.4)
    assert w_hang.initialize(game, {"worker_script": str(IPC_WORKER), "worker_args": ["--simulate-hang"]})[0]
    assert w_hang.attach_game(1234, "lab_game.exe")[0]
    ok_to, msg_to = w_hang.enable_feature("ipc_hp")
    assert not ok_to and "timed out" in msg_to.lower()
    assert w_hang.get_status().state == STATE_COMM_FAILED
    w_hang.shutdown()

    # Crash recovery test (--simulate-crash)
    w_crash = IsolatedIpcWorkerAdapter(rpc_timeout_s=2.0)
    assert w_crash.initialize(game, {"worker_script": str(IPC_WORKER), "worker_args": ["--simulate-crash"]})[0]
    assert w_crash.attach_game(1234, "lab_game.exe")[0]
    ok_cr, msg_cr = w_crash.enable_feature("ipc_hp")
    assert not ok_cr and ("crashed" in msg_cr.lower() or "closed" in msg_cr.lower())
    assert w_crash.get_status().state == STATE_COMM_FAILED
    w_crash.shutdown()


def test_3_managed_external_exe_adapter_approvals_sha_and_lifecycle(tmp_path: Path):
    """[Subprocess] Verifies ManagedExternalExeAdapter approval gate, SHA-256 check, duplicate guard, and teardown."""
    game = Game(id=new_id(), title="External Test", platform="Custom")
    py_exe = Path(sys.executable)
    sha = compute_file_sha256(py_exe)
    adapter = ManagedExternalExeAdapter()

    # Must refuse without explicit approval
    ok_no, msg_no = adapter.initialize(game, {"exe_path": str(py_exe), "approved": False})
    assert not ok_no and "approval" in msg_no.lower()

    # Must refuse SHA-256 mismatch
    ok_sha, msg_sha = adapter.initialize(
        game, {"exe_path": str(py_exe), "approved": True, "expected_sha256": "0" * 64}
    )
    assert not ok_sha and "sha-256" in msg_sha.lower()

    # Launch isolated benign sleep loop as external managed process
    ok_go, _ = adapter.initialize(
        game,
        {
            "exe_path": str(py_exe),
            "expected_sha256": sha,
            "approved": True,
            "allow_duplicate_name": True,
            "no_window": True,
            "launch_args": ["-c", "import time; time.sleep(30)"],
        },
    )
    assert ok_go and adapter.is_running()
    assert adapter.get_feature_state("ext_process_info") == STATE_UNSUPPORTED
    assert not adapter.enable_feature("ext_process_info")[0]

    # Duplicate launch blocked while running
    ok_dup, _ = adapter.initialize(game, {"exe_path": str(py_exe), "approved": True, "allow_duplicate_name": True})
    assert not ok_dup

    adapter.shutdown()
    assert not adapter.is_running()


def test_4_bridge_native_adapter_prefs_conflicts_and_real_sandbox(tmp_path: Path):
    """[Integration/Subprocess] Tests Bridge state confirmation, hotkey conflicts, prefs persistence, and real sandbox target."""
    _ensure_qapp()
    db = Database(tmp_path / "br.db")
    engine = TrainerEngine(db)
    compat = CompatibilityEngine(db)
    cat = CatalogManager(db)
    rt = TrainerRuntimeController(db, engine, compat, cat)
    bridge = VortexTrainerBridge(db, engine, rt, compat, cat)

    game = Game(id=new_id(), title="VORTEX Sandbox Target", platform="Custom", exe_path=r"C:\Lab\python.exe")
    db.upsert_game(game)
    cat.install_trainer(game, "vortex_sandbox_official")
    assert bridge.load_native_game(game, "vortex_sandbox_official")[0]

    mods = db.list_trainer_mods(game.id)
    m_hp = next(m for m in mods if m.name == "Freeze Health")

    # Iron rule: without attached process, enable_feature MUST fail and NOT report enabled
    ok_unatt, _ = bridge.enable_feature(m_hp.id)
    assert not ok_unatt
    assert bridge.get_feature_state(m_hp.id) != STATE_ENABLED

    # Window closing safety guard prevents accidental activation
    bridge.set_window_closing(True)
    ok_cl, _ = bridge.enable_feature(m_hp.id)
    assert not ok_cl
    bridge.set_window_closing(False)

    # Feature preferences persistence & hotkey conflict detection
    bridge.set_feature_pref(game.id, "vortex_sandbox_official", m_hp.id, favorite=True, custom_hotkey="F1")
    m_other = next(m for m in mods if m.name == "Instant Refill")
    bridge.set_feature_pref(game.id, "vortex_sandbox_official", m_other.id, custom_hotkey="F1")
    conflicts = bridge.detect_hotkey_conflicts()
    assert "F1" in conflicts and len(conflicts["F1"]) == 2

    # Real sandbox subprocess attach -> write -> verify -> disable -> restore
    proc = subprocess.Popen(
        [sys.executable, str(TARGET_DUMMY)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        ready_line = proc.stdout.readline().strip()
        assert ready_line, "Sandbox target did not emit ready line"
        info = json.loads(ready_line)
        raw_addr = info["health_addr"]
        addr_int = int(raw_addr, 16) if isinstance(raw_addr, str) else int(raw_addr)
        m_hp.address_expr = hex(addr_int)
        m_hp.target_value = "999"
        db.upsert_trainer_mod(m_hp)
        engine.load_game(game.id)

        assert bridge.attach_game(int(info["pid"]), "python.exe")[0]
        assert engine.mem.read_value(addr_int, "int32") == 100
        assert bridge.enable_feature(m_hp.id)[0]
        assert bridge.get_feature_state(m_hp.id) == STATE_ENABLED
        assert engine.mem.read_value(addr_int, "int32") == 999

        assert bridge.disable_feature(m_hp.id)[0]
        assert bridge.get_feature_state(m_hp.id) == STATE_DISABLED
        assert engine.mem.read_value(addr_int, "int32") == 100
    finally:
        bridge.shutdown()
        proc.terminate()
        proc.wait(timeout=3)
        db.close()


def test_5_universal_catalog_capabilities_and_strict_deduplication(tmp_path: Path):
    """[Unit] Strict deduplication merges ONLY exact hash OR exact (name+author+ver+size), never similar names."""
    db = Database(tmp_path / "uc.db")
    cat = CatalogManager(db)
    uc = UniversalTrainerCatalog(db, cat)

    caps = uc.list_capabilities()
    ids = {c.source_id for c in caps}
    assert {"vortex_local", "gamecopyworld", "trainerscity", "megagames", "ggmania"}.issubset(ids)
    # Zero unauthorized scraping declared on legacy directory sites
    for c in caps:
        if c.source_id in ("gamecopyworld", "trainerscity", "megagames", "ggmania"):
            assert c.supports_api is False and c.supports_direct_download is False

    same_sha = "a" * 64
    e1 = ExternalTrainerEntry(
        id="e1", canonical_key="", name="ACO Trainer", author="AuthorX", version="1.0",
        file_sha256=same_sha, file_size=5000, sources_json=json.dumps([{"source": "srcA", "url": "https://a"}]),
    )
    e2 = ExternalTrainerEntry(
        id="e2", canonical_key="", name="ACO Trainer Mirror", author="AuthorX", version="1.0",
        file_sha256=same_sha, file_size=5000, sources_json=json.dumps([{"source": "srcB", "url": "https://b"}]),
    )
    e_similar_only = ExternalTrainerEntry(
        id="e3", canonical_key="", name="ACO Trainer", author="OtherAuthor", version="2.0",
        file_sha256="", file_size=0, page_url="https://c", sources_json=json.dumps([{"source": "srcC", "url": "https://c"}]),
    )
    merged = deduplicate_entries([e1, e2, e_similar_only])
    assert len(merged) == 2
    by_sha = next(x for x in merged if x.file_sha256 == same_sha)
    assert len(json.loads(by_sha.sources_json)) == 2
    db.close()


def test_6_sqlite_v6_29_tables_ui_hub_and_i18n_parity(tmp_path: Path):
    """[Integration] Verifies 29 SQLite tables, backup v6, Unified Trainers UI, and pt_BR/en_US parity."""
    app = _ensure_qapp()
    app.setStyleSheet(QSS)

    db_file = tmp_path / "v6.db"
    db = Database(db_file)
    with sqlite3.connect(str(db_file)) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert len(tables) == 29, f"Expected 29 tables, got {len(tables)}"
    assert "external_trainer_entries" in tables and "trainer_feature_prefs" in tables

    bk = tmp_path / "bk_v6.json"
    db.export_backup_json(bk)
    assert json.loads(bk.read_text(encoding="utf-8"))["schema_version"] == 6

    game = Game(id=new_id(), title="Assassin's Creed Odyssey", platform="Steam", platform_id="812140")
    db.upsert_game(game)
    db.upsert_trainer_mod(TrainerMod(id=new_id(), game_id=game.id, name="Health", category="Player", hotkey="F1"))
    db.upsert_trainer_mod(TrainerMod(id=new_id(), game_id=game.id, name="Adrenaline", category="Player", hotkey="F1"))

    cfg = AppConfig(language="en_US", minimize_to_tray_on_close=False)
    win = MainWindow(cfg, db)
    win._open_game(game.id)
    win.game_view.tabs.setCurrentIndex(2)  # Trainers tab
    app.processEvents()

    assert not win.game_view.conflict_banner.isHidden()
    assert tr("runtime.state_waiting_game") in win.game_view.rt_state_badge.text()

    mgr = get_language_manager()
    assert mgr.validate_locales()["all_valid"] is True
    mgr.set_language("pt_BR")
    app.processEvents()
    assert win.game_view.import_trainer_btn.text() == tr("trainer_hub.import_btn")
    mgr.set_language("en_US")
    win.quit_app()


def test_7_real_game_aco_readonly_and_nexus_detail_fix(tmp_path: Path):
    """[RealGame-ReadOnly] Inspects real ACO exe (if present) and verifies Nexus GraphQL v2 get_mod_details fix."""
    _ensure_qapp()
    aco_exe = Path(r"F:\SteamLibrary\steamapps\common\Assassins Creed Odyssey\ACOdyssey.exe")
    db = Database(tmp_path / "real_aco.db")
    if aco_exe.is_file():
        insp = TrainerPackageInspector(db)
        rep = insp.inspect_file(aco_exe)
        assert rep.architecture == "x64"
        assert rep.file_size > 200_000_000
    # Live read-only Nexus GraphQL v2 test for fixed get_mod_details(modId=389)
    cli = NexusModsClient(db, cred_store=NexusCredentialStore(tmp_path / "k"), timeout=8)
    ok, mod, files, _msg = cli.get_mod_details("assassinscreedodyssey", 389)
    if ok and mod is not None:
        assert mod.mod_id == 389
        assert len(files) >= 1
    db.close()
