"""Floating toast notification banner."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

_LEVEL_COLORS = {
    "success": ("#34D399", "rgba(52, 211, 153, 0.14)"),
    "info": ("#60A5FA", "rgba(96, 165, 250, 0.14)"),
    "warn": ("#FBBF24", "rgba(251, 191, 36, 0.14)"),
    "error": ("#F87171", "rgba(248, 113, 113, 0.16)"),
}


class ToastBanner(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ToastBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._label = QLabel("")
        self._label.setWordWrap(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 9)
        lay.addWidget(self._label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, level: str, text: str, duration_ms: int = 3400) -> None:
        fg, bg = _LEVEL_COLORS.get(level, _LEVEL_COLORS["info"])
        self.setStyleSheet(
            f"QFrame#ToastBanner {{ background-color: #1B1726; border: 1px solid {fg}; border-radius: 10px; }}"
        )
        self._label.setStyleSheet(f"color: #F1F5F9; font-weight: 600; background: transparent;")
        self._label.setText(text)
        self.adjustSize()
        if self.parentWidget():
            pw = self.parentWidget().width()
            ph = self.parentWidget().height()
            tw = min(max(240, self.sizeHint().width() + 8), pw - 40)
            self.setFixedWidth(tw)
            self.adjustSize()
            self.move(pw - self.width() - 24, ph - self.height() - 24)
        self.raise_()
        self.show()
        self._timer.start(duration_ms)
