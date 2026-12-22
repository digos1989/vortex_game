"""Real Assassin's Creed Odyssey adapter, Steam buildid, 2-column Dark Fusion UI & read-only checks.

Explicit test categories:
- [Unit] Steam appmanifest ACF parser & buildid edge cases
- [Fixture/Isolated-RealCopy] ACOdyssey.ini read/patch/verify/exact byte-for-byte restore
- [Subprocess] Live Win32 CPU priority boost & restore via psutil.Process.nice()
- [Integration/UI] 2-column Trainers hub, adapter selector, right sidebar info, i18n parity
- [RealGame-ReadOnly] Real ACO executable, appmanifest_812140.acf, live Nexus metadata (no mutation)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.database import Database, new_id
from vortex.core.models import Game
from vortex.localization import get_language_manager, tr
from vortex.runtime import (
    ACOdysseyTrainerAdapter,
    STATE_COMM_FAILED,
    STATE_CONNECTED,
    STATE_DISABLED,
    STATE_ENABLED,
    STATE_WAITING_GAME,
)
from vortex.services.nexus_client import NexusCredentialStore, NexusModsClient
from vortex.ui.main_window import MainWindow
from vortex.ui.theme import QSS
from vortex.win32.pe_info import compute_file_sha256, read_steam_buildid

REAL_ACO_DIR = Path(r"F:\SteamLibrary\steamapps\common\Assassins Creed Odyssey")
REAL_ACO_EXE = REAL_ACO_DIR / "ACOdyssey.exe"
REAL_ACO_INI = Path.home() / "Documents" / "Assassin's Creed Odyssey" / "ACOdyssey.ini"


def _ensure_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_1_steam_buildid_parser_unit(tmp_path: Path):
    """[Unit] Parses Steam buildid from appmanifest_<appid>.acf and handles missing files cleanly."""
    steamapps = tmp_path / "steamapps"
    gdir = steamapps / "common" / "Assassins Creed Odyssey"
    gdir.mkdir(parents=True)
    acf = steamapps / "appmanifest_812140.acf"
    acf.write_text('"AppState"\n{\n\t"appid"\t\t"812140"\n\t"buildid"\t\t"17083392"\n}\n', encoding="utf-8")
    assert read_steam_buildid(gdir, "812140") == "17083392"
    assert read_steam_buildid(gdir, "999999") == ""
    assert read_steam_buildid(tmp_path / "nonexistent", "812140") == ""


def test_2_aco_adapter_ini_real_copy_verify_and_byte_restore(tmp_path: Path):
    """[Fixture/Isolated-RealCopy] Patches an isolated copy of ACOdyssey.ini, verifies read-back & exact rollback."""
    ini_copy = tmp_path / "ACOdyssey.ini"
    if REAL_ACO_INI.is_file():
        shutil.copy2(REAL_ACO_INI, ini_copy)
    else:
        ini_copy.write_text(
            "[Language]\nClient=pt-BR\n[Graphics]\nBloom=1\nDOF=1\nVSyncMode=1\nMaxFPS=30\nIsFpsLimitEnabled=0\nCrowdDensity=0\n",
            encoding="utf-8",
        )
    orig_sha = compute_file_sha256(ini_copy)
    game = Game(id=new_id(), title="Assassin's Creed Odyssey", platform="Steam", platform_id="812140", install_dir=str(tmp_path))

    adp = ACOdysseyTrainerAdapter(ini_path=ini_copy)
    assert adp.initialize(game)[0]
    feats = adp.get_features()
    assert len(feats) == 6

    # Enable & verify read-back on INI tweaks
    assert adp.enable_feature("aco_disable_bloom")[0]
    assert adp.get_feature_state("aco_disable_bloom") == STATE_ENABLED
    assert "Bloom=0" in ini_copy.read_text(encoding="utf-8")

    assert adp.enable_feature("aco_disable_dof")[0]
    assert "DOF=0" in ini_copy.read_text(encoding="utf-8")

    assert adp.set_parameter("aco_fps_cap", 75)[0]
    assert adp.enable_feature("aco_fps_cap")[0]
    txt = ini_copy.read_text(encoding="utf-8")
    assert "IsFpsLimitEnabled=1" in txt and "MaxFPS=75" in txt

    assert adp.set_parameter("aco_crowd_density", 3)[0]
    assert adp.enable_feature("aco_crowd_density")[0]
    assert "CrowdDensity=3" in ini_copy.read_text(encoding="utf-8")

    # Shutdown restores EXACT original bytes & removes .vortex.bak
    adp.shutdown()
    assert compute_file_sha256(ini_copy) == orig_sha
    assert not (tmp_path / "ACOdyssey.ini.vortex.bak").exists()

    # Missing INI file honestly fails with STATE_COMM_FAILED
    missing_adp = ACOdysseyTrainerAdapter(ini_path=tmp_path / "missing_aco.ini")
    missing_adp.initialize(game)
    ok_miss, _ = missing_adp.enable_feature("aco_disable_bloom")
    assert not ok_miss
    assert missing_adp.get_feature_state("aco_disable_bloom") == STATE_COMM_FAILED


def test_3_aco_adapter_live_subprocess_priority_boost_and_restore(tmp_path: Path):
    """[Subprocess] Raises & verifies real Win32 CPU priority on benign child process, then restores."""
    game = Game(id=new_id(), title="Assassin's Creed Odyssey", platform="Steam", platform_id="812140")
    adp = ACOdysseyTrainerAdapter(ini_path=tmp_path / "unused.ini")
    adp.initialize(game)

    # Without attached game process, MUST refuse & report waiting_game
    ok_det, _ = adp.enable_feature("aco_proc_high_prio")
    assert not ok_det
    assert adp.get_feature_state("aco_proc_high_prio") == STATE_WAITING_GAME

    # Anti-cheat blocked
    assert not adp.attach_game(9999, "EasyAntiCheat.exe")[0]

    # Real benign Python child subprocess
    proc = subprocess.Popen(
        [sys.executable, "-c", "import os, time; print(os.getpid(), flush=True); time.sleep(20)"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        real_pid = int(proc.stdout.readline().strip())
        ps_proc = psutil.Process(real_pid)
        orig_nice = int(ps_proc.nice())

        assert adp.attach_game(real_pid, "python.exe")[0]
        assert adp.get_status().state == STATE_CONNECTED

        assert adp.enable_feature("aco_proc_high_prio")[0]
        assert adp.get_feature_state("aco_proc_high_prio") == STATE_ENABLED
        assert int(ps_proc.nice()) == int(psutil.HIGH_PRIORITY_CLASS)

        assert adp.disable_feature("aco_proc_high_prio")[0]
        assert adp.get_feature_state("aco_proc_high_prio") == STATE_DISABLED
        assert int(ps_proc.nice()) == orig_nice
        adp.shutdown()
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def test_4_two_column_dark_fusion_trainers_ui_and_i18n(tmp_path: Path):
    """[Integration/UI] Verifies 2-column Trainers hub, ACO adapter switch, sidebar cards, and pt_BR/en_US."""
    app = _ensure_qapp()
    app.setStyleSheet(QSS)
    db = Database(tmp_path / "aco_ui.db")
    game = Game(
        id=new_id(),
        title="Assassin's Creed Odyssey",
        platform="Steam",
        platform_id="812140",
        install_dir=str(REAL_ACO_DIR) if REAL_ACO_DIR.is_dir() else str(tmp_path),
        exe_path=str(REAL_ACO_EXE) if REAL_ACO_EXE.is_file() else "",
    )
    db.upsert_game(game)

    cfg = AppConfig(language="pt_BR", minimize_to_tray_on_close=False)
    win = MainWindow(cfg, db)
    win._open_game(game.id)
    win.game_view.tabs.setCurrentIndex(2)
    app.processEvents()

    # Adapter combo offers ACO Engine & Process Adapter automatically
    aco_idx = win.game_view.adapter_combo.findData("aco_engine_adapter")
    assert aco_idx >= 0
    win.game_view.adapter_combo.setCurrentIndex(aco_idx)
    app.processEvents()

    assert win.game_view.bridge.active_adapter.adapter_name == "aco_engine_adapter"
    assert win.game_view.trainer_active_title.text() == tr("trainer_hub.active_title")
    assert win.game_view.info_author_v.text() == "VORTEX ACO Adapter"
    assert win.game_view.info_mode_v.text() == tr("runtime.mode_native_api")

    # Live switch to en_US updates 2-column labels cleanly
    mgr = get_language_manager()
    assert mgr.validate_locales()["all_valid"] is True
    mgr.set_language("en_US")
    app.processEvents()
    assert win.game_view.trainer_active_title.text() == "Active Trainer"
    assert win.game_view.side_status_title.text() == "Trainer Status"
    mgr.set_language("pt_BR")
    win.quit_app()


def test_5_real_aco_readonly_and_nexus_candidates(tmp_path: Path):
    """[RealGame-ReadOnly] Verifies real ACO buildid=17083392, exe metadata & live Nexus candidates."""
    if REAL_ACO_EXE.is_file():
        assert REAL_ACO_EXE.stat().st_size == 286453072
        assert read_steam_buildid(REAL_ACO_DIR, "812140") == "17083392"
    if REAL_ACO_INI.is_file():
        assert REAL_ACO_INI.stat().st_size > 100

    db = Database(tmp_path / "nx_aco.db")
    cli = NexusModsClient(db, cred_store=NexusCredentialStore(tmp_path / "k"), timeout=8)
    ok_hex, mod_hex, files_hex, _ = cli.get_mod_details("assassinscreedodyssey", 389)
    if ok_hex and mod_hex:
        assert mod_hex.author.lower() == "hex"
        assert len(files_hex) >= 1
    ok_ct, mod_ct, files_ct, _ = cli.get_mod_details("assassinscreedodyssey", 251)
    if ok_ct and mod_ct:
        assert "deezbuggs" in mod_ct.author.lower()
        assert len(files_ct) >= 1
    db.close()
