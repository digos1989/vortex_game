"""System tray integration for VORTEX with live retranslation."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..core.config import get_resource_path
from ..localization import tr


class VortexTray(QSystemTrayIcon):
    show_requested = Signal()
    overlay_requested = Signal()
    hud_requested = Signal()
    exit_requested = Signal()

    def __init__(self, parent=None) -> None:
        icon_path = get_resource_path("assets", "vortex_icon.png")
        super().__init__(QIcon(str(icon_path)) if icon_path.exists() else QIcon(), parent)
        self._ov_hk = "Alt+W"
        self._hud_hk = "Alt+H"

        menu = QMenu()
        self._act_show = menu.addAction("")
        self._act_ov = menu.addAction("")
        self._act_hud = menu.addAction("")
        menu.addSeparator()
        self._act_exit = menu.addAction("")

        self._act_show.triggered.connect(self.show_requested.emit)
        self._act_ov.triggered.connect(self.overlay_requested.emit)
        self._act_hud.triggered.connect(self.hud_requested.emit)
        self._act_exit.triggered.connect(self.exit_requested.emit)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self.retranslate_ui()

    def set_hotkeys(self, overlay_hk: str, hud_hk: str) -> None:
        self._ov_hk = overlay_hk or "Alt+W"
        self._hud_hk = hud_hk or "Alt+H"
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setToolTip(tr("tray.tooltip"))
        self._act_show.setText(tr("tray.show"))
        self._act_ov.setText(tr("tray.toggle_overlay", hotkey=self._ov_hk))
        self._act_hud.setText(tr("tray.toggle_hud", hotkey=self._hud_hk))
        self._act_exit.setText(tr("tray.exit"))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()
