"""Categorized Settings with live Language/Idioma switching, Safety & Diagnostics, and Live Logs."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.config import AppConfig, get_data_dir, get_resource_path, is_portable_mode
from ...core.database import Database
from ...core.logger import add_log_listener, get_log_dir, get_recent_logs
from ...core.safety import SafetyGuard
from ...localization import get_language_manager, tr
from ...services.catalog_manager import CatalogManager
from ..widgets.hotkey_edit import HotkeyEdit
from ..widgets.ui_kit import PageHeader

_HUD_POS_OPTIONS = (
    ("Top-Left", "settings.pos_top_left"),
    ("Top-Right", "settings.pos_top_right"),
    ("Bottom-Left", "settings.pos_bottom_left"),
    ("Bottom-Right", "settings.pos_bottom_right"),
)


class SettingsView(QWidget):
    config_saved = Signal()
    test_overlay_requested = Signal()
    test_hud_requested = Signal()
    sandbox_launched = Signal(int, str)
    status_toast = Signal(str, str)

    def __init__(
        self,
        config: AppConfig,
        db: Database,
        catalog_mgr: Optional[CatalogManager] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.db = db
        self.catalog_mgr = catalog_mgr or CatalogManager(db, parent=self)
        self._sandbox_proc: Optional[subprocess.Popen] = None
        self.catalog_mgr.sync_finished.connect(self._on_catalog_sync_done)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(14)

        self.header = PageHeader()
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._save)
        self.header.actions_layout.addWidget(self.save_btn)
        root.addWidget(self.header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_general_tab(), "")
        self.tabs.addTab(self._build_overlay_tab(), "")
        self.tabs.addTab(self._build_engine_tab(), "")
        self.tabs.addTab(self._build_safety_tab(), "")
        self.tabs.addTab(self._build_logs_tab(), "")
        root.addWidget(self.tabs, 1)

        self.retranslate_ui()

    def _build_general_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        card = QFrame()
        card.setObjectName("Card")
        fl = QFormLayout(card)
        fl.setContentsMargins(20, 18, 20, 18)
        fl.setSpacing(12)

        # Language / Idioma selector (instant live switch, zero restart!)
        self.lang_label = QLabel()
        lang_box = QVBoxLayout()
        lang_box.setSpacing(4)
        self.lang_combo = QComboBox()
        self.lang_combo.setMinimumWidth(260)
        lang_mgr = get_language_manager()
        for info in lang_mgr.available_languages():
            self.lang_combo.addItem(info.display_label, info.code)
        cur_idx = self.lang_combo.findData(lang_mgr.current_language)
        if cur_idx >= 0:
            self.lang_combo.setCurrentIndex(cur_idx)
        self.lang_combo.currentIndexChanged.connect(self._on_language_selected)
        self.lang_hint = QLabel()
        self.lang_hint.setObjectName("Muted")
        lang_box.addWidget(self.lang_combo, 0, Qt.AlignmentFlag.AlignLeft)
        lang_box.addWidget(self.lang_hint)

        self.auto_attach_chk = QCheckBox()
        self.auto_attach_chk.setChecked(self.config.auto_attach_on_launch)
        self.auto_attach_hint = QLabel()
        self.auto_attach_hint.setObjectName("Aux")
        aa_box = QVBoxLayout()
        aa_box.setSpacing(2)
        aa_box.addWidget(self.auto_attach_chk)
        aa_box.addWidget(self.auto_attach_hint)

        self.start_min_chk = QCheckBox()
        self.start_min_chk.setChecked(self.config.start_minimized_to_tray)

        self.close_tray_chk = QCheckBox()
        self.close_tray_chk.setChecked(self.config.minimize_to_tray_on_close)

        self.storage_title_lbl = QLabel()
        self.storage_lbl = QLabel()
        self.storage_lbl.setObjectName("Mono")

        self.open_data_btn = QPushButton()
        self.open_data_btn.clicked.connect(lambda: os.startfile(str(get_data_dir())))

        fl.addRow(self.lang_label, lang_box)
        fl.addRow(aa_box)
        fl.addRow(self.start_min_chk)
        fl.addRow(self.close_tray_chk)
        fl.addRow(self.storage_title_lbl, self.storage_lbl)
        fl.addRow("", self.open_data_btn)
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _build_overlay_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        card = QFrame()
        card.setObjectName("Card")
        fl = QFormLayout(card)
        fl.setContentsMargins(20, 18, 20, 18)
        fl.setSpacing(12)

        self.ov_hk_lbl = QLabel()
        self.ov_hk = HotkeyEdit(self.config.overlay_hotkey)
        self.hud_hk_lbl = QLabel()
        self.hud_hk = HotkeyEdit(self.config.hud_hotkey)

        self.opacity_lbl = QLabel()
        self.opacity_sl = QSlider(Qt.Orientation.Horizontal)
        self.opacity_sl.setRange(40, 100)
        self.opacity_sl.setValue(int(self.config.overlay_opacity * 100))
        self.opacity_hint = QLabel()
        self.opacity_hint.setObjectName("Aux")
        op_box = QVBoxLayout()
        op_box.setSpacing(2)
        op_box.addWidget(self.opacity_sl)
        op_box.addWidget(self.opacity_hint)

        self.hud_pos_lbl = QLabel()
        self.hud_pos = QComboBox()
        for pos_id, _tk in _HUD_POS_OPTIONS:
            self.hud_pos.addItem("", pos_id)
        p_idx = self.hud_pos.findData(self.config.hud_position)
        if p_idx >= 0:
            self.hud_pos.setCurrentIndex(p_idx)

        self.quick_test_lbl = QLabel()
        test_row = QHBoxLayout()
        self.t_ov_btn = QPushButton()
        self.t_ov_btn.clicked.connect(self.test_overlay_requested.emit)
        self.t_hud_btn = QPushButton()
        self.t_hud_btn.clicked.connect(self.test_hud_requested.emit)
        test_row.addWidget(self.t_ov_btn)
        test_row.addWidget(self.t_hud_btn)
        test_row.addStretch(1)

        self.overlay_note = QLabel()
        self.overlay_note.setObjectName("Muted")
        self.overlay_note.setWordWrap(True)

        fl.addRow(self.ov_hk_lbl, self.ov_hk)
        fl.addRow(self.hud_hk_lbl, self.hud_hk)
        fl.addRow(self.opacity_lbl, op_box)
        fl.addRow(self.hud_pos_lbl, self.hud_pos)
        fl.addRow(self.quick_test_lbl, test_row)
        fl.addRow("", self.overlay_note)
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _build_engine_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        card = QFrame()
        card.setObjectName("Card")
        fl = QFormLayout(card)
        fl.setContentsMargins(20, 18, 20, 18)
        fl.setSpacing(12)

        self.freeze_lbl = QLabel()
        self.freeze_spin = QSpinBox()
        self.freeze_spin.setRange(25, 2000)
        self.freeze_spin.setSuffix(" ms")
        self.freeze_spin.setValue(self.config.freeze_interval_ms)
        self.freeze_hint = QLabel()
        self.freeze_hint.setObjectName("Aux")
        fr_box = QVBoxLayout()
        fr_box.setSpacing(2)
        fr_box.addWidget(self.freeze_spin)
        fr_box.addWidget(self.freeze_hint)

        self.tel_lbl = QLabel()
        self.tel_spin = QSpinBox()
        self.tel_spin.setRange(500, 10000)
        self.tel_spin.setSuffix(" ms")
        self.tel_spin.setValue(self.config.telemetry_refresh_ms)
        self.tel_hint = QLabel()
        self.tel_hint.setObjectName("Aux")
        tl_box = QVBoxLayout()
        tl_box.setSpacing(2)
        tl_box.addWidget(self.tel_spin)
        tl_box.addWidget(self.tel_hint)

        self.max_scan_lbl = QLabel()
        self.max_scan_spin = QSpinBox()
        self.max_scan_spin.setRange(1000, 2000000)
        self.max_scan_spin.setSingleStep(50000)
        self.max_scan_spin.setValue(self.config.max_scan_results)

        fl.addRow(self.freeze_lbl, fr_box)
        fl.addRow(self.tel_lbl, tl_box)
        fl.addRow(self.max_scan_lbl, self.max_scan_spin)

        self.custom_dirs_lbl = QLabel()
        dirs_box = QVBoxLayout()
        self.custom_dirs_list = QListWidget()
        self.custom_dirs_list.setMaximumHeight(110)
        for d in self.config.custom_game_dirs:
            self.custom_dirs_list.addItem(d)
        dbtns = QHBoxLayout()
        self.add_d_btn = QPushButton()
        self.add_d_btn.clicked.connect(self._add_custom_dir)
        self.rm_d_btn = QPushButton()
        self.rm_d_btn.clicked.connect(self._rm_custom_dir)
        dbtns.addWidget(self.add_d_btn)
        dbtns.addWidget(self.rm_d_btn)
        dbtns.addStretch(1)
        dirs_box.addWidget(self.custom_dirs_list)
        dirs_box.addLayout(dbtns)
        fl.addRow(self.custom_dirs_lbl, dirs_box)

        lay.addWidget(card)

        # Catalog Sources & Sync Panel
        cat_card = QFrame()
        cat_card.setObjectName("Card")
        cl = QVBoxLayout(cat_card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(10)

        self.cat_title_lbl = QLabel()
        self.cat_title_lbl.setObjectName("SectionTitle")
        self.cat_hint_lbl = QLabel()
        self.cat_hint_lbl.setObjectName("Aux")
        self.cat_hint_lbl.setWordWrap(True)
        cl.addWidget(self.cat_title_lbl)
        cl.addWidget(self.cat_hint_lbl)

        self.sources_table = QTableWidget(0, 4)
        self.sources_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.sources_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.sources_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.sources_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.sources_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.sources_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sources_table.setMaximumHeight(140)
        cl.addWidget(self.sources_table)

        add_row = QHBoxLayout()
        self.src_name_edit = QLineEdit()
        self.src_type_combo = QComboBox()
        self.src_type_combo.addItem("", "local_file")
        self.src_type_combo.addItem("", "remote_url")
        self.src_loc_edit = QLineEdit()
        self.add_src_btn = QPushButton()
        self.add_src_btn.clicked.connect(self._add_catalog_source)
        self.rm_src_btn = QPushButton()
        self.rm_src_btn.setObjectName("DangerBtn")
        self.rm_src_btn.clicked.connect(self._remove_catalog_source)
        self.sync_src_btn = QPushButton()
        self.sync_src_btn.setObjectName("PrimaryBtn")
        self.sync_src_btn.clicked.connect(self._sync_catalog_sources)
        add_row.addWidget(self.src_name_edit, 1)
        add_row.addWidget(self.src_type_combo)
        add_row.addWidget(self.src_loc_edit, 2)
        add_row.addWidget(self.add_src_btn)
        add_row.addWidget(self.rm_src_btn)
        add_row.addWidget(self.sync_src_btn)
        cl.addLayout(add_row)

        lay.addWidget(cat_card)
        lay.addStretch(1)
        return w

    def _build_safety_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)

        diag_card = QFrame()
        diag_card.setObjectName("Card")
        dl = QHBoxLayout(diag_card)
        dl.setContentsMargins(16, 14, 16, 14)
        info = QVBoxLayout()
        self.backup_title = QLabel()
        self.backup_title.setObjectName("SectionTitle")
        self.backup_desc = QLabel()
        self.backup_desc.setObjectName("Muted")
        self.backup_desc.setWordWrap(True)
        info.addWidget(self.backup_title)
        info.addWidget(self.backup_desc)
        dl.addLayout(info, 1)

        self.exp_btn = QPushButton()
        self.exp_btn.clicked.connect(self._export_db)
        self.imp_btn = QPushButton()
        self.imp_btn.clicked.connect(self._import_db)
        self.sb_btn = QPushButton()
        self.sb_btn.setObjectName("Accent2Btn")
        self.sb_btn.clicked.connect(self._launch_sandbox)
        dl.addWidget(self.exp_btn)
        dl.addWidget(self.imp_btn)
        dl.addWidget(self.sb_btn)
        lay.addWidget(diag_card)

        bl_card = QFrame()
        bl_card.setObjectName("Card")
        bl_lay = QVBoxLayout(bl_card)
        bl_lay.setContentsMargins(16, 14, 16, 14)
        self.bl_title = QLabel()
        self.bl_title.setObjectName("SectionTitle")
        bl_box = QPlainTextEdit(", ".join(SafetyGuard.get_blocklist()))
        bl_box.setReadOnly(True)
        bl_box.setMaximumHeight(130)
        bl_lay.addWidget(self.bl_title)
        bl_lay.addWidget(bl_box)
        lay.addWidget(bl_card)
        lay.addStretch(1)
        return w

    def _build_logs_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.logs_title_lbl = QLabel()
        self.logs_title_lbl.setObjectName("SectionTitle")
        self.open_logs_btn = QPushButton()
        self.open_logs_btn.clicked.connect(lambda: os.startfile(str(get_log_dir())))
        self.clr_logs_btn = QPushButton()
        bar.addWidget(self.logs_title_lbl)
        bar.addStretch(1)
        bar.addWidget(self.open_logs_btn)
        bar.addWidget(self.clr_logs_btn)
        lay.addLayout(bar)

        self.logs_box = QPlainTextEdit()
        self.logs_box.setReadOnly(True)
        self.logs_box.setStyleSheet("font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 11px;")
        for line in get_recent_logs():
            self.logs_box.appendPlainText(line)
        self.clr_logs_btn.clicked.connect(self.logs_box.clear)
        add_log_listener(self._append_log)
        lay.addWidget(self.logs_box, 1)
        return w

    def retranslate_ui(self) -> None:
        self.header.set_text(tr("settings.title"), tr("dashboard.quick_settings_sub"))
        self.save_btn.setText(tr("settings.save_btn"))
        self.tabs.setTabText(0, tr("settings.tab_general"))
        self.tabs.setTabText(1, tr("settings.tab_overlay"))
        self.tabs.setTabText(2, tr("settings.tab_engine"))
        self.tabs.setTabText(3, tr("settings.tab_safety"))
        self.tabs.setTabText(4, tr("settings.tab_logs"))

        self.lang_label.setText(tr("settings.language"))
        self.lang_hint.setText(tr("settings.language_hint"))
        # Sync combo selection cleanly without re-firing signal
        cur = get_language_manager().current_language
        idx = self.lang_combo.findData(cur)
        if idx >= 0 and self.lang_combo.currentIndex() != idx:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx)
            self.lang_combo.blockSignals(False)

        self.auto_attach_chk.setText(tr("settings.auto_attach"))
        self.auto_attach_hint.setText(tr("settings.auto_attach_hint"))
        self.start_min_chk.setText(tr("settings.start_minimized"))
        self.close_tray_chk.setText(tr("settings.close_to_tray"))
        self.storage_title_lbl.setText(tr("settings.storage_mode"))
        self.storage_lbl.setText(
            tr("settings.storage_portable")
            if is_portable_mode()
            else tr("settings.storage_appdata", path=get_data_dir())
        )
        self.open_data_btn.setText(tr("settings.open_data_folder"))

        self.ov_hk_lbl.setText(tr("settings.overlay_hotkey"))
        self.hud_hk_lbl.setText(tr("settings.hud_hotkey"))
        self.opacity_lbl.setText(tr("settings.overlay_opacity"))
        self.opacity_hint.setText(tr("settings.overlay_opacity_hint"))
        self.hud_pos_lbl.setText(tr("settings.hud_position"))
        for i, (_pid, tk) in enumerate(_HUD_POS_OPTIONS):
            self.hud_pos.setItemText(i, tr(tk))
        self.quick_test_lbl.setText(tr("settings.quick_test"))
        self.t_ov_btn.setText(tr("settings.test_overlay"))
        self.t_hud_btn.setText(tr("settings.test_hud"))
        self.overlay_note.setText(tr("settings.overlay_note"))

        self.freeze_lbl.setText(tr("settings.freeze_interval"))
        self.freeze_hint.setText(tr("settings.freeze_interval_hint"))
        self.tel_lbl.setText(tr("settings.telemetry_interval"))
        self.tel_hint.setText(tr("settings.telemetry_interval_hint"))
        self.max_scan_lbl.setText(tr("settings.max_scan_results"))
        self.custom_dirs_lbl.setText(tr("settings.custom_dirs"))
        self.add_d_btn.setText(tr("settings.add_folder"))
        self.rm_d_btn.setText(tr("settings.remove_selected"))

        self.cat_title_lbl.setText(tr("catalog.sources_title"))
        self.cat_hint_lbl.setText(tr("catalog.sources_hint"))
        self.src_name_edit.setPlaceholderText(tr("catalog.source_name_ph"))
        self.src_loc_edit.setPlaceholderText(tr("catalog.source_loc_ph"))
        self.src_type_combo.setItemText(0, tr("catalog.source_type_local"))
        self.src_type_combo.setItemText(1, tr("catalog.source_type_remote"))
        self.add_src_btn.setText(tr("catalog.add_source_btn"))
        self.rm_src_btn.setText(tr("catalog.remove_source_btn"))
        self.sync_src_btn.setText(tr("catalog.sync_now_btn"))
        self.sources_table.setHorizontalHeaderLabels([
            tr("catalog.source_col_name"),
            tr("catalog.source_col_type"),
            tr("catalog.source_col_status"),
            tr("catalog.source_col_loc"),
        ])
        self._refresh_catalog_sources()

        self.backup_title.setText(tr("settings.backup_title"))
        self.backup_desc.setText(tr("settings.backup_desc"))
        self.exp_btn.setText(tr("settings.export_db"))
        self.imp_btn.setText(tr("settings.import_db"))
        self.sb_btn.setText(tr("settings.launch_sandbox"))
        self.bl_title.setText(tr("settings.blocklist_title"))

        self.logs_title_lbl.setText(tr("settings.logs_title"))
        self.open_logs_btn.setText(tr("settings.open_log_folder"))
        self.clr_logs_btn.setText(tr("settings.clear_view"))

    def _on_language_selected(self, _idx: int) -> None:
        code = str(self.lang_combo.currentData() or "en_US")
        mgr = get_language_manager()
        if code == mgr.current_language:
            return
        self.config.language = code
        self.config.save()
        mgr.set_language(code)
        meta = mgr.get_meta(code)
        self.status_toast.emit("success", tr("settings.language_switched", name=meta.native_name))

    def _append_log(self, msg: str) -> None:
        try:
            self.logs_box.appendPlainText(msg)
        except RuntimeError:
            pass

    def _add_custom_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("settings.pick_custom_dir"))
        if d:
            self.custom_dirs_list.addItem(d)

    def _rm_custom_dir(self) -> None:
        row = self.custom_dirs_list.currentRow()
        if row >= 0:
            self.custom_dirs_list.takeItem(row)

    def _refresh_catalog_sources(self) -> None:
        sources = self.catalog_mgr.list_sources()
        self.sources_table.setRowCount(len(sources))
        for r, s in enumerate(sources):
            it = QTableWidgetItem(s.name)
            it.setData(Qt.ItemDataRole.UserRole, s.id)
            self.sources_table.setItem(r, 0, it)
            self.sources_table.setItem(r, 1, QTableWidgetItem(s.source_type))
            self.sources_table.setItem(r, 2, QTableWidgetItem(s.last_status or "—"))
            self.sources_table.setItem(r, 3, QTableWidgetItem(s.location))

    def _add_catalog_source(self) -> None:
        loc = self.src_loc_edit.text().strip()
        stype = str(self.src_type_combo.currentData() or "local_file")
        if not loc:
            return
        name = self.src_name_edit.text().strip() or (Path(loc).stem if stype == "local_file" else loc)
        self.catalog_mgr.add_source(name, stype, loc)
        self.src_name_edit.clear()
        self.src_loc_edit.clear()
        self._refresh_catalog_sources()
        self.status_toast.emit("success", tr("catalog.source_added_toast", name=name))

    def _remove_catalog_source(self) -> None:
        row = self.sources_table.currentRow()
        if row < 0:
            return
        sid = str(self.sources_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        if not self.catalog_mgr.remove_source(sid):
            self.status_toast.emit("warning", tr("catalog.source_bundled_locked"))
            return
        self._refresh_catalog_sources()

    def _sync_catalog_sources(self) -> None:
        self.status_toast.emit("info", tr("catalog.sync_started"))
        self.catalog_mgr.sync_sources_async()

    def _on_catalog_sync_done(self, ok: bool, msg: str) -> None:
        self._refresh_catalog_sources()
        self.status_toast.emit("success" if ok else "warning", tr("catalog.sync_done", msg=msg))

    def _save(self) -> None:
        self.config.language = str(self.lang_combo.currentData() or self.config.language or "en_US")
        self.config.auto_attach_on_launch = self.auto_attach_chk.isChecked()
        self.config.start_minimized_to_tray = self.start_min_chk.isChecked()
        self.config.minimize_to_tray_on_close = self.close_tray_chk.isChecked()
        self.config.overlay_hotkey = self.ov_hk.hotkey() or "Alt+W"
        self.config.hud_hotkey = self.hud_hk.hotkey() or "Alt+H"
        self.config.overlay_opacity = self.opacity_sl.value() / 100.0
        self.config.hud_position = str(self.hud_pos.currentData() or "Top-Right")
        self.config.freeze_interval_ms = self.freeze_spin.value()
        self.config.telemetry_refresh_ms = self.tel_spin.value()
        self.config.max_scan_results = self.max_scan_spin.value()
        self.config.custom_game_dirs = [
            self.custom_dirs_list.item(i).text() for i in range(self.custom_dirs_list.count())
        ]
        self.config.save()
        self.config_saved.emit()
        self.status_toast.emit("success", tr("settings.saved_toast"))

    def _export_db(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("settings.export_db_title"), "vortex_backup.json", "JSON (*.json)")
        if path:
            self.db.export_backup_json(Path(path))
            self.status_toast.emit("success", tr("settings.export_db_success", file=Path(path).name))

    def _import_db(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("settings.import_db_title"), "", "JSON (*.json)")
        if path:
            try:
                cnt = self.db.import_backup_json(Path(path))
                self.status_toast.emit("success", tr("settings.import_db_success", count=cnt))
            except Exception as exc:
                self.status_toast.emit("error", tr("settings.import_db_error", error=exc))

    def _launch_sandbox(self) -> None:
        script = get_resource_path("diagnostics", "test_target_dummy.py")
        if not script.exists():
            script = get_resource_path("tests", "test_target_dummy.py")
        if not script.exists():
            self.status_toast.emit("error", tr("settings.sandbox_missing"))
            return
        py = sys.executable if not getattr(sys, "frozen", False) else "python"
        try:
            self._sandbox_proc = subprocess.Popen(
                [py, str(script)],
                creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == "win32" else 0,
            )
            self.sandbox_launched.emit(self._sandbox_proc.pid, "Sandbox Target")
            self.status_toast.emit("success", tr("settings.sandbox_launched", pid=self._sandbox_proc.pid))
        except Exception as exc:
            self.status_toast.emit("error", tr("settings.sandbox_error", error=exc))
