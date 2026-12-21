"""Tests for MODs-only UX: SQLite migration, ModCatalogService, Pinned & Collapsible categories."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.database import Database, new_id
from vortex.core.models import Game, TrainerMod
from vortex.services.mod_catalog import ModCatalogService
from vortex.ui.main_window import MainWindow
from vortex.ui.theme import QSS
from vortex.ui.widgets.collapsible_section import CollapsibleSection


def test_sqlite_migration_adds_playstyle_and_pinned(tmp_path: Path):
    db_file = tmp_path / "legacy_mods.db"
    # Create older trainer_mods table without playstyle/pinned
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE games (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            platform TEXT NOT NULL DEFAULT 'Custom',
            platform_id TEXT NOT NULL DEFAULT '',
            install_dir TEXT NOT NULL DEFAULT '',
            exe_path TEXT NOT NULL DEFAULT '',
            launch_uri TEXT NOT NULL DEFAULT '',
            launch_args TEXT NOT NULL DEFAULT '',
            cover_path TEXT NOT NULL DEFAULT '',
            hero_path TEXT NOT NULL DEFAULT '',
            save_dir TEXT NOT NULL DEFAULT '',
            mods_dir TEXT NOT NULL DEFAULT '',
            favorite INTEGER NOT NULL DEFAULT 0,
            playtime_seconds INTEGER NOT NULL DEFAULT 0,
            last_played TEXT NOT NULL DEFAULT '',
            auto_apply_profile_id TEXT
        );
        CREATE TABLE trainer_mods (
            id TEXT PRIMARY KEY,
            game_id TEXT NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            mod_type TEXT NOT NULL DEFAULT 'toggle_freeze',
            value_type TEXT NOT NULL DEFAULT 'int32',
            address_expr TEXT NOT NULL DEFAULT '0x0',
            target_value TEXT NOT NULL DEFAULT '0',
            min_value REAL NOT NULL DEFAULT 0.0,
            max_value REAL NOT NULL DEFAULT 1000.0,
            step REAL NOT NULL DEFAULT 1.0,
            hotkey TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE CASCADE
        );
        INSERT INTO games (id, title) VALUES ('g1', 'Old Game');
        INSERT INTO trainer_mods (id, game_id, name, category) VALUES ('m1', 'g1', 'Old Mod', 'Player');
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_file)
    mods = db.list_trainer_mods("g1")
    assert len(mods) == 1
    assert mods[0].name == "Old Mod"
    assert mods[0].playstyle == "assist"
    assert mods[0].pinned is False

    # Update with new fields
    mods[0].playstyle = "sandbox"
    mods[0].pinned = True
    db.upsert_trainer_mod(mods[0])
    reloaded = db.get_trainer_mod("m1")
    assert reloaded.playstyle == "sandbox"
    assert reloaded.pinned is True
    db.close()


def test_mod_catalog_service_and_update(tmp_path: Path):
    user_cat = tmp_path / "mod_suggestions_user.json"
    svc = ModCatalogService(user_catalog_path=user_cat)

    # Built-in suggestions match RDR2 + universal
    rdr = svc.get_suggestions(game_title="Red Dead Redemption 2", playstyle="all", lang="pt_BR")
    assert any(s.game == "Red Dead Redemption 2" for s in rdr)
    assert any(s.game == "Universal" for s in rdr)

    sandbox = svc.get_suggestions(game_title="Red Dead Redemption 2", playstyle="sandbox", lang="en_US")
    assert all(s.playstyle == "sandbox" for s in sandbox)

    # Import custom local catalog update
    custom_file = tmp_path / "custom_catalog.json"
    custom_file.write_text(
        json.dumps(
            {
                "format": "vortex-catalog-v1",
                "suggestions": [
                    {
                        "id": "custom_test_mod",
                        "game": "Universal",
                        "category": "Teleport",
                        "playstyle": "sandbox",
                        "mod_type": "set_value",
                        "value_type": "float",
                        "name_en": "Custom Jump",
                        "name_pt": "Salto Personalizado",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    ok, _msg, cnt = svc.import_catalog_file(custom_file)
    assert ok and cnt == 1
    updated = svc.get_suggestions(query="Custom Jump", lang="en_US")
    assert len(updated) == 1
    tm = svc.build_trainer_mod("g1", updated[0], lang="pt_BR")
    assert tm.name == "Salto Personalizado"
    assert tm.category == "Teleport"
    assert tm.playstyle == "sandbox"


def test_game_detail_pinned_and_collapsible_categories(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(QSS)
    cfg = AppConfig(language="en_US", minimize_to_tray_on_close=False)
    db = Database(tmp_path / "mods_ui.db")

    g = Game(id=new_id(), title="Red Dead Redemption 2", platform="Steam")
    db.upsert_game(g)
    m_pin = TrainerMod(id=new_id(), game_id=g.id, name="Dead Eye", category="Player", playstyle="assist", pinned=True)
    m_inv = TrainerMod(id=new_id(), game_id=g.id, name="Gold", category="Inventory", playstyle="sandbox", pinned=False)
    m_veh = TrainerMod(id=new_id(), game_id=g.id, name="Horse", category="Vehicles", playstyle="easier", pinned=False)
    for m in (m_pin, m_inv, m_veh):
        db.upsert_trainer_mod(m)

    win = MainWindow(cfg, db)
    win._open_game(g.id)
    app.processEvents()

    # Should have Pinned + Player + Inventory + Vehicles collapsible sections
    secs = [
        win.game_view.mods_layout.itemAt(i).widget()
        for i in range(win.game_view.mods_layout.count())
    ]
    secs = [w for w in secs if isinstance(w, CollapsibleSection)]
    assert len(secs) == 4
    titles = [s.title_lbl.text() for s in secs]
    assert titles[0] == "Pinned"
    assert "Player" in titles
    assert "Inventory" in titles
    assert "Vehicles" in titles

    # Filter to sandbox -> only Inventory mod remains
    win.game_view._set_playstyle_filter("sandbox")
    app.processEvents()
    secs_sb = [
        win.game_view.mods_layout.itemAt(i).widget()
        for i in range(win.game_view.mods_layout.count())
    ]
    secs_sb = [w for w in secs_sb if isinstance(w, CollapsibleSection)]
    assert len(secs_sb) == 1
    assert secs_sb[0].title_lbl.text() == "Inventory"

    win.quit_app()
