"""Tests for legacy SIGIL -> VORTEX automatic data migration and format compatibility."""
from __future__ import annotations

import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import migrate_legacy_sigil_data
from vortex.core.database import Database, new_id
from vortex.core.models import Game, SaveSnapshot
from vortex.services.trainer_engine import TrainerEngine


def test_legacy_sigil_data_migration(tmp_path: Path):
    legacy = tmp_path / "Sigil"
    target = tmp_path / "Vortex"
    (legacy / "saves" / "g1").mkdir(parents=True)
    snap_file = legacy / "saves" / "g1" / "backup.zip"
    snap_file.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    (legacy / "config.json").write_text(
        json.dumps({"theme_accent": "#22D3EE", "overlay_hotkey": "Alt+W"}),
        encoding="utf-8",
    )

    old_db = Database(legacy / "sigil.db")
    g = Game(id="g1", title="Legacy Game", platform="Steam", platform_id="999")
    old_db.upsert_game(g)
    old_db.insert_save_snapshot(
        SaveSnapshot(
            id=new_id(),
            game_id="g1",
            name="Old Backup",
            archive_path=str(snap_file),
            size_bytes=22,
        )
    )
    old_db.close()

    migrated = migrate_legacy_sigil_data(target, legacy_dir=legacy)
    assert migrated is True
    assert (target / "vortex.db").exists()
    assert (target / "saves" / "g1" / "backup.zip").exists()
    # Legacy directory must stay untouched
    assert (legacy / "sigil.db").exists()

    cfg = json.loads((target / "config.json").read_text(encoding="utf-8"))
    assert cfg["theme_accent"] == "#A855F7"

    new_db = Database(target / "vortex.db")
    games = new_db.list_games()
    assert len(games) == 1
    assert games[0].title == "Legacy Game"

    snaps = new_db.list_save_snapshots("g1")
    assert len(snaps) == 1
    assert snaps[0].archive_path.startswith(str(target))
    new_db.close()

    # Running again must be a no-op
    assert migrate_legacy_sigil_data(target, legacy_dir=legacy) is False


def test_import_legacy_sigil_trainer_json(tmp_path: Path):
    db = Database(tmp_path / "compat.db")
    g = Game(id=new_id(), title="Compat Game")
    db.upsert_game(g)
    eng = TrainerEngine(db)

    legacy_json = tmp_path / "old.sigil-trainer.json"
    legacy_json.write_text(
        json.dumps(
            {
                "format": "sigil-trainer-v1",
                "game_title": "Compat Game",
                "mods": [
                    {
                        "name": "Legacy God Mode",
                        "category": "Combat",
                        "mod_type": "toggle_freeze",
                        "value_type": "int32",
                        "address_expr": "0x1234",
                        "target_value": "999",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    cnt = eng.import_trainer_json(g.id, legacy_json)
    assert cnt == 1
    assert db.list_trainer_mods(g.id)[0].name == "Legacy God Mode"
    db.close()
