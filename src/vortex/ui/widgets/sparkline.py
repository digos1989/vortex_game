"""Real-time anti-aliased area sparkline chart widget."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


class SparklineWidget(QWidget):
    def __init__(self, color: str = "#8B5CF6", max_points: int = 60, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._data: deque[float] = deque([0.0] * max_points, maxlen=max_points)
        self.setMinimumHeight(56)

    def push(self, value_percent: float) -> None:
        clamped = max(0.0, min(100.0, float(value_percent)))
        self._data.append(clamped)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = float(self.width())
        h = float(self.height())
        if w <= 2 or h <= 2 or len(self._data) < 2:
            return

        # Subtle gridlines
        grid_pen = QPen(QColor(255, 255, 255, 16), 1.0)
        p.setPen(grid_pen)
        for frac in (0.25, 0.5, 0.75):
            y = h * frac
            p.drawLine(QPointF(0, y), QPointF(w, y))

        pts = list(self._data)
        dx = w / (len(pts) - 1)
        pad = 3.0
        usable_h = h - pad * 2

        line_path = QPainterPath()
        for i, v in enumerate(pts):
            x = i * dx
            y = pad + usable_h * (1.0 - v / 100.0)
            if i == 0:
                line_path.moveTo(x, y)
            else:
                line_path.lineTo(x, y)

        area_path = QPainterPath(line_path)
        area_path.lineTo(w, h)
        area_path.lineTo(0, h)
        area_path.closeSubpath()

        grad = QLinearGradient(0, 0, 0, h)
        c_top = QColor(self._color)
        c_top.setAlpha(95)
        c_bot = QColor(self._color)
        c_bot.setAlpha(6)
        grad.setColorAt(0.0, c_top)
        grad.setColorAt(1.0, c_bot)
        p.fillPath(area_path, grad)

        p.setPen(QPen(self._color, 2.0))
        p.drawPath(line_path)
        p.end()
