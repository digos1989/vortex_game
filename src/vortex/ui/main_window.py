"""Main VORTEX Dark Fusion desktop window with Dashboard hub, vector sidebar, live i18n & overlays."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.config import AppConfig, get_resource_path
from ..core.crypto import TrustKeyStore
from ..core.database import Database
from ..core.logger import get_logger
from ..core.models import TelemetrySample
from ..localization import get_language_manager, tr
from ..services.catalog_manager import CatalogManager
from ..services.compatibility import CompatibilityEngine
from ..services.dependency_manager import DependencyManager
from ..services.game_scanner import scan_and_merge_library
from ..services.lan_remote import LanRemoteServer
from ..services.mod_manager import ModManager
from ..services.nexus_client import NexusCredentialStore, NexusModsClient
from ..services.save_manager import SaveManager
from ..services.smart_installer import SmartModInstaller
from ..services.telemetry import TelemetryService
from ..services.trainer_engine import TrainerEngine
from ..services.trainer_runtime import TrainerRuntimeController
from ..runtime import TrainerPackageInspector, UniversalTrainerCatalog, VortexTrainerBridge
from ..studio import (
    ContentImportInspector,
    GameAnalyzer,
    GameFileAnalyzer,
    MemoryResearchService,
    ModDiscoveryService,
    ModGenerator,
    TrainerGenerator,
)
from ..win32.hotkeys import GlobalHotkeyManager
from ..win32.process import find_process_for_game, launch_game
from .icons import make_icon
from .overlay_window import CompactHudOverlay, InteractiveOverlay
from .theme import TOKENS
from .tray import VortexTray
from .views.dashboard_view import DashboardView
from .views.game_detail_view import GameDetailView
from .views.library_view import LibraryView
from .views.monitor_view import MonitorView
from .views.remote_view import RemoteView
from .views.settings_view import SettingsView
from .views.studio_view import StudioView
from .widgets.toast import ToastBanner
from .widgets.ui_kit import StatusBadge

logger = get_logger("ui.main_window")

_NAV_MAIN = (
    ("dashboard", "nav.dashboard", "dashboard"),
    ("library", "nav.library", "library"),
    ("game", "nav.game", "game"),
)
_NAV_SYS = (
    ("studio", "nav.studio", "studio"),
    ("monitor", "nav.monitor", "monitor"),
    ("remote", "nav.remote", "remote"),
    ("settings", "nav.settings", "settings"),
)
_ALL_NAV = _NAV_MAIN + _NAV_SYS


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, db: Database) -> None:
        super().__init__()
        self.config = config
        self.db = db
        self._quitting = False
        self._active_nav = "dashboard"

        icon_path = get_resource_path("assets", "vortex_icon.png")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1300, 810)
        self.setMinimumSize(1020, 660)

        # Services (100% preserved + Automatic Trainer Platform + Engineering Studio)
        self.engine = TrainerEngine(self.db, freeze_interval_ms=config.freeze_interval_ms, parent=self)
        self.keystore = TrustKeyStore(self.db)
        self.compat_engine = CompatibilityEngine(self.db)
        self.catalog_mgr = CatalogManager(self.db, keystore=self.keystore, parent=self)
        self.runtime = TrainerRuntimeController(self.db, self.engine, self.compat_engine, self.catalog_mgr, parent=self)
        self.save_mgr = SaveManager(self.db)
        self.mod_mgr = ModManager(self.db)
        self.dep_mgr = DependencyManager(self.db)
        self.nexus_creds = NexusCredentialStore()
        self.nexus_client = NexusModsClient(self.db, cred_store=self.nexus_creds, parent=self)
        self.installer = SmartModInstaller(self.db, self.mod_mgr, self.dep_mgr)
        self.trainer_inspector = TrainerPackageInspector(self.db, keystore=self.keystore)
        self.trainer_bridge = VortexTrainerBridge(
            self.db, self.engine, self.runtime, self.compat_engine, self.catalog_mgr, parent=self
        )
        self.universal_catalog = UniversalTrainerCatalog(
            self.db, self.catalog_mgr, nexus_client=self.nexus_client
        )
        self.game_analyzer = GameAnalyzer(self.db)
        self.file_analyzer = GameFileAnalyzer(self.db)
        self.discovery_svc = ModDiscoveryService()
        self.research_svc = MemoryResearchService(self.db)
        self.mod_gen = ModGenerator(self.db, self.mod_mgr)
        self.trainer_gen = TrainerGenerator(self.db, self.catalog_mgr, self.keystore)
        self.importer = ContentImportInspector(self.db, keystore=self.keystore)
        self.telemetry = TelemetryService(self.db, refresh_ms=config.telemetry_refresh_ms, parent=self)
        self.remote = LanRemoteServer(self.engine, parent=self)
        self.hotkeys = GlobalHotkeyManager(parent=self)
        app = QApplication.instance()
        if app:
            self.hotkeys.install(app)

        # Overlays
        self.overlay = InteractiveOverlay(config, self.engine)
        self.hud = CompactHudOverlay(config, self.engine)

        # Layout shell
        central = QWidget()
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Fixed Sidebar (#100E18)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(244)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 20, 14, 16)
        sb.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(36, 36)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_path = get_resource_path("assets", "vortex_mark_64.png")
        if not mark_path.exists():
            mark_path = get_resource_path("assets", "vortex_mark_32.png")
        if mark_path.exists():
            pm = QPixmap(str(mark_path))
            if not pm.isNull():
                logo.setPixmap(pm.scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        brand = QLabel("VORTEX")
        brand.setStyleSheet(f"font-size: 18px; font-weight: 800; letter-spacing: 3px; color: {TOKENS['text_primary']};")
        self.offline_pill = QLabel()
        self.offline_pill.setStyleSheet(f"color: {TOKENS['violet_secondary']}; font-size: 9px; font-weight: 700; letter-spacing: 0.7px;")
        brand_text.addWidget(brand)
        brand_text.addWidget(self.offline_pill)
        brand_row.addWidget(logo)
        brand_row.addLayout(brand_text, 1)
        ver = QLabel(f"v{__version__}")
        ver.setObjectName("Aux")
        brand_row.addWidget(ver, 0, Qt.AlignmentFlag.AlignTop)
        sb.addLayout(brand_row)
        sb.addSpacing(12)

        self.nav_sec_main = QLabel()
        self.nav_sec_main.setObjectName("NavSection")
        sb.addWidget(self.nav_sec_main)

        self._nav_btns: dict[str, QPushButton] = {}
        self._nav_icons: dict[str, str] = {}
        for key, _tkey, icon_name in _NAV_MAIN:
            btn = self._create_nav_button(key, icon_name)
            sb.addWidget(btn)

        sb.addSpacing(10)
        self.nav_sec_sys = QLabel()
        self.nav_sec_sys.setObjectName("NavSection")
        sb.addWidget(self.nav_sec_sys)

        for key, _tkey, icon_name in _NAV_SYS:
            btn = self._create_nav_button(key, icon_name)
            sb.addWidget(btn)

        sb.addStretch(1)

        # Bottom live status card
        status_card = QFrame()
        status_card.setObjectName("StatusPill")
        sc = QVBoxLayout(status_card)
        sc.setContentsMargins(12, 12, 12, 12)
        sc.setSpacing(8)
        self.sb_status_badge = StatusBadge("", "neutral")
        self.sb_ov_btn = QPushButton()
        self.sb_ov_btn.setIcon(make_icon("overlay", TOKENS["neon_highlight"], 15))
        self.sb_ov_btn.setStyleSheet("padding: 6px 8px; font-size: 11px;")
        self.sb_ov_btn.clicked.connect(self.overlay.toggle_visible)
        self.sb_hud_btn = QPushButton()
        self.sb_hud_btn.setIcon(make_icon("hud", TOKENS["text_secondary"], 15))
        self.sb_hud_btn.setStyleSheet("padding: 6px 8px; font-size: 11px;")
        self.sb_hud_btn.clicked.connect(self.hud.toggle_visible)
        sc.addWidget(self.sb_status_badge)
        sc.addWidget(self.sb_ov_btn)
        sc.addWidget(self.sb_hud_btn)
        sb.addWidget(status_card)
        shell.addWidget(sidebar)

        # Content stack
        self.stack = QStackedWidget()
        self.dashboard_view = DashboardView(self.db, self.mod_mgr)
        self.library_view = LibraryView(self.db, catalog_mgr=self.catalog_mgr, compat_engine=self.compat_engine)
        self.game_view = GameDetailView(
            self.db,
            self.engine,
            self.save_mgr,
            self.mod_mgr,
            catalog_mgr=self.catalog_mgr,
            compat_engine=self.compat_engine,
            runtime=self.runtime,
            nexus_client=self.nexus_client,
            dep_mgr=self.dep_mgr,
            installer=self.installer,
            file_analyzer=self.file_analyzer,
            bridge=self.trainer_bridge,
            universal_catalog=self.universal_catalog,
            inspector=self.trainer_inspector,
        )
        self.studio_view = StudioView(
            self.db,
            self.engine,
            self.mod_mgr,
            self.catalog_mgr,
            self.keystore,
            self.game_analyzer,
            self.file_analyzer,
            self.discovery_svc,
            self.research_svc,
            self.mod_gen,
            self.trainer_gen,
            self.importer,
        )
        self.monitor_view = MonitorView()
        self.remote_view = RemoteView(self.config, self.remote)
        self.settings_view = SettingsView(self.config, self.db, catalog_mgr=self.catalog_mgr)

        self.stack.addWidget(self.dashboard_view)  # 0
        self.stack.addWidget(self.library_view)    # 1
        self.stack.addWidget(self.game_view)       # 2
        self.stack.addWidget(self.monitor_view)    # 3
        self.stack.addWidget(self.remote_view)     # 4
        self.stack.addWidget(self.settings_view)   # 5
        self.stack.addWidget(self.studio_view)     # 6
        shell.addWidget(self.stack, 1)

        self.toast = ToastBanner(self)

        # Tray
        self.tray = VortexTray(self)
        self.tray.show_requested.connect(self._restore_from_tray)
        self.tray.overlay_requested.connect(self.overlay.toggle_visible)
        self.tray.hud_requested.connect(self.hud.toggle_visible)
        self.tray.exit_requested.connect(self.quit_app)
        if self.tray.isSystemTrayAvailable():
            self.tray.show()

        # Wire signals
        self.dashboard_view.navigate_requested.connect(self.navigate)
        self.dashboard_view.game_selected.connect(self._open_game)
        self.dashboard_view.game_launch_requested.connect(self._launch_game)
        self.dashboard_view.scan_requested.connect(self._scan_games)

        self.library_view.game_selected.connect(self._open_game)
        self.library_view.game_launch_requested.connect(self._launch_game)
        self.library_view.scan_requested.connect(self._scan_games)
        self.library_view.status_toast.connect(self.toast.show_message)

        self.game_view.launch_requested.connect(self._launch_game)
        self.game_view.hotkeys_refresh_requested.connect(self._register_hotkeys)
        self.game_view.status_toast.connect(self.toast.show_message)
        self.game_view.back_requested.connect(lambda: self.navigate("library"))
        self.game_view.studio_requested.connect(self._open_in_studio)

        self.monitor_view.attach_requested.connect(self._attach_from_monitor)
        self.monitor_view.status_toast.connect(self.toast.show_message)

        self.studio_view.status_toast.connect(self.toast.show_message)

        self.remote_view.status_toast.connect(self.toast.show_message)

        self.settings_view.config_saved.connect(self._apply_config)
        self.settings_view.test_overlay_requested.connect(self.overlay.toggle_visible)
        self.settings_view.test_hud_requested.connect(self.hud.toggle_visible)
        self.settings_view.sandbox_launched.connect(self._on_sandbox_launched)
        self.settings_view.status_toast.connect(self.toast.show_message)

        self.engine.attached_changed.connect(self._on_attached_changed)
        self.engine.status_message.connect(self.toast.show_message)
        self.telemetry.sample_ready.connect(self._on_telemetry)
        self.hotkeys.triggered.connect(self._on_hotkey)

        get_language_manager().language_changed.connect(self._on_language_changed)

        self.retranslate_ui()
        self.navigate("dashboard")
        self._register_hotkeys()
        self.telemetry.start()

        if not self.db.list_games():
            QTimer.singleShot(250, self._scan_games)
        elif config.last_selected_game_id and self.db.get_game(config.last_selected_game_id):
            self.game_view.load_game(config.last_selected_game_id)

    def _create_nav_button(self, key: str, icon_name: str) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("NavBtn")
        btn.setIconSize(QSize(17, 17))
        btn.setIcon(make_icon(icon_name, TOKENS["text_secondary"], 17))
        btn.setProperty("active", False)
        btn.clicked.connect(lambda _=False, k=key: self.navigate(k))
        self._nav_btns[key] = btn
        self._nav_icons[key] = icon_name
        return btn

    def _on_language_changed(self, _code: str) -> None:
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("common.window_title"))
        self.offline_pill.setText(tr("common.offline_badge"))
        self.nav_sec_main.setText(tr("nav.section_main"))
        self.nav_sec_sys.setText(tr("nav.section_system"))
        for key, tkey, _ico in _ALL_NAV:
            if key in self._nav_btns:
                self._nav_btns[key].setText(f"  {tr(tkey)}")
        self.sb_ov_btn.setText(tr("nav.overlay_btn", hotkey=self.config.overlay_hotkey))
        self.sb_hud_btn.setText(tr("nav.hud_btn", hotkey=self.config.hud_hotkey))
        self._on_attached_changed(self.engine.attached_pid, self.engine.attached_exe)

        self.tray.set_hotkeys(self.config.overlay_hotkey, self.config.hud_hotkey)
        self.overlay.retranslate_ui()
        self.hud.retranslate_ui()
        self.dashboard_view.retranslate_ui()
        self.library_view.retranslate_ui()
        self.game_view.retranslate_ui()
        self.monitor_view.retranslate_ui()
        self.remote_view.retranslate_ui()
        self.settings_view.retranslate_ui()
        self.studio_view.retranslate_ui()

    def navigate(self, key: str) -> None:
        idx_map = {
            "dashboard": 0,
            "library": 1,
            "game": 2,
            "monitor": 3,
            "remote": 4,
            "settings": 5,
            "studio": 6,
        }
        if key not in idx_map:
            return
        self._active_nav = key
        self.stack.setCurrentIndex(idx_map[key])
        for k, b in self._nav_btns.items():
            active = k == key
            b.setProperty("active", active)
            b.setIcon(
                make_icon(
                    self._nav_icons[k],
                    TOKENS["neon_highlight"] if active else TOKENS["text_secondary"],
                    17,
                )
            )
            b.style().unpolish(b)
            b.style().polish(b)
        if key == "dashboard":
            self.dashboard_view.refresh()
        elif key == "library":
            self.library_view.refresh()
        elif key == "studio":
            self.studio_view.refresh()

    def _open_game(self, game_id: str) -> None:
        self.game_view.load_game(game_id)
        self.studio_view.scanner_panel.set_game_id(game_id)
        self.config.last_selected_game_id = game_id
        self.config.save()
        self.navigate("game")

    def _open_in_studio(self, game_id: str) -> None:
        self.navigate("studio")
        idx = self.studio_view.game_combo.findData(game_id)
        if idx >= 0:
            self.studio_view.game_combo.setCurrentIndex(idx)
        self.studio_view.scanner_panel.set_game_id(game_id)

    def _scan_games(self) -> None:
        added, updated = scan_and_merge_library(self.db, self.config)
        self.library_view.refresh()
        self.dashboard_view.refresh()
        self.toast.show_message("success", tr("library.scan_complete", added=added, updated=updated))

    def _launch_game(self, game_id: str) -> None:
        game = self.db.get_game(game_id)
        if not game:
            return
        ok, msg = launch_game(game)
        self.toast.show_message("success" if ok else "error", msg)
        if ok and self.config.auto_attach_on_launch:
            QTimer.singleShot(3500, lambda g=game: self._try_auto_attach(g))

    def _try_auto_attach(self, game) -> None:
        proc = find_process_for_game(game)
        if proc:
            self.engine.load_game(game.id)
            ok, _ = self.engine.attach(proc.pid, proc.name)
            if ok:
                self.telemetry.track_process(proc.pid, game.id)
                if game.auto_apply_profile_id:
                    self.engine.apply_profile(game.auto_apply_profile_id)

    def _attach_from_monitor(self, pid: int, name: str) -> None:
        ok, msg = self.engine.attach(pid, name)
        if ok:
            self.telemetry.track_process(pid, self.engine.active_game_id)
        self.toast.show_message("success" if ok else "error", msg)

    def _on_sandbox_launched(self, pid: int, _name: str) -> None:
        def _attach():
            ok, msg = self.engine.attach(pid, "python.exe")
            if ok:
                self.telemetry.track_process(pid, self.engine.active_game_id)
            self.toast.show_message("info", tr("settings.sandbox_attached", msg=msg))
        QTimer.singleShot(800, _attach)

    def _on_attached_changed(self, pid: int, exe: str) -> None:
        if pid > 0:
            self.sb_status_badge.set_status(tr("nav.attached_process", exe=exe, pid=pid), "success")
        else:
            self.sb_status_badge.set_status(tr("nav.no_process"), "neutral")

    def _on_telemetry(self, sample: TelemetrySample) -> None:
        if self.isVisible():
            if self.stack.currentIndex() == 0:
                self.dashboard_view.update_sample(sample)
            elif self.stack.currentIndex() == 3:
                self.monitor_view.update_sample(sample)
        if self.overlay.isVisible():
            self.overlay.update_telemetry(sample)
        if self.hud.isVisible():
            self.hud.update_telemetry(sample)

    def _register_hotkeys(self) -> None:
        self.hotkeys.unregister_all()
        self.hotkeys.register("sys:overlay", self.config.overlay_hotkey)
        self.hotkeys.register("sys:hud", self.config.hud_hotkey)
        self.sb_ov_btn.setText(tr("nav.overlay_btn", hotkey=self.config.overlay_hotkey))
        self.sb_hud_btn.setText(tr("nav.hud_btn", hotkey=self.config.hud_hotkey))
        self.tray.set_hotkeys(self.config.overlay_hotkey, self.config.hud_hotkey)
        if self.engine.active_game_id:
            for mod in self.db.list_trainer_mods(self.engine.active_game_id):
                if mod.hotkey:
                    self.hotkeys.register(f"mod:{mod.id}", mod.hotkey)

    def _on_hotkey(self, action_id: str) -> None:
        if action_id == "sys:overlay":
            self.overlay.toggle_visible()
        elif action_id == "sys:hud":
            self.hud.toggle_visible()
        elif action_id.startswith("mod:"):
            mid = action_id[4:]
            ok, msg = self.engine.toggle_mod(mid)
            self.toast.show_message("success" if ok else "warn", msg)
            if self.overlay.isVisible():
                self.overlay.refresh_mods()

    def _apply_config(self) -> None:
        self.engine.set_freeze_interval(self.config.freeze_interval_ms)
        self.telemetry.set_refresh_ms(self.config.telemetry_refresh_ms)
        self._register_hotkeys()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.config.minimize_to_tray_on_close and self.tray.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            return
        self.shutdown_services()
        event.accept()

    def quit_app(self) -> None:
        self._quitting = True
        self.shutdown_services()
        QApplication.quit()

    def shutdown_services(self) -> None:
        logger.info("Shutting down VORTEX services...")
        self.hotkeys.unregister_all()
        self.remote.stop()
        self.telemetry.stop()
        self.trainer_bridge.set_window_closing(True)
        self.trainer_bridge.shutdown()
        self.engine.shutdown()
        self.overlay.hide()
        self.hud.hide()
        self.tray.hide()
        self.db.close()
