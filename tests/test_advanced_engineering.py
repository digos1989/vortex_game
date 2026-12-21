"""Advanced engineering, cryptography, adapters, and security hardening tests."""
from __future__ import annotations

import copy
import json
import os
import stat
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from vortex.core.crypto import (
    TrustKeyStore,
    compute_key_id,
    format_signature,
    generate_keypair,
    sign_bytes,
)
from vortex.core.database import Database, new_id
from vortex.core.models import Game
from vortex.services.mod_manager import ModManager
from vortex.services.package_validator import (
    _canonical_bytes,
    compute_package_sha256,
    validate_package,
)
from vortex.studio import (
    ContentImportInspector,
    GameFileAnalyzer,
    MemoryResearchService,
    ModGenerator,
    TrainerGenerator,
)
from vortex.studio.engines import EngineRegistry
from vortex.studio.game_analyzer import _MACHINE_MAP
from vortex.studio.games import ACOdysseyAdapter, GameAdapterRegistry, RDR2Adapter
from vortex.win32.pe_info import compute_file_sha256


def _base_pkg() -> dict:
    raw = {
        "id": "adv_test_pkg",
        "schema_version": "2.0",
        "game_title": "Adv Lab",
        "game_match": {"steam_appid": "1234", "exe_names": ["Adv.exe"], "title_aliases": ["Adv Lab"]},
        "name": "Adv Pack",
        "creator": "Lab Author",
        "trainer_version": "1.0.0",
        "updated_at": "2026-12-21",
        "platforms": ["Steam"],
        "compatible_versions": ["1.0.0.0"],
        "compatible_hashes": [],
        "options": [
            {
                "id": "o1",
                "name": "Opt 1",
                "control_type": "toggle",
                "value_type": "int32",
                "address_expr": "0x1000",
                "target_value": "42",
            }
        ],
    }
    raw["integrity_sha256"] = compute_package_sha256(raw)
    return raw


def test_crypto_strict_trust_tiers_revocation_rotation_and_spoofing(tmp_path: Path):
    db = Database(tmp_path / "crypto.db")
    off_seed, off_pub = generate_keypair()
    off_kid = compute_key_id(off_pub)
    ks = TrustKeyStore(db, keys_dir=tmp_path / "keys", official_keys={off_kid: off_pub.hex()})

    # Cannot dynamically inject an 'official' key
    _s_evil, p_evil = generate_keypair()
    with pytest.raises(ValueError):
        ks.add_trusted_key("Fake Official", p_evil.hex(), origin="official")

    # 1. Valid OFFICIAL signature -> official_signed
    raw = _base_pkg()
    raw["signature"] = format_signature(off_kid, sign_bytes(off_seed, _canonical_bytes(raw)))
    ok, pkg, errs = validate_package(raw, trusted_keys=ks.get_key_records(), require_signature=True)
    assert ok and pkg is not None and not errs
    assert pkg.trust_level == "official_signed"

    # 2. Valid LOCAL signature -> strictly local_signed (NEVER official_signed!)
    local_tk, _lseed = ks.ensure_local_publisher_key()
    raw_local = _base_pkg()
    raw_local["trust_level"] = "official_signed"  # metadata spoofing attempt!
    raw_local["source_id"] = "official_bundled"   # metadata spoofing attempt!
    raw_local["integrity_sha256"] = compute_package_sha256(raw_local)
    raw_local["signature"] = ks.sign_canonical_bytes(_canonical_bytes(raw_local))
    ok_l, pkg_l, _ = validate_package(raw_local, trusted_keys=ks.get_key_records(), require_signature=True)
    assert ok_l and pkg_l is not None
    assert pkg_l.trust_level == "local_signed"

    # 3. Unknown key rejected when require_signature=True
    unk_seed, unk_pub = generate_keypair()
    raw_unk = _base_pkg()
    raw_unk["signature"] = format_signature(compute_key_id(unk_pub), sign_bytes(unk_seed, _canonical_bytes(raw_unk)))
    ok_u, _p_u, errs_u = validate_package(raw_unk, trusted_keys=ks.get_key_records(), require_signature=True)
    assert not ok_u and any("unknown" in e.lower() or "untrusted" in e.lower() for e in errs_u)

    # 4. Incompatible algorithm rejected
    raw_alg = _base_pkg()
    raw_alg["signature"] = f"rsa:{off_kid}:{'aa' * 64}"
    ok_a, _p_a, errs_a = validate_package(raw_alg, trusted_keys=ks.get_key_records(), require_signature=True)
    assert not ok_a and any("algorithm" in e.lower() for e in errs_a)

    # 5. Wrong schema version rejected
    raw_ver = _base_pkg()
    raw_ver["schema_version"] = "9.9"
    raw_ver["integrity_sha256"] = compute_package_sha256(raw_ver)
    ok_v, _p_v, errs_v = validate_package(raw_ver, trusted_keys=ks.get_key_records())
    assert not ok_v and any("schema_version" in e for e in errs_v)

    # 6. Key revocation blocks previously valid signature
    assert ks.revoke_key(local_tk.key_id, reason="Test revoke") is True
    ok_rev, _p_rev, errs_rev = validate_package(raw_local, trusted_keys=ks.get_key_records(), require_signature=True)
    assert not ok_rev and any("revoked" in e.lower() for e in errs_rev)

    # 7. Key rotation creates a new active key and revokes previous
    new_tk, prev_kid = ks.rotate_local_publisher_key(revoke_previous=True)
    assert prev_kid == local_tk.key_id
    assert new_tk.key_id != local_tk.key_id
    assert not new_tk.revoked
    db.close()


def test_pluggable_engine_adapters_and_arm64(tmp_path: Path):
    assert _MACHINE_MAP[0xAA64] == "ARM64"
    reg = EngineRegistry()

    # Unity IL2CPP
    u = tmp_path / "u_il2cpp"
    (u / "Game_Data" / "il2cpp_data").mkdir(parents=True)
    (u / "GameAssembly.dll").write_bytes(b"MZ")
    (u / "Game_Data" / "il2cpp_data" / "global-metadata.dat").write_bytes(b"META")
    r_u = reg.inspect(u)
    assert r_u.engine_type == "unity" and r_u.variant == "IL2CPP"

    # Unreal
    ue = tmp_path / "ue"
    (ue / "Engine" / "Binaries").mkdir(parents=True)
    (ue / "Game" / "Content" / "Paks").mkdir(parents=True)
    (ue / "Game" / "Content" / "Paks" / "pakchunk0.pak").write_bytes(b"\x00" * 16)
    assert reg.inspect(ue).engine_type == "unreal"

    # Godot
    gd = tmp_path / "gd"
    gd.mkdir()
    (gd / "game.pck").write_bytes(b"GDPC\x02\x00\x00\x00\x04\x00\x00\x00\x02\x00\x00\x00")
    r_gd = reg.inspect(gd)
    assert r_gd.engine_type == "godot" and "4.2" in r_gd.variant

    # RAGE
    rg = tmp_path / "rg"
    rg.mkdir()
    (rg / "common_0.rpf").write_bytes(b"RPF8\x00\x00\x00\x00")
    assert reg.inspect(rg).engine_type == "rage"

    # Anvil
    av = tmp_path / "av"
    av.mkdir()
    (av / "DataPC.forge").write_bytes(b"scimitar\x00")
    assert reg.inspect(av).engine_type == "anvil"

    # Source
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    (src / "bin" / "tier0.dll").write_bytes(b"MZ")
    assert reg.inspect(src).engine_type == "source"

    # RPG Maker
    rm = tmp_path / "rm"
    (rm / "www" / "js").mkdir(parents=True)
    (rm / "www" / "data").mkdir(parents=True)
    (rm / "www" / "js" / "rpg_core.js").write_text("// core", encoding="utf-8")
    (rm / "www" / "data" / "Actors.json").write_text("[]", encoding="utf-8")
    assert reg.inspect(rm).engine_type == "rpgmaker"


def test_game_adapters_xml_ini_config_mods_and_dependencies(tmp_path: Path):
    db = Database(tmp_path / "ga.db")
    mod_mgr = ModManager(db, vault_dir=tmp_path / "vault")
    mgen = ModGenerator(db, mod_mgr)
    gar = GameAdapterRegistry()

    rdr2 = Game(id=new_id(), title="Red Dead Redemption 2", platform="Steam", platform_id="1174180", install_dir=str(tmp_path / "rdr2"))
    aco = Game(id=new_id(), title="Assassin's Creed Odyssey", platform="Steam", platform_id="812140", install_dir=str(tmp_path / "aco"))
    (tmp_path / "rdr2").mkdir()
    (tmp_path / "aco").mkdir()
    db.upsert_game(rdr2)
    db.upsert_game(aco)

    assert isinstance(gar.find_adapter(rdr2), RDR2Adapter)
    assert isinstance(gar.find_adapter(aco), ACOdysseyAdapter)

    # XML patch & exact byte-for-byte rollback
    xml_path = tmp_path / "system.xml"
    orig_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<rage><advancedGraphics><motionBlur value="true" /></advancedGraphics></rage>'
    xml_path.write_text(orig_xml, encoding="utf-8")
    orig_sha = compute_file_sha256(xml_path)

    ok_x, msg_x, entry_x, rec_x = mgen.generate_external_config_mod(
        rdr2, "No Motion Blur", xml_path, {"advancedGraphics/motionBlur@value": "false"}
    )
    assert ok_x and entry_x and rec_x, msg_x
    manifest = json.loads(rec_x.manifest_json)
    assert manifest["manifest_version"] == "2.0"
    assert "rollback_procedure" in manifest

    assert mod_mgr.enable_mod(entry_x.id)[0]
    assert 'value="false"' in xml_path.read_text(encoding="utf-8")
    assert mod_mgr.disable_mod(entry_x.id)[0]
    assert compute_file_sha256(xml_path) == orig_sha

    # Missing framework dependency refused cleanly
    ok_fw, msg_fw, _e, _r = mgen.generate_framework_config_mod(
        aco, "Missing BepInEx", "BepInEx", "test.cfg", "a=1\n"
    )
    assert not ok_fw and "missing" in msg_fw.lower()
    db.close()


def test_security_audit_zip_slip_symlink_bomb_and_atomic_rollback(tmp_path: Path):
    db = Database(tmp_path / "sec.db")
    mod_mgr = ModManager(db, vault_dir=tmp_path / "vault")
    inspector = ContentImportInspector(db)
    fa = GameFileAnalyzer(db)

    game = Game(id=new_id(), title="Sec Game", platform="Custom", install_dir=str(tmp_path / "g"))
    (tmp_path / "g").mkdir()
    db.upsert_game(game)

    # 1. Backslash Windows zip-slip blocked
    bs_zip = tmp_path / "bs_slip.zip"
    with zipfile.ZipFile(bs_zip, "w") as zf:
        zf.writestr("..\\evil.txt", "boom")
    assert inspector.inspect_file(bs_zip).risk_level == "blocked"
    assert not mod_mgr.add_mod(game.id, "bs", str(bs_zip))[0]

    # 2. Symlink inside ZIP blocked
    sym_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "/etc/passwd")
    assert inspector.inspect_file(sym_zip).risk_level == "blocked"
    assert not fa.extract_open_resource(str(tmp_path), "sym.zip", out_dir=tmp_path / "ext")[0]

    # 3. Zip-bomb expansion ratio blocked
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.txt", b"0" * (2 * 1024 * 1024))  # > 100x compression ratio
    assert inspector.inspect_file(bomb_zip).risk_level == "blocked"

    # 4. Extraction provenance logged into SQLite extraction_records
    good_cfg = tmp_path / "g" / "ok.ini"
    good_cfg.write_text("[Main]\nVolume=80\n", encoding="utf-8")
    ok_ex, _msg_ex, _meta = fa.extract_open_resource(
        str(tmp_path / "g"), "ok.ini", game_id=game.id, out_dir=tmp_path / "ext"
    )
    assert ok_ex
    assert len(db.list_extraction_records(game.id)) == 1

    # 5. Atomic rollback in ModManager.enable_mod if copy fails mid-deploy
    src_dir = tmp_path / "twofiles"
    src_dir.mkdir()
    (src_dir / "a.txt").write_text("MOD_A", encoding="utf-8")
    (src_dir / "b.txt").write_text("MOD_B", encoding="utf-8")
    vanilla_a = tmp_path / "g" / "a.txt"
    vanilla_a.write_text("VANILLA_A", encoding="utf-8")

    entry, _ = mod_mgr.add_mod(game.id, "TwoFileMod", str(src_dir))
    assert entry is not None

    real_copy2 = __import__("shutil").copy2
    calls = {"n": 0}

    def failing_copy2(src, dst, *a, **kw):
        calls["n"] += 1
        # Fail specifically on the final file copy (b.txt) after a.txt was already replaced
        if str(dst).endswith("b.txt"):
            raise OSError("Simulated disk write failure")
        return real_copy2(src, dst, *a, **kw)

    with patch("vortex.services.mod_manager.shutil.copy2", side_effect=failing_copy2):
        ok_en, _ = mod_mgr.enable_mod(entry.id)
    assert not ok_en
    assert vanilla_a.read_text(encoding="utf-8") == "VANILLA_A"
    assert not (tmp_path / "g" / "b.txt").exists()
    db.close()


def test_memory_research_5_states_grouping_and_history(tmp_path: Path):
    db = Database(tmp_path / "mr.db")
    research = MemoryResearchService(db)
    game = Game(id=new_id(), title="MR Lab", platform="Custom")
    db.upsert_game(game)

    d = research.record_discovery(game, "Gold", "0x2000", "int32", "9999")
    assert d.validation_state == "candidate"
    grouped = research.group_discoveries(game.id)
    assert len(grouped["by_state"]["candidate"]) == 1

    research.mark_stale(d.id, reason="Test patch")
    d2 = db.get_memory_discovery(d.id)
    assert d2.validation_state == "stale"
    ev = json.loads(d2.evidence_json)
    assert len(ev["validation_history"]) >= 2
    db.close()
