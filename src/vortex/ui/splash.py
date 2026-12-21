"""Futuristic neon-purple frameless Splash Screen featuring the official VORTEX emblem."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.config import get_resource_path
from ..localization import tr


class VortexSplashScreen(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SplashScreen
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(440, 400)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        shell = QFrame()
        shell.setStyleSheet(
            """
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #15121E, stop:0.55 #100E18, stop:1 #08070D);
                border: 1.5px solid #8B5CF6;
                border-radius: 20px;
            }
            """
        )
        lay = QVBoxLayout(shell)
        lay.setContentsMargins(32, 30, 32, 26)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo_lbl = QLabel()
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_lbl.setStyleSheet("border: none; background: transparent;")
        logo_path = get_resource_path("assets", "vortex_splash_200.png")
        if not logo_path.exists():
            logo_path = get_resource_path("assets", "vortex_logo_transparent.png")
        if logo_path.exists():
            pm = QPixmap(str(logo_path))
            if not pm.isNull():
                logo_lbl.setPixmap(
                    pm.scaled(
                        172,
                        172,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        lay.addWidget(logo_lbl)

        title = QLabel("VORTEX")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            "color: #F5F3FA; font-size: 32px; font-weight: 800; letter-spacing: 8px; "
            "border: none; background: transparent; margin-top: 4px;"
        )
        lay.addWidget(title)

        sub = QLabel(tr("splash.subtitle", version=__version__))
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet(
            "color: #A78BFA; font-size: 11px; font-weight: 700; letter-spacing: 2px; "
            "border: none; background: transparent;"
        )
        lay.addWidget(sub)

        lay.addSpacing(12)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(10)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setStyleSheet(
            """
            QProgressBar {
                background-color: #1B1726;
                border: none;
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6D28D9, stop:1 #A78BFA);
                border-radius: 3px;
            }
            """
        )
        lay.addWidget(self.progress)

        self.status_lbl = QLabel(tr("splash.loading_init"))
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lbl.setStyleSheet(
            "color: #A19BB8; font-size: 11px; border: none; background: transparent;"
        )
        lay.addWidget(self.status_lbl)

        outer.addWidget(shell)

    def set_status(self, text: str, percent: int) -> None:
        self.status_lbl.setText(text)
        self.progress.setValue(max(0, min(100, percent)))
