"""Dialogs for Nexus Mods Integration & Smart Mod Installation confirmation."""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.config import get_data_dir
from ...core.models import ExternalMod, ExternalModFile
from ...localization import fmt_bytes, fmt_int, tr
from ...services.nexus_client import NexusModsClient
from ...services.smart_installer import InstallPlan
from ..theme import TOKENS
from ..widgets.ui_kit import StatusBadge


class NexusApiKeyDialog(QDialog):
    """Configures the user's personal Nexus Mods API key encrypted via Windows DPAPI."""

    key_changed = Signal()

    def __init__(self, nexus_client: NexusModsClient, parent=None) -> None:
        super().__init__(parent)
        self.nexus_client = nexus_client
        self.setWindowTitle(tr("nexus.api_dialog_title"))
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        hint = QLabel(tr("nexus.api_dialog_hint"))
        hint.setObjectName("Aux")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        form = QFormLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText(tr("nexus.api_key_ph"))
        existing = self.nexus_client.cred_store.load_api_key()
        if existing:
            self.key_edit.setText(existing)
        form.addRow(tr("nexus.api_key_label"), self.key_edit)
        lay.addLayout(form)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setObjectName("Muted")
        lay.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.validate_btn = QPushButton(tr("nexus.api_validate_btn"))
        self.validate_btn.clicked.connect(self._on_validate)
        self.clear_btn = QPushButton(tr("nexus.api_clear_btn"))
        self.clear_btn.setObjectName("DangerBtn")
        self.clear_btn.clicked.connect(self._on_clear)
        self.save_btn = QPushButton(tr("common.save"))
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._on_save)
        close_btn = QPushButton(tr("common.close"))
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.validate_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        btn_row.addWidget(self.save_btn)
        lay.addLayout(btn_row)

    def _on_validate(self) -> None:
        key = self.key_edit.text().strip()
        if not key:
            self.status_lbl.setText(tr("nexus.api_empty"))
            return
        ok, _info, msg = self.nexus_client.validate_api_key(key)
        self.status_lbl.setText(msg)
        self.status_lbl.setStyleSheet(
            f"color: {TOKENS['success'] if ok else TOKENS['error']}; font-weight: 600;"
        )

    def _on_clear(self) -> None:
        self.nexus_client.cred_store.clear_api_key()
        self.key_edit.clear()
        self.status_lbl.setText(tr("nexus.api_cleared"))
        self.status_lbl.setStyleSheet(f"color: {TOKENS['warning']};")
        self.key_changed.emit()

    def _on_save(self) -> None:
        key = self.key_edit.text().strip()
        if not key:
            self.status_lbl.setText(tr("nexus.api_empty"))
            return
        self.nexus_client.cred_store.save_api_key(key)
        self.status_lbl.setText(tr("nexus.api_saved"))
        self.status_lbl.setStyleSheet(f"color: {TOKENS['success']}; font-weight: 600;")
        self.key_changed.emit()
        self.accept()


class NexusModDetailDialog(QDialog):
    """Detailed view of a Nexus Mods catalog entry with Description, Files & Requirements tabs."""

    archive_ready_for_import = Signal(str, object)  # (local_path, ExternalMod)

    def __init__(
        self,
        nexus_client: NexusModsClient,
        ext_mod: ExternalMod,
        files: Optional[List[ExternalModFile]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.nexus_client = nexus_client
        self.ext_mod = ext_mod
        self.files: List[ExternalModFile] = list(files or [])
        self.setWindowTitle(tr("nexus.detail_title", name=ext_mod.name))
        self.resize(760, 540)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # Header card
        hdr = QFrame()
        hdr.setObjectName("CardElevated")
        hl = QVBoxLayout(hdr)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(4)
        title_row = QHBoxLayout()
        t_lbl = QLabel(ext_mod.name)
        t_lbl.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {TOKENS['text_primary']};")
        cat_badge = StatusBadge(ext_mod.category_name or "Mod", "purple")
        stats_lbl = QLabel(
            tr(
                "nexus.card_stats",
                downloads=fmt_int(ext_mod.downloads),
                endorsements=fmt_int(ext_mod.endorsements),
            )
        )
        stats_lbl.setObjectName("Aux")
        title_row.addWidget(t_lbl, 1)
        title_row.addWidget(cat_badge)
        title_row.addWidget(stats_lbl)
        hl.addLayout(title_row)

        meta = QLabel(
            tr(
                "nexus.detail_meta",
                author=ext_mod.author or "—",
                version=ext_mod.version or "—",
                category=ext_mod.category_name or "—",
                updated=ext_mod.updated_at or "—",
            )
        )
        meta.setObjectName("Muted")
        hl.addWidget(meta)
        lay.addWidget(hdr)

        # Inner Tabs
        tabs = QTabWidget()

        # Description
        desc_box = QPlainTextEdit()
        desc_box.setReadOnly(True)
        desc_box.setPlainText(ext_mod.description or ext_mod.summary or "")
        tabs.addTab(desc_box, tr("nexus.detail_desc_tab"))

        # Files
        files_w = QWidget()
        fl = QVBoxLayout(files_w)
        fl.setContentsMargins(0, 6, 0, 0)
        self.files_table = QTableWidget(0, 5)
        self.files_table.setHorizontalHeaderLabels([
            tr("nexus.col_file_name"),
            tr("nexus.col_file_ver"),
            tr("nexus.col_file_cat"),
            tr("nexus.col_file_size"),
            tr("nexus.col_file_date"),
        ])
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.files_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        fl.addWidget(self.files_table, 1)
        if not self.files:
            no_f = QLabel(tr("nexus.no_files"))
            no_f.setObjectName("Muted")
            fl.addWidget(no_f)
        self._populate_files()
        tabs.addTab(files_w, tr("nexus.detail_files_tab"))

        # Requirements
        req_box = QPlainTextEdit()
        req_box.setReadOnly(True)
        req_box.setPlainText(self._format_requirements())
        tabs.addTab(req_box, tr("nexus.detail_reqs_tab"))

        lay.addWidget(tabs, 1)

        # Bottom Actions
        act = QHBoxLayout()
        compat_btn = QPushButton(tr("nexus.check_compat_btn"))
        compat_btn.clicked.connect(
            lambda: QMessageBox.information(self, tr("nexus.check_compat_btn"), tr("nexus.compat_msg"))
        )
        open_btn = QPushButton(tr("nexus.open_page_btn"))
        open_btn.clicked.connect(self._open_page)
        dl_btn = QPushButton(tr("nexus.download_btn"))
        dl_btn.setObjectName("PrimaryBtn")
        dl_btn.clicked.connect(self._download_selected_file)
        close_btn = QPushButton(tr("common.close"))
        close_btn.clicked.connect(self.accept)

        act.addWidget(compat_btn)
        act.addWidget(open_btn)
        act.addStretch(1)
        act.addWidget(dl_btn)
        act.addWidget(close_btn)
        lay.addLayout(act)

    def _populate_files(self) -> None:
        self.files_table.setRowCount(len(self.files))
        for r, f in enumerate(self.files):
            it = QTableWidgetItem(f.name)
            it.setData(Qt.ItemDataRole.UserRole, f)
            self.files_table.setItem(r, 0, it)
            self.files_table.setItem(r, 1, QTableWidgetItem(f.version or "—"))
            self.files_table.setItem(r, 2, QTableWidgetItem(f.category or "—"))
            self.files_table.setItem(r, 3, QTableWidgetItem(fmt_bytes(f.size_bytes)))
            self.files_table.setItem(r, 4, QTableWidgetItem(f.uploaded_at or "—"))
        if self.files:
            self.files_table.selectRow(0)

    def _format_requirements(self) -> str:
        lines: List[str] = []
        try:
            for rq in json.loads(self.ext_mod.requirements_json or "[]"):
                nm = rq.get("modName") or rq.get("url") or "Unknown"
                notes = rq.get("notes") or ""
                lines.append(f"• {nm}" + (f" — {notes}" if notes else ""))
        except Exception:
            pass
        try:
            for dq in json.loads(self.ext_mod.dlc_requirements_json or "[]"):
                exp = (dq.get("gameExpansion") or {}).get("name") or "DLC"
                notes = dq.get("notes") or ""
                lines.append(f"• [DLC] {exp}" + (f" — {notes}" if notes else ""))
        except Exception:
            pass
        return "\n".join(lines) if lines else tr("nexus.no_reqs")

    def _open_page(self) -> None:
        if self.ext_mod.page_url:
            webbrowser.open(self.ext_mod.page_url)

    def _download_selected_file(self) -> None:
        if not self.nexus_client.cred_store.has_api_key():
            QMessageBox.information(self, tr("nexus.download_btn"), tr("nexus.dl_needs_key"))
            return
        row = self.files_table.currentRow()
        if row < 0 or not self.files:
            QMessageBox.warning(self, tr("nexus.download_btn"), tr("nexus.no_files"))
            return
        mf: ExternalModFile = self.files_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        ok, links, msg = self.nexus_client.get_download_links(
            self.ext_mod.game_domain, self.ext_mod.mod_id, mf.file_id
        )
        if not ok or not links:
            QMessageBox.warning(self, tr("nexus.download_btn"), msg)
            return
        uri = str(links[0].get("URI", "")).strip()
        if not uri:
            QMessageBox.warning(self, tr("nexus.download_btn"), "Missing mirror URI.")
            return
        dl_dir = get_data_dir() / "downloads" / self.ext_mod.game_domain
        fname = f"{self.ext_mod.mod_id}_{mf.file_id}_{mf.name}.zip"
        ok_dl, local_path, sha_or_err = self.nexus_client.download_mod_file(uri, dl_dir, fname)
        if not ok_dl:
            QMessageBox.warning(self, tr("nexus.download_btn"), sha_or_err)
            return
        QMessageBox.information(
            self,
            tr("nexus.download_btn"),
            tr("nexus.dl_success", path=local_path, sha=sha_or_err[:16]),
        )
        self.archive_ready_for_import.emit(local_path, self.ext_mod)
        self.accept()


class InstallConfirmDialog(QDialog):
    """Explicit confirmation dialog presenting the full SmartModInstaller inspection plan."""

    def __init__(self, plan: InstallPlan, parent=None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle(tr("installer.confirm_title"))
        self.setMinimumWidth(560)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hdr = QLabel(tr("installer.confirm_header", name=plan.mod_name, version=plan.version))
        hdr.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {TOKENS['text_primary']};")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        risk_tone = {
            "low": "success",
            "medium": "warning",
            "high": "error",
            "blocked": "error",
        }.get(plan.security_risk, "neutral")
        risk_lbl = tr(f"installer.risk_{plan.security_risk}") if plan.security_risk in ("low", "medium", "high", "blocked") else plan.security_risk

        card = QFrame()
        card.setObjectName("CardElevated")
        form = QFormLayout(card)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(6)
        form.addRow(tr("installer.field_format"), QLabel(plan.detected_format))
        form.addRow(tr("installer.field_target"), QLabel(plan.target_subdir or "<game root>"))
        form.addRow(tr("installer.field_risk"), StatusBadge(risk_lbl, risk_tone))
        sha_lbl = QLabel(plan.source_sha256[:24] + "…" if len(plan.source_sha256) > 24 else (plan.source_sha256 or "—"))
        sha_lbl.setObjectName("Mono")
        form.addRow(tr("installer.field_sha"), sha_lbl)
        if plan.fomod and plan.fomod.module_name:
            form.addRow(tr("installer.field_fomod"), QLabel(f"{plan.fomod.module_name} ({len(plan.fomod.steps)} steps)"))
        if plan.missing_dependencies:
            miss_lbl = QLabel(", ".join(plan.missing_dependencies))
            miss_lbl.setStyleSheet(f"color: {TOKENS['warning']}; font-weight: 600;")
            miss_lbl.setWordWrap(True)
            form.addRow(tr("installer.field_deps"), miss_lbl)
        if plan.conflicts:
            cf_lbl = QLabel(", ".join(plan.conflicts))
            cf_lbl.setStyleSheet(f"color: {TOKENS['error']}; font-weight: 600;")
            cf_lbl.setWordWrap(True)
            form.addRow(tr("installer.field_conflicts"), cf_lbl)
        bk_lbl = QLabel(plan.backup_strategy)
        bk_lbl.setObjectName("Aux")
        bk_lbl.setWordWrap(True)
        form.addRow(tr("installer.field_backup"), bk_lbl)
        lay.addWidget(card)

        # Files & findings preview
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setMaximumHeight(160)
        lines: List[str] = []
        if plan.findings:
            lines.append(tr("installer.field_findings"))
            for fn in plan.findings:
                lines.append(f"  • {fn}")
            lines.append("")
        lines.append(tr("installer.field_files", count=len(plan.target_files)))
        for fp in plan.target_files[:60]:
            lines.append(f"  - {fp}")
        if len(plan.target_files) > 60:
            lines.append(f"  ... (+{len(plan.target_files) - 60} more)")
        preview.setPlainText("\n".join(lines))
        lay.addWidget(preview)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_b = btns.button(QDialogButtonBox.StandardButton.Ok)
        cancel_b = btns.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_b:
            ok_b.setText(tr("installer.install_confirm_btn"))
            ok_b.setObjectName("PrimaryBtn")
            ok_b.setEnabled(plan.can_install and plan.security_risk != "blocked")
        if cancel_b:
            cancel_b.setText(tr("common.cancel"))
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
