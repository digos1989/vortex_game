"""Comprehensive tests for VORTEX i18n: parity, auto-detect, formatting, persistence & live UI switch."""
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
from vortex.core.database import Database, new_id
from vortex.core.models import Game, TrainerMod
from vortex.localization import (
    LanguageManager,
    detect_system_language,
    fmt_bytes,
    fmt_date,
    fmt_datetime,
    fmt_int,
    fmt_number,
    fmt_percent,
    fmt_playtime,
    get_language_manager,
    tr,
)
from vortex.ui.main_window import MainWindow
from vortex.ui.theme import QSS


def test_locales_integrity_and_parity():
    mgr = LanguageManager()
    report = mgr.validate_locales()
    assert report["reference"] == "en_US"
    assert report["reference_count"] > 100
    assert "pt_BR" in report["locales"]
    pt = report["locales"]["pt_BR"]
    assert pt["missing_keys"] == [], f"Missing keys in pt_BR: {pt['missing_keys']}"
    assert pt["extra_keys"] == [], f"Extra keys in pt_BR: {pt['extra_keys']}"
    assert pt["empty_values"] == [], f"Empty values in pt_BR: {pt['empty_values']}"
    assert pt["placeholder_mismatches"] == [], f"Placeholder mismatches: {pt['placeholder_mismatches']}"
    assert report["all_valid"] is True


def test_detect_system_language_rules():
    assert detect_system_language(lcid_override=0x0416) == "pt_BR"
    assert detect_system_language(lcid_override=0x0409) == "en_US"
    assert detect_system_language(lcid_override=0x0809) == "en_US"
    assert detect_system_language(lcid_override=0x040C) == "en_US"  # French fallback
    assert detect_system_language(lcid_override=0x0411) == "en_US"  # Japanese fallback
    assert detect_system_language(locale_override="pt-BR") == "pt_BR"
    assert detect_system_language(locale_override="en-GB") == "en_US"
    assert detect_system_language(locale_override="de_DE") == "en_US"


def test_manual_switch_interpolation_and_fallback():
    mgr = get_language_manager()
    mgr.set_language("en_US")
    assert tr("settings.language") == "Language:"
    assert tr("library.title") == "Game Library"
    assert tr("library.count_many", count=5) == "5 local games · 100% offline"

    mgr.set_language("pt_BR")
    assert tr("settings.language") == "Idioma:"
    assert tr("library.title") == "Biblioteca de Jogos"
    assert tr("library.count_many", count=5) == "5 jogos locais · 100% offline"

    # Missing key returns key safely
    assert tr("nonexistent.section.key") == "nonexistent.section.key"

    # Unsupported locale falls back to en_US
    mgr.set_language("xx_ZZ")
    assert mgr.current_language == "en_US"


def test_localized_formatting():
    mgr = get_language_manager()

    mgr.set_language("pt_BR")
    assert fmt_number(1234.56, 2) == "1.234,56"
    assert fmt_int(1234567) == "1.234.567"
    assert fmt_percent(75.5, 1) == "75,5%"
    assert fmt_date("2026-12-21") == "21/12/2026"
    assert fmt_datetime("2026-12-21 17:30:00") == "21/12/2026 17:30"
    assert fmt_bytes(1536) == "1,5 KB"
    assert fmt_playtime(125) == "2m"

    mgr.set_language("en_US")
    assert fmt_number(1234.56, 2) == "1,234.56"
    assert fmt_int(1234567) == "1,234,567"
    assert fmt_percent(75.5, 1) == "75.5%"
    assert fmt_date("2026-12-21") == "12/21/2026"
    assert fmt_datetime("2026-12-21 17:30:00") == "12/21/2026 17:30"
    assert fmt_bytes(1536) == "1.5 KB"


def test_config_language_persistence(tmp_path: Path):
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(language="pt_BR", freeze_interval_ms=222)
    cfg.save(cfg_file)
    loaded = AppConfig.load(cfg_file)
    assert loaded.language == "pt_BR"
    assert loaded.freeze_interval_ms == 222


def test_live_ui_retranslation_without_restart(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(QSS)
    mgr = get_language_manager()
    mgr.set_language("en_US")

    cfg = AppConfig(language="en_US", minimize_to_tray_on_close=False)
    cfg_path = tmp_path / "config.json"
    cfg.save = lambda path=None: AppConfig.save(cfg, path or cfg_path)  # type: ignore[method-assign]

    db = Database(tmp_path / "ui_i18n.db")
    g = Game(id=new_id(), title="Test Odyssey", platform="Steam")
    db.upsert_game(g)
    db.upsert_trainer_mod(
        TrainerMod(id=new_id(), game_id=g.id, name="Health", address_expr="0x1234", target_value="999")
    )

    win = MainWindow(cfg, db)
    win.navigate("settings")
    win._open_game(g.id)
    win.navigate("settings")
    app.processEvents()

    # Initially English
    assert win.windowTitle() == "VORTEX — Offline Game Companion"
    assert win._nav_btns["dashboard"].text().strip() == "Dashboard"
    assert win._nav_btns["library"].text().strip() == "Library"
    assert win.dashboard_view.header.title_lbl.text() == "Control Center"
    assert win.library_view.header.title_lbl.text() == "Game Library"
    assert win.game_view.tabs.tabText(1) == "Mods"
    assert win.studio_view.tabs.tabText(5) == "Memory Scanner"

    # Switch to pt_BR directly via SettingsView language combo (simulating user click!)
    pt_idx = win.settings_view.lang_combo.findData("pt_BR")
    assert pt_idx >= 0
    win.settings_view.lang_combo.setCurrentIndex(pt_idx)
    app.processEvents()

    # Verify live instant retranslation AND preserved current view ("settings" = idx 5)
    assert win.stack.currentIndex() == 5
    assert cfg.language == "pt_BR"
    assert win.windowTitle() == "VORTEX — Companheiro de Jogos Offline"
    assert win._nav_btns["dashboard"].text().strip() == "Painel"
    assert win._nav_btns["library"].text().strip() == "Biblioteca"
    assert win._nav_btns["settings"].text().strip() == "Configurações"
    assert win.dashboard_view.header.title_lbl.text() == "Central de Controle"
    assert win.library_view.header.title_lbl.text() == "Biblioteca de Jogos"
    assert win.game_view.tabs.tabText(0) == "Visão Geral"
    assert win.game_view.tabs.tabText(1) == "Mods"
    assert win.game_view.tabs.tabText(2) == "Trainers"
    assert win.game_view.tabs.tabText(3) == "Dependências"
    assert win.game_view.tabs.tabText(4) == "Arquivos e Instalação"
    assert win.game_view.tabs.tabText(5) == "Saves"
    assert win.studio_view.tabs.tabText(5) == "Scanner de Memória"
    assert win.monitor_view.header.title_lbl.text() == "Monitor de Desempenho"
    assert win.remote_view.header.title_lbl.text() == "Controle Remoto LAN"
    assert win.overlay.close_btn.text() == "Esc ×"
    assert win.tray.toolTip() == "VORTEX — Companheiro de Jogos Local"

    # Switch back to en_US live
    en_idx = win.settings_view.lang_combo.findData("en_US")
    assert en_idx >= 0
    win.settings_view.lang_combo.setCurrentIndex(en_idx)
    app.processEvents()

    assert win.windowTitle() == "VORTEX — Offline Game Companion"
    assert win._nav_btns["dashboard"].text().strip() == "Dashboard"
    assert win._nav_btns["library"].text().strip() == "Library"
    assert win.game_view.tabs.tabText(1) == "Mods"
    assert win.studio_view.tabs.tabText(5) == "Memory Scanner"

    win.quit_app()
