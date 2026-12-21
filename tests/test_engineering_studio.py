"""End-to-end laboratory tests for VORTEX Engineering Studio (real PE, real mod rollback, real live subprocess)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from vortex.core.config import AppConfig
from vortex.core.crypto import (
    TrustKeyStore,
    generate_keypair,
    public_key_from_seed,
    sign_bytes,
    verify_bytes,
)
from vortex.core.database import Database, new_id
from vortex.core.models import Game
from vortex.localization import get_language_manager
from vortex.services.catalog_manager import CatalogManager
from vortex.services.compatibility import CompatibilityEngine
from vortex.services.mod_manager import ModManager
from vortex.services.package_validator import compute_package_sha256, validate_package
from vortex.services.trainer_engine import TrainerEngine
from vortex.services.trainer_runtime import TrainerRuntimeController
from vortex.studio import (
    DISCIPLINES,
    ContentImportInspector,
    GameAnalyzer,
    GameFileAnalyzer,
    MemoryResearchService,
    ModDiscoveryService,
    ModGenerator,
    TrainerGenerator,
)
from vortex.ui.main_window import MainWindow


def _ensure_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_ed25519_rfc8032_vector_1_and_tamper_rejection():
    # RFC 8032 Section 7.1 Test Vector 1 (empty message)
    seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    expected_pub = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    expected_sig = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    pub = public_key_from_seed(seed)
    assert pub == expected_pub
    sig = sign_bytes(seed, b"")
    assert sig == expected_sig
    assert verify_bytes(pub, b"", sig) is True
    assert verify_bytes(pub, b"tampered", sig) is False
    bad_sig = bytearray(sig)
    bad_sig[0] ^= 0xFF
    assert verify_bytes(pub, b"", bytes(bad_sig)) is False

    # Different key must fail verification
    _s2, pub2 = generate_keypair()
    assert verify_bytes(pub2, b"", sig) is False


def test_lab_game_analysis_discovery_file_extract_and_reversible_mod(tmp_path: Path):
    db = Database(tmp_path / "lab.db")
    mod_mgr = ModManager(db, vault_dir=tmp_path / "vault")

    # Build a realistic Unity + BepInEx lab game using real python.exe PE binary
    gdir = tmp_path / "LabUnityGame"
    gdir.mkdir()
    exe_dst = gdir / "LabGame.exe"
    shutil.copy2(sys.executable, exe_dst)
    (gdir / "UnityPlayer.dll").write_bytes(b"MZ" + b"\x00" * 64)
    (gdir / "BepInEx" / "config").mkdir(parents=True)
    (gdir / "LabGame_Data" / "Managed").mkdir(parents=True)
    cfg_file = gdir / "settings.json"
    original_cfg_text = json.dumps({"fov": 75, "audio": {"master": 0.8}}, indent=2)
    cfg_file.write_text(original_cfg_text, encoding="utf-8")
    (gdir / "video.ini").write_text("[Display]\nWidth=1920\nHeight=1080\n", encoding="utf-8")
    (gdir / "world.pak").write_bytes(b"PAK_CONTAINER_DATA")

    zip_path = gdir / "open_assets.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("notes.txt", "Open lab notes")
        zf.writestr("LICENSE.txt", "MIT License\nCopyright 2026 VORTEX Lab")

    game = Game(id=new_id(), title="Lab Unity Game", platform="Custom", install_dir=str(gdir), exe_path=str(exe_dst))
    db.upsert_game(game)

    # 1. GameAnalyzer (real pefile + version.dll + SHA-256)
    analyzer = GameAnalyzer(db)
    rep1 = analyzer.analyze_game(game)
    assert rep1.architecture in ("x64", "x86")
    assert len(rep1.exe_sha256) == 64
    assert rep1.engine_type == "unity"
    assert rep1.engine_variant == "Mono"
    assert "BepInEx" in json.loads(rep1.mod_frameworks_json)

    # 2. GameFileAnalyzer + discipline separation
    assert len(DISCIPLINES) == 5
    fa = GameFileAnalyzer()
    fs = fa.scan_directory(str(gdir))
    assert any(f.rel_path == "settings.json" and f.extractable for f in fs.open_configs)
    assert any(f.rel_path == "world.pak" and not f.extractable for f in fs.containers)
    ok_ex, _msg_ex, meta = fa.extract_open_resource(str(gdir), "open_assets.zip", out_dir=tmp_path / "extracted")
    assert ok_ex and len(meta["extracted_files"]) == 2
    assert cfg_file.read_text(encoding="utf-8") == original_cfg_text  # untouched!

    # 3. ModDiscoveryService
    disc_svc = ModDiscoveryService()
    opps = disc_svc.discover(rep1, fs)
    opp_ids = {o.id for o in opps}
    assert "opp_bepinex" in opp_ids
    assert "opp_open_configs" in opp_ids
    assert "opp_containers_readonly" in opp_ids

    # 4. ModGenerator: generate REAL reversible config_patch mod, enable, verify disk, disable, verify rollback!
    gen = ModGenerator(db, mod_mgr)
    ok_m, _msg_m, entry, gen_rec = gen.generate_config_patch_mod(
        game, "FOV 105 Patch", "settings.json", {"fov": 105, "audio.master": 1.0}
    )
    assert ok_m and entry is not None and gen_rec is not None

    ok_en, _ = mod_mgr.enable_mod(entry.id)
    assert ok_en
    patched = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert patched["fov"] == 105
    assert patched["audio"]["master"] == 1.0

    ok_dis, _ = mod_mgr.disable_mod(entry.id)
    assert ok_dis
    assert cfg_file.read_text(encoding="utf-8") == original_cfg_text

    # 5. Version diff detection when binary changes
    exe_dst.write_bytes(exe_dst.read_bytes() + b"\x00" * 16)
    rep2 = analyzer.analyze_game(game)
    diff = json.loads(rep2.version_diff_json)
    assert any("sha256 changed" in c for c in diff["changes"])
    db.close()


def test_real_subprocess_research_validate_generate_sign_and_execute_trainer(tmp_path: Path):
    _ensure_qapp()
    dummy_script = Path(__file__).resolve().parent / "test_target_dummy.py"
    proc = subprocess.Popen(
        [sys.executable, str(dummy_script)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        info = json.loads(proc.stdout.readline())
        pid = int(info["pid"])
        health_addr = info["health_addr"]

        db = Database(tmp_path / "studio_e2e.db")
        keystore = TrustKeyStore(db, keys_dir=tmp_path / "keys")
        engine = TrainerEngine(db)
        compat = CompatibilityEngine(db)
        catalog = CatalogManager(db, keystore=keystore)
        runtime = TrainerRuntimeController(db, engine, compat, catalog)
        research = MemoryResearchService(db)
        tgen = TrainerGenerator(db, catalog, keystore, output_dir=tmp_path / "gen_trainers")

        game = Game(id=new_id(), title="Dummy Target", platform="Custom", exe_path=sys.executable)
        db.upsert_game(game)
        inst = compat.inspect_game_installation(game)

        # Attach directly to real live dummy process
        ok_att, msg_att = engine.attach(pid, Path(sys.executable).name)
        assert ok_att, msg_att

        # Record unverified candidate -> TrainerGenerator MUST REFUSE!
        disc = research.record_discovery(
            game,
            "Freeze Health",
            health_addr,
            value_type="int32",
            target_value="999",
            control_type="toggle",
            build_version=inst.file_version or inst.product_version,
            build_hash=inst.exe_sha256,
        )
        ok_ref, msg_ref, _p_ref, _out_ref = tgen.generate_from_discoveries(game, [disc])
        assert not ok_ref and "refused" in msg_ref.lower()

        # Read-only observation first (never writes memory!)
        ok_obs, msg_obs, obs_disc = research.validate_discovery(disc.id, engine.mem, allow_write=False)
        assert ok_obs, msg_obs
        assert obs_disc is not None and obs_disc.validation_state == "observed"
        ok_ref2, _m2, _p2, _o2 = tgen.generate_from_discoveries(game, [obs_disc])
        assert not ok_ref2, "TrainerGenerator must refuse 'observed' discovery!"

        # Explicit live validation (read=100 -> probe write=101 -> readback=101 -> restore=100!)
        ok_val, msg_val, val_disc = research.validate_discovery(disc.id, engine.mem, allow_write=True)
        assert ok_val, msg_val
        assert val_disc is not None and val_disc.validation_state == "verified"

        # Confirm dummy process value was restored cleanly to 100
        proc.stdin.write("read\n")
        proc.stdin.flush()
        state_after_val = json.loads(proc.stdout.readline())
        assert state_after_val["health"] == 100

        # Snapshot comparison helper check
        assert research.compare_snapshots({1: 100, 2: 50}, {1: 90, 2: 50}, "decreased") == [1]

        # Generate SIGNED v2 trainer package and publish into CatalogManager
        ok_gen, msg_gen, pkg, out_path = tgen.generate_from_discoveries(
            game, [val_disc], package_name="Dummy Verified Signed Pack", sign_package=True, publish_to_catalog=True
        )
        assert ok_gen, msg_gen
        # Local Studio key MUST strictly be 'local_signed', NEVER 'official_signed'!
        assert pkg is not None and pkg.trust_level == "local_signed"
        assert out_path is not None and out_path.is_file()

        # Install from CatalogManager, activate via TrainerRuntimeController, verify LIVE health==999!
        ok_inst, _m, cnt = catalog.install_trainer(game, pkg.id)
        assert ok_inst and cnt == 1
        mod = db.list_trainer_mods(game.id)[0]
        engine.load_game(game.id)

        ok_on, msg_on = runtime.activate_option(game, mod.id)
        assert ok_on, msg_on
        proc.stdin.write("read\n")
        proc.stdin.flush()
        state_on = json.loads(proc.stdout.readline())
        assert state_on["health"] == 999

        # Deactivate via TrainerRuntimeController -> verify LIVE health restored to 100!
        ok_off, msg_off = runtime.deactivate_option(game, mod.id, restore_original=True)
        assert ok_off, msg_off
        proc.stdin.write("read\n")
        proc.stdin.flush()
        state_off = json.loads(proc.stdout.readline())
        assert state_off["health"] == 100

        # Build change invalidates old verified discovery to 'stale'
        stale_cnt = research.invalidate_on_build_change(game.id, "99.0.0.0", "deadbeef" * 8)
        assert stale_cnt == 1
        assert db.get_memory_discovery(disc.id).validation_state == "stale"

        engine.shutdown()
        db.close()
    finally:
        try:
            proc.stdin.write("quit\n")
            proc.stdin.flush()
        except Exception:
            pass
        proc.terminate()
        proc.wait(timeout=5)


def test_content_importer_security_and_signed_validation(tmp_path: Path):
    db = Database(tmp_path / "imp.db")
    keystore = TrustKeyStore(db, keys_dir=tmp_path / "keys")
    catalog = CatalogManager(db, keystore=keystore)
    engine = TrainerEngine(db)
    mod_mgr = ModManager(db, vault_dir=tmp_path / "vault")
    inspector = ContentImportInspector(db, keystore=keystore)

    game = Game(id=new_id(), title="Import Lab", platform="Custom", install_dir=str(tmp_path / "game"))
    (tmp_path / "game").mkdir()
    db.upsert_game(game)

    # 1. Block dangerous executable
    bad_exe = tmp_path / "mystery.exe"
    bad_exe.write_bytes(b"MZ")
    a_exe = inspector.inspect_file(bad_exe, game_id=game.id)
    assert a_exe.risk_level == "blocked"
    ok_b, _ = inspector.approve_and_import(a_exe.id, game, catalog, engine, mod_mgr)
    assert not ok_b

    # 2. Block zip-slip archive
    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../../evil.txt", "nope")
    a_slip = inspector.inspect_file(slip_zip, game_id=game.id)
    assert a_slip.risk_level == "blocked"

    # 3. Approve & import valid signed v2 package
    raw = {
        "id": "ext_signed_demo",
        "schema_version": "2.0",
        "game_title": "Import Lab",
        "game_match": {"steam_appid": "", "exe_names": [], "title_aliases": ["Import Lab"]},
        "name": "External Signed Pack",
        "creator": "Verified Author",
        "trainer_version": "1.0.0",
        "updated_at": "2026-12-21",
        "platforms": ["Custom"],
        "compatible_versions": [],
        "compatible_hashes": [],
        "options": [
            {
                "id": "opt1",
                "name": "Test Opt",
                "control_type": "toggle",
                "value_type": "int32",
                "address_expr": "0x0",
                "target_value": "1",
            }
        ],
    }
    raw["integrity_sha256"] = compute_package_sha256(raw)
    canonical = json.dumps(
        {k: v for k, v in raw.items() if k not in {"integrity_sha256", "signature", "trust_level", "source_id"}},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    raw["signature"] = keystore.sign_canonical_bytes(canonical)
    pkg_path = tmp_path / "ext_signed_demo.json"
    pkg_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    a_ok = inspector.inspect_file(pkg_path, game_id=game.id)
    assert a_ok.detected_format == "vortex_pkg_v2"
    assert a_ok.risk_level == "low"
    ok_imp, msg_imp = inspector.approve_and_import(a_ok.id, game, catalog, engine, mod_mgr)
    assert ok_imp, msg_imp
    assert catalog.get_trainer("ext_signed_demo").trust_level == "local_signed"

    # Reject tampered signature even if SHA-256 is recomputed
    raw_bad = dict(raw)
    raw_bad["name"] = "Tampered Name"
    raw_bad["integrity_sha256"] = compute_package_sha256(raw_bad)
    ok_sig, _p_sig, errs_sig = validate_package(
        raw_bad, trusted_keys=keystore.get_trusted_key_map(), require_signature=True
    )
    assert not ok_sig and any("signature" in e.lower() for e in errs_sig)

    engine.shutdown()
    db.close()


def test_studio_ui_and_locale_parity(tmp_path: Path):
    app = _ensure_qapp()
    report = get_language_manager().validate_locales()
    assert report["all_valid"] is True, report

    cfg = AppConfig()
    cfg.minimize_to_tray_on_close = False
    db = Database(tmp_path / "studio_ui.db")
    db.upsert_game(Game(id=new_id(), title="Studio Smoke Game", platform="Custom"))
    win = MainWindow(cfg, db)
    win.navigate("studio")
    app.processEvents()
    assert win.studio_view.tabs.count() == 5
    for idx in range(win.studio_view.tabs.count()):
        win.studio_view.tabs.setCurrentIndex(idx)
        app.processEvents()
    win.quit_app()
