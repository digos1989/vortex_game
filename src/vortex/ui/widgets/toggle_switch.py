"""Smooth animated toggle switch widget."""
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox


class ToggleSwitch(QCheckBox):
    def __init__(self, parent=None, width: int = 44, height: int = 24) -> None:
        super().__init__(parent)
        self.setFixedSize(width, height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._offset = 1.0 if self.isChecked() else 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    offset = Property(float, get_offset, set_offset)

    def setCheckedSilent(self, checked: bool) -> None:
        old = self.blockSignals(True)
        super().setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self.blockSignals(old)
        self.update()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0

        off_color = QColor("#2B243D")
        on_color = QColor("#8B5CF6")
        bg = QColor(
            int(off_color.red() + (on_color.red() - off_color.red()) * self._offset),
            int(off_color.green() + (on_color.green() - off_color.green()) * self._offset),
            int(off_color.blue() + (on_color.blue() - off_color.blue()) * self._offset),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)

        pad = 3.0
        knob_d = h - pad * 2
        x = pad + self._offset * (w - knob_d - pad * 2)
        p.setBrush(QColor("#F5F3FA"))
        p.drawEllipse(QRectF(x, pad, knob_d, knob_d))
        p.end()
