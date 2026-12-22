"""Dialogs for inspecting/importing trainers and browsing universal deduplicated trainer sources."""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...core.models import ExternalTrainerEntry, Game
from ...localization import tr
from ...runtime import (
    MODE_MANAGED_EXTERNAL,
    MODE_NATIVE_API,
    MODE_SCRIPT_ADAPTER,
    MODE_TABLE_PARSER,
    TrainerInspectionReport,
    TrainerPackageInspector,
    UniversalTrainerCatalog,
)
from ..theme import TOKENS
from ..widgets.ui_kit import StatusBadge


class TrainerImportDialog(QDialog):
    """Read-only inspection and explicit-approval import/launch dialog for any trainer file."""

    approved_import = Signal(object)  # TrainerInspectionReport
    approved_external_launch = Signal(object)  # TrainerInspectionReport

    def __init__(self, inspector: TrainerPackageInspector, game: Game, parent=None) -> None:
        super().__init__(parent)
        self.inspector = inspector
        self.game = game
        self.report: Optional[TrainerInspectionReport] = None
        self.setWindowTitle(tr("trainer_import.dialog_title"))
        self.resize(640, 520)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        top = QHBoxLayout()
        hint = QLabel(tr("trainer_import.pick_hint"))
        hint.setObjectName("Aux")
        hint.setWordWrap(True)
        pick_btn = QPushButton(tr("trainer_import.select_btn"))
        pick_btn.setObjectName("PrimaryBtn")
        pick_btn.clicked.connect(self._pick_file)
        top.addWidget(hint, 1)
        top.addWidget(pick_btn)
        lay.addLayout(top)

        self.card = QFrame()
        self.card.setObjectName("CardElevated")
        self.form = QFormLayout(self.card)
        self.form.setContentsMargins(14, 12, 14, 12)
        self.form.setSpacing(6)
        self.lbl_fmt = QLabel("—")
        self.lbl_mode = QLabel("—")
        self.lbl_risk = StatusBadge("—", "neutral")
        self.lbl_sha = QLabel("—")
        self.lbl_sha.setObjectName("Mono")
        self.lbl_arch = QLabel("—")
        self.lbl_auth = QLabel("—")
        self.lbl_net = QLabel("—")
        self.form.addRow(tr("trainer_import.field_format"), self.lbl_fmt)
        self.form.addRow(tr("trainer_import.field_mode"), self.lbl_mode)
        self.form.addRow(tr("trainer_import.field_risk"), self.lbl_risk)
        self.form.addRow(tr("trainer_import.field_sha"), self.lbl_sha)
        self.form.addRow(tr("trainer_import.field_arch"), self.lbl_arch)
        self.form.addRow(tr("trainer_import.field_auth"), self.lbl_auth)
        self.form.addRow(tr("trainer_import.field_net"), self.lbl_net)
        lay.addWidget(self.card)

        self.details_box = QPlainTextEdit()
        self.details_box.setReadOnly(True)
        lay.addWidget(self.details_box, 1)

        btns = QHBoxLayout()
        self.import_btn = QPushButton(tr("trainer_import.confirm_btn"))
        self.import_btn.setObjectName("PrimaryBtn")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._on_approve_import)
        self.launch_btn = QPushButton(tr("trainer_import.launch_ext_btn"))
        self.launch_btn.setObjectName("Accent2Btn")
        self.launch_btn.setEnabled(False)
        self.launch_btn.clicked.connect(self._on_approve_launch)
        close_btn = QPushButton(tr("common.close"))
        close_btn.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        btns.addWidget(self.import_btn)
        btns.addWidget(self.launch_btn)
        lay.addLayout(btns)

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("trainer_import.pick_title"), "", tr("trainer_import.pick_filter")
        )
        if not path:
            return
        self.load_path(Path(path))

    def load_path(self, path: Path) -> None:
        rep = self.inspector.inspect_file(path)
        self.report = rep
        self.lbl_fmt.setText(rep.detected_format)
        self.lbl_mode.setText(tr(f"runtime.mode_{rep.integration_mode}"))
        tone = {"low": "success", "medium": "warning", "high": "error", "blocked": "error"}.get(rep.security_risk, "neutral")
        self.lbl_risk.set_status(rep.security_risk.upper(), tone)
        self.lbl_sha.setText(rep.sha256[:28] + "…" if len(rep.sha256) > 28 else (rep.sha256 or "—"))
        self.lbl_arch.setText(rep.architecture or "—")
        if rep.detected_format == "standalone_exe":
            self.lbl_auth.setText(tr("trainer_import.auth_present") if rep.signed_authenticode else tr("trainer_import.auth_unsigned"))
        else:
            self.lbl_auth.setText(rep.ed25519_trust or "—")
        self.lbl_net.setText(", ".join(rep.network_imports) if rep.network_imports else "—")

        lines: List[str] = [tr("trainer_import.field_findings")]
        for fn in rep.findings:
            lines.append(f"  • {fn}")
        lines.append("")
        lines.append(tr("trainer_import.field_features", count=len(rep.features)))
        for f in rep.features[:40]:
            nm = f.get("name", f.get("feature_id", "item"))
            hk = f.get("hotkey", "")
            lines.append(f"  - {nm}" + (f" [{hk}]" if hk else ""))
        self.details_box.setPlainText("\n".join(lines))

        blocked = rep.security_risk == "blocked"
        self.import_btn.setEnabled(not blocked and rep.can_import and rep.integration_mode in (MODE_NATIVE_API, MODE_TABLE_PARSER, MODE_SCRIPT_ADAPTER))
        self.launch_btn.setEnabled(not blocked and rep.can_launch_external and rep.integration_mode == MODE_MANAGED_EXTERNAL)

    def _on_approve_import(self) -> None:
        if not self.report or self.report.security_risk == "blocked":
            QMessageBox.warning(self, tr("trainer_import.dialog_title"), tr("trainer_import.blocked_msg"))
            return
        self.approved_import.emit(self.report)
        self.accept()

    def _on_approve_launch(self) -> None:
        if not self.report or self.report.security_risk == "blocked":
            QMessageBox.warning(self, tr("trainer_import.dialog_title"), tr("trainer_import.blocked_msg"))
            return
        self.approved_external_launch.emit(self.report)
        self.accept()


class UniversalCatalogDialog(QDialog):
    """Displays declared capabilities of all trainer sources & deduplicated entries for the active game."""

    import_local_requested = Signal()

    def __init__(self, catalog: UniversalTrainerCatalog, game: Game, parent=None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self.game = game
        self.setWindowTitle(tr("sources_dialog.title"))
        self.resize(780, 560)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hint = QLabel(tr("sources_dialog.hint"))
        hint.setObjectName("Aux")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.src_table = QTableWidget(0, 4)
        self.src_table.setHorizontalHeaderLabels([
            tr("sources_dialog.col_source"),
            tr("sources_dialog.col_api"),
            tr("sources_dialog.col_dl"),
            tr("sources_dialog.col_policy"),
        ])
        self.src_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.src_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.src_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.src_table.setMaximumHeight(185)
        lay.addWidget(self.src_table)

        bar = QHBoxLayout()
        res_lbl = QLabel(tr("sources_dialog.results_title"))
        res_lbl.setObjectName("SectionTitle")
        search_btn = QPushButton(tr("sources_dialog.search_btn"))
        search_btn.setObjectName("PrimaryBtn")
        search_btn.clicked.connect(lambda: self._load_entries(include_remote=True))
        open_src_btn = QPushButton(tr("sources_dialog.open_url_btn"))
        open_src_btn.clicked.connect(self._open_selected_source)
        imp_btn = QPushButton(tr("sources_dialog.import_local_btn"))
        imp_btn.setObjectName("Accent2Btn")
        imp_btn.clicked.connect(lambda: (self.import_local_requested.emit(), self.accept()))
        bar.addWidget(res_lbl)
        bar.addStretch(1)
        bar.addWidget(search_btn)
        bar.addWidget(open_src_btn)
        bar.addWidget(imp_btn)
        lay.addLayout(bar)

        self.res_table = QTableWidget(0, 5)
        self.res_table.setHorizontalHeaderLabels([
            tr("sources_dialog.col_name"),
            tr("sources_dialog.col_author"),
            tr("sources_dialog.col_ver"),
            tr("sources_dialog.col_mode"),
            tr("sources_dialog.col_sources_cnt"),
        ])
        self.res_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.res_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.res_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.res_table, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton(tr("common.close"))
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        lay.addLayout(close_row)

        self._load_sources()
        self._load_entries(include_remote=False)

    def _load_sources(self) -> None:
        caps = self.catalog.list_capabilities()
        self.src_table.setRowCount(len(caps))
        for r, c in enumerate(caps):
            it = QTableWidgetItem(c.display_name)
            it.setData(Qt.ItemDataRole.UserRole, c.base_url)
            self.src_table.setItem(r, 0, it)
            self.src_table.setItem(r, 1, QTableWidgetItem(tr("sources_dialog.cap_yes") if c.supports_api else tr("sources_dialog.cap_no")))
            self.src_table.setItem(r, 2, QTableWidgetItem(tr("sources_dialog.cap_yes") if c.supports_direct_download else tr("sources_dialog.cap_no")))
            self.src_table.setItem(r, 3, QTableWidgetItem(c.policy_note))

    def _load_entries(self, *, include_remote: bool) -> None:
        entries: List[ExternalTrainerEntry] = self.catalog.search_game(self.game, include_remote=include_remote)
        self.res_table.setRowCount(len(entries))
        for r, e in enumerate(entries):
            it = QTableWidgetItem(e.name)
            it.setData(Qt.ItemDataRole.UserRole, e.page_url)
            self.res_table.setItem(r, 0, it)
            self.res_table.setItem(r, 1, QTableWidgetItem(e.author or "—"))
            self.res_table.setItem(r, 2, QTableWidgetItem(e.version or "—"))
            self.res_table.setItem(r, 3, QTableWidgetItem(tr(f"runtime.mode_{e.integration_mode}")))
            try:
                srcs = json.loads(e.sources_json or "[]")
            except Exception:
                srcs = []
            self.res_table.setItem(r, 4, QTableWidgetItem(str(len(srcs))))

    def _open_selected_source(self) -> None:
        row = self.res_table.currentRow()
        if row >= 0:
            url = str(self.res_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
            if url.startswith("http"):
                webbrowser.open(url)
                return
        srow = self.src_table.currentRow()
        if srow >= 0:
            url = str(self.src_table.item(srow, 0).data(Qt.ItemDataRole.UserRole) or "")
            if url.startswith("http"):
                webbrowser.open(url)
