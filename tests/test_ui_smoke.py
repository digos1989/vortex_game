"""Offscreen Qt6 UI smoke tests covering all views, tabs, overlays, and persistence."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.config import AppConfig
from vortex.core.database import Database, new_id, now_iso
from vortex.core.models import Game, GuideNote, MapAsset, MapPin, TrainerMod
from vortex.ui.main_window import MainWindow
from vortex.ui.splash import VortexSplashScreen
from vortex.ui.theme import QSS


def test_main_window_all_views_and_overlays(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(QSS)

    cfg = AppConfig()
    cfg.minimize_to_tray_on_close = False
    db = Database(tmp_path / "ui.db")

    g = Game(id=new_id(), title="UI Smoke Game", platform="Custom")
    db.upsert_game(g)
    db.upsert_trainer_mod(
        TrainerMod(
            id=new_id(),
            game_id=g.id,
            name="Infinite HP",
            mod_type="toggle_freeze",
            value_type="int32",
            address_expr="0x1234",
            target_value="999",
        )
    )
    asset = MapAsset(id=new_id(), game_id=g.id, name="World", image_path=str(tmp_path / "missing.png"), created_at=now_iso())
    db.insert_map(asset)
    db.upsert_map_pin(
        MapPin(id=new_id(), game_id=g.id, map_id=asset.id, x_norm=0.5, y_norm=0.5, title="Boss", category="Boss")
    )
    db.upsert_guide(GuideNote(id=new_id(), game_id=g.id, title="Starter Tips", content_md="# Hello"))

    splash = VortexSplashScreen()
    splash.set_status("Testing...", 50)
    splash.show()
    app.processEvents()
    splash.close()

    win = MainWindow(cfg, db)
    win.show()
    for page in ("dashboard", "library", "game", "studio", "monitor", "remote", "settings"):
        win.navigate(page)
        app.processEvents()

    # Library sort modes
    for i in range(win.library_view.sort_combo.count()):
        win.library_view.sort_combo.setCurrentIndex(i)
        app.processEvents()

    win._open_game(g.id)
    for tab_idx in range(win.game_view.tabs.count()):
        win.game_view.tabs.setCurrentIndex(tab_idx)
        app.processEvents()

    win.overlay.toggle_visible()
    app.processEvents()
    assert win.overlay.isVisible()
    win.overlay.hide_and_restore()

    win.hud.toggle_visible()
    app.processEvents()
    assert win.hud.isVisible()
    win.hud.toggle_visible()

    # Verify JSON DB backup export/import
    bk = tmp_path / "backup.json"
    db.export_backup_json(bk)
    assert bk.exists()

    win.quit_app()
