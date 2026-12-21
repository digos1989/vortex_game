"""VORTEX desktop application entry point with single-instance guard, i18n auto-detect & splash."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from vortex.core.config import AppConfig
from vortex.core.database import Database
from vortex.core.logger import setup_logging
from vortex.localization import detect_system_language, get_language_manager, tr
from vortex.ui.main_window import MainWindow
from vortex.ui.splash import VortexSplashScreen
from vortex.ui.theme import QSS

_INSTANCE_KEY = "vortex_single_instance_v1"


def main() -> int:
    setup_logging()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("VORTEX")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(QSS)

    # Single-instance check
    probe = QLocalSocket()
    probe.connectToServer(_INSTANCE_KEY)
    if probe.waitForConnected(200):
        probe.write(b"SHOW")
        probe.flush()
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(_INSTANCE_KEY)
    ipc_server = QLocalServer()
    ipc_server.listen(_INSTANCE_KEY)

    config = AppConfig.load()
    # Initialize language BEFORE creating splash or any widgets
    lang_mgr = get_language_manager()
    if not config.language:
        config.language = detect_system_language()
        config.save()
    lang_mgr.set_language(config.language, emit_if_same=False)

    show_splash = (
        not config.start_minimized_to_tray
        and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
    )
    splash: VortexSplashScreen | None = None
    if show_splash:
        splash = VortexSplashScreen()
        screen = app.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            splash.move(geo.center() - splash.rect().center())
        splash.show()
        splash.set_status(tr("splash.loading_db"), 30)
        app.processEvents()

    db = Database()
    if splash:
        splash.set_status(tr("splash.loading_ui"), 70)
        app.processEvents()

    window = MainWindow(config, db)

    def _on_new_conn() -> None:
        sock = ipc_server.nextPendingConnection()
        if sock:
            sock.waitForReadyRead(100)
            sock.close()
        window.showNormal()
        window.raise_()
        window.activateWindow()

    ipc_server.newConnection.connect(_on_new_conn)

    if config.start_minimized_to_tray and window.tray.isSystemTrayAvailable():
        window.hide()
    else:
        if splash:
            splash.set_status(tr("splash.loading_ready"), 100)
            app.processEvents()
            QTimer.singleShot(650, lambda: (splash.close(), window.show()))
        else:
            window.show()

    rc = app.exec()
    ipc_server.close()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
