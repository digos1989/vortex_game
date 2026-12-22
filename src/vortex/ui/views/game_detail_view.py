"""Game Detail Control Hub with live i18n and 7 tabs: Overview, Mods (+ Nexus), Trainers, Dependencies, Files, Saves, Maps & Guides."""
from __future__ import annotations

import os
import shutil
import webbrowser
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.config import get_data_dir
from ...core.database import Database, new_id, now_iso
from ...core.models import (
    ExternalMod,
    Game,
    GuideNote,
    MapAsset,
    MapPin,
    ModDependencyRecord,
    TrainerMod,
    TrainerOptionDef,
    TrainerPackageDef,
)
from ...localization import fmt_bytes, fmt_datetime, fmt_int, fmt_playtime, get_language_manager, tr
from ...runtime import (
    TrainerFeature,
    TrainerInspectionReport,
    TrainerPackageInspector,
    UniversalTrainerCatalog,
    VortexTrainerBridge,
)
from ...services.catalog_manager import CatalogManager
from ...services.compatibility import (
    COMPAT_COMPATIBLE,
    COMPAT_INCOMPATIBLE,
    COMPAT_OUTDATED,
    COMPAT_UNCONFIRMED,
    COMPAT_UNDER_REVIEW,
    COMPAT_UPDATE_AVAILABLE,
    CompatibilityEngine,
)
from ...services.dependency_manager import DependencyManager
from ...services.mod_catalog import ModCatalogService
from ...services.mod_manager import ModManager
from ...services.nexus_client import NexusModsClient, resolve_nexus_domain
from ...services.save_manager import SaveManager, detect_save_directory
from ...services.smart_installer import SmartModInstaller
from ...services.trainer_engine import TrainerEngine
from ...services.trainer_runtime import TrainerRuntimeController
from ...studio.file_analyzer import GameFileAnalyzer
from ...studio.games import GameAdapterRegistry
from ...win32.process import find_process_for_game, list_running_processes, set_process_priority
from ..icons import make_icon
from ..theme import TOKENS
from ..widgets.collapsible_section import CollapsibleSection
from ..widgets.hotkey_edit import HotkeyEdit
from ..widgets.map_canvas import PIN_COLORS, MapCanvas
from ..widgets.toggle_switch import ToggleSwitch
from ..widgets.ui_kit import EmptyState, StatCard, StatusBadge
from .nexus_dialogs import InstallConfirmDialog, NexusApiKeyDialog, NexusModDetailDialog
from .trainer_dialogs import TrainerImportDialog, UniversalCatalogDialog

_PRIO_OPTIONS = (
    ("normal", "common.priority_normal"),
    ("above_normal", "common.priority_above_normal"),
    ("high", "common.priority_high"),
)

_MOD_TYPE_OPTIONS = (
    ("toggle_freeze", "mod_editor.type_toggle_freeze"),
    ("precision_slider", "mod_editor.type_precision_slider"),
    ("set_value", "mod_editor.type_set_value"),
    ("increment", "mod_editor.type_increment"),
)

_MAP_CAT_KEYS = (
    ("Collectible", "maps.cat_collectible"),
    ("Boss", "maps.cat_boss"),
    ("Quest", "maps.cat_quest"),
    ("Waypoint", "maps.cat_waypoint"),
    ("Secret", "maps.cat_secret"),
    ("Resource", "maps.cat_resource"),
)

_PLAYSTYLE_FILTERS = (
    ("all", "trainer.playstyle_all"),
    ("assist", "trainer.playstyle_assist"),
    ("easier", "trainer.playstyle_easier"),
    ("sandbox", "trainer.playstyle_sandbox"),
)

_STANDARD_CATEGORIES = (
    ("Player", "trainer.cat_player"),
    ("Inventory", "trainer.cat_inventory"),
    ("Stats", "trainer.cat_stats"),
    ("Performance", "trainer_hub.cat_performance"),
    ("Graphics", "trainer_hub.cat_graphics"),
    ("World", "trainer_hub.cat_world"),
    ("Combat", "trainer_hub.cat_combat"),
    ("Skills", "trainer_hub.cat_skills"),
    ("Resources", "trainer_hub.cat_resources"),
    ("Vehicles", "trainer.cat_vehicles"),
    ("Teleport", "trainer.cat_teleport"),
)

_CATEGORY_ORDER = {cat_id: i for i, (cat_id, _k) in enumerate(_STANDARD_CATEGORIES)}
_CATEGORY_LABEL_KEYS = {cat_id.lower(): tkey for cat_id, tkey in _STANDARD_CATEGORIES}


_COMPAT_TONE = {
    COMPAT_COMPATIBLE: "success",
    COMPAT_UNCONFIRMED: "warning",
    COMPAT_UPDATE_AVAILABLE: "info",
    COMPAT_OUTDATED: "warning",
    COMPAT_INCOMPATIBLE: "error",
    COMPAT_UNDER_REVIEW: "neutral",
}


def _category_display_name(raw_cat: str) -> str:
    key = _CATEGORY_LABEL_KEYS.get((raw_cat or "").strip().lower())
    return tr(key) if key else (raw_cat or tr("trainer.cat_player"))


class _ModSuggestionsDialog(QDialog):
    mod_added = Signal()

    def __init__(self, db: Database, catalog: ModCatalogService, game: Game, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.catalog = catalog
        self.game = game
        self.setWindowTitle(tr("suggestions.dialog_title"))
        self.resize(680, 520)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("suggestions.search_placeholder"))
        self.search.textChanged.connect(self._render)
        self.ps_combo = QComboBox()
        for pid, pk in _PLAYSTYLE_FILTERS:
            self.ps_combo.addItem(tr(pk), pid)
        self.ps_combo.currentIndexChanged.connect(self._render)
        upd_btn = QPushButton(tr("suggestions.import_catalog"))
        upd_btn.clicked.connect(self._import_catalog)
        top.addWidget(self.search, 1)
        top.addWidget(self.ps_combo)
        top.addWidget(upd_btn)
        lay.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.host = QWidget()
        self.host.setStyleSheet("background: transparent;")
        self.list_lay = QVBoxLayout(self.host)
        self.list_lay.setContentsMargins(0, 2, 6, 6)
        self.list_lay.setSpacing(8)
        self.list_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.host)
        lay.addWidget(self.scroll, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton(tr("common.close"))
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        lay.addLayout(close_row)

        self._render()

    def _import_catalog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("suggestions.import_catalog"), "", tr("trainer.import_json_filter")
        )
        if not path:
            return
        ok, msg, cnt = self.catalog.import_catalog_file(Path(path))
        if ok:
            QMessageBox.information(self, tr("suggestions.dialog_title"), tr("suggestions.catalog_updated", count=cnt))
            self._render()
        else:
            QMessageBox.warning(self, tr("suggestions.dialog_title"), msg)

    def _render(self) -> None:
        while self.list_lay.count():
            it = self.list_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        lang = get_language_manager().current_language
        items = self.catalog.get_suggestions(
            game_title=self.game.title,
            playstyle=str(self.ps_combo.currentData() or "all"),
            query=self.search.text(),
            lang=lang,
        )
        if not items:
            lbl = QLabel(tr("suggestions.empty_state"))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setObjectName("Muted")
            lbl.setStyleSheet("padding: 40px;")
            self.list_lay.addWidget(lbl)
            return

        for s in items:
            card = QFrame()
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 14, 10)
            row.setSpacing(10)

            info = QVBoxLayout()
            info.setSpacing(3)
            trow = QHBoxLayout()
            trow.setSpacing(6)
            nm = QLabel(s.display_name(lang))
            nm.setStyleSheet(f"font-weight: 700; color: {TOKENS['text_primary']};")
            tag = StatusBadge(
                tr("suggestions.universal_tag") if s.game.lower() == "universal" else tr("suggestions.game_specific_tag"),
                "neutral" if s.game.lower() == "universal" else "purple",
            )
            cat_badge = StatusBadge(_category_display_name(s.category), "info")
            trow.addWidget(nm)
            trow.addWidget(tag)
            trow.addWidget(cat_badge)
            trow.addStretch(1)

            desc = QLabel(s.display_desc(lang))
            desc.setObjectName("Aux")
            desc.setWordWrap(True)
            info.addLayout(trow)
            info.addWidget(desc)
            row.addLayout(info, 1)

            add_btn = QPushButton(tr("suggestions.add_btn"))
            add_btn.setObjectName("PrimaryBtn")
            add_btn.clicked.connect(lambda _=False, sg=s: self._add(sg))
            row.addWidget(add_btn)
            self.list_lay.addWidget(card)

    def _add(self, suggestion) -> None:
        lang = get_language_manager().current_language
        mod = self.catalog.build_trainer_mod(self.game.id, suggestion, lang=lang)
        self.db.upsert_trainer_mod(mod)
        self.mod_added.emit()


class _ModEditorDialog(QDialog):
    def __init__(self, game_id: str, existing: Optional[TrainerMod] = None, parent=None) -> None:
        super().__init__(parent)
        self.game_id = game_id
        self.existing = existing
        self.setWindowTitle(tr("mod_editor.title_edit") if existing else tr("mod_editor.title_new"))
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(existing.name if existing else "")
        self.cat_edit = QComboBox()
        self.cat_edit.setEditable(True)
        for cat_id, _k in _STANDARD_CATEGORIES:
            self.cat_edit.addItem(cat_id)
        self.cat_edit.setCurrentText(existing.category if existing else "Player")

        self.playstyle_combo = QComboBox()
        for ps_id, ps_key in _PLAYSTYLE_FILTERS[1:]:
            self.playstyle_combo.addItem(tr(ps_key), ps_id)
        if existing:
            pidx = self.playstyle_combo.findData(existing.playstyle)
            if pidx >= 0:
                self.playstyle_combo.setCurrentIndex(pidx)

        self.pinned_chk = QCheckBox(tr("mod_editor.pinned"))
        self.pinned_chk.setChecked(existing.pinned if existing else False)

        self.mod_type_combo = QComboBox()
        for m_id, m_key in _MOD_TYPE_OPTIONS:
            self.mod_type_combo.addItem(tr(m_key), m_id)
        if existing:
            idx = self.mod_type_combo.findData(existing.mod_type)
            if idx >= 0:
                self.mod_type_combo.setCurrentIndex(idx)

        self.val_type_combo = QComboBox()
        self.val_type_combo.addItems(["int32", "int64", "float", "double", "int16", "int8", "bytes"])
        if existing:
            self.val_type_combo.setCurrentText(existing.value_type)

        self.addr_edit = QLineEdit(existing.address_expr if existing else "0x0")
        self.addr_edit.setPlaceholderText(tr("mod_editor.address_placeholder"))
        self.target_edit = QLineEdit(str(existing.target_value) if existing else "100")

        self.min_spin = QDoubleSpinBox()
        self.min_spin.setRange(-1e9, 1e9)
        self.min_spin.setValue(existing.min_value if existing else 0.0)

        self.max_spin = QDoubleSpinBox()
        self.max_spin.setRange(-1e9, 1e9)
        self.max_spin.setValue(existing.max_value if existing else 1000.0)

        self.step_spin = QDoubleSpinBox()
        self.step_spin.setRange(0.01, 1e6)
        self.step_spin.setValue(existing.step if existing else 1.0)

        self.hotkey_edit = HotkeyEdit(existing.hotkey if existing else "")
        self.desc_edit = QLineEdit(existing.description if existing else "")

        form.addRow(tr("mod_editor.name"), self.name_edit)
        form.addRow(tr("mod_editor.category"), self.cat_edit)
        form.addRow(tr("mod_editor.playstyle"), self.playstyle_combo)
        form.addRow("", self.pinned_chk)
        form.addRow(tr("mod_editor.mod_type"), self.mod_type_combo)
        form.addRow(tr("mod_editor.value_type"), self.val_type_combo)
        form.addRow(tr("mod_editor.address"), self.addr_edit)
        form.addRow(tr("mod_editor.target_value"), self.target_edit)
        form.addRow(tr("mod_editor.min_val"), self.min_spin)
        form.addRow(tr("mod_editor.max_val"), self.max_spin)
        form.addRow(tr("mod_editor.step_val"), self.step_spin)
        form.addRow(tr("mod_editor.hotkey"), self.hotkey_edit)
        form.addRow(tr("mod_editor.description"), self.desc_edit)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        if btns.button(QDialogButtonBox.StandardButton.Ok):
            btns.button(QDialogButtonBox.StandardButton.Ok).setText(tr("common.ok"))
        if btns.button(QDialogButtonBox.StandardButton.Cancel):
            btns.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def build_mod(self) -> Optional[TrainerMod]:
        name = self.name_edit.text().strip()
        if not name:
            return None
        return TrainerMod(
            id=self.existing.id if self.existing else new_id(),
            game_id=self.game_id,
            name=name,
            category=self.cat_edit.currentText().strip() or "Player",
            mod_type=str(self.mod_type_combo.currentData() or "toggle_freeze"),
            value_type=self.val_type_combo.currentText(),
            address_expr=self.addr_edit.text().strip() or "0x0",
            target_value=self.target_edit.text().strip() or "0",
            min_value=self.min_spin.value(),
            max_value=self.max_spin.value(),
            step=self.step_spin.value(),
            hotkey=self.hotkey_edit.hotkey(),
            enabled=self.existing.enabled if self.existing else False,
            description=self.desc_edit.text().strip(),
            playstyle=str(self.playstyle_combo.currentData() or "assist"),
            pinned=self.pinned_chk.isChecked(),
        )


class _ProcessPickerDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("process_picker.title"))
        self.resize(620, 440)
        self.selected: Optional[tuple[int, str]] = None

        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("process_picker.search_placeholder"))
        self.search.textChanged.connect(self._load)
        lay.addWidget(self.search)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([
            tr("process_picker.col_pid"),
            tr("process_picker.col_name"),
            tr("process_picker.col_ram"),
        ])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(lambda *_: self._choose())
        lay.addWidget(self.table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        if btns.button(QDialogButtonBox.StandardButton.Ok):
            btns.button(QDialogButtonBox.StandardButton.Ok).setText(tr("common.ok"))
        if btns.button(QDialogButtonBox.StandardButton.Cancel):
            btns.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        btns.accepted.connect(self._choose)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._load()

    def _load(self) -> None:
        q = self.search.text().strip().lower()
        procs = [p for p in list_running_processes() if not q or q in p.name.lower()][:150]
        self.table.setRowCount(len(procs))
        for r, p in enumerate(procs):
            it = QTableWidgetItem(str(p.pid))
            it.setData(Qt.ItemDataRole.UserRole, (p.pid, p.name))
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, QTableWidgetItem(p.name))
            self.table.setItem(r, 2, QTableWidgetItem(f"{p.ram_mb:.1f}"))

    def _choose(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.selected = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.accept()


class _BannerHeader(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(138)
        self._hero_pm: Optional[QPixmap] = None
        self.setStyleSheet("border-radius: 14px; border: 1px solid #271F42;")

    def set_hero(self, path: str) -> None:
        if path and Path(path).exists():
            pm = QPixmap(path)
            self._hero_pm = pm if not pm.isNull() else None
        else:
            self._hero_pm = None
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        if self._hero_pm:
            scaled = self._hero_pm.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - rect.width()) // 2)
            sy = max(0, (scaled.height() - rect.height()) // 2)
            p.drawPixmap(0, 0, scaled.copy(sx, sy, rect.width(), rect.height()))
            scrim = QLinearGradient(0, 0, rect.width(), 0)
            scrim.setColorAt(0.0, QColor(7, 6, 11, 236))
            scrim.setColorAt(0.65, QColor(13, 11, 20, 200))
            scrim.setColorAt(1.0, QColor(7, 6, 11, 222))
            p.fillRect(rect, scrim)
        else:
            grad = QLinearGradient(0, 0, rect.width(), rect.height())
            grad.setColorAt(0.0, QColor("#1D1433"))
            grad.setColorAt(1.0, QColor("#0B0912"))
            p.fillRect(rect, grad)
        p.end()


class GameDetailView(QWidget):
    launch_requested = Signal(str)
    hotkeys_refresh_requested = Signal()
    status_toast = Signal(str, str)
    back_requested = Signal()
    studio_requested = Signal(str)

    def __init__(
        self,
        db: Database,
        engine: TrainerEngine,
        save_mgr: SaveManager,
        mod_mgr: ModManager,
        catalog_mgr: Optional[CatalogManager] = None,
        compat_engine: Optional[CompatibilityEngine] = None,
        runtime: Optional[TrainerRuntimeController] = None,
        nexus_client: Optional[NexusModsClient] = None,
        dep_mgr: Optional[DependencyManager] = None,
        installer: Optional[SmartModInstaller] = None,
        file_analyzer: Optional[GameFileAnalyzer] = None,
        bridge: Optional[VortexTrainerBridge] = None,
        universal_catalog: Optional[UniversalTrainerCatalog] = None,
        inspector: Optional[TrainerPackageInspector] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = engine
        self.save_mgr = save_mgr
        self.mod_mgr = mod_mgr
        self.catalog = ModCatalogService()
        self.compat_engine = compat_engine or CompatibilityEngine(db)
        self.catalog_mgr = catalog_mgr or CatalogManager(db, parent=self)
        self.runtime = runtime or TrainerRuntimeController(db, engine, self.compat_engine, self.catalog_mgr, parent=self)
        self.dep_mgr = dep_mgr or DependencyManager(db)
        self.nexus_client = nexus_client or NexusModsClient(db, parent=self)
        self.installer = installer or SmartModInstaller(db, mod_mgr, self.dep_mgr)
        self.file_analyzer = file_analyzer or GameFileAnalyzer(db)
        self.trainer_inspector = inspector or TrainerPackageInspector(db, keystore=getattr(self.catalog_mgr, "keystore", None))
        self.bridge = bridge or VortexTrainerBridge(db, engine, self.runtime, self.compat_engine, self.catalog_mgr, parent=self)
        self.universal_catalog = universal_catalog or UniversalTrainerCatalog(db, self.catalog_mgr, nexus_client=self.nexus_client)
        self.game_adapters = GameAdapterRegistry()
        self.game: Optional[Game] = None
        self._live_labels: dict[str, QLabel] = {}
        self._option_meta: dict[str, TrainerOptionDef] = {}
        self._active_playstyle: str = "all"
        self._active_feature_query: str = ""
        self._active_cat_filter: str = "all"
        self._current_map_id: Optional[str] = None
        self._current_guide_id: Optional[str] = None
        self._nexus_mods_cache: list[ExternalMod] = []
        self._toggle_widgets: dict[str, ToggleSwitch] = {}
        self._feature_state_labels: dict[str, QLabel] = {}

        self.bridge.status_changed.connect(self._on_bridge_status_changed)

        self.catalog_mgr.catalog_updated.connect(lambda _n: self._refresh_trainers() if self.game else None)
        self.catalog_mgr.installed_changed.connect(
            lambda gid: (self.engine.reload_active_game(), self._refresh_trainers(), self._refresh_overview()) if self.game and gid == self.game.id else None
        )
        self.catalog_mgr.sync_finished.connect(
            lambda ok, msg: (
                self.status_toast.emit("success" if ok else "warning", tr("catalog.sync_done", msg=msg)),
                self._refresh_trainers() if self.game else None,
            )
        )
        self.nexus_client.mods_loaded.connect(self._on_nexus_mods_loaded)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)

        # Banner
        self.banner = _BannerHeader()
        blay = QHBoxLayout(self.banner)
        blay.setContentsMargins(20, 16, 20, 16)
        blay.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(4)
        self.back_btn = QPushButton()
        self.back_btn.setStyleSheet("padding: 4px 12px; font-size: 12px; background: rgba(15,20,30,0.75);")
        self.back_btn.clicked.connect(self.back_requested.emit)
        left.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignLeft)

        title_line = QHBoxLayout()
        title_line.setSpacing(10)
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet("font-size: 24px; font-weight: 800; color: #F5F3FA;")
        self.launcher_badge = StatusBadge("", "purple")
        self.version_badge = StatusBadge("", "neutral")
        self.compat_badge = StatusBadge("", "neutral")
        self.framework_badge = StatusBadge("", "info")
        self.framework_badge.setVisible(False)
        self.mods_count_badge = StatusBadge("", "neutral")
        self.deps_badge = StatusBadge("", "neutral")
        title_line.addWidget(self.title_lbl)
        title_line.addWidget(self.launcher_badge)
        title_line.addWidget(self.version_badge)
        title_line.addWidget(self.compat_badge)
        title_line.addWidget(self.framework_badge)
        title_line.addWidget(self.mods_count_badge)
        title_line.addWidget(self.deps_badge)
        title_line.addStretch(1)
        self.meta_lbl = QLabel("")
        self.meta_lbl.setStyleSheet("color: #B4ADBF; font-size: 12px;")
        left.addLayout(title_line)
        left.addWidget(self.meta_lbl)
        blay.addLayout(left, 1)

        actions = QVBoxLayout()
        actions.setSpacing(8)
        row_top = QHBoxLayout()
        self.attach_btn = QPushButton()
        self.attach_btn.clicked.connect(self._on_attach_toggle)
        self.prio_combo = QComboBox()
        for pk, _tk in _PRIO_OPTIONS:
            self.prio_combo.addItem("", pk)
        self.prio_combo.currentIndexChanged.connect(self._on_priority_change)
        self.play_btn = QPushButton()
        self.play_btn.setObjectName("PrimaryBtn")
        self.play_btn.setFixedHeight(36)
        self.play_btn.clicked.connect(self._on_play)
        row_top.addWidget(self.attach_btn)
        row_top.addWidget(self.prio_combo)
        row_top.addWidget(self.play_btn)
        actions.addLayout(row_top)

        self.attach_status = QLabel()
        self.attach_status.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.attach_status.setStyleSheet("color: #A19BB8; font-size: 12px; font-weight: 600;")
        actions.addWidget(self.attach_status)
        blay.addLayout(actions)
        root.addWidget(self.banner)

        # 7-Tab Active Game Control Hub (Scanner relocated to Engineering Studio)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overview_tab(), "")     # 0
        self.tabs.addTab(self._build_mods_tab(), "")         # 1
        self.tabs.addTab(self._build_trainers_tab(), "")     # 2
        self.tabs.addTab(self._build_deps_tab(), "")         # 3
        self.tabs.addTab(self._build_files_tab(), "")        # 4
        self.tabs.addTab(self._build_saves_tab(), "")        # 5
        self.tabs.addTab(self._build_maps_guides_tab(), "")  # 6
        root.addWidget(self.tabs, 1)

        self._live_timer = QTimer(self)
        self._live_timer.setInterval(1000)
        self._live_timer.timeout.connect(self._refresh_live_values)
        self._live_timer.start()

        self.engine.attached_changed.connect(self._on_attached_changed)
        self.engine.mods_changed.connect(lambda gid: self._refresh_trainers() if self.game and gid == self.game.id else None)
        self.engine.mod_updated.connect(lambda _mid: self._refresh_live_values())
        self.retranslate_ui()

    # ---------------- BUILD TABS ----------------
    def _build_overview_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        host.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 10, 4, 8)
        lay.setSpacing(16)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self.ov_kpi_mods = StatCard("mod", accent_color=TOKENS["info"])
        self.ov_kpi_trainers = StatCard("trainer", accent_color=TOKENS["neon_highlight"])
        self.ov_kpi_deps = StatCard("shield", accent_color=TOKENS["warning"])
        self.ov_kpi_compat = StatCard("studio", accent_color=TOKENS["purple_primary"])
        kpi_row.addWidget(self.ov_kpi_mods, 1)
        kpi_row.addWidget(self.ov_kpi_trainers, 1)
        kpi_row.addWidget(self.ov_kpi_deps, 1)
        kpi_row.addWidget(self.ov_kpi_compat, 1)
        lay.addLayout(kpi_row)

        # Real alerts card
        alerts_card = QFrame()
        alerts_card.setObjectName("CardElevated")
        al = QVBoxLayout(alerts_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(8)
        self.ov_alerts_title = QLabel()
        self.ov_alerts_title.setObjectName("SectionTitle")
        al.addWidget(self.ov_alerts_title)
        self.ov_alerts_box = QVBoxLayout()
        self.ov_alerts_box.setSpacing(6)
        al.addLayout(self.ov_alerts_box)
        lay.addWidget(alerts_card)

        # Quick jump grid
        nav_card = QFrame()
        nav_card.setObjectName("Card")
        nl = QVBoxLayout(nav_card)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(10)
        self.ov_quick_title = QLabel()
        self.ov_quick_title.setObjectName("SectionTitle")
        nl.addWidget(self.ov_quick_title)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.ov_go_mods = QPushButton()
        self.ov_go_mods.setObjectName("PrimaryBtn")
        self.ov_go_mods.clicked.connect(lambda: (self.tabs.setCurrentIndex(1), self._set_mods_subtab(0)))
        self.ov_go_nexus = QPushButton()
        self.ov_go_nexus.setObjectName("Accent2Btn")
        self.ov_go_nexus.clicked.connect(lambda: (self.tabs.setCurrentIndex(1), self._set_mods_subtab(1)))
        self.ov_go_trainers = QPushButton()
        self.ov_go_trainers.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        self.ov_go_deps = QPushButton()
        self.ov_go_deps.clicked.connect(lambda: self.tabs.setCurrentIndex(3))
        self.ov_go_files = QPushButton()
        self.ov_go_files.clicked.connect(lambda: self.tabs.setCurrentIndex(4))
        self.ov_go_saves = QPushButton()
        self.ov_go_saves.clicked.connect(lambda: self.tabs.setCurrentIndex(5))
        self.ov_go_studio = QPushButton()
        self.ov_go_studio.clicked.connect(lambda: self.studio_requested.emit(self.game.id) if self.game else None)
        grid.addWidget(self.ov_go_mods, 0, 0)
        grid.addWidget(self.ov_go_nexus, 0, 1)
        grid.addWidget(self.ov_go_trainers, 0, 2)
        grid.addWidget(self.ov_go_deps, 1, 0)
        grid.addWidget(self.ov_go_files, 1, 1)
        grid.addWidget(self.ov_go_saves, 1, 2)
        grid.addWidget(self.ov_go_studio, 2, 0, 1, 3)
        nl.addLayout(grid)
        lay.addWidget(nav_card)
        lay.addStretch(1)

        scroll.setWidget(host)
        return scroll

    def _build_deps_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        self.deps_scan_btn = QPushButton()
        self.deps_scan_btn.setObjectName("PrimaryBtn")
        self.deps_scan_btn.clicked.connect(self._scan_dependencies)
        self.deps_open_url_btn = QPushButton()
        self.deps_open_url_btn.clicked.connect(self._open_selected_dep_url)
        self.deps_summary_lbl = QLabel()
        self.deps_summary_lbl.setObjectName("Aux")
        bar.addWidget(self.deps_scan_btn)
        bar.addWidget(self.deps_open_url_btn)
        bar.addStretch(1)
        bar.addWidget(self.deps_summary_lbl)
        lay.addLayout(bar)

        self.deps_table = QTableWidget(0, 5)
        self.deps_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.deps_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.deps_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.deps_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.deps_table, 1)
        return w

    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        # Installation & Build summary card
        sum_card = QFrame()
        sum_card.setObjectName("CardElevated")
        sl = QVBoxLayout(sum_card)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(6)
        hdr_row = QHBoxLayout()
        self.files_sum_title = QLabel()
        self.files_sum_title.setObjectName("SectionTitle")
        self.files_scan_btn = QPushButton()
        self.files_scan_btn.setObjectName("PrimaryBtn")
        self.files_scan_btn.clicked.connect(self._quick_scan_game_files)
        self.files_open_dir_btn = QPushButton()
        self.files_open_dir_btn.clicked.connect(self._open_game_dir)
        hdr_row.addWidget(self.files_sum_title)
        hdr_row.addStretch(1)
        hdr_row.addWidget(self.files_scan_btn)
        hdr_row.addWidget(self.files_open_dir_btn)
        sl.addLayout(hdr_row)

        self.files_sum_box = QPlainTextEdit()
        self.files_sum_box.setReadOnly(True)
        self.files_sum_box.setMaximumHeight(112)
        self.files_sum_box.setStyleSheet("font-family: 'Cascadia Code', monospace; font-size: 11px;")
        sl.addWidget(self.files_sum_box)
        lay.addWidget(sum_card)

        splitter = QSplitter(Qt.Orientation.Vertical)

        hist_w = QWidget()
        hl = QVBoxLayout(hist_w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        h_bar = QHBoxLayout()
        self.files_hist_title = QLabel()
        self.files_hist_title.setObjectName("SectionTitle")
        self.files_uninstall_btn = QPushButton()
        self.files_uninstall_btn.setObjectName("DangerBtn")
        self.files_uninstall_btn.clicked.connect(self._uninstall_selected_install_record)
        h_bar.addWidget(self.files_hist_title)
        h_bar.addStretch(1)
        h_bar.addWidget(self.files_uninstall_btn)
        hl.addLayout(h_bar)

        self.install_hist_table = QTableWidget(0, 6)
        self.install_hist_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.install_hist_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.install_hist_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hl.addWidget(self.install_hist_table, 1)
        splitter.addWidget(hist_w)

        self.files_quick_table = QTableWidget(0, 4)
        self.files_quick_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files_quick_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        splitter.addWidget(self.files_quick_table)
        splitter.setSizes([210, 170])
        lay.addWidget(splitter, 1)
        return w

    def _build_trainers_tab(self) -> QWidget:
        """2-column Dark Fusion 'Trainer Ativo' workspace inspired by the reference layout."""
        outer_w = QWidget()
        split = QHBoxLayout(outer_w)
        split.setContentsMargins(0, 8, 0, 0)
        split.setSpacing(14)

        # ---- LEFT MAIN COLUMN (~74%) ----
        left_w = QWidget()
        lay = QVBoxLayout(left_w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Active Trainer Header + Adapter/Engine Selector
        hdr_card = QFrame()
        hdr_card.setObjectName("CardElevated")
        hl = QHBoxLayout(hdr_card)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(12)
        ico = QLabel()
        ico.setFixedSize(36, 36)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico.setPixmap(make_icon("trainer", TOKENS["neon_highlight"], 24).pixmap(24, 24))
        ico.setStyleSheet(
            f"background: {TOKENS['surface_hover']}; border: 1px solid {TOKENS['purple_primary']}; border-radius: 10px;"
        )
        hl.addWidget(ico)
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        self.trainer_active_title = QLabel()
        self.trainer_active_title.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {TOKENS['text_primary']};")
        self.trainer_active_sub = QLabel()
        self.trainer_active_sub.setObjectName("Aux")
        tbox.addWidget(self.trainer_active_title)
        tbox.addWidget(self.trainer_active_sub)
        hl.addLayout(tbox, 1)

        self.adapter_lbl = QLabel()
        self.adapter_lbl.setObjectName("Aux")
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(210)
        self.adapter_combo.currentIndexChanged.connect(self._on_adapter_selected)
        hl.addWidget(self.adapter_lbl)
        hl.addWidget(self.adapter_combo)
        lay.addWidget(hdr_card)

        # Search, Category & Import/Sources Toolbar
        hub_bar = QFrame()
        hub_bar.setObjectName("Card")
        hub_lay = QHBoxLayout(hub_bar)
        hub_lay.setContentsMargins(10, 7, 10, 7)
        hub_lay.setSpacing(8)
        self.trainer_search_edit = QLineEdit()
        self.trainer_search_edit.setMinimumWidth(160)
        self.trainer_search_edit.textChanged.connect(self._on_trainer_search_changed)
        self.trainer_cat_combo = QComboBox()
        self.trainer_cat_combo.setMinimumWidth(130)
        self.trainer_cat_combo.currentIndexChanged.connect(self._on_trainer_cat_changed)
        self.import_trainer_btn = QPushButton()
        self.import_trainer_btn.setObjectName("PrimaryBtn")
        self.import_trainer_btn.clicked.connect(self._open_trainer_import_dialog)
        self.sources_btn = QPushButton()
        self.sources_btn.clicked.connect(self._open_universal_sources_dialog)
        hub_lay.addWidget(self.trainer_search_edit, 1)
        hub_lay.addWidget(self.trainer_cat_combo)
        hub_lay.addWidget(self.sources_btn)
        hub_lay.addWidget(self.import_trainer_btn)
        lay.addWidget(hub_bar)

        # Managed external process bar (hidden unless external EXE trainer is running)
        self.ext_bar = QFrame()
        self.ext_bar.setObjectName("CardElevated")
        self.ext_bar.setVisible(False)
        ebl = QHBoxLayout(self.ext_bar)
        ebl.setContentsMargins(12, 6, 12, 6)
        self.ext_bar_lbl = QLabel()
        self.ext_bar_lbl.setStyleSheet(f"font-weight: 700; color: {TOKENS['neon_highlight']};")
        self.ext_stop_btn = QPushButton()
        self.ext_stop_btn.setObjectName("DangerBtn")
        self.ext_stop_btn.clicked.connect(self._stop_external_trainer)
        ebl.addWidget(self.ext_bar_lbl, 1)
        ebl.addWidget(self.ext_stop_btn)
        lay.addWidget(self.ext_bar)

        # Hotkey conflict warning banner (auto-shown on duplicates)
        self.conflict_banner = QLabel()
        self.conflict_banner.setVisible(False)
        self.conflict_banner.setWordWrap(True)
        self.conflict_banner.setStyleSheet(
            f"background: #2A1F10; border: 1px solid {TOKENS['warning']}; border-radius: 8px; "
            f"padding: 6px 10px; color: {TOKENS['warning']}; font-size: 12px; font-weight: 600;"
        )
        lay.addWidget(self.conflict_banner)

        # Automatic Trainer Strip (populated per game from local/remote catalog)
        self.catalog_strip = QFrame()
        self.catalog_strip.setObjectName("CardElevated")
        self.catalog_strip_lay = QVBoxLayout(self.catalog_strip)
        self.catalog_strip_lay.setContentsMargins(14, 10, 14, 10)
        self.catalog_strip_lay.setSpacing(8)
        lay.addWidget(self.catalog_strip)

        # Playstyle filter pills (All / Assist / Easier / Sandbox)
        ps_bar = QFrame()
        ps_bar.setObjectName("ToolbarCard")
        ps_lay = QHBoxLayout(ps_bar)
        ps_lay.setContentsMargins(10, 7, 10, 7)
        ps_lay.setSpacing(8)
        self._ps_btns: dict[str, QPushButton] = {}
        for ps_id, _tkey in _PLAYSTYLE_FILTERS:
            btn = QPushButton()
            btn.setObjectName("FilterPill")
            btn.setProperty("active", ps_id == "all")
            btn.clicked.connect(lambda _=False, p=ps_id: self._set_playstyle_filter(p))
            ps_lay.addWidget(btn)
            self._ps_btns[ps_id] = btn
        ps_lay.addStretch(1)
        self.sync_cat_btn = QPushButton()
        self.sync_cat_btn.clicked.connect(self._sync_catalog)
        ps_lay.addWidget(self.sync_cat_btn)
        self.suggestions_btn = QPushButton()
        self.suggestions_btn.setObjectName("Accent2Btn")
        self.suggestions_btn.clicked.connect(self._open_suggestions)
        ps_lay.addWidget(self.suggestions_btn)
        lay.addWidget(ps_bar)

        # Presets bar
        self.presets_bar_w = QWidget()
        bar = QHBoxLayout(self.presets_bar_w)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(140)
        self.apply_prof_btn = QPushButton()
        self.apply_prof_btn.clicked.connect(self._apply_profile)
        self.save_prof_btn = QPushButton()
        self.save_prof_btn.clicked.connect(self._save_profile)
        self.auto_prof_btn = QPushButton()
        self.auto_prof_btn.clicked.connect(self._set_auto_profile)
        bar.addWidget(self.profile_combo)
        bar.addWidget(self.apply_prof_btn)
        bar.addWidget(self.save_prof_btn)
        bar.addWidget(self.auto_prof_btn)
        bar.addStretch(1)
        lay.addWidget(self.presets_bar_w)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.mods_host = QWidget()
        self.mods_host.setStyleSheet("background: transparent;")
        self.mods_layout = QVBoxLayout(self.mods_host)
        self.mods_layout.setContentsMargins(0, 4, 6, 10)
        self.mods_layout.setSpacing(8)
        self.mods_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.mods_host)
        lay.addWidget(scroll, 1)

        # Footer disclaimer bar
        footer = QFrame()
        footer.setObjectName("Card")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(12, 7, 12, 7)
        self.trainer_footer_lbl = QLabel()
        self.trainer_footer_lbl.setObjectName("Aux")
        self.trainer_more_btn = QPushButton()
        self.trainer_more_btn.setObjectName("GhostBtn")
        self.trainer_more_btn.clicked.connect(self._show_active_trainer_details)
        fl.addWidget(self.trainer_footer_lbl, 1)
        fl.addWidget(self.trainer_more_btn)
        lay.addWidget(footer)

        # Collapsible Advanced / Creator Tools section
        self.adv_tools_sec = CollapsibleSection(
            tr("catalog.advanced_tools_title"),
            active_count=0,
            total_count=5,
            expanded=False,
            accent_color=TOKENS["text_muted"],
        )
        adv_row_w = QWidget()
        adv_row = QHBoxLayout(adv_row_w)
        adv_row.setContentsMargins(0, 4, 0, 2)
        adv_row.setSpacing(8)
        self.add_mod_btn = QPushButton()
        self.add_mod_btn.clicked.connect(self._new_mod)
        self.imp_creator_btn = QPushButton()
        self.imp_creator_btn.clicked.connect(self._import_creator_package)
        self.imp_ct_btn = QPushButton()
        self.imp_ct_btn.clicked.connect(self._import_ct)
        self.imp_json_btn = QPushButton()
        self.imp_json_btn.clicked.connect(self._import_json)
        self.exp_json_btn = QPushButton()
        self.exp_json_btn.clicked.connect(self._export_json)
        adv_row.addWidget(self.add_mod_btn)
        adv_row.addWidget(self.imp_creator_btn)
        adv_row.addWidget(self.imp_ct_btn)
        adv_row.addWidget(self.imp_json_btn)
        adv_row.addWidget(self.exp_json_btn)
        adv_row.addStretch(1)
        self.adv_tools_sec.add_widget(adv_row_w)
        lay.addWidget(self.adv_tools_sec)

        split.addWidget(left_w, 1)

        # ---- RIGHT AUXILIARY SIDEBAR (4 Dark Fusion cards) ----
        side = QFrame()
        side.setFixedWidth(262)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)

        # Card 1: Status do Trainer
        st_card = QFrame()
        st_card.setObjectName("CardElevated")
        st_l = QVBoxLayout(st_card)
        st_l.setContentsMargins(14, 12, 14, 12)
        st_l.setSpacing(6)
        self.side_status_title = QLabel()
        self.side_status_title.setObjectName("SectionTitle")
        self.rt_state_badge = StatusBadge("", "neutral")
        self.rt_ev_badge = StatusBadge("", "info")
        self.rt_status_desc = QLabel()
        self.rt_status_desc.setObjectName("Aux")
        self.rt_status_desc.setWordWrap(True)
        self.rt_prefix_lbl = QLabel()
        self.rt_prefix_lbl.setVisible(False)
        self.rt_ev_prefix_lbl = QLabel()
        self.rt_ev_prefix_lbl.setVisible(False)
        st_l.addWidget(self.side_status_title)
        st_l.addWidget(self.rt_state_badge)
        st_l.addWidget(self.rt_ev_badge)
        st_l.addWidget(self.rt_status_desc)
        sl.addWidget(st_card)

        # Card 2: Atalhos Rápidos
        hk_card = QFrame()
        hk_card.setObjectName("Card")
        hk_l = QVBoxLayout(hk_card)
        hk_l.setContentsMargins(14, 12, 14, 12)
        hk_l.setSpacing(6)
        self.side_hk_title = QLabel()
        self.side_hk_title.setObjectName("SectionTitle")
        hk_l.addWidget(self.side_hk_title)
        self.side_hk_ov_lbl = QLabel()
        self.side_hk_ov_lbl.setObjectName("Aux")
        self.side_hk_hud_lbl = QLabel()
        self.side_hk_hud_lbl.setObjectName("Aux")
        hk_l.addWidget(self.side_hk_ov_lbl)
        hk_l.addWidget(self.side_hk_hud_lbl)
        sl.addWidget(hk_card)

        # Card 3: Informações
        info_card = QFrame()
        info_card.setObjectName("Card")
        in_l = QVBoxLayout(info_card)
        in_l.setContentsMargins(14, 12, 14, 12)
        in_l.setSpacing(6)
        self.side_info_title = QLabel()
        self.side_info_title.setObjectName("SectionTitle")
        in_l.addWidget(self.side_info_title)
        in_form = QFormLayout()
        in_form.setSpacing(4)
        self.info_author_k = QLabel()
        self.info_author_v = QLabel("—")
        self.info_ver_k = QLabel()
        self.info_ver_v = QLabel("—")
        self.info_origin_k = QLabel()
        self.info_origin_v = QLabel("—")
        self.info_mode_k = QLabel()
        self.info_mode_v = QLabel("—")
        self.info_build_k = QLabel()
        self.info_build_v = QLabel("—")
        self.info_compat_k = QLabel()
        self.info_compat_v = QLabel("—")
        for lbl_v in (self.info_author_v, self.info_ver_v, self.info_origin_v, self.info_mode_v, self.info_build_v, self.info_compat_v):
            lbl_v.setStyleSheet(f"color: {TOKENS['text_primary']}; font-weight: 600; font-size: 11px;")
            lbl_v.setWordWrap(True)
        in_form.addRow(self.info_author_k, self.info_author_v)
        in_form.addRow(self.info_ver_k, self.info_ver_v)
        in_form.addRow(self.info_origin_k, self.info_origin_v)
        in_form.addRow(self.info_mode_k, self.info_mode_v)
        in_form.addRow(self.info_build_k, self.info_build_v)
        in_form.addRow(self.info_compat_k, self.info_compat_v)
        in_l.addLayout(in_form)
        self.side_details_btn = QPushButton()
        self.side_details_btn.clicked.connect(self._show_active_trainer_details)
        in_l.addWidget(self.side_details_btn)
        sl.addWidget(info_card)

        # Card 4: Dica
        tip_card = QFrame()
        tip_card.setObjectName("Card")
        tp_l = QVBoxLayout(tip_card)
        tp_l.setContentsMargins(14, 12, 14, 12)
        tp_l.setSpacing(6)
        self.side_tip_title = QLabel()
        self.side_tip_title.setObjectName("SectionTitle")
        self.side_tip_body = QLabel()
        self.side_tip_body.setObjectName("Aux")
        self.side_tip_body.setWordWrap(True)
        tp_l.addWidget(self.side_tip_title)
        tp_l.addWidget(self.side_tip_body)
        sl.addWidget(tip_card)
        sl.addStretch(1)

        split.addWidget(side)
        return outer_w

    def _build_saves_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        dir_row = QHBoxLayout()
        self.save_folder_lbl = QLabel()
        dir_row.addWidget(self.save_folder_lbl)
        self.save_dir_edit = QLineEdit()
        self.save_browse_btn = QPushButton()
        self.save_browse_btn.clicked.connect(self._pick_save_dir)
        self.save_auto_btn = QPushButton()
        self.save_auto_btn.clicked.connect(self._auto_detect_save)
        self.save_open_btn = QPushButton()
        self.save_open_btn.clicked.connect(self._open_save_dir)
        dir_row.addWidget(self.save_dir_edit, 1)
        dir_row.addWidget(self.save_browse_btn)
        dir_row.addWidget(self.save_auto_btn)
        dir_row.addWidget(self.save_open_btn)
        lay.addLayout(dir_row)

        act_row = QHBoxLayout()
        self.snap_btn = QPushButton()
        self.snap_btn.setObjectName("PrimaryBtn")
        self.snap_btn.clicked.connect(self._create_snapshot)
        self.rest_btn = QPushButton()
        self.rest_btn.clicked.connect(self._restore_snapshot)
        self.del_snap_btn = QPushButton()
        self.del_snap_btn.setObjectName("DangerBtn")
        self.del_snap_btn.clicked.connect(self._delete_snapshot)
        act_row.addWidget(self.snap_btn)
        act_row.addWidget(self.rest_btn)
        act_row.addWidget(self.del_snap_btn)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        self.saves_table = QTableWidget(0, 4)
        self.saves_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.saves_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.saves_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.saves_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.saves_table, 1)
        return w

    def _build_mods_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        # Sub-navigation bar: Installed Mods | Nexus Mods Catalog
        nav = QFrame()
        nav.setObjectName("ToolbarCard")
        nlay = QHBoxLayout(nav)
        nlay.setContentsMargins(10, 7, 10, 7)
        nlay.setSpacing(8)
        self.mods_sub_installed_btn = QPushButton()
        self.mods_sub_installed_btn.setObjectName("FilterPill")
        self.mods_sub_installed_btn.setProperty("active", True)
        self.mods_sub_installed_btn.clicked.connect(lambda: self._set_mods_subtab(0))
        self.mods_sub_nexus_btn = QPushButton()
        self.mods_sub_nexus_btn.setObjectName("FilterPill")
        self.mods_sub_nexus_btn.setProperty("active", False)
        self.mods_sub_nexus_btn.clicked.connect(lambda: self._set_mods_subtab(1))
        nlay.addWidget(self.mods_sub_installed_btn)
        nlay.addWidget(self.mods_sub_nexus_btn)
        nlay.addStretch(1)

        self.smart_import_btn = QPushButton()
        self.smart_import_btn.setObjectName("PrimaryBtn")
        self.smart_import_btn.clicked.connect(self._smart_import_mod)
        self.nexus_key_btn = QPushButton()
        self.nexus_key_btn.clicked.connect(self._open_nexus_api_key_dialog)
        nlay.addWidget(self.nexus_key_btn)
        nlay.addWidget(self.smart_import_btn)
        lay.addWidget(nav)

        self.mods_stack = QStackedWidget()

        # Page 0: Installed Mods
        inst_page = QWidget()
        il = QVBoxLayout(inst_page)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(8)
        act = QHBoxLayout()
        self.add_zip_btn = QPushButton()
        self.add_zip_btn.clicked.connect(self._add_local_mod_zip)
        self.add_dir_btn = QPushButton()
        self.add_dir_btn.clicked.connect(self._add_local_mod_dir)
        act.addWidget(self.add_zip_btn)
        act.addWidget(self.add_dir_btn)
        act.addStretch(1)
        il.addLayout(act)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.local_mods_host = QWidget()
        self.local_mods_host.setStyleSheet("background: transparent;")
        self.local_mods_layout = QVBoxLayout(self.local_mods_host)
        self.local_mods_layout.setContentsMargins(0, 4, 6, 8)
        self.local_mods_layout.setSpacing(8)
        self.local_mods_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.local_mods_host)
        il.addWidget(scroll, 1)
        self.mods_stack.addWidget(inst_page)

        # Page 1: Nexus Mods Catalog
        nex_page = QWidget()
        nl = QVBoxLayout(nex_page)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(8)

        nbar = QHBoxLayout()
        nbar.setSpacing(8)
        self.nexus_search_edit = QLineEdit()
        self.nexus_search_edit.returnPressed.connect(self._search_nexus_mods)
        self.nexus_cat_combo = QComboBox()
        self.nexus_cat_combo.setMinimumWidth(150)
        self.nexus_sort_combo = QComboBox()
        self.nexus_sort_combo.addItem("", "endorsements")
        self.nexus_sort_combo.addItem("", "downloads")
        self.nexus_sort_combo.addItem("", "updated")
        self.nexus_sort_combo.addItem("", "name")
        self.nexus_search_btn = QPushButton()
        self.nexus_search_btn.setObjectName("PrimaryBtn")
        self.nexus_search_btn.clicked.connect(self._search_nexus_mods)
        nbar.addWidget(self.nexus_search_edit, 1)
        nbar.addWidget(self.nexus_cat_combo)
        nbar.addWidget(self.nexus_sort_combo)
        nbar.addWidget(self.nexus_search_btn)
        nl.addLayout(nbar)

        self.nexus_status_lbl = QLabel()
        self.nexus_status_lbl.setObjectName("Aux")
        self.nexus_status_lbl.setWordWrap(True)
        nl.addWidget(self.nexus_status_lbl)

        nex_scroll = QScrollArea()
        nex_scroll.setWidgetResizable(True)
        self.nexus_host = QWidget()
        self.nexus_host.setStyleSheet("background: transparent;")
        self.nexus_layout = QVBoxLayout(self.nexus_host)
        self.nexus_layout.setContentsMargins(0, 4, 6, 8)
        self.nexus_layout.setSpacing(8)
        self.nexus_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        nex_scroll.setWidget(self.nexus_host)
        nl.addWidget(nex_scroll, 1)
        self.mods_stack.addWidget(nex_page)

        lay.addWidget(self.mods_stack, 1)
        return w

    def _build_maps_guides_tab(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Horizontal)

        map_pane = QWidget()
        ml = QVBoxLayout(map_pane)
        ml.setContentsMargins(0, 8, 8, 0)
        ml.setSpacing(8)

        mbar = QHBoxLayout()
        self.map_combo = QComboBox()
        self.map_combo.currentIndexChanged.connect(self._on_map_selected)
        self.imp_map_btn = QPushButton()
        self.imp_map_btn.clicked.connect(self._import_map)
        self.place_pin_btn = QPushButton()
        self.place_pin_btn.setCheckable(True)
        self.place_pin_btn.toggled.connect(self._on_place_pin_toggled)
        self.pin_filter = QComboBox()
        self.pin_filter.addItem("", "All")
        for ck, _tk in _MAP_CAT_KEYS:
            self.pin_filter.addItem("", ck)
        self.pin_filter.currentIndexChanged.connect(self._refresh_map_pins)
        self.pin_stats = QLabel()
        self.pin_stats.setObjectName("Muted")
        self.zoom_in_btn = QPushButton()
        self.zoom_in_btn.setIcon(make_icon("zoom_in", TOKENS["text_secondary"], 14))
        self.zoom_in_btn.setFixedSize(30, 30)
        self.zoom_out_btn = QPushButton()
        self.zoom_out_btn.setIcon(make_icon("zoom_out", TOKENS["text_secondary"], 14))
        self.zoom_out_btn.setFixedSize(30, 30)
        self.zoom_fit_btn = QPushButton()
        self.zoom_fit_btn.setIcon(make_icon("fit", TOKENS["text_secondary"], 14))
        self.zoom_fit_btn.setFixedSize(30, 30)
        mbar.addWidget(self.map_combo, 1)
        mbar.addWidget(self.imp_map_btn)
        mbar.addWidget(self.place_pin_btn)
        mbar.addWidget(self.pin_filter)
        mbar.addWidget(self.zoom_out_btn)
        mbar.addWidget(self.zoom_in_btn)
        mbar.addWidget(self.zoom_fit_btn)
        mbar.addWidget(self.pin_stats)
        ml.addLayout(mbar)

        self.map_canvas = MapCanvas()
        self.map_canvas.pin_place_requested.connect(self._on_pin_place)
        self.map_canvas.pin_clicked.connect(self._on_pin_clicked)
        self.zoom_in_btn.clicked.connect(self.map_canvas.zoom_in)
        self.zoom_out_btn.clicked.connect(self.map_canvas.zoom_out)
        self.zoom_fit_btn.clicked.connect(self.map_canvas.fit_view)
        ml.addWidget(self.map_canvas, 1)
        splitter.addWidget(map_pane)

        guide_pane = QWidget()
        gl = QVBoxLayout(guide_pane)
        gl.setContentsMargins(8, 8, 0, 0)
        gl.setSpacing(8)

        gbar = QHBoxLayout()
        self.guides_title_lbl = QLabel()
        self.guides_title_lbl.setObjectName("SectionTitle")
        self.new_guide_btn = QPushButton()
        self.new_guide_btn.clicked.connect(self._new_guide)
        self.save_guide_btn = QPushButton()
        self.save_guide_btn.setObjectName("PrimaryBtn")
        self.save_guide_btn.clicked.connect(self._save_guide)
        self.del_guide_btn = QPushButton()
        self.del_guide_btn.setObjectName("DangerBtn")
        self.del_guide_btn.clicked.connect(self._delete_guide)
        gbar.addWidget(self.guides_title_lbl)
        gbar.addStretch(1)
        gbar.addWidget(self.new_guide_btn)
        gbar.addWidget(self.save_guide_btn)
        gbar.addWidget(self.del_guide_btn)
        gl.addLayout(gbar)

        self.guides_list = QListWidget()
        self.guides_list.setMaximumHeight(110)
        self.guides_list.currentItemChanged.connect(self._on_guide_selected)
        gl.addWidget(self.guides_list)

        self.guide_title = QLineEdit()
        gl.addWidget(self.guide_title)

        editor_split = QSplitter(Qt.Orientation.Vertical)
        self.guide_editor = QPlainTextEdit()
        self.guide_preview = QTextBrowser()
        self.guide_editor.textChanged.connect(lambda: self.guide_preview.setMarkdown(self.guide_editor.toPlainText()))
        editor_split.addWidget(self.guide_editor)
        editor_split.addWidget(self.guide_preview)
        gl.addWidget(editor_split, 1)

        splitter.addWidget(guide_pane)
        splitter.setSizes([640, 380])
        return splitter

    # ---------------- RETRANSLATE ----------------
    def retranslate_ui(self) -> None:
        self.back_btn.setText(tr("game_detail.back_library"))
        self.play_btn.setText(tr("game_detail.launch_btn"))
        self.prio_combo.setToolTip(tr("game_detail.priority_tooltip"))
        for idx, (_pk, tk) in enumerate(_PRIO_OPTIONS):
            self.prio_combo.setItemText(idx, tr(tk))

        self.tabs.setTabText(0, tr("game_detail.tab_overview"))
        self.tabs.setTabText(1, tr("game_detail.tab_mods"))
        self.tabs.setTabText(2, tr("game_detail.tab_trainers"))
        self.tabs.setTabText(3, tr("game_detail.tab_deps"))
        self.tabs.setTabText(4, tr("game_detail.tab_files"))
        self.tabs.setTabText(5, tr("game_detail.tab_saves"))
        self.tabs.setTabText(6, tr("game_detail.tab_maps_guides"))

        self.ov_alerts_title.setText(tr("overview.alerts_title"))
        self.ov_quick_title.setText(tr("overview.quick_title"))
        self.ov_go_mods.setText(tr("overview.go_mods"))
        self.ov_go_nexus.setText(tr("overview.go_nexus"))
        self.ov_go_trainers.setText(tr("overview.go_trainers"))
        self.ov_go_deps.setText(tr("overview.go_deps"))
        self.ov_go_files.setText(tr("overview.go_files"))
        self.ov_go_saves.setText(tr("overview.go_saves"))
        self.ov_go_studio.setText(tr("overview.go_studio"))

        self.mods_sub_installed_btn.setText(tr("nexus.subtab_installed"))
        self.mods_sub_nexus_btn.setText(tr("nexus.subtab_catalog"))
        self.smart_import_btn.setText(tr("installer.smart_import_btn"))
        self._update_nexus_key_btn_text()
        self.nexus_search_edit.setPlaceholderText(tr("nexus.search_ph"))
        self.nexus_search_btn.setText(tr("nexus.search_btn"))
        sort_keys = ("nexus.sort_endorsements", "nexus.sort_downloads", "nexus.sort_updated", "nexus.sort_name")
        for idx, sk in enumerate(sort_keys):
            self.nexus_sort_combo.setItemText(idx, tr(sk))
        if not self._nexus_mods_cache:
            self.nexus_status_lbl.setText(tr("nexus.empty_catalog"))

        self.deps_scan_btn.setText(tr("deps.scan_btn"))
        self.deps_open_url_btn.setText(tr("deps.open_url_btn"))
        self.deps_table.setHorizontalHeaderLabels([
            tr("deps.col_name"),
            tr("deps.col_status"),
            tr("deps.col_version"),
            tr("deps.col_path"),
            tr("deps.col_notes"),
        ])

        self.files_sum_title.setText(tr("files_tab.summary_title"))
        self.files_scan_btn.setText(tr("files_tab.scan_files_btn"))
        self.files_open_dir_btn.setText(tr("files_tab.open_dir_btn"))
        self.files_hist_title.setText(tr("files_tab.history_title"))
        self.files_uninstall_btn.setText(tr("files_tab.uninstall_btn"))
        self.install_hist_table.setHorizontalHeaderLabels([
            tr("files_tab.col_mod"),
            tr("files_tab.col_ver"),
            tr("files_tab.col_format"),
            tr("files_tab.col_target"),
            tr("files_tab.col_status"),
            tr("files_tab.col_date"),
        ])
        self.files_quick_table.setHorizontalHeaderLabels([
            tr("files_tab.col_rel"),
            tr("files_tab.col_cat"),
            tr("files_tab.col_size"),
            tr("files_tab.col_disc"),
        ])

        self.apply_prof_btn.setText(tr("trainer.apply_profile"))
        self.save_prof_btn.setText(tr("trainer.save_profile"))
        self.auto_prof_btn.setText(tr("trainer.set_auto_apply"))
        self.sync_cat_btn.setText(tr("catalog.sync_btn"))
        self.suggestions_btn.setText(tr("trainer.suggestions_btn"))
        self.rt_prefix_lbl.setText(tr("trainer_hub.runtime_label"))
        self.rt_ev_prefix_lbl.setText(tr("trainer_hub.evidence_label"))
        self.trainer_search_edit.setPlaceholderText(tr("trainer_hub.search_ph"))
        self.import_trainer_btn.setText(tr("trainer_hub.import_btn"))
        self.sources_btn.setText(tr("trainer_hub.sources_btn"))
        self.ext_stop_btn.setText(tr("trainer_hub.ext_stop_btn"))
        self.trainer_active_title.setText(tr("trainer_hub.active_title"))
        self.trainer_active_sub.setText(tr("trainer_hub.active_subtitle"))
        self.adapter_lbl.setText(tr("trainer_hub.adapter_selector_label"))
        self.trainer_footer_lbl.setText(tr("trainer_hub.footer_note"))
        self.trainer_more_btn.setText(tr("trainer_hub.more_info"))
        self.side_status_title.setText(tr("trainer_hub.side_status_title"))
        self.side_hk_title.setText(tr("trainer_hub.side_hotkeys_title"))
        self.side_info_title.setText(tr("trainer_hub.side_info_title"))
        self.side_tip_title.setText(tr("trainer_hub.side_tip_title"))
        self.side_tip_body.setText(tr("trainer_hub.side_tip_body"))
        self.info_author_k.setText(tr("trainer_hub.info_author"))
        self.info_ver_k.setText(tr("trainer_hub.info_version"))
        self.info_origin_k.setText(tr("trainer_hub.info_origin"))
        self.info_mode_k.setText(tr("trainer_hub.info_mode"))
        self.info_build_k.setText(tr("trainer_hub.info_build"))
        self.info_compat_k.setText(tr("trainer_hub.info_compat"))
        self.side_details_btn.setText(tr("trainer_hub.view_details"))
        self.side_hk_ov_lbl.setText(f"Alt+W — {tr('trainer_hub.hk_overlay')}")
        self.side_hk_hud_lbl.setText(f"Alt+H — {tr('trainer_hub.hk_hud')}")
        self._populate_adapter_combo()
        self._on_bridge_status_changed(self.bridge.get_status())
        for ps_id, tkey in _PLAYSTYLE_FILTERS:
            if ps_id in self._ps_btns:
                self._ps_btns[ps_id].setText(tr(tkey))
        self.imp_creator_btn.setText(tr("catalog.import_creator_btn"))
        self.imp_ct_btn.setText(tr("trainer.import_ct"))
        self.imp_json_btn.setText(tr("trainer.import_json"))
        self.exp_json_btn.setText(tr("trainer.export_json"))
        self.add_mod_btn.setText(tr("trainer.new_mod"))
        self.adv_tools_sec.set_title(tr("catalog.advanced_tools_title"))

        self.save_folder_lbl.setText(tr("saves.folder_label"))
        self.save_dir_edit.setPlaceholderText(tr("saves.folder_placeholder"))
        self.save_browse_btn.setText(tr("common.browse"))
        self.save_auto_btn.setText(tr("saves.auto_detect"))
        self.save_open_btn.setText(tr("saves.open_folder"))
        self.snap_btn.setText(tr("saves.create_snapshot"))
        self.rest_btn.setText(tr("saves.restore_selected"))
        self.del_snap_btn.setText(tr("saves.delete_selected"))
        self.saves_table.setHorizontalHeaderLabels([
            tr("saves.col_name"),
            tr("saves.col_created"),
            tr("saves.col_size"),
            tr("saves.col_notes"),
        ])

        self.add_zip_btn.setText(tr("local_mods.add_zip"))
        self.add_dir_btn.setText(tr("local_mods.add_folder"))

        self.imp_map_btn.setText(tr("maps.import_map"))
        self.place_pin_btn.setText(tr("maps.place_pin_on") if self.place_pin_btn.isChecked() else tr("maps.place_pin_off"))
        self.zoom_in_btn.setToolTip(tr("maps.zoom_in"))
        self.zoom_out_btn.setToolTip(tr("maps.zoom_out"))
        self.zoom_fit_btn.setToolTip(tr("maps.zoom_fit"))
        self.pin_filter.setItemText(0, tr("maps.filter_all"))
        for idx, (_ck, tk) in enumerate(_MAP_CAT_KEYS, start=1):
            self.pin_filter.setItemText(idx, tr(tk))

        self.guides_title_lbl.setText(tr("guides.section_title"))
        self.new_guide_btn.setText(tr("guides.new_btn"))
        self.save_guide_btn.setText(tr("common.save"))
        self.del_guide_btn.setText(tr("common.delete"))
        self.guide_title.setPlaceholderText(tr("guides.title_placeholder"))
        self.guide_editor.setPlaceholderText(tr("guides.editor_placeholder"))

        if self.game:
            self.meta_lbl.setText(
                tr(
                    "game_detail.meta_line",
                    platform=self.game.platform,
                    playtime=fmt_playtime(self.game.playtime_seconds),
                    path=self.game.install_dir or tr("game_detail.custom_entry"),
                )
            )
        else:
            self.title_lbl.setText(tr("game_detail.select_game"))
            self.meta_lbl.setText("")

        self._on_attached_changed(self.engine.attached_pid, self.engine.attached_exe)
        self._refresh_trainers()
        self._refresh_saves()
        self._refresh_local_mods()
        self._refresh_deps()
        self._refresh_files_tab()
        self._refresh_overview()
        self._refresh_map_pins()

    # ---------------- LOAD GAME ----------------
    def load_game(self, game_id: str) -> None:
        g = self.db.get_game(game_id)
        if not g:
            return
        self.game = g
        self.banner.set_hero(g.hero_path or g.cover_path)
        self.title_lbl.setText(g.title)
        self.launcher_badge.set_status(g.platform, "purple")
        self.meta_lbl.setText(
            tr(
                "game_detail.meta_line",
                platform=g.platform,
                playtime=fmt_playtime(g.playtime_seconds),
                path=g.install_dir or tr("game_detail.custom_entry"),
            )
        )
        self.save_dir_edit.setText(g.save_dir)
        self.engine.load_game(g.id)
        self.bridge.load_native_game(g)
        self._populate_adapter_combo()
        self._nexus_mods_cache = []
        self._populate_nexus_categories()
        self._refresh_trainers()
        self._refresh_saves()
        self._refresh_local_mods()
        self._refresh_deps()
        self._refresh_files_tab()
        self._refresh_overview()
        self._refresh_maps()
        self._refresh_guides()
        self._on_attached_changed(self.engine.attached_pid, self.engine.attached_exe)
        # Load cached Nexus entries immediately without hitting network
        dom = resolve_nexus_domain(g)
        cached = self.db.list_external_mods(dom)
        if cached:
            self._nexus_mods_cache = cached
            self._render_nexus_cards(cached)
            self.nexus_status_lbl.setText(tr("nexus.offline_banner"))
        else:
            self._render_nexus_cards([])
            self.nexus_status_lbl.setText(tr("nexus.empty_catalog"))

    # ---------------- ATTACH / LAUNCH ----------------
    def _on_play(self) -> None:
        if self.game:
            self.launch_requested.emit(self.game.id)

    def _on_attach_toggle(self) -> None:
        if self.engine.is_attached:
            self.runtime.detach_and_restore(self.game)
            self.status_toast.emit("info", tr("services.detached_info"))
            return
        if self.game:
            auto = find_process_for_game(self.game)
            if auto:
                ok, msg = self.runtime.attach_for_game(self.game, auto.pid, auto.name, require_compatibility=False)
                self.status_toast.emit("success" if ok else "error", msg)
                return
        dlg = _ProcessPickerDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected:
            pid, name = dlg.selected
            if self.game:
                ok, msg = self.runtime.attach_for_game(self.game, pid, name, require_compatibility=False)
            else:
                ok, msg = self.engine.attach(pid, name)
            self.status_toast.emit("success" if ok else "error", msg)

    def _on_attached_changed(self, pid: int, exe: str) -> None:
        if pid > 0:
            self.attach_btn.setText(tr("game_detail.detach_btn"))
            self.attach_status.setText(tr("game_detail.status_attached", exe=exe, pid=pid))
            self.attach_status.setStyleSheet("color: #10B981; font-size: 12px; font-weight: 700;")
        else:
            self.attach_btn.setText(tr("game_detail.attach_btn"))
            self.attach_status.setText(tr("game_detail.status_detached"))
            self.attach_status.setStyleSheet("color: #A19BB8; font-size: 12px; font-weight: 600;")
        self._on_bridge_status_changed(self.bridge.get_status())

    def _on_priority_change(self, _idx: int) -> None:
        if self.engine.is_attached:
            lvl = str(self.prio_combo.currentData() or "normal")
            ok, msg = set_process_priority(self.engine.attached_pid, lvl)
            self.status_toast.emit("success" if ok else "error", msg)

    # ---------------- TRAINERS LOGIC ----------------
    def _set_playstyle_filter(self, ps_id: str) -> None:
        self._active_playstyle = ps_id
        for k, b in self._ps_btns.items():
            b.setProperty("active", k == ps_id)
            b.style().unpolish(b)
            b.style().polish(b)
        self._refresh_trainers()

    def _open_suggestions(self) -> None:
        if not self.game:
            return
        dlg = _ModSuggestionsDialog(self.db, self.catalog, self.game, parent=self)
        dlg.mod_added.connect(lambda: (self.engine.reload_active_game(), self._refresh_trainers()))
        dlg.exec()

    def _toggle_pin_mod(self, mod_id: str) -> None:
        m = self.db.get_trainer_mod(mod_id)
        if not m:
            return
        m.pinned = not m.pinned
        self.db.upsert_trainer_mod(m)
        self.engine.reload_active_game()
        self._refresh_trainers()

    def _quick_edit_hotkey(self, mod_id: str) -> None:
        m = self.db.get_trainer_mod(mod_id)
        if not m:
            return
        spec, ok = QInputDialog.getText(
            self,
            tr("trainer.hotkey_edit_title"),
            tr("trainer.hotkey_edit_prompt", name=m.name),
            text=m.hotkey,
        )
        if ok:
            m.hotkey = spec.strip()
            self.db.upsert_trainer_mod(m)
            self.engine.reload_active_game()
            self._refresh_trainers()
            self.status_toast.emit("success", tr("trainer.hotkey_updated", name=m.name))

    def _refresh_profiles(self) -> None:
        self.profile_combo.clear()
        if not self.game:
            return
        for p in self.db.list_profiles(self.game.id):
            suffix = " ★" if self.game.auto_apply_profile_id == p.id else ""
            self.profile_combo.addItem(p.name + suffix, p.id)

    def _refresh_catalog_strip(self) -> None:
        while self.catalog_strip_lay.count():
            it = self.catalog_strip_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                sub = it.layout()
                while sub.count():
                    sit = sub.takeAt(0)
                    if sit.widget():
                        sit.widget().deleteLater()
        if not self.game:
            self.catalog_strip.setVisible(False)
            return

        self.catalog_strip.setVisible(True)
        inst = self.compat_engine.inspect_game_installation(self.game)
        ver_str = inst.file_version or inst.product_version or ""
        self.version_badge.set_status(
            tr("compat.version_badge", version=ver_str) if ver_str else tr("compat.version_unknown"),
            "neutral",
        )
        if inst.engine_type and inst.mod_framework:
            self.framework_badge.set_status(
                tr("compat.framework_badge", engine=inst.engine_type.capitalize(), framework=inst.mod_framework),
                "info",
            )
            self.framework_badge.setVisible(True)
        elif inst.engine_type == "unity":
            self.framework_badge.set_status(tr("compat.engine_badge", engine="Unity"), "info")
            self.framework_badge.setVisible(True)
        else:
            self.framework_badge.setVisible(False)

        matches = self.catalog_mgr.find_trainers_for_game(self.game)
        installed_map = {ic.trainer_id: ic for ic in self.catalog_mgr.get_installed_for_game(self.game.id)}
        total_opts = len(self.db.list_trainer_mods(self.game.id))
        self.mods_count_badge.set_status(tr("compat.mods_count", count=total_opts), "neutral")

        if not matches:
            self.compat_badge.set_status(tr("compat.unconfirmed"), "neutral")
            empty_row = QHBoxLayout()
            msg_box = QVBoxLayout()
            msg_box.setSpacing(2)
            t_lbl = QLabel(tr("catalog.no_trainer_title"))
            t_lbl.setStyleSheet(f"font-weight: 700; color: {TOKENS['text_primary']};")
            d_lbl = QLabel(tr("catalog.no_trainer_desc"))
            d_lbl.setObjectName("Aux")
            d_lbl.setWordWrap(True)
            msg_box.addWidget(t_lbl)
            msg_box.addWidget(d_lbl)
            empty_row.addLayout(msg_box, 1)
            self.catalog_strip_lay.addLayout(empty_row)
            return

        hdr_lbl = QLabel(tr("catalog.strip_title"))
        hdr_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {TOKENS['violet_secondary']}; letter-spacing: 0.6px;")
        self.catalog_strip_lay.addWidget(hdr_lbl)

        for idx, pkg in enumerate(matches):
            ic = installed_map.get(pkg.id)
            compat_res = self.compat_engine.evaluate(
                self.game,
                pkg,
                installation=inst,
                installed_version=ic.trainer_version if ic else "",
                persist=True,
            )
            if idx == 0:
                self.compat_badge.set_status(
                    tr(f"compat.{compat_res.status}"),
                    _COMPAT_TONE.get(compat_res.status, "neutral"),
                )
                self.compat_badge.setToolTip(compat_res.reason)

            row = QHBoxLayout()
            row.setSpacing(8)
            info_col = QVBoxLayout()
            info_col.setSpacing(1)
            t_row = QHBoxLayout()
            t_row.setSpacing(6)
            nm = QLabel(pkg.name)
            nm.setStyleSheet(f"font-weight: 700; color: {TOKENS['text_primary']};")
            c_badge = StatusBadge(tr(f"compat.{compat_res.status}"), _COMPAT_TONE.get(compat_res.status, "neutral"))
            c_badge.setToolTip(compat_res.reason)
            trust_key = {
                "official_signed": "catalog.trust_official",
                "local_signed": "catalog.trust_local_signed",
                "local_verified": "catalog.trust_local",
            }.get(pkg.trust_level, "catalog.trust_unverified")
            t_badge = StatusBadge(tr(trust_key), "purple")
            t_row.addWidget(nm)
            t_row.addWidget(c_badge)
            t_row.addWidget(t_badge)
            t_row.addStretch(1)
            sub = QLabel(tr("catalog.creator_ver", creator=pkg.creator, version=pkg.trainer_version))
            sub.setObjectName("Aux")
            info_col.addLayout(t_row)
            info_col.addWidget(sub)
            row.addLayout(info_col, 1)

            cl_btn = QPushButton(tr("catalog.changelog_btn"))
            cl_btn.clicked.connect(lambda _=False, p=pkg: self._show_changelog(p))
            row.addWidget(cl_btn)

            if ic is None:
                inst_btn = QPushButton(tr("catalog.install_btn"))
                inst_btn.setObjectName("PrimaryBtn")
                inst_btn.clicked.connect(lambda _=False, tid=pkg.id, p=pkg: self._install_catalog_trainer(tid, p))
                row.addWidget(inst_btn)
            elif ic.trainer_version != pkg.trainer_version:
                upd_btn = QPushButton(tr("catalog.update_btn", version=pkg.trainer_version))
                upd_btn.setObjectName("PrimaryBtn")
                upd_btn.clicked.connect(lambda _=False, tid=pkg.id, p=pkg: self._install_catalog_trainer(tid, p))
                row.addWidget(upd_btn)
                rm_btn = QPushButton(tr("catalog.uninstall_btn"))
                rm_btn.setObjectName("DangerBtn")
                rm_btn.clicked.connect(lambda _=False, tid=pkg.id, p=pkg: self._uninstall_catalog_trainer(tid, p))
                row.addWidget(rm_btn)
            else:
                rm_btn = QPushButton(tr("catalog.uninstall_btn"))
                rm_btn.setObjectName("DangerBtn")
                rm_btn.clicked.connect(lambda _=False, tid=pkg.id, p=pkg: self._uninstall_catalog_trainer(tid, p))
                row.addWidget(rm_btn)

            self.catalog_strip_lay.addLayout(row)

    def _install_catalog_trainer(self, trainer_id: str, pkg: TrainerPackageDef) -> None:
        if not self.game:
            return
        ok, msg, cnt = self.catalog_mgr.install_trainer(self.game, trainer_id)
        if ok:
            self.status_toast.emit("success", tr("catalog.installed_toast", name=pkg.name, version=pkg.trainer_version, count=cnt))
        else:
            self.status_toast.emit("error", msg)

    def _uninstall_catalog_trainer(self, trainer_id: str, pkg: TrainerPackageDef) -> None:
        if not self.game:
            return
        ok, msg = self.catalog_mgr.uninstall_trainer(self.game.id, trainer_id)
        if ok:
            self.status_toast.emit("info", tr("catalog.uninstalled_toast", name=pkg.name))
        else:
            self.status_toast.emit("error", msg)

    def _sync_catalog(self) -> None:
        self.status_toast.emit("info", tr("catalog.sync_started"))
        self.catalog_mgr.sync_sources_async()

    def _show_changelog(self, pkg: TrainerPackageDef) -> None:
        lines = []
        for entry in pkg.changelog:
            lines.append(f"v{entry.get('version', '')} ({entry.get('date', '')})\n{entry.get('notes', '')}")
        body = "\n\n".join(lines) if lines else tr("catalog.changelog_empty")
        if pkg.startup_notes:
            body += f"\n\n---\n{pkg.startup_notes}"
        QMessageBox.information(self, tr("catalog.changelog_title", name=pkg.name), body)

    def _import_creator_package(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("catalog.import_creator_title"), "", tr("trainer.import_json_filter")
        )
        if not path:
            return
        ok, pkg, msg = self.catalog_mgr.import_trainer_package(Path(path))
        if ok and pkg:
            self.status_toast.emit("success", tr("catalog.import_creator_ok", name=pkg.name, version=pkg.trainer_version))
            self._refresh_trainers()
        else:
            self.status_toast.emit("error", tr("catalog.import_creator_err", error=msg))

    def _refresh_trainers(self) -> None:
        self._refresh_profiles()
        self._refresh_catalog_strip()
        self._live_labels.clear()
        self._toggle_widgets.clear()
        self._feature_state_labels.clear()
        while self.mods_layout.count():
            it = self.mods_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.game:
            return

        self._option_meta = self.catalog_mgr.get_option_meta_map(self.game.id)
        active_st = self.bridge.get_status()
        if active_st.adapter_name != "native_vortex":
            self.presets_bar_w.setVisible(False)
            self.catalog_strip.setVisible(False)
            self._render_bridge_features(self.bridge.get_features())
            self._refresh_side_info_panel()
            return
        self.presets_bar_w.setVisible(True)
        self.catalog_strip.setVisible(True)
        self._refresh_side_info_panel()
        all_mods = self.db.list_trainer_mods(self.game.id)
        prefs = {p.feature_id: p for p in self.db.list_trainer_feature_prefs(self.game.id)}
        self._populate_trainer_categories(all_mods)

        mods = list(all_mods)
        if self._active_playstyle != "all":
            mods = [m for m in mods if (m.playstyle or "assist").lower() == self._active_playstyle]
        if self._active_feature_query:
            q = self._active_feature_query.lower()
            mods = [
                m for m in mods
                if q in m.name.lower() or q in (m.description or "").lower() or q in (m.category or "").lower()
            ]
        if self._active_cat_filter == "__pinned__":
            mods = [m for m in mods if (prefs.get(m.id).pinned if m.id in prefs else m.pinned)]
        elif self._active_cat_filter == "__favorites__":
            mods = [m for m in mods if (m.id in prefs and prefs[m.id].favorite)]
        elif self._active_cat_filter not in ("all", ""):
            mods = [m for m in mods if (m.category or "Player").strip().lower() == self._active_cat_filter.lower()]

        conflicts = self.bridge.detect_hotkey_conflicts()
        if conflicts:
            details = "; ".join(f"{k}: {', '.join(v)}" for k, v in sorted(conflicts.items()))
            self.conflict_banner.setText(tr("trainer_hub.conflict_banner", details=details))
            self.conflict_banner.setVisible(True)
        else:
            self.conflict_banner.setVisible(False)

        if not mods:
            empty = EmptyState("trainer", tr("game_detail.tab_trainers"), tr("trainer.empty_state"), tr("trainer.suggestions_btn"))
            empty.action_clicked.connect(self._open_suggestions)
            self.mods_layout.addWidget(empty)
            return

        # 1. Pinned section at top ("Fixado")
        pinned = [m for m in mods if (prefs.get(m.id).pinned if m.id in prefs else m.pinned)]
        if pinned:
            p_sec = CollapsibleSection(
                tr("trainer.section_pinned"),
                active_count=sum(1 for m in pinned if m.enabled and self.engine.is_attached),
                total_count=len(pinned),
                expanded=True,
                accent_color=TOKENS["warning"],
            )
            for m in pinned:
                p_sec.add_widget(self._create_mod_card(m))
            self.mods_layout.addWidget(p_sec)

        # 2. Collapsible Category sections
        grouped: dict[str, list[TrainerMod]] = {}
        for m in mods:
            cat = (m.category or "Player").strip()
            grouped.setdefault(cat, []).append(m)

        ordered_cats = sorted(
            grouped.keys(),
            key=lambda c: (_CATEGORY_ORDER.get(c, 50), c.lower()),
        )
        for cat in ordered_cats:
            items = grouped[cat]
            sec = CollapsibleSection(
                _category_display_name(cat),
                active_count=sum(1 for m in items if m.enabled and self.engine.is_attached),
                total_count=len(items),
                expanded=True,
                accent_color=TOKENS["purple_primary"],
            )
            for m in items:
                sec.add_widget(self._create_mod_card(m))
            self.mods_layout.addWidget(sec)

        self.hotkeys_refresh_requested.emit()
        self._refresh_live_values()

    def _create_mod_card(self, m: TrainerMod) -> QFrame:
        card = QFrame()
        card.setObjectName("CardActive" if m.enabled else "Card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(9)

        # Favorite button (♥ / ♡) persisted in trainer_feature_prefs
        pref = None
        if self.game:
            pref = next((p for p in self.db.list_trainer_feature_prefs(self.game.id) if p.feature_id == m.id), None)
        is_fav = bool(pref.favorite) if pref else False
        fav_btn = QPushButton("♥" if is_fav else "♡")
        fav_btn.setFixedSize(24, 26)
        fav_btn.setToolTip(tr("trainer_hub.fav_tooltip"))
        fav_btn.setStyleSheet(
            f"padding: 0; border-radius: 6px; font-size: 13px; background: transparent; border: none; "
            f"color: {TOKENS['error'] if is_fav else TOKENS['text_muted']};"
        )
        fav_btn.clicked.connect(lambda _=False, mid=m.id, cur=is_fav: self._toggle_fav_mod(mid, cur))
        top.addWidget(fav_btn)

        # Pin button (★ / ☆)
        is_pin = bool(pref.pinned) if pref else m.pinned
        pin_btn = QPushButton("★" if is_pin else "☆")
        pin_btn.setFixedSize(26, 26)
        pin_btn.setToolTip(tr("trainer.pin_tooltip"))
        pin_btn.setStyleSheet(
            f"padding: 0; border-radius: 6px; font-size: 14px; background: transparent; border: none; "
            f"color: {TOKENS['warning'] if is_pin else TOKENS['text_muted']};"
        )
        pin_btn.clicked.connect(lambda _=False, mid=m.id: self._toggle_pin_mod(mid))
        top.addWidget(pin_btn)

        info = QVBoxLayout()
        info.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        name_lbl = QLabel(m.name)
        name_lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {TOKENS['text_primary']};")
        title_row.addWidget(name_lbl)
        ps_key = f"trainer.playstyle_{(m.playstyle or 'assist').lower()}"
        ps_lbl = QLabel(tr(ps_key))
        ps_lbl.setStyleSheet(
            f"color: {TOKENS['text_muted']}; font-size: 10px; font-weight: 700; "
            f"background: {TOKENS['bg_secondary']}; border: 1px solid {TOKENS['border']}; border-radius: 6px; padding: 1px 6px;"
        )
        title_row.addWidget(ps_lbl)
        title_row.addStretch(1)
        meta_lbl = QLabel(f"{m.value_type}  ·  {m.address_expr}")
        meta_lbl.setObjectName("Mono")
        meta_lbl.setStyleSheet(f"color: {TOKENS['text_muted']}; font-size: 11px;")
        info.addLayout(title_row)
        info.addWidget(meta_lbl)
        top.addLayout(info, 1)

        live_lbl = QLabel(tr("trainer.live_idle"))
        live_lbl.setObjectName("Mono")
        live_lbl.setStyleSheet(f"color: {TOKENS['neon_highlight']}; padding: 0 6px; font-weight: 600;")
        self._live_labels[m.id] = live_lbl
        top.addWidget(live_lbl)

        opt_meta = self._option_meta.get(m.id)
        ctrl_type = opt_meta.control_type if opt_meta else (
            "action" if m.mod_type in ("set_value", "increment") else
            "numeric" if m.mod_type == "precision_slider" else "toggle"
        )

        # Compact Off/On Toggle OR Action button
        if ctrl_type == "action" or m.mod_type in ("set_value", "increment"):
            btn_txt = (
                f"+{m.step:g}" if m.mod_type == "increment"
                else tr("catalog.control_action_btn", value=m.target_value)
            )
            btn = QPushButton(btn_txt)
            btn.setObjectName("Accent2Btn")
            btn.clicked.connect(lambda _=False, mid=m.id: self._trigger_action(mid))
            top.addWidget(btn)
        else:
            confirmed_on = bool(m.enabled and self.engine.is_attached)
            state_lbl = QLabel(tr("trainer.toggle_on") if confirmed_on else tr("trainer.toggle_off"))
            state_lbl.setFixedWidth(26)
            state_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            state_lbl.setStyleSheet(
                f"font-size: 11px; font-weight: 700; color: {TOKENS['success'] if confirmed_on else TOKENS['text_muted']};"
            )
            sw = ToggleSwitch(width=40, height=22)
            sw.setCheckedSilent(confirmed_on)
            sw.setToolTip(tr("trainer.deactivate") if confirmed_on else tr("trainer.activate"))
            sw.toggled.connect(lambda checked, mid=m.id: self._toggle_mod(mid, checked))
            self._toggle_widgets[m.id] = sw
            self._feature_state_labels[m.id] = state_lbl
            top.addWidget(state_lbl)
            top.addWidget(sw)

        # Right-aligned clickable Hotkey Badge
        hk_btn = QPushButton(m.hotkey or tr("trainer.no_hotkey"))
        hk_btn.setFixedHeight(26)
        hk_btn.setMinimumWidth(68)
        hk_btn.setToolTip(tr("trainer.hotkey_edit_title"))
        hk_btn.setStyleSheet(
            f"background: {TOKENS['bg_secondary']}; border: 1px solid {TOKENS['border_strong']}; "
            f"border-radius: 6px; padding: 2px 9px; font-family: 'Cascadia Code', monospace; "
            f"font-size: 11px; color: {TOKENS['neon_highlight'] if m.hotkey else TOKENS['text_muted']};"
        )
        hk_btn.clicked.connect(lambda _=False, mid=m.id: self._quick_edit_hotkey(mid))
        top.addWidget(hk_btn)

        edit_btn = QPushButton(tr("common.edit"))
        edit_btn.setFixedHeight(26)
        edit_btn.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        edit_btn.clicked.connect(lambda _=False, mod=m: self._edit_mod(mod))
        del_btn = QPushButton("×")
        del_btn.setFixedSize(26, 26)
        del_btn.setObjectName("DangerBtn")
        del_btn.setStyleSheet("padding: 0;")
        del_btn.setToolTip(tr("common.delete"))
        del_btn.clicked.connect(lambda _=False, mid=m.id: self._delete_mod(mid))
        top.addWidget(edit_btn)
        top.addWidget(del_btn)
        outer.addLayout(top)

        if ctrl_type == "choice" and opt_meta and opt_meta.choices:
            crow = QHBoxLayout()
            crow.addWidget(QLabel(tr("catalog.control_choice_label")))
            combo = QComboBox()
            for ch in opt_meta.choices:
                combo.addItem(ch.get("label", ch.get("value", "")), ch.get("value", ""))
            cur_idx = combo.findData(str(m.target_value))
            if cur_idx >= 0:
                combo.setCurrentIndex(cur_idx)
            combo.currentIndexChanged.connect(
                lambda _i, mid=m.id, cb=combo: self._set_slider(mid, str(cb.currentData() or "0"))
            )
            crow.addWidget(combo, 1)
            outer.addLayout(crow)
        elif ctrl_type in ("numeric", "multiplier", "quantity") or m.mod_type == "precision_slider":
            srow = QHBoxLayout()
            scale = 100 if m.value_type in ("float", "double") else 1
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(int(m.min_value * scale), int(m.max_value * scale))
            try:
                cur_num = float(m.target_value)
            except ValueError:
                cur_num = m.min_value
            sl.setValue(int(cur_num * scale))

            spin = QDoubleSpinBox()
            spin.setRange(m.min_value, m.max_value)
            spin.setSingleStep(m.step)
            spin.setDecimals(2 if m.value_type in ("float", "double") else 0)
            if ctrl_type == "multiplier":
                spin.setSuffix(tr("catalog.control_mult_suffix"))
            spin.setValue(cur_num)
            spin.setFixedWidth(112)

            sl.valueChanged.connect(lambda v, sp=spin, sc=scale: (sp.blockSignals(True), sp.setValue(v / sc), sp.blockSignals(False)))
            sl.sliderReleased.connect(lambda mid=m.id, s=sl, sc=scale: self._set_slider(mid, s.value() / sc))
            spin.editingFinished.connect(
                lambda mid=m.id, sp=spin, s=sl, sc=scale: (
                    s.blockSignals(True),
                    s.setValue(int(sp.value() * sc)),
                    s.blockSignals(False),
                    self._set_slider(mid, sp.value()),
                )
            )
            srow.addWidget(QLabel(f"{m.min_value:g}"))
            srow.addWidget(sl, 1)
            srow.addWidget(QLabel(f"{m.max_value:g}"))
            srow.addWidget(spin)
            outer.addLayout(srow)

        return card

    def _toggle_mod(self, mod_id: str, force: Optional[bool] = None) -> None:
        if self.game:
            m = self.db.get_trainer_mod(mod_id)
            target = (not m.enabled) if (force is None and m) else bool(force)
            if target:
                ok, msg = self.bridge.enable_feature(mod_id)
            else:
                ok, msg = self.bridge.disable_feature(mod_id)
            # Iron rule: never leave toggle visually ON unless runtime confirmed activation
            sw = self._toggle_widgets.get(mod_id)
            lbl = self._feature_state_labels.get(mod_id)
            confirmed_on = target and ok
            if sw is not None:
                sw.setCheckedSilent(confirmed_on)
            if lbl is not None:
                lbl.setText(tr("trainer.toggle_on") if confirmed_on else tr("trainer.toggle_off"))
                lbl.setStyleSheet(
                    f"font-size: 11px; font-weight: 700; color: {TOKENS['success'] if confirmed_on else TOKENS['text_muted']};"
                )
        else:
            ok, msg = self.engine.toggle_mod(mod_id, force)
        self.status_toast.emit("success" if ok else "warn", msg)

    # ---------------- UNIFIED TRAINER RUNTIME HUB ----------------
    def _on_bridge_status_changed(self, st) -> None:
        st_key = f"runtime.state_{st.state}"
        tone = {
            "connected": "success",
            "ready": "success",
            "enabled": "success",
            "waiting_game": "warning",
            "incompatible": "error",
            "init_failed": "error",
            "comm_failed": "error",
        }.get(st.state, "neutral")
        self.rt_state_badge.set_status(tr(st_key), tone)
        ev_key = f"runtime.ev_{st.compat_level}"
        self.rt_ev_badge.set_status(tr(ev_key), "info" if st.compat_level != "lab_validated" else "success")
        if st.message:
            self.rt_state_badge.setToolTip(st.message)
        if st.external_pid > 0:
            self.ext_bar_lbl.setText(tr("trainer_hub.ext_bar_title", name=st.trainer_name, pid=st.external_pid))
            self.ext_bar.setVisible(True)
        else:
            self.ext_bar.setVisible(False)
        self.rt_status_desc.setText(st.message or tr(st_key))
        self._refresh_side_info_panel()

    def _is_aco_game(self, g: Optional[Game]) -> bool:
        if not g:
            return False
        return (g.platform.lower() == "steam" and str(g.platform_id) == "812140") or "odyssey" in (g.title or "").lower()

    def _populate_adapter_combo(self) -> None:
        cur = str(self.adapter_combo.currentData() or "native_vortex")
        self.adapter_combo.blockSignals(True)
        self.adapter_combo.clear()
        self.adapter_combo.addItem(tr("trainer_hub.adapter_native"), "native_vortex")
        if self._is_aco_game(self.game):
            self.adapter_combo.addItem(tr("trainer_hub.adapter_aco_engine"), "aco_engine_adapter")
        idx = self.adapter_combo.findData(cur)
        self.adapter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.adapter_combo.blockSignals(False)

    def _on_adapter_selected(self, _idx: int = 0) -> None:
        if not self.game:
            return
        aid = str(self.adapter_combo.currentData() or "native_vortex")
        if aid == "aco_engine_adapter":
            ok, msg = self.bridge.load_aco_adapter(self.game)
            self.status_toast.emit("success" if ok else "warning", msg)
        else:
            self.bridge.load_native_game(self.game)
        self._refresh_trainers()

    def _refresh_side_info_panel(self) -> None:
        info = self.bridge.get_active_trainer_info()
        self.info_author_v.setText(str(info.get("author") or "—"))
        self.info_ver_v.setText(str(info.get("version") or "—"))
        self.info_origin_v.setText(str(info.get("origin") or "—"))
        mode = str(info.get("integration_mode") or "classified_only")
        self.info_mode_v.setText(tr(f"runtime.mode_{mode}"))
        if self.game:
            inst = self.compat_engine.inspect_game_installation(self.game)
            self.info_build_v.setText(inst.file_version or inst.product_version or tr("compat.version_unknown"))
        else:
            self.info_build_v.setText("—")
        ev = str(info.get("compat_level") or "author_declared")
        cs = str(info.get("compat_status") or "unconfirmed")
        self.info_compat_v.setText(f"{tr(f'compat.{cs}')} · {tr(f'runtime.ev_{ev}')}")

    def _show_active_trainer_details(self) -> None:
        info = self.bridge.get_active_trainer_info()
        lines = [
            f"Trainer: {info.get('name', '—')}",
            f"Author: {info.get('author', '—')}",
            f"Version: {info.get('version', '—')}",
            f"Origin: {info.get('origin', '—')}",
            f"Integration Mode: {info.get('integration_mode', '—')}",
            f"Compatibility: {info.get('compat_status', '—')} ({info.get('compat_level', '—')})",
            f"State: {info.get('state', '—')}",
            f"Status: {info.get('message', '—')}",
        ]
        QMessageBox.information(self, tr("trainer_hub.side_info_title"), "\n".join(lines))

    def _render_bridge_features(self, features: list[TrainerFeature]) -> None:
        q = self._active_feature_query.lower()
        filtered = [
            f for f in features
            if not q or q in f.name.lower() or q in (f.description or "").lower() or q in (f.category or "").lower()
        ]
        # Populate category filter from real adapter features
        cats = sorted({(f.category or "General") for f in features})
        cur_c = self._active_cat_filter
        self.trainer_cat_combo.blockSignals(True)
        self.trainer_cat_combo.clear()
        self.trainer_cat_combo.addItem(tr("trainer_hub.cat_all"), "all")
        for c in cats:
            self.trainer_cat_combo.addItem(_category_display_name(c), c)
        cidx = self.trainer_cat_combo.findData(cur_c)
        if cidx >= 0:
            self.trainer_cat_combo.setCurrentIndex(cidx)
        self.trainer_cat_combo.blockSignals(False)

        if self._active_cat_filter not in ("all", "", "__pinned__", "__favorites__"):
            filtered = [f for f in filtered if (f.category or "General").lower() == self._active_cat_filter.lower()]

        conflicts = self.bridge.detect_hotkey_conflicts()
        if conflicts:
            details = "; ".join(f"{k}: {', '.join(v)}" for k, v in sorted(conflicts.items()))
            self.conflict_banner.setText(tr("trainer_hub.conflict_banner", details=details))
            self.conflict_banner.setVisible(True)
        else:
            self.conflict_banner.setVisible(False)

        grouped: dict[str, list[TrainerFeature]] = {}
        for f in filtered:
            grouped.setdefault(f.category or "General", []).append(f)
        for cat in sorted(grouped.keys()):
            items = grouped[cat]
            sec = CollapsibleSection(
                _category_display_name(cat),
                active_count=sum(1 for x in items if x.state == "enabled"),
                total_count=len(items),
                expanded=True,
                accent_color=TOKENS["purple_primary"],
            )
            for f in items:
                sec.add_widget(self._create_bridge_feature_card(f))
            self.mods_layout.addWidget(sec)

    def _create_bridge_feature_card(self, f: TrainerFeature) -> QFrame:
        is_on = f.state == "enabled"
        card = QFrame()
        card.setObjectName("CardActive" if is_on else "Card")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(12)

        bolt = QLabel("⚡")
        bolt.setStyleSheet(f"color: {TOKENS['neon_highlight']}; font-size: 14px;")
        row.addWidget(bolt)

        info = QVBoxLayout()
        info.setSpacing(2)
        nm = QLabel(f.name)
        nm.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {TOKENS['text_primary']};")
        desc_text = f.description + (f"  [{f.last_error}]" if f.last_error else "")
        ds = QLabel(desc_text)
        ds.setStyleSheet(f"font-size: 11px; color: {TOKENS['error'] if f.last_error else TOKENS['text_secondary']};")
        ds.setWordWrap(True)
        info.addWidget(nm)
        info.addWidget(ds)
        row.addLayout(info, 1)

        if f.hotkey:
            hk_lbl = QLabel(f.hotkey)
            hk_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hk_lbl.setMinimumWidth(42)
            hk_lbl.setStyleSheet(
                f"background: {TOKENS['bg_secondary']}; border: 1px solid {TOKENS['border_strong']}; "
                f"border-radius: 6px; padding: 3px 8px; font-family: 'Cascadia Code', monospace; "
                f"font-size: 11px; color: {TOKENS['neon_highlight']};"
            )
            row.addWidget(hk_lbl)

        if f.control_type == "choice" and f.choices:
            cb = QComboBox()
            for ch in f.choices:
                cb.addItem(ch.get("label", ch.get("value", "")), ch.get("value", ""))
            idx = cb.findData(str(f.target_value))
            if idx >= 0:
                cb.setCurrentIndex(idx)
            cb.currentIndexChanged.connect(
                lambda _i, fid=f.feature_id, box=cb: (self.bridge.set_parameter(fid, str(box.currentData() or "0")), None)
            )
            row.addWidget(cb)
        elif f.control_type == "numeric":
            sp = QDoubleSpinBox()
            sp.setRange(f.min_value, f.max_value)
            sp.setSingleStep(f.step)
            sp.setDecimals(0)
            try:
                sp.setValue(float(f.target_value))
            except ValueError:
                sp.setValue(f.min_value)
            sp.setFixedWidth(78)
            sp.editingFinished.connect(
                lambda fid=f.feature_id, spin=sp: (self.bridge.set_parameter(fid, spin.value()), None)
            )
            row.addWidget(sp)

        if f.control_type == "readonly":
            row.addWidget(StatusBadge(tr(f"runtime.state_{f.state}"), "neutral"))
        else:
            sw = ToggleSwitch(width=42, height=22)
            sw.setCheckedSilent(is_on)
            sw.toggled.connect(lambda checked, fid=f.feature_id, w=sw: self._toggle_bridge_feature(fid, checked, w))
            self._toggle_widgets[f.feature_id] = sw
            row.addWidget(sw)
        return card

    def _toggle_bridge_feature(self, feature_id: str, checked: bool, sw: ToggleSwitch) -> None:
        if checked:
            ok, msg = self.bridge.enable_feature(feature_id)
            if not ok:
                sw.setCheckedSilent(False)
        else:
            ok, msg = self.bridge.disable_feature(feature_id)
            if not ok:
                sw.setCheckedSilent(True)
        self.status_toast.emit("success" if ok else "warn", msg)
        self._refresh_trainers()

    def _on_trainer_search_changed(self, text: str) -> None:
        self._active_feature_query = text.strip()
        self._refresh_trainers()

    def _on_trainer_cat_changed(self, _idx: int = 0) -> None:
        self._active_cat_filter = str(self.trainer_cat_combo.currentData() or "all")
        self._refresh_trainers()

    def _populate_trainer_categories(self, mods: list[TrainerMod]) -> None:
        cur = self._active_cat_filter
        self.trainer_cat_combo.blockSignals(True)
        self.trainer_cat_combo.clear()
        self.trainer_cat_combo.addItem(tr("trainer_hub.cat_all"), "all")
        self.trainer_cat_combo.addItem(tr("trainer_hub.filter_pinned"), "__pinned__")
        self.trainer_cat_combo.addItem(tr("trainer_hub.filter_favorites"), "__favorites__")
        cats = sorted({(m.category or "Player").strip() for m in mods})
        for c in cats:
            self.trainer_cat_combo.addItem(_category_display_name(c), c)
        idx = self.trainer_cat_combo.findData(cur)
        if idx >= 0:
            self.trainer_cat_combo.setCurrentIndex(idx)
        self.trainer_cat_combo.blockSignals(False)

    def _toggle_fav_mod(self, mod_id: str, cur: bool) -> None:
        if not self.game:
            return
        self.bridge.set_feature_pref(self.game.id, "", mod_id, favorite=not cur)
        self._refresh_trainers()

    def _open_trainer_import_dialog(self) -> None:
        if not self.game:
            return
        dlg = TrainerImportDialog(self.trainer_inspector, self.game, parent=self)
        dlg.approved_import.connect(self._handle_approved_trainer_import)
        dlg.approved_external_launch.connect(self._handle_approved_external_launch)
        dlg.exec()

    def _handle_approved_trainer_import(self, rep: TrainerInspectionReport) -> None:
        if not self.game:
            return
        src = Path(rep.source_path)
        if rep.detected_format == "vortex_pkg_v2":
            ok, pkg, msg = self.catalog_mgr.import_trainer_package(src)
            if ok and pkg:
                self.status_toast.emit("success", tr("trainer_import.imported_ok", name=pkg.name, mode=tr(f"runtime.mode_{rep.integration_mode}")))
                self._refresh_trainers()
            else:
                self.status_toast.emit("error", msg)
        elif rep.detected_format == "trainer_json_v1":
            cnt = self.engine.import_trainer_json(self.game.id, src)
            self.status_toast.emit("success", tr("trainer.import_json_success", count=cnt))
            self._refresh_trainers()
        elif rep.detected_format == "cheat_table":
            cnt = self.engine.import_cheat_table(self.game.id, src)
            self.status_toast.emit("success", tr("trainer.import_ct_success", count=cnt, file=src.name))
            self._refresh_trainers()
        elif rep.detected_format == "vortex_ipc_v1":
            import json as _json
            raw = _json.loads(src.read_text(encoding="utf-8"))
            wpath = src.parent / str(raw.get("worker_script", ""))
            ok, msg = self.bridge.load_ipc_trainer(self.game, wpath, approved=True, trainer_name=rep.name)
            self.status_toast.emit("success" if ok else "error", msg)

    def _handle_approved_external_launch(self, rep: TrainerInspectionReport) -> None:
        if not self.game:
            return
        ok, msg = self.bridge.load_external_exe_trainer(self.game, rep.source_path, rep, approved=True)
        self.status_toast.emit("success" if ok else "error", tr("trainer_import.ext_launched", name=rep.name) if ok else msg)

    def _stop_external_trainer(self) -> None:
        self.bridge.stop_external_or_worker()

    def _open_universal_sources_dialog(self) -> None:
        if not self.game:
            return
        dlg = UniversalCatalogDialog(self.universal_catalog, self.game, parent=self)
        dlg.import_local_requested.connect(self._open_trainer_import_dialog)
        dlg.exec()

    def _trigger_action(self, mod_id: str) -> None:
        if self.game:
            ok, msg = self.runtime.trigger_action_option(self.game, mod_id)
        else:
            ok, msg = self.engine.toggle_mod(mod_id, None)
        self.status_toast.emit("success" if ok else "warn", msg)

    def _set_slider(self, mod_id: str, val: float | str) -> None:
        if self.game:
            ok, msg = self.runtime.set_option_value(self.game, mod_id, val)
        else:
            ok, msg = self.engine.set_precision_value(mod_id, val)
        self.status_toast.emit("success" if ok else "info", msg)

    def _refresh_live_values(self) -> None:
        if not self.game or not self.engine.is_attached or self.tabs.currentIndex() != 2:
            return
        for mod in self.engine.get_active_mods():
            lbl = self._live_labels.get(mod.id)
            if lbl:
                v = self.engine.read_mod_live_value(mod)
                lbl.setText(tr("trainer.live_prefix", value=v) if v is not None else tr("trainer.live_unknown"))

    def _new_mod(self) -> None:
        if not self.game:
            return
        dlg = _ModEditorDialog(self.game.id, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            mod = dlg.build_mod()
            if mod:
                self.db.upsert_trainer_mod(mod)
                self.engine.reload_active_game()
                self._refresh_trainers()

    def _edit_mod(self, mod: TrainerMod) -> None:
        if not self.game:
            return
        dlg = _ModEditorDialog(self.game.id, existing=mod, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            updated = dlg.build_mod()
            if updated:
                self.db.upsert_trainer_mod(updated)
                self.engine.reload_active_game()
                self._refresh_trainers()

    def _delete_mod(self, mod_id: str) -> None:
        self.db.delete_trainer_mod(mod_id)
        self.engine.reload_active_game()
        self._refresh_trainers()

    def _save_profile(self) -> None:
        if not self.game:
            return
        name, ok = QInputDialog.getText(self, tr("trainer.save_profile_title"), tr("trainer.save_profile_prompt"))
        if ok and name.strip():
            self.engine.save_current_as_profile(self.game.id, name.strip())
            self._refresh_profiles()
            self.status_toast.emit("success", tr("trainer.profile_saved", name=name.strip()))

    def _apply_profile(self) -> None:
        pid = self.profile_combo.currentData()
        if pid:
            ok, msg = self.engine.apply_profile(pid)
            self.status_toast.emit("success" if ok else "error", msg)

    def _set_auto_profile(self) -> None:
        pid = self.profile_combo.currentData()
        if not self.game or not pid:
            return
        self.game.auto_apply_profile_id = pid
        self.db.upsert_game(self.game)
        self._refresh_profiles()
        self.status_toast.emit("success", tr("trainer.auto_profile_updated"))

    def _import_ct(self) -> None:
        if not self.game:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("trainer.import_ct_title"), "", tr("trainer.import_ct_filter")
        )
        if path:
            try:
                cnt = self.engine.import_cheat_table(self.game.id, Path(path))
                self._refresh_trainers()
                self.status_toast.emit("success", tr("trainer.import_ct_success", count=cnt, file=Path(path).name))
            except Exception as exc:
                self.status_toast.emit("error", tr("trainer.import_ct_error", error=exc))

    def _import_json(self) -> None:
        if not self.game:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("trainer.import_json_title"), "", tr("trainer.import_json_filter")
        )
        if path:
            try:
                cnt = self.engine.import_trainer_json(self.game.id, Path(path))
                self._refresh_trainers()
                self.status_toast.emit("success", tr("trainer.import_json_success", count=cnt))
            except Exception as exc:
                self.status_toast.emit("error", tr("trainer.import_json_error", error=exc))

    def _export_json(self) -> None:
        if not self.game:
            return
        default_name = f"{self.game.title}.vortex-trainer.json".replace(" ", "_")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("trainer.export_json_title"), default_name, tr("trainer.import_json_filter")
        )
        if path:
            cnt = self.engine.export_trainer_json(self.game.id, Path(path))
            self.status_toast.emit("success", tr("trainer.export_json_success", count=cnt, file=Path(path).name))

    # ---------------- SAVES LOGIC ----------------
    def _pick_save_dir(self) -> None:
        if not self.game:
            return
        d = QFileDialog.getExistingDirectory(self, tr("saves.pick_dir_title"), self.game.save_dir or str(Path.home()))
        if d:
            self.game.save_dir = d
            self.save_dir_edit.setText(d)
            self.db.upsert_game(self.game)

    def _auto_detect_save(self) -> None:
        if not self.game:
            return
        found = detect_save_directory(self.game)
        if found:
            self.game.save_dir = found
            self.save_dir_edit.setText(found)
            self.db.upsert_game(self.game)
            self.status_toast.emit("success", tr("saves.detected_toast", path=found))
        else:
            self.status_toast.emit("warn", tr("saves.not_detected_toast"))

    def _open_save_dir(self) -> None:
        d = self.save_dir_edit.text().strip()
        if d and Path(d).exists():
            os.startfile(d)

    def _refresh_saves(self) -> None:
        self.saves_table.setRowCount(0)
        if not self.game:
            return
        snaps = self.db.list_save_snapshots(self.game.id)
        self.saves_table.setRowCount(len(snaps))
        for r, s in enumerate(snaps):
            it = QTableWidgetItem(s.name)
            it.setData(Qt.ItemDataRole.UserRole, s.id)
            self.saves_table.setItem(r, 0, it)
            self.saves_table.setItem(r, 1, QTableWidgetItem(fmt_datetime(s.created_at)))
            self.saves_table.setItem(r, 2, QTableWidgetItem(fmt_bytes(s.size_bytes)))
            self.saves_table.setItem(r, 3, QTableWidgetItem(s.notes))

    def _create_snapshot(self) -> None:
        if not self.game:
            return
        self.game.save_dir = self.save_dir_edit.text().strip()
        self.db.upsert_game(self.game)
        name, ok = QInputDialog.getText(
            self, tr("saves.create_title"), tr("saves.create_prompt"), text=tr("saves.default_name")
        )
        if not ok or not name.strip():
            return
        snap, msg = self.save_mgr.create_snapshot(self.game, name.strip())
        self._refresh_saves()
        self.status_toast.emit("success" if snap else "error", msg)

    def _restore_snapshot(self) -> None:
        row = self.saves_table.currentRow()
        if row < 0:
            return
        name_item = self.saves_table.item(row, 0)
        sid = name_item.data(Qt.ItemDataRole.UserRole)
        reply = QMessageBox.question(
            self,
            tr("saves.confirm_restore_title"),
            tr("saves.confirm_restore_body", name=name_item.text()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, msg = self.save_mgr.restore_snapshot(sid)
        self._refresh_saves()
        self.status_toast.emit("success" if ok else "error", msg)

    def _delete_snapshot(self) -> None:
        row = self.saves_table.currentRow()
        if row < 0:
            return
        sid = self.saves_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        ok, msg = self.save_mgr.delete_snapshot(sid)
        self._refresh_saves()
        self.status_toast.emit("info" if ok else "error", msg)

    # ---------------- LOCAL MODS LOGIC ----------------
    def _refresh_local_mods(self) -> None:
        while self.local_mods_layout.count():
            it = self.local_mods_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.game:
            return
        mods = self.db.list_local_mods(self.game.id)
        if not mods:
            empty = EmptyState("mod", tr("game_detail.tab_mods"), tr("local_mods.empty_state"), tr("local_mods.add_zip"))
            empty.action_clicked.connect(self._add_local_mod_zip)
            self.local_mods_layout.addWidget(empty)
            return

        conflicts = self.mod_mgr.detect_conflicts(self.game.id)
        for m in mods:
            card = QFrame()
            card.setObjectName("CardActive" if m.enabled else "Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(12)
            info = QVBoxLayout()
            info.setSpacing(4)
            title_row = QHBoxLayout()
            title_row.setSpacing(8)
            nm = QLabel(m.name)
            nm.setStyleSheet(f"font-weight: 700; color: {TOKENS['text_primary']};")
            title_row.addWidget(nm)
            st_badge = StatusBadge(
                tr("local_mods.badge_active") if m.enabled else tr("local_mods.badge_inactive"),
                "success" if m.enabled else "neutral",
            )
            title_row.addWidget(st_badge)
            if m.id in conflicts:
                cf_badge = StatusBadge(tr("local_mods.badge_conflict"), "warning")
                cf_badge.setToolTip(tr("local_mods.conflict_tooltip", names=", ".join(conflicts[m.id])))
                title_row.addWidget(cf_badge)
            title_row.addStretch(1)
            sub = QLabel(
                tr("local_mods.meta_line", subdir=m.target_subdir or tr("local_mods.root_label"), source=m.source_path)
            )
            sub.setObjectName("Muted")
            info.addLayout(title_row)
            info.addWidget(sub)
            row.addLayout(info, 1)

            sw = ToggleSwitch()
            sw.setCheckedSilent(m.enabled)
            sw.toggled.connect(lambda checked, mid=m.id: self._toggle_local_mod(mid, checked))
            row.addWidget(sw)

            rm = QPushButton(tr("common.remove"))
            rm.setObjectName("DangerBtn")
            rm.clicked.connect(lambda _=False, mid=m.id: self._remove_local_mod(mid))
            row.addWidget(rm)
            self.local_mods_layout.addWidget(card)

    def _add_local_mod_zip(self) -> None:
        if not self.game:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("local_mods.pick_zip_title"), "", tr("local_mods.pick_zip_filter")
        )
        if not path:
            return
        subdir, ok = QInputDialog.getText(self, tr("local_mods.subdir_title"), tr("local_mods.subdir_prompt"))
        if not ok:
            return
        entry, msg = self.mod_mgr.add_mod(self.game.id, Path(path).stem, path, subdir)
        self._refresh_local_mods()
        self._refresh_overview()
        self.status_toast.emit("success" if entry else "error", msg)

    def _add_local_mod_dir(self) -> None:
        if not self.game:
            return
        path = QFileDialog.getExistingDirectory(self, tr("local_mods.pick_dir_title"))
        if not path:
            return
        subdir, ok = QInputDialog.getText(self, tr("local_mods.subdir_title"), tr("local_mods.subdir_prompt"))
        if not ok:
            return
        entry, msg = self.mod_mgr.add_mod(self.game.id, Path(path).name, path, subdir)
        self._refresh_local_mods()
        self._refresh_overview()
        self.status_toast.emit("success" if entry else "error", msg)

    def _toggle_local_mod(self, mod_id: str, checked: bool) -> None:
        ok, msg = self.mod_mgr.enable_mod(mod_id) if checked else self.mod_mgr.disable_mod(mod_id)
        self._refresh_local_mods()
        self._refresh_overview()
        self.status_toast.emit("success" if ok else "error", msg)

    def _remove_local_mod(self, mod_id: str) -> None:
        ok, msg = self.mod_mgr.remove_mod(mod_id)
        self._refresh_local_mods()
        self._refresh_overview()
        self.status_toast.emit("info" if ok else "error", msg)

    # ---------------- MAPS & GUIDES ----------------
    def _refresh_maps(self) -> None:
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        self._current_map_id = None
        if self.game:
            for m in self.db.list_maps(self.game.id):
                self.map_combo.addItem(m.name, m.id)
        self.map_combo.blockSignals(False)
        if self.map_combo.count() > 0:
            self._on_map_selected(0)
        else:
            self.map_canvas.clear_map()
            self.pin_stats.setText(tr("maps.done_stats", done=0, total=0))

    def _import_map(self) -> None:
        if not self.game:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("maps.import_title"), "", tr("maps.import_filter")
        )
        if not path:
            return
        maps_dir = get_data_dir() / "maps" / self.game.id
        maps_dir.mkdir(parents=True, exist_ok=True)
        dst = maps_dir / f"{new_id()}_{Path(path).name}"
        shutil.copy2(path, dst)
        asset = MapAsset(id=new_id(), game_id=self.game.id, name=Path(path).stem, image_path=str(dst), created_at=now_iso())
        self.db.insert_map(asset)
        self._refresh_maps()
        self.status_toast.emit("success", tr("maps.imported_toast", name=asset.name))

    def _on_map_selected(self, idx: int) -> None:
        if not self.game or idx < 0:
            return
        mid = self.map_combo.itemData(idx)
        self._current_map_id = mid
        for m in self.db.list_maps(self.game.id):
            if m.id == mid:
                self.map_canvas.load_image(m.image_path)
                break
        self._refresh_map_pins()

    def _on_place_pin_toggled(self, checked: bool) -> None:
        self.place_pin_btn.setText(tr("maps.place_pin_on") if checked else tr("maps.place_pin_off"))
        self.map_canvas.set_place_mode(checked)

    def _refresh_map_pins(self, _idx: int = 0) -> None:
        if not self._current_map_id:
            self.pin_stats.setText(tr("maps.done_stats", done=0, total=0))
            return
        pins = self.db.list_map_pins(self._current_map_id)
        done = sum(1 for p in pins if p.completed)
        self.pin_stats.setText(tr("maps.done_stats", done=done, total=len(pins)))
        cat_filter = str(self.pin_filter.currentData() or "All")
        self.map_canvas.set_pins(pins, cat_filter)

    def _on_pin_place(self, x_norm: float, y_norm: float) -> None:
        if not self.game or not self._current_map_id:
            return
        title, ok = QInputDialog.getText(self, tr("maps.new_pin_title"), tr("maps.new_pin_name"))
        if not ok or not title.strip():
            return
        labels = [tr(tk) for _ck, tk in _MAP_CAT_KEYS]
        cat_label, ok2 = QInputDialog.getItem(
            self, tr("maps.new_pin_cat_title"), tr("maps.new_pin_cat_prompt"), labels, 0, False
        )
        if not ok2:
            return
        cat_id = _MAP_CAT_KEYS[labels.index(cat_label)][0] if cat_label in labels else "Collectible"
        notes, _ = QInputDialog.getText(self, tr("maps.new_pin_notes_title"), tr("maps.new_pin_notes_prompt"))
        pin = MapPin(
            id=new_id(),
            game_id=self.game.id,
            map_id=self._current_map_id,
            x_norm=x_norm,
            y_norm=y_norm,
            title=title.strip(),
            category=cat_id,
            notes=notes.strip(),
            completed=False,
        )
        self.db.upsert_map_pin(pin)
        self.place_pin_btn.setChecked(False)
        self._refresh_map_pins()

    def _on_pin_clicked(self, pin_id: str) -> None:
        if not self._current_map_id:
            return
        pin = next((p for p in self.db.list_map_pins(self._current_map_id) if p.id == pin_id), None)
        if not pin:
            return
        box = QMessageBox(self)
        box.setWindowTitle(pin.title)
        cat_txt = tr(f"maps.cat_{pin.category.lower()}")
        status_txt = tr("maps.pin_status_done") if pin.completed else tr("maps.pin_status_pending")
        box.setText(tr("maps.pin_info", category=cat_txt, status=status_txt, notes=pin.notes))
        toggle_btn = box.addButton(
            tr("maps.mark_pending") if pin.completed else tr("maps.mark_completed"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        del_btn = box.addButton(tr("maps.delete_pin"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("common.close"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == toggle_btn:
            pin.completed = not pin.completed
            self.db.upsert_map_pin(pin)
            self._refresh_map_pins()
        elif clicked == del_btn:
            self.db.delete_map_pin(pin.id)
            self._refresh_map_pins()

    def _refresh_guides(self) -> None:
        self.guides_list.clear()
        self._current_guide_id = None
        self.guide_title.clear()
        self.guide_editor.clear()
        if not self.game:
            return
        for note in self.db.list_guides(self.game.id):
            it = QListWidgetItem(note.title)
            it.setData(Qt.ItemDataRole.UserRole, note)
            self.guides_list.addItem(it)
        if self.guides_list.count() > 0:
            self.guides_list.setCurrentRow(0)

    def _on_guide_selected(self, cur: Optional[QListWidgetItem], _prev) -> None:
        if not cur:
            return
        note: GuideNote = cur.data(Qt.ItemDataRole.UserRole)
        self._current_guide_id = note.id
        self.guide_title.setText(note.title)
        self.guide_editor.setPlainText(note.content_md)

    def _new_guide(self) -> None:
        if not self.game:
            return
        note = GuideNote(
            id=new_id(),
            game_id=self.game.id,
            title=tr("guides.default_title"),
            content_md=tr("guides.default_content"),
            updated_at=now_iso(),
        )
        self.db.upsert_guide(note)
        self._refresh_guides()

    def _save_guide(self) -> None:
        if not self.game or not self._current_guide_id:
            return
        note = GuideNote(
            id=self._current_guide_id,
            game_id=self.game.id,
            title=self.guide_title.text().strip() or tr("guides.untitled"),
            content_md=self.guide_editor.toPlainText(),
            updated_at=now_iso(),
        )
        self.db.upsert_guide(note)
        self._refresh_guides()
        self.status_toast.emit("success", tr("guides.saved_toast", title=note.title))

    def _delete_guide(self) -> None:
        if not self._current_guide_id:
            return
        self.db.delete_guide(self._current_guide_id)
        self._refresh_guides()

    # ---------------- OVERVIEW HUB ----------------
    def _refresh_overview(self) -> None:
        while self.ov_alerts_box.count():
            it = self.ov_alerts_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.game:
            return

        local_mods = self.db.list_local_mods(self.game.id)
        installs = [r for r in self.db.list_mod_installs(self.game.id) if r.status == "installed"]
        trainers_avail = len(self.catalog_mgr.find_trainers_for_game(self.game))
        trainer_opts = len(self.db.list_trainer_mods(self.game.id))
        deps = self.db.list_mod_dependencies(self.game.id)
        if not deps:
            deps = self.dep_mgr.scan_game(self.game)
        deps_inst = sum(1 for d in deps if d.status == "installed")
        deps_miss = [d.name for d in deps if d.status == "missing"]

        self.ov_kpi_mods.update_content(
            tr("overview.kpi_mods"),
            fmt_int(len(local_mods)),
            tr("overview.kpi_mods_sub", history=fmt_int(len(installs))),
        )
        self.ov_kpi_trainers.update_content(
            tr("overview.kpi_trainers"),
            fmt_int(trainers_avail),
            tr("overview.kpi_trainers_sub", options=fmt_int(trainer_opts)),
        )
        self.ov_kpi_deps.update_content(
            tr("overview.kpi_deps"),
            fmt_int(len(deps_miss)),
            tr("overview.kpi_deps_sub", installed=fmt_int(deps_inst), total=fmt_int(len(deps))),
        )

        # Update header badges with real counts
        self.mods_count_badge.set_status(tr("game_detail.mods_installed_badge", count=len(local_mods)), "info" if local_mods else "neutral")
        if deps_miss:
            self.deps_badge.set_status(tr("game_detail.deps_pending_badge", count=len(deps_miss)), "warning")
            self.deps_badge.setVisible(True)
        elif deps:
            self.deps_badge.set_status(tr("game_detail.deps_ok_badge"), "success")
            self.deps_badge.setVisible(True)
        else:
            self.deps_badge.setVisible(False)

        # Real compatibility & engine metadata
        inst = self.compat_engine.inspect_game_installation(self.game)
        compat_text = self.compat_badge.text() or tr("compat.unconfirmed")
        build_sub = f"{inst.engine_type or 'unknown'} · {inst.file_version or inst.product_version or tr('compat.version_unknown')}"
        self.ov_kpi_compat.update_content(tr("overview.kpi_compat"), compat_text, build_sub)

        # Collect real alerts only (never fabricate!)
        alerts: list[tuple[str, str]] = []
        if not self.game.exe_path or not Path(self.game.exe_path).exists():
            alerts.append(("warning", tr("overview.alert_no_exe")))
        if deps_miss:
            alerts.append(("warning", tr("overview.alert_missing_deps", names=", ".join(deps_miss))))
        conflicts = self.mod_mgr.detect_conflicts(self.game.id)
        if conflicts:
            names = sorted({n for lst in conflicts.values() for n in lst})
            alerts.append(("error", tr("overview.alert_conflicts", names=", ".join(names))))
        if compat_text in (tr("compat.unconfirmed"), ""):
            alerts.append(("info", tr("overview.alert_unconfirmed_compat")))
        provs = self.db.list_mod_provenance(self.game.id)
        if any(p.evidence_stage == "real_install" and p.compat_status == "unconfirmed" for p in provs[:5]):
            alerts.append(("info", tr("overview.alert_prov_install")))

        if not alerts:
            lbl = QLabel(tr("overview.no_alerts"))
            lbl.setStyleSheet(f"color: {TOKENS['success']}; font-size: 13px;")
            lbl.setWordWrap(True)
            self.ov_alerts_box.addWidget(lbl)
        else:
            for tone, text in alerts:
                row = QFrame()
                row.setStyleSheet(
                    f"background: {TOKENS['surface']}; border: 1px solid {TOKENS['border']}; border-radius: 8px;"
                )
                rl = QHBoxLayout(row)
                rl.setContentsMargins(10, 8, 10, 8)
                rl.setSpacing(10)
                badge_txt = {"error": "!", "warning": "!", "info": "i"}.get(tone, "•")
                rl.addWidget(StatusBadge(badge_txt, tone))
                msg = QLabel(text)
                msg.setWordWrap(True)
                msg.setStyleSheet(f"color: {TOKENS['text_primary']}; font-size: 12px;")
                rl.addWidget(msg, 1)
                self.ov_alerts_box.addWidget(row)

    # ---------------- MODS SUB-TABS & SMART IMPORT ----------------
    def _set_mods_subtab(self, index: int) -> None:
        self.mods_stack.setCurrentIndex(index)
        for i, btn in enumerate((self.mods_sub_installed_btn, self.mods_sub_nexus_btn)):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _smart_import_mod(self) -> None:
        if not self.game:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("installer.pick_title"), "", tr("installer.pick_filter")
        )
        if not path:
            return
        self._run_install_plan(Path(path), source_label="manual_import")

    def _run_install_plan(
        self,
        archive_path: Path,
        *,
        external_mod: Optional[ExternalMod] = None,
        source_label: str = "manual_import",
    ) -> None:
        if not self.game:
            return
        plan = self.installer.inspect_package(
            archive_path, self.game, external_mod=external_mod, source_label=source_label
        )
        if not plan.can_install or plan.security_risk == "blocked":
            QMessageBox.critical(
                self,
                tr("installer.blocked_title"),
                tr("installer.blocked_msg", reason="\n• ".join(plan.findings) or "Security policy"),
            )
            return
        dlg = InstallConfirmDialog(plan, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        ok, msg, _rec = self.installer.execute_install(plan, approved=True)
        if ok:
            self.status_toast.emit("success", tr("installer.installed_toast", name=plan.mod_name))
        else:
            self.status_toast.emit("error", msg)
        self._refresh_local_mods()
        self._refresh_files_tab()
        self._refresh_overview()

    # ---------------- NEXUS MODS CATALOG ----------------
    def _update_nexus_key_btn_text(self) -> None:
        has_key = self.nexus_client.cred_store.has_api_key()
        self.nexus_key_btn.setText(tr("nexus.api_key_configured") if has_key else tr("nexus.api_key_btn"))

    def _open_nexus_api_key_dialog(self) -> None:
        dlg = NexusApiKeyDialog(self.nexus_client, parent=self)
        dlg.key_changed.connect(self._update_nexus_key_btn_text)
        dlg.key_changed.connect(self._populate_nexus_categories)
        dlg.exec()

    def _populate_nexus_categories(self) -> None:
        cur = str(self.nexus_cat_combo.currentData() or "All")
        self.nexus_cat_combo.blockSignals(True)
        self.nexus_cat_combo.clear()
        self.nexus_cat_combo.addItem(tr("nexus.category_all"), "All")
        if self.game:
            dom = resolve_nexus_domain(self.game)
            for cname in self.nexus_client.get_categories(dom):
                self.nexus_cat_combo.addItem(cname, cname)
        idx = self.nexus_cat_combo.findData(cur)
        if idx >= 0:
            self.nexus_cat_combo.setCurrentIndex(idx)
        self.nexus_cat_combo.blockSignals(False)

    def _search_nexus_mods(self) -> None:
        if not self.game:
            return
        dom = resolve_nexus_domain(self.game)
        q = self.nexus_search_edit.text().strip()
        cat = str(self.nexus_cat_combo.currentData() or "All")
        sort_by = str(self.nexus_sort_combo.currentData() or "endorsements")
        self.nexus_status_lbl.setText(tr("nexus.loading"))
        self.nexus_client.search_mods_async(dom, query=q, category=cat, sort_by=sort_by, count=24)

    def _on_nexus_mods_loaded(self, domain: str, mods: list, total: int, from_cache: bool, _msg: str) -> None:
        if not self.game or resolve_nexus_domain(self.game) != domain:
            return
        self._nexus_mods_cache = list(mods)
        if from_cache:
            self.nexus_status_lbl.setText(tr("nexus.offline_banner"))
        else:
            self.nexus_status_lbl.setText(tr("nexus.live_banner", total=fmt_int(total), domain=domain))
        self._populate_nexus_categories()
        self._render_nexus_cards(self._nexus_mods_cache)

    def _render_nexus_cards(self, mods: list[ExternalMod]) -> None:
        while self.nexus_layout.count():
            it = self.nexus_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not mods:
            empty = EmptyState("mod", tr("nexus.subtab_catalog"), tr("nexus.empty_catalog"), tr("nexus.search_btn"))
            empty.action_clicked.connect(self._search_nexus_mods)
            self.nexus_layout.addWidget(empty)
            return

        for em in mods:
            card = QFrame()
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 14, 10)
            row.setSpacing(12)

            info = QVBoxLayout()
            info.setSpacing(3)
            trow = QHBoxLayout()
            trow.setSpacing(8)
            nm = QLabel(em.name)
            nm.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {TOKENS['text_primary']};")
            trow.addWidget(nm)
            if em.category_name:
                trow.addWidget(StatusBadge(em.category_name, "purple"))
            trow.addStretch(1)
            stats = QLabel(
                tr("nexus.card_stats", downloads=fmt_int(em.downloads), endorsements=fmt_int(em.endorsements))
            )
            stats.setObjectName("Aux")
            trow.addWidget(stats)
            info.addLayout(trow)

            meta = QLabel(tr("nexus.card_author", author=em.author or "—", version=em.version or "—"))
            meta.setObjectName("Muted")
            info.addWidget(meta)

            if em.summary:
                summ = QLabel(em.summary[:220] + ("…" if len(em.summary) > 220 else ""))
                summ.setObjectName("Aux")
                summ.setWordWrap(True)
                info.addWidget(summ)
            row.addLayout(info, 1)

            btns = QVBoxLayout()
            btns.setSpacing(6)
            det_btn = QPushButton(tr("nexus.details_btn"))
            det_btn.setObjectName("PrimaryBtn")
            det_btn.clicked.connect(lambda _=False, m=em: self._open_nexus_detail(m))
            open_btn = QPushButton(tr("nexus.open_page_btn"))
            open_btn.clicked.connect(lambda _=False, u=em.page_url: webbrowser.open(u) if u else None)
            btns.addWidget(det_btn)
            btns.addWidget(open_btn)
            row.addLayout(btns)
            self.nexus_layout.addWidget(card)

    def _open_nexus_detail(self, ext_mod: ExternalMod) -> None:
        ok, detailed, files, _msg = self.nexus_client.get_mod_details(ext_mod.game_domain, ext_mod.mod_id)
        target = detailed if (ok and detailed) else ext_mod
        dlg = NexusModDetailDialog(self.nexus_client, target, files=files, parent=self)
        dlg.archive_ready_for_import.connect(
            lambda p, em: self._run_install_plan(Path(p), external_mod=em, source_label="nexus_api")
        )
        dlg.exec()

    # ---------------- DEPENDENCIES TAB ----------------
    def _scan_dependencies(self) -> None:
        if not self.game:
            return
        self.dep_mgr.scan_game(self.game)
        self._refresh_deps()
        self._refresh_overview()
        self.status_toast.emit("success", self.deps_summary_lbl.text())

    def _refresh_deps(self) -> None:
        self.deps_table.setRowCount(0)
        if not self.game:
            self.deps_summary_lbl.setText("")
            return
        deps = self.db.list_mod_dependencies(self.game.id)
        if not deps:
            deps = self.dep_mgr.scan_game(self.game)
        self.deps_table.setRowCount(len(deps))
        inst_cnt = 0
        miss_cnt = 0
        for r, d in enumerate(deps):
            if d.status == "installed":
                inst_cnt += 1
                st_txt = tr("deps.status_installed")
            elif d.status == "missing":
                miss_cnt += 1
                st_txt = tr("deps.status_missing")
            else:
                st_txt = tr("deps.status_optional")
            it = QTableWidgetItem(d.name)
            it.setData(Qt.ItemDataRole.UserRole, d)
            self.deps_table.setItem(r, 0, it)
            st_item = QTableWidgetItem(st_txt)
            color = TOKENS["success"] if d.status == "installed" else (TOKENS["warning"] if d.status == "missing" else TOKENS["text_muted"])
            st_item.setForeground(QColor(color))
            self.deps_table.setItem(r, 1, st_item)
            self.deps_table.setItem(r, 2, QTableWidgetItem(d.detected_version or "—"))
            self.deps_table.setItem(r, 3, QTableWidgetItem(d.detected_path or "—"))
            self.deps_table.setItem(r, 4, QTableWidgetItem(d.notes))
        self.deps_summary_lbl.setText(
            tr("deps.summary", installed=inst_cnt, missing=miss_cnt, total=len(deps))
            if deps else tr("deps.empty_state")
        )

    def _open_selected_dep_url(self) -> None:
        row = self.deps_table.currentRow()
        if row < 0:
            return
        rec: ModDependencyRecord = self.deps_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if rec and rec.official_url:
            webbrowser.open(rec.official_url)
        else:
            self.status_toast.emit("info", tr("deps.no_url"))

    # ---------------- FILES & INSTALLATION TAB ----------------
    def _refresh_files_tab(self) -> None:
        if not self.game:
            self.files_sum_box.clear()
            self.install_hist_table.setRowCount(0)
            return
        inst = self.compat_engine.inspect_game_installation(self.game)
        adapter = self.game_adapters.find_adapter(self.game)
        adapter_txt = f"{adapter.describe(self.game).adapter_id}" if adapter else "generic"
        configs = adapter.describe(self.game).config_paths_found if adapter else []
        lines = [
            f"{tr('files_tab.lbl_dir')} {self.game.install_dir or '—'}",
            f"{tr('files_tab.lbl_exe')} {self.game.exe_path or '—'}",
            f"{tr('files_tab.lbl_ver')} {inst.file_version or inst.product_version or 'N/A'}",
            f"{tr('files_tab.lbl_sha')} {inst.exe_sha256 or 'N/A'}",
            f"{tr('files_tab.lbl_engine')} {inst.engine_type or 'unknown'} / {adapter_txt}",
            f"{tr('files_tab.lbl_configs')} {', '.join(configs) if configs else '—'}",
        ]
        self.files_sum_box.setPlainText("\n".join(lines))

        hist = self.db.list_mod_installs(self.game.id)
        self.install_hist_table.setRowCount(len(hist))
        for r, h in enumerate(hist):
            it = QTableWidgetItem(h.mod_name)
            it.setData(Qt.ItemDataRole.UserRole, h.id)
            self.install_hist_table.setItem(r, 0, it)
            self.install_hist_table.setItem(r, 1, QTableWidgetItem(h.version))
            self.install_hist_table.setItem(r, 2, QTableWidgetItem(h.mod_format))
            self.install_hist_table.setItem(r, 3, QTableWidgetItem(h.target_root or "<root>"))
            self.install_hist_table.setItem(r, 4, QTableWidgetItem(h.status))
            self.install_hist_table.setItem(r, 5, QTableWidgetItem(fmt_datetime(h.installed_at)))

    def _quick_scan_game_files(self) -> None:
        if not self.game or not self.game.install_dir:
            return
        fs = self.file_analyzer.scan_directory(self.game.install_dir)
        self.files_quick_table.setRowCount(len(fs.all_files))
        for r, f in enumerate(fs.all_files):
            self.files_quick_table.setItem(r, 0, QTableWidgetItem(f.rel_path))
            self.files_quick_table.setItem(r, 1, QTableWidgetItem(f.category))
            self.files_quick_table.setItem(r, 2, QTableWidgetItem(fmt_bytes(f.size_bytes)))
            self.files_quick_table.setItem(r, 3, QTableWidgetItem(f.discipline))
        self.status_toast.emit("info", f"Scanned {fs.scanned_count} file(s).")

    def _open_game_dir(self) -> None:
        if self.game and self.game.install_dir and Path(self.game.install_dir).is_dir():
            os.startfile(self.game.install_dir)

    def _uninstall_selected_install_record(self) -> None:
        row = self.install_hist_table.currentRow()
        if row < 0:
            return
        iid = str(self.install_hist_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
        mname = self.install_hist_table.item(row, 0).text()
        reply = QMessageBox.question(
            self,
            tr("installer.confirm_uninstall_title"),
            tr("installer.confirm_uninstall_body", name=mname),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ok, msg = self.installer.uninstall_install_record(iid)
        if ok:
            self.status_toast.emit("info", tr("installer.uninstall_ok", name=mname))
        else:
            self.status_toast.emit("error", tr("installer.uninstall_blocked", error=msg))
        self._refresh_local_mods()
        self._refresh_files_tab()
        self._refresh_overview()
