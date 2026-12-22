"""VORTEX Engineering Studio view — analysis, discovery, research, generators & trust keys."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.crypto import TrustKeyStore
from ...core.database import Database
from ...core.models import Game
from ...localization import fmt_bytes, tr
from ...services.catalog_manager import CatalogManager
from ...services.mod_manager import ModManager
from ...services.trainer_engine import TrainerEngine
from ...studio.content_importer import ContentImportInspector
from ...studio.file_analyzer import FileAnalysisSummary, GameFileAnalyzer
from ...studio.game_analyzer import GameAnalyzer
from ...studio.games import GameAdapterRegistry
from ...studio.memory_research import MemoryResearchService
from ...studio.mod_discovery import ModDiscoveryService
from ...studio.mod_generator import ModGenerator
from ...studio.trainer_generator import TrainerGenerator
from ..theme import TOKENS
from ..widgets.ui_kit import PageHeader
from .scanner_panel import ScannerPanel


class StudioView(QWidget):
    status_toast = Signal(str, str)

    def __init__(
        self,
        db: Database,
        engine: TrainerEngine,
        mod_mgr: ModManager,
        catalog_mgr: CatalogManager,
        keystore: TrustKeyStore,
        game_analyzer: GameAnalyzer,
        file_analyzer: GameFileAnalyzer,
        discovery_svc: ModDiscoveryService,
        research_svc: MemoryResearchService,
        mod_gen: ModGenerator,
        trainer_gen: TrainerGenerator,
        importer: ContentImportInspector,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = engine
        self.mod_mgr = mod_mgr
        self.catalog_mgr = catalog_mgr
        self.keystore = keystore
        self.game_analyzer = game_analyzer
        self.file_analyzer = file_analyzer
        self.discovery_svc = discovery_svc
        self.research_svc = research_svc
        self.mod_gen = mod_gen
        self.trainer_gen = trainer_gen
        self.importer = importer
        self.game_adapters = GameAdapterRegistry()
        self._last_file_summary: Optional[FileAnalysisSummary] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(12)

        self.header = PageHeader()
        root.addWidget(self.header)

        # Target Game Selector Toolbar
        bar = QFrame()
        bar.setObjectName("ToolbarCard")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(10)
        self.game_lbl = QLabel()
        self.game_combo = QComboBox()
        self.game_combo.setMinimumWidth(280)
        self.game_combo.currentIndexChanged.connect(self._on_game_changed)
        self.analyze_btn = QPushButton()
        self.analyze_btn.setObjectName("PrimaryBtn")
        self.analyze_btn.clicked.connect(self._run_full_analysis)
        bl.addWidget(self.game_lbl)
        bl.addWidget(self.game_combo, 1)
        bl.addWidget(self.analyze_btn)
        root.addWidget(bar)

        # Progress & Stage indicator
        prog_row = QHBoxLayout()
        self.stage_lbl = QLabel()
        self.stage_lbl.setObjectName("Aux")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setTextVisible(False)
        prog_row.addWidget(self.stage_lbl)
        prog_row.addWidget(self.progress_bar, 1)
        root.addLayout(prog_row)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_analyzer_tab(), "")
        self.tabs.addTab(self._build_files_tab(), "")
        self.tabs.addTab(self._build_research_tab(), "")
        self.tabs.addTab(self._build_generators_tab(), "")
        self.tabs.addTab(self._build_security_tab(), "")
        self.scanner_panel = ScannerPanel(self.engine)
        self.scanner_panel.status_toast.connect(self.status_toast.emit)
        self.tabs.addTab(self.scanner_panel, "")
        root.addWidget(self.tabs, 1)

        self.retranslate_ui()
        self.refresh()

    # ---------------- TABS ----------------
    def _build_analyzer_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        self.report_title_lbl = QLabel()
        self.report_title_lbl.setObjectName("SectionTitle")
        self.report_box = QPlainTextEdit()
        self.report_box.setReadOnly(True)
        self.report_box.setMaximumHeight(175)
        self.report_box.setStyleSheet("font-family: 'Cascadia Code', monospace; font-size: 11px;")
        lay.addWidget(self.report_title_lbl)
        lay.addWidget(self.report_box)

        self.opps_title_lbl = QLabel()
        self.opps_title_lbl.setObjectName("SectionTitle")
        self.opps_table = QTableWidget(0, 5)
        self.opps_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.opps_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.opps_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.opps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.opps_title_lbl)
        lay.addWidget(self.opps_table, 1)
        return w

    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        act = QHBoxLayout()
        self.scan_files_btn = QPushButton()
        self.scan_files_btn.setObjectName("PrimaryBtn")
        self.scan_files_btn.clicked.connect(self._scan_files)
        self.extract_btn = QPushButton()
        self.extract_btn.clicked.connect(self._extract_selected_file)
        self.inspect_ext_btn = QPushButton()
        self.inspect_ext_btn.setObjectName("Accent2Btn")
        self.inspect_ext_btn.clicked.connect(self._inspect_external_file)
        act.addWidget(self.scan_files_btn)
        act.addWidget(self.extract_btn)
        act.addStretch(1)
        act.addWidget(self.inspect_ext_btn)
        lay.addLayout(act)

        self.files_table = QTableWidget(0, 5)
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.files_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.files_table, 1)
        return w

    def _build_research_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        act = QHBoxLayout()
        self.rec_disc_btn = QPushButton()
        self.rec_disc_btn.setObjectName("PrimaryBtn")
        self.rec_disc_btn.clicked.connect(self._record_discovery)
        self.obs_disc_btn = QPushButton()
        self.obs_disc_btn.clicked.connect(self._observe_selected_discovery)
        self.val_disc_btn = QPushButton()
        self.val_disc_btn.setObjectName("Accent2Btn")
        self.val_disc_btn.clicked.connect(self._validate_selected_discovery)
        self.stale_disc_btn = QPushButton()
        self.stale_disc_btn.clicked.connect(self._mark_selected_stale)
        act.addWidget(self.rec_disc_btn)
        act.addWidget(self.obs_disc_btn)
        act.addWidget(self.val_disc_btn)
        act.addWidget(self.stale_disc_btn)
        act.addStretch(1)
        lay.addLayout(act)

        self.disc_table = QTableWidget(0, 5)
        self.disc_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.disc_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.disc_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.disc_table, 1)
        return w

    def _build_generators_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)

        # Mod Generator card
        mcard = QFrame()
        mcard.setObjectName("Card")
        ml = QVBoxLayout(mcard)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(8)
        self.gen_mod_title = QLabel()
        self.gen_mod_title.setObjectName("SectionTitle")
        ml.addWidget(self.gen_mod_title)
        mrow = QHBoxLayout()
        self.mod_name_edit = QLineEdit()
        self.mod_target_edit = QLineEdit()
        self.mod_overrides_edit = QLineEdit()
        self.gen_mod_btn = QPushButton()
        self.gen_mod_btn.setObjectName("PrimaryBtn")
        self.gen_mod_btn.clicked.connect(self._generate_config_mod)
        mrow.addWidget(self.mod_name_edit, 1)
        mrow.addWidget(self.mod_target_edit, 1)
        mrow.addWidget(self.mod_overrides_edit, 2)
        mrow.addWidget(self.gen_mod_btn)
        ml.addLayout(mrow)
        lay.addWidget(mcard)

        # Trainer Generator card
        tcard = QFrame()
        tcard.setObjectName("Card")
        tl = QVBoxLayout(tcard)
        tl.setContentsMargins(16, 14, 16, 14)
        tl.setSpacing(8)
        self.gen_trainer_title = QLabel()
        self.gen_trainer_title.setObjectName("SectionTitle")
        self.gen_trainer_hint = QLabel()
        self.gen_trainer_hint.setObjectName("Aux")
        self.gen_trainer_hint.setWordWrap(True)
        tl.addWidget(self.gen_trainer_title)
        tl.addWidget(self.gen_trainer_hint)
        trow = QHBoxLayout()
        self.trainer_name_edit = QLineEdit()
        self.sign_pkg_chk = QCheckBox()
        self.sign_pkg_chk.setChecked(True)
        self.gen_trainer_btn = QPushButton()
        self.gen_trainer_btn.setObjectName("PrimaryBtn")
        self.gen_trainer_btn.clicked.connect(self._generate_signed_trainer)
        trow.addWidget(self.trainer_name_edit, 2)
        trow.addWidget(self.sign_pkg_chk)
        trow.addWidget(self.gen_trainer_btn)
        tl.addLayout(trow)
        lay.addWidget(tcard)

        self.gen_history_title = QLabel()
        self.gen_history_title.setObjectName("SectionTitle")
        self.gen_history_table = QTableWidget(0, 4)
        self.gen_history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.gen_history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.gen_history_title)
        lay.addWidget(self.gen_history_table, 1)
        return w

    def _build_security_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        kbar = QHBoxLayout()
        self.keys_title_lbl = QLabel()
        self.keys_title_lbl.setObjectName("SectionTitle")
        self.gen_key_btn = QPushButton()
        self.gen_key_btn.setObjectName("PrimaryBtn")
        self.gen_key_btn.clicked.connect(self._ensure_key)
        self.rotate_key_btn = QPushButton()
        self.rotate_key_btn.clicked.connect(self._rotate_key)
        self.revoke_key_btn = QPushButton()
        self.revoke_key_btn.setObjectName("DangerBtn")
        self.revoke_key_btn.clicked.connect(self._revoke_selected_key)
        kbar.addWidget(self.keys_title_lbl)
        kbar.addStretch(1)
        kbar.addWidget(self.gen_key_btn)
        kbar.addWidget(self.rotate_key_btn)
        kbar.addWidget(self.revoke_key_btn)
        lay.addLayout(kbar)

        self.keys_table = QTableWidget(0, 5)
        self.keys_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.keys_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.keys_table.setMaximumHeight(160)
        self.keys_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.keys_table)

        abar = QHBoxLayout()
        self.audits_title_lbl = QLabel()
        self.audits_title_lbl.setObjectName("SectionTitle")
        self.approve_imp_btn = QPushButton()
        self.approve_imp_btn.setObjectName("Accent2Btn")
        self.approve_imp_btn.clicked.connect(self._approve_selected_audit)
        abar.addWidget(self.audits_title_lbl)
        abar.addStretch(1)
        abar.addWidget(self.approve_imp_btn)
        lay.addLayout(abar)

        self.audits_table = QTableWidget(0, 5)
        self.audits_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.audits_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.audits_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.audits_table, 1)
        return w

    # ---------------- RETRANSLATE & REFRESH ----------------
    def retranslate_ui(self) -> None:
        self.header.set_text(tr("studio.title"), tr("studio.subtitle"))
        self.game_lbl.setText(tr("studio.game_label"))
        self.analyze_btn.setText(tr("studio.analyze_btn"))
        self.stage_lbl.setText(tr("studio.stage_idle"))

        self.tabs.setTabText(0, tr("studio.tab_analyzer"))
        self.tabs.setTabText(1, tr("studio.tab_files"))
        self.tabs.setTabText(2, tr("studio.tab_research"))
        self.tabs.setTabText(3, tr("studio.tab_generators"))
        self.tabs.setTabText(4, tr("studio.tab_security"))
        self.tabs.setTabText(5, tr("studio.tab_scanner"))
        self.scanner_panel.retranslate_ui()

        self.report_title_lbl.setText(tr("studio.report_title"))
        self.opps_title_lbl.setText(tr("studio.opps_title"))
        self.opps_table.setHorizontalHeaderLabels([
            tr("studio.col_opp_title"),
            tr("studio.col_opp_discipline"),
            tr("studio.col_opp_method"),
            tr("studio.col_opp_conf"),
            tr("studio.col_opp_evidence"),
        ])

        self.scan_files_btn.setText(tr("studio.scan_files_btn"))
        self.extract_btn.setText(tr("studio.extract_btn"))
        self.inspect_ext_btn.setText(tr("studio.inspect_ext_btn"))
        self.files_table.setHorizontalHeaderLabels([
            tr("studio.col_file_path"),
            tr("studio.col_file_cat"),
            tr("studio.col_file_size"),
            tr("studio.col_file_disc"),
            tr("studio.col_file_magic"),
        ])

        self.rec_disc_btn.setText(tr("studio.record_disc_btn"))
        self.obs_disc_btn.setText(tr("studio.observe_disc_btn"))
        self.val_disc_btn.setText(tr("studio.validate_disc_btn"))
        self.stale_disc_btn.setText(tr("studio.mark_stale_btn"))
        self.disc_table.setHorizontalHeaderLabels([
            tr("studio.col_disc_label"),
            tr("studio.col_disc_addr"),
            tr("studio.col_disc_type"),
            tr("studio.col_disc_state"),
            tr("studio.col_disc_build"),
        ])

        self.gen_mod_title.setText(tr("studio.gen_mod_title"))
        self.mod_name_edit.setPlaceholderText(tr("studio.mod_name_ph"))
        self.mod_target_edit.setPlaceholderText(tr("studio.mod_target_ph"))
        self.mod_overrides_edit.setPlaceholderText(tr("studio.mod_overrides_ph"))
        self.gen_mod_btn.setText(tr("studio.gen_mod_btn"))
        self.gen_trainer_title.setText(tr("studio.gen_trainer_title"))
        self.gen_trainer_hint.setText(tr("studio.gen_trainer_hint"))
        self.trainer_name_edit.setPlaceholderText(tr("studio.trainer_name_ph"))
        self.sign_pkg_chk.setText(tr("studio.sign_pkg_chk"))
        self.gen_trainer_btn.setText(tr("studio.gen_trainer_btn"))
        self.gen_history_title.setText(tr("studio.gen_history_title"))
        self.gen_history_table.setHorizontalHeaderLabels([
            tr("mod_editor.name"),
            tr("studio.col_opp_method"),
            tr("studio.col_disc_build"),
            "SHA-256",
        ])

        self.keys_title_lbl.setText(tr("studio.keys_title"))
        self.gen_key_btn.setText(tr("studio.gen_key_btn"))
        self.rotate_key_btn.setText(tr("studio.rotate_key_btn"))
        self.revoke_key_btn.setText(tr("studio.revoke_key_btn"))
        self.keys_table.setHorizontalHeaderLabels([
            tr("studio.col_key_id"),
            tr("studio.col_key_label"),
            tr("studio.col_key_origin"),
            tr("studio.col_key_status"),
            tr("studio.col_key_pub"),
        ])
        self.audits_title_lbl.setText(tr("studio.audits_title"))
        self.approve_imp_btn.setText(tr("studio.approve_import_btn"))
        self.audits_table.setHorizontalHeaderLabels([
            tr("studio.col_audit_name"),
            tr("studio.col_audit_fmt"),
            tr("studio.col_audit_risk"),
            tr("studio.col_audit_lic"),
            tr("studio.col_audit_status"),
        ])

    def refresh(self) -> None:
        cur_id = self.game_combo.currentData()
        self.game_combo.blockSignals(True)
        self.game_combo.clear()
        for g in self.db.list_games():
            self.game_combo.addItem(f"{g.title} ({g.platform})", g.id)
        if cur_id:
            idx = self.game_combo.findData(cur_id)
            if idx >= 0:
                self.game_combo.setCurrentIndex(idx)
        self.game_combo.blockSignals(False)
        self._on_game_changed()
        self._refresh_security_tables()

    def _selected_game(self) -> Optional[Game]:
        gid = self.game_combo.currentData()
        return self.db.get_game(str(gid)) if gid else None

    def _on_game_changed(self, _idx: int = 0) -> None:
        g = self._selected_game()
        if not g:
            self.report_box.setPlainText(tr("studio.no_game"))
            self.opps_table.setRowCount(0)
            self.disc_table.setRowCount(0)
            self.gen_history_table.setRowCount(0)
            return
        rep = self.db.get_latest_engineering_report(g.id)
        if rep:
            self._render_report(rep)
        else:
            self.report_box.setPlainText(tr("studio.report_empty"))
            self.opps_table.setRowCount(0)
        self._refresh_discoveries(g.id)
        self._refresh_generated_mods(g.id)
        self.scanner_panel.set_game_id(g.id)

    def _run_full_analysis(self) -> None:
        g = self._selected_game()
        if not g:
            return
        self.stage_lbl.setText(tr("studio.stage_pe"))
        self.progress_bar.setValue(30)
        rep = self.game_analyzer.analyze_game(g, persist=False)
        self.stage_lbl.setText(tr("studio.stage_files"))
        self.progress_bar.setValue(70)
        fs = self.file_analyzer.scan_directory(g.install_dir)
        self._last_file_summary = fs
        opps = self.discovery_svc.discover(rep, fs)
        rep.opportunities_json = json.dumps([o.to_dict() for o in opps], ensure_ascii=False)
        self.db.insert_engineering_report(rep)
        self._render_report(rep)
        self._render_files(fs)
        self.stage_lbl.setText(tr("studio.stage_done"))
        self.progress_bar.setValue(100)
        self.status_toast.emit("success", f"{g.title}: {len(opps)} opportunities discovered.")

    def _render_report(self, rep) -> None:
        fws = json.loads(rep.mod_frameworks_json or "[]")
        imps = json.loads(rep.imports_summary_json or "{}")
        diff = json.loads(rep.version_diff_json or "{}")
        eng_info = imps.get("engine_adapter", {}) if isinstance(imps.get("engine_adapter"), dict) else {}
        lims = eng_info.get("limitations", [])
        lines = [
            f"EXE: {rep.exe_path or 'N/A'}",
            f"VERSION: {rep.file_version or rep.product_version or 'N/A'}  |  ARCH: {rep.architecture or 'N/A'}  |  SUBSYSTEM: {rep.subsystem or 'N/A'}",
            f"SHA-256: {rep.exe_sha256 or 'N/A'}",
            f"ENGINE: {rep.engine_type or 'unknown'} {rep.engine_variant or ''}  |  FRAMEWORKS: {', '.join(fws) if fws else 'none'}",
            f"IMPORTS: gfx={','.join(imps.get('graphics', [])) or '-'}  sdk={','.join(imps.get('sdks', [])) or '-'}  packed_hint={rep.packed_hint}",
            f"DIFF: {', '.join(diff.get('changes', [])) or 'no changes / first scan'}",
            f"LIMITATIONS: {'; '.join(lims) if lims else 'none reported'}",
            f"ANALYZED AT: {rep.analyzed_at}",
        ]
        g = self._selected_game()
        if g:
            ga = self.game_adapters.find_adapter(g)
            if ga:
                spec = ga.describe(g)
                lines.append(f"GAME ADAPTER: {spec.adapter_id}  |  CONFIGS: {', '.join(spec.config_paths_found) or 'none'}")
        self.report_box.setPlainText("\n".join(lines))

        opps = json.loads(rep.opportunities_json or "[]")
        self.opps_table.setRowCount(len(opps))
        for r, o in enumerate(opps):
            self.opps_table.setItem(r, 0, QTableWidgetItem(str(o.get("title", ""))))
            self.opps_table.setItem(r, 1, QTableWidgetItem(str(o.get("discipline", ""))))
            self.opps_table.setItem(r, 2, QTableWidgetItem(str(o.get("method", ""))))
            self.opps_table.setItem(r, 3, QTableWidgetItem(str(o.get("confidence", ""))))
            self.opps_table.setItem(r, 4, QTableWidgetItem("; ".join(o.get("evidence", []))))

    def _scan_files(self) -> None:
        g = self._selected_game()
        if not g:
            return
        fs = self.file_analyzer.scan_directory(g.install_dir)
        self._last_file_summary = fs
        self._render_files(fs)
        self.status_toast.emit("info", f"Scanned {fs.scanned_count} file(s).")

    def _render_files(self, fs: FileAnalysisSummary) -> None:
        self.files_table.setRowCount(len(fs.all_files))
        for r, f in enumerate(fs.all_files):
            it = QTableWidgetItem(f.rel_path)
            it.setData(Qt.ItemDataRole.UserRole, f.rel_path)
            self.files_table.setItem(r, 0, it)
            self.files_table.setItem(r, 1, QTableWidgetItem(f.category))
            self.files_table.setItem(r, 2, QTableWidgetItem(fmt_bytes(f.size_bytes)))
            self.files_table.setItem(r, 3, QTableWidgetItem(f.discipline))
            self.files_table.setItem(r, 4, QTableWidgetItem(f.magic or f.ext))

    def _extract_selected_file(self) -> None:
        g = self._selected_game()
        row = self.files_table.currentRow()
        if not g or row < 0:
            return
        rel = str(self.files_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        ok, msg, _meta = self.file_analyzer.extract_open_resource(g.install_dir, rel)
        self.status_toast.emit("success" if ok else "warning", msg)

    def _inspect_external_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("studio.inspect_ext_btn"), "")
        if not path:
            return
        g = self._selected_game()
        rec = self.importer.inspect_file(Path(path), game_id=g.id if g else "")
        self._refresh_security_tables()
        self.status_toast.emit(
            "warning" if rec.risk_level in ("high", "blocked") else "success",
            f"{rec.file_name}: {rec.detected_format} (risk={rec.risk_level})",
        )

    def _refresh_discoveries(self, game_id: str) -> None:
        items = self.db.list_memory_discoveries(game_id)
        self.disc_table.setRowCount(len(items))
        for r, d in enumerate(items):
            it = QTableWidgetItem(d.label)
            it.setData(Qt.ItemDataRole.UserRole, d.id)
            self.disc_table.setItem(r, 0, it)
            self.disc_table.setItem(r, 1, QTableWidgetItem(d.address_expr))
            self.disc_table.setItem(r, 2, QTableWidgetItem(f"{d.control_type} / {d.value_type}"))
            self.disc_table.setItem(r, 3, QTableWidgetItem(d.validation_state))
            self.disc_table.setItem(r, 4, QTableWidgetItem(d.build_version or d.build_hash[:8] or "—"))

    def _record_discovery(self) -> None:
        g = self._selected_game()
        if not g:
            return
        label, ok1 = QInputDialog.getText(self, tr("studio.record_disc_btn"), tr("studio.col_disc_label"))
        if not ok1 or not label.strip():
            return
        addr, ok2 = QInputDialog.getText(self, tr("studio.record_disc_btn"), tr("studio.col_disc_addr"), text="0x0")
        if not ok2 or not addr.strip():
            return
        target, ok3 = QInputDialog.getText(self, tr("studio.record_disc_btn"), tr("mod_editor.target_value"), text="100")
        if not ok3:
            return
        self.research_svc.record_discovery(g, label, addr, "int32", target)
        self._refresh_discoveries(g.id)

    def _observe_selected_discovery(self) -> None:
        g = self._selected_game()
        row = self.disc_table.currentRow()
        if not g or row < 0:
            return
        did = str(self.disc_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        ok, msg, _ = self.research_svc.observe_discovery(did, self.engine.mem)
        self._refresh_discoveries(g.id)
        self.status_toast.emit("success" if ok else "warning", msg)

    def _validate_selected_discovery(self) -> None:
        g = self._selected_game()
        row = self.disc_table.currentRow()
        if not g or row < 0:
            return
        did = str(self.disc_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        ok, msg, _ = self.research_svc.validate_discovery(did, self.engine.mem, allow_write=True)
        self._refresh_discoveries(g.id)
        self.status_toast.emit("success" if ok else "warning", msg)

    def _mark_selected_stale(self) -> None:
        g = self._selected_game()
        row = self.disc_table.currentRow()
        if not g or row < 0:
            return
        did = str(self.disc_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        self.research_svc.mark_stale(did)
        self._refresh_discoveries(g.id)

    def _generate_config_mod(self) -> None:
        g = self._selected_game()
        if not g:
            return
        name = self.mod_name_edit.text().strip() or "Studio Config Mod"
        rel = self.mod_target_edit.text().strip()
        try:
            overrides = json.loads(self.mod_overrides_edit.text().strip() or "{}")
        except Exception as exc:
            self.status_toast.emit("error", f"Invalid JSON overrides: {exc}")
            return
        ok, msg, _entry, _rec = self.mod_gen.generate_config_patch_mod(g, name, rel, overrides)
        self.status_toast.emit("success" if ok else "error", msg)
        self._refresh_generated_mods(g.id)

    def _generate_signed_trainer(self) -> None:
        g = self._selected_game()
        if not g:
            return
        discs = self.db.list_memory_discoveries(g.id)
        ok, msg, _pkg, _path = self.trainer_gen.generate_from_discoveries(
            g,
            discs,
            package_name=self.trainer_name_edit.text().strip(),
            sign_package=self.sign_pkg_chk.isChecked(),
            publish_to_catalog=True,
        )
        self.status_toast.emit("success" if ok else "warning", msg)
        self._refresh_security_tables()

    def _refresh_generated_mods(self, game_id: str) -> None:
        recs = self.db.list_generated_mods(game_id)
        self.gen_history_table.setRowCount(len(recs))
        for r, m in enumerate(recs):
            self.gen_history_table.setItem(r, 0, QTableWidgetItem(m.name))
            self.gen_history_table.setItem(r, 1, QTableWidgetItem(m.mod_kind))
            self.gen_history_table.setItem(r, 2, QTableWidgetItem(m.game_version or "—"))
            self.gen_history_table.setItem(r, 3, QTableWidgetItem(m.package_sha256[:16]))

    def _ensure_key(self) -> None:
        tk, _seed = self.keystore.ensure_local_publisher_key()
        self._refresh_security_tables()
        self.status_toast.emit("success", f"Ed25519 local publisher key ready: {tk.key_id}")

    def _rotate_key(self) -> None:
        new_tk, old_kid = self.keystore.rotate_local_publisher_key()
        self._refresh_security_tables()
        self.status_toast.emit("info", f"Rotated local key: {old_kid or 'none'} -> {new_tk.key_id}")

    def _revoke_selected_key(self) -> None:
        row = self.keys_table.currentRow()
        if row < 0:
            return
        kid = str(self.keys_table.item(row, 0).text() or "")
        if self.keystore.revoke_key(kid, reason="Revoked from Studio UI"):
            self._refresh_security_tables()
            self.status_toast.emit("warning", f"Revoked key: {kid}")

    def _approve_selected_audit(self) -> None:
        g = self._selected_game()
        row = self.audits_table.currentRow()
        if not g or row < 0:
            return
        aid = str(self.audits_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        ok, msg = self.importer.approve_and_import(aid, g, self.catalog_mgr, self.engine, self.mod_mgr)
        self._refresh_security_tables()
        self.status_toast.emit("success" if ok else "error", msg)

    def _refresh_security_tables(self) -> None:
        keys = self.keystore.list_trusted_keys()
        self.keys_table.setRowCount(len(keys))
        for r, k in enumerate(keys):
            status = "revoked" if k.revoked else ("active" if k.enabled else "disabled")
            self.keys_table.setItem(r, 0, QTableWidgetItem(k.key_id))
            self.keys_table.setItem(r, 1, QTableWidgetItem(k.label))
            self.keys_table.setItem(r, 2, QTableWidgetItem(k.origin))
            self.keys_table.setItem(r, 3, QTableWidgetItem(status))
            self.keys_table.setItem(r, 4, QTableWidgetItem(k.public_key_hex))

        audits = self.db.list_import_audits()
        self.audits_table.setRowCount(len(audits))
        for r, a in enumerate(audits):
            it = QTableWidgetItem(a.file_name)
            it.setData(Qt.ItemDataRole.UserRole, a.id)
            self.audits_table.setItem(r, 0, it)
            self.audits_table.setItem(r, 1, QTableWidgetItem(a.detected_format))
            self.audits_table.setItem(r, 2, QTableWidgetItem(a.risk_level))
            self.audits_table.setItem(r, 3, QTableWidgetItem(a.license_detected))
            self.audits_table.setItem(r, 4, QTableWidgetItem(a.status))
