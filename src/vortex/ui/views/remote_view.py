"""Offline LAN Mobile Remote view with live i18n, segno QR code and request log."""
from __future__ import annotations

import io

import segno
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.config import AppConfig
from ...localization import tr
from ...services.lan_remote import LanRemoteServer
from ..theme import TOKENS
from ..widgets.ui_kit import PageHeader, StatusBadge


class RemoteView(QWidget):
    status_toast = Signal(str, str)

    def __init__(self, config: AppConfig, remote: LanRemoteServer, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.remote = remote

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(16)

        self.header = PageHeader()
        self.state_badge = StatusBadge("", "neutral")
        self.header.actions_layout.addWidget(self.state_badge)
        root.addWidget(self.header)

        body = QHBoxLayout()
        body.setSpacing(16)

        ctrl = QFrame()
        ctrl.setObjectName("CardElevated")
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(20, 20, 20, 20)
        cl.setSpacing(12)

        port_row = QHBoxLayout()
        self.port_lbl = QLabel()
        port_row.addWidget(self.port_lbl)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(int(config.lan_remote_port))
        port_row.addWidget(self.port_spin)
        port_row.addStretch(1)
        cl.addLayout(port_row)

        self.toggle_btn = QPushButton()
        self.toggle_btn.setObjectName("PrimaryBtn")
        self.toggle_btn.clicked.connect(self._toggle_server)
        cl.addWidget(self.toggle_btn)

        self.url_lbl = QLabel("—")
        self.url_lbl.setObjectName("Mono")
        self.url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url_lbl.setStyleSheet("font-size: 14px; color: #C084FC; padding: 6px 0;")
        cl.addWidget(self.url_lbl)

        self.qr_lbl = QLabel()
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setFixedSize(210, 210)
        self.qr_lbl.setStyleSheet("background: #0B0912; border: 1px solid #271F42; border-radius: 12px; color: #7C7496;")
        cl.addWidget(self.qr_lbl, 0, Qt.AlignmentFlag.AlignLeft)
        cl.addStretch(1)
        body.addWidget(ctrl, 0)

        log_card = QFrame()
        log_card.setObjectName("Card")
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(16, 16, 16, 16)
        ll.setSpacing(8)
        lhdr = QHBoxLayout()
        self.log_title = QLabel()
        self.log_title.setObjectName("SectionTitle")
        self.clr_btn = QPushButton()
        lhdr.addWidget(self.log_title)
        lhdr.addStretch(1)
        lhdr.addWidget(self.clr_btn)
        ll.addLayout(lhdr)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setStyleSheet("font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px;")
        self.clr_btn.clicked.connect(self.log_box.clear)
        ll.addWidget(self.log_box, 1)
        body.addWidget(log_card, 1)

        root.addLayout(body, 1)

        self.remote.request_logged.connect(self.log_box.appendPlainText)
        self.remote.state_changed.connect(self._on_state_changed)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.header.set_text(tr("remote.title"), tr("remote.subtitle"))
        self.port_lbl.setText(tr("remote.port_label"))
        self.log_title.setText(tr("remote.log_title"))
        self.clr_btn.setText(tr("common.clear"))
        self._on_state_changed(self.remote.is_running, self.remote.url)

    def _toggle_server(self) -> None:
        if self.remote.is_running:
            self.remote.stop()
            self.config.lan_remote_enabled = False
            self.config.save()
        else:
            port = self.port_spin.value()
            self.config.lan_remote_port = port
            self.config.save()
            ok, info = self.remote.start(port=port)
            if not ok:
                self.status_toast.emit("error", info)
            else:
                self.config.lan_remote_enabled = True
                self.config.save()
                self.status_toast.emit("success", tr("remote.started_toast", url=info))

    def _on_state_changed(self, running: bool, url: str) -> None:
        if running:
            self.state_badge.set_status(tr("remote.status_running"), "success")
            self.toggle_btn.setText(tr("remote.stop_btn"))
            self.toggle_btn.setObjectName("DangerBtn")
            self.toggle_btn.style().unpolish(self.toggle_btn)
            self.toggle_btn.style().polish(self.toggle_btn)
            self.url_lbl.setText(url)
            self.port_spin.setEnabled(False)
            self._render_qr(url)
        else:
            self.state_badge.set_status(tr("remote.status_stopped"), "neutral")
            self.toggle_btn.setText(tr("remote.start_btn"))
            self.toggle_btn.setObjectName("PrimaryBtn")
            self.toggle_btn.style().unpolish(self.toggle_btn)
            self.toggle_btn.style().polish(self.toggle_btn)
            self.url_lbl.setText("—")
            self.port_spin.setEnabled(True)
            self.qr_lbl.clear()
            self.qr_lbl.setText(tr("remote.qr_placeholder"))

    def _render_qr(self, url: str) -> None:
        qr = segno.make(url, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=6, border=2, dark="#07060B", light="#F8F7FF")
        pm = QPixmap()
        pm.loadFromData(buf.getvalue(), "PNG")
        self.qr_lbl.setPixmap(
            pm.scaled(196, 196, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        )
