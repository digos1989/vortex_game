"""Tests for SaveManager (with pre-restore auto backup) and ModManager (deploy + vanilla rollback)."""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.database import Database, new_id
from vortex.core.models import Game
from vortex.services.mod_manager import ModManager
from vortex.services.save_manager import SaveManager


def test_save_snapshot_and_restore_with_auto_backup(tmp_path: Path):
    db = Database(tmp_path / "s.db")
    save_dir = tmp_path / "saves_src"
    save_dir.mkdir()
    slot = save_dir / "slot1.sav"
    slot.write_text("GOLD=500", encoding="utf-8")

    g = Game(id=new_id(), title="SaveTest", save_dir=str(save_dir))
    db.upsert_game(g)

    mgr = SaveManager(db, base_dir=tmp_path / "vault")
    snap, msg = mgr.create_snapshot(g, "Before Boss", "Clean save")
    assert snap is not None, msg
    assert Path(snap.archive_path).exists()

    # Mutate live save
    slot.write_text("GOLD=0", encoding="utf-8")

    # Restore -> must create Pre-Restore Auto Backup FIRST
    ok, msg = mgr.restore_snapshot(snap.id)
    assert ok, msg
    assert slot.read_text(encoding="utf-8") == "GOLD=500"

    all_snaps = db.list_save_snapshots(g.id)
    assert len(all_snaps) == 2
    assert any("Pre-Restore" in s.name for s in all_snaps)
    db.close()


def test_local_mod_deploy_and_vanilla_rollback(tmp_path: Path):
    db = Database(tmp_path / "m.db")
    game_dir = tmp_path / "game"
    (game_dir / "data").mkdir(parents=True)
    vanilla = game_dir / "data" / "config.ini"
    vanilla.write_text("vanilla=true", encoding="utf-8")

    g = Game(id=new_id(), title="ModTest", install_dir=str(game_dir))
    db.upsert_game(g)

    mod_zip = tmp_path / "hd_patch.zip"
    with zipfile.ZipFile(mod_zip, "w") as zf:
        zf.writestr("config.ini", "modded=true")
        zf.writestr("new_file.txt", "hello mod")

    mgr = ModManager(db, vault_dir=tmp_path / "mod_vault")
    entry, msg = mgr.add_mod(g.id, "HD Patch", str(mod_zip), target_subdir="data")
    assert entry is not None, msg

    ok, msg = mgr.enable_mod(entry.id)
    assert ok, msg
    assert vanilla.read_text(encoding="utf-8") == "modded=true"
    assert (game_dir / "data" / "new_file.txt").exists()

    ok, msg = mgr.disable_mod(entry.id)
    assert ok, msg
    assert vanilla.read_text(encoding="utf-8") == "vanilla=true"
    assert not (game_dir / "data" / "new_file.txt").exists()

    # Conflict detection between overlapping mods
    mod_zip_2 = tmp_path / "alt_patch.zip"
    with zipfile.ZipFile(mod_zip_2, "w") as zf:
        zf.writestr("config.ini", "alt=true")
    entry2, msg2 = mgr.add_mod(g.id, "Alt Patch", str(mod_zip_2), target_subdir="data")
    assert entry2 is not None, msg2
    conflicts = mgr.detect_conflicts(g.id)
    assert "Alt Patch" in conflicts.get(entry.id, [])
    assert "HD Patch" in conflicts.get(entry2.id, [])
    db.close()
