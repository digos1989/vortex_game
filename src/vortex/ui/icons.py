"""DPI-independent vector icon renderer for VORTEX Dark Fusion."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def make_pixmap(name: str, color: str = "#B4ADBF", size: int = 18) -> QPixmap:
    """Render a crisp anti-aliased minimal vector icon on a 24x24 virtual canvas."""
    scale = 2  # Supersample 2x for razor-sharp HiDPI output
    px_size = size * scale
    pm = QPixmap(px_size, px_size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(px_size / 24.0, px_size / 24.0)

    pen = QPen(QColor(color), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "dashboard":
        p.drawRoundedRect(QRectF(3, 3, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(13.5, 3, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(3, 13.5, 7.5, 7.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(13.5, 13.5, 7.5, 7.5), 1.6, 1.6)
    elif name == "library":
        p.drawRoundedRect(QRectF(3, 4, 4, 16), 1.0, 1.0)
        p.drawRoundedRect(QRectF(9, 4, 4, 16), 1.0, 1.0)
        path = QPainterPath()
        path.moveTo(15.5, 5)
        path.lineTo(19.5, 4)
        path.lineTo(22, 19)
        path.lineTo(18, 20)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "game":
        p.drawRoundedRect(QRectF(2.5, 6.5, 19, 11.5), 4.5, 4.5)
        p.drawLine(QPointF(7, 12.2), QPointF(10.6, 12.2))
        p.drawLine(QPointF(8.8, 10.4), QPointF(8.8, 14.0))
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(15.6, 10.9), 1.0, 1.0)
        p.drawEllipse(QPointF(17.7, 13.1), 1.0, 1.0)
    elif name == "monitor":
        path = QPainterPath()
        path.moveTo(2.5, 12.5)
        path.lineTo(7, 12.5)
        path.lineTo(9.8, 5.5)
        path.lineTo(13.8, 18.5)
        path.lineTo(16.8, 12.5)
        path.lineTo(21.5, 12.5)
        p.drawPath(path)
    elif name == "remote":
        p.drawRoundedRect(QRectF(6.5, 2.5, 11, 19), 2.2, 2.2)
        p.drawLine(QPointF(10.5, 18.2), QPointF(13.5, 18.2))
        p.drawArc(QRectF(9, 6.5, 6, 4.5), 35 * 16, 110 * 16)
    elif name == "settings":
        p.drawEllipse(QPointF(12, 12), 3.3, 3.3)
        p.drawEllipse(QPointF(12, 12), 7.6, 7.6)
        for deg in range(0, 360, 45):
            import math
            rad = math.radians(deg)
            p.drawLine(
                QPointF(12 + 7.6 * math.cos(rad), 12 + 7.6 * math.sin(rad)),
                QPointF(12 + 9.8 * math.cos(rad), 12 + 9.8 * math.sin(rad)),
            )
    elif name == "overlay":
        p.drawRoundedRect(QRectF(3, 5, 13, 10), 2.0, 2.0)
        p.drawRoundedRect(QRectF(8, 9, 13, 10), 2.0, 2.0)
    elif name == "hud":
        p.drawRoundedRect(QRectF(3, 7, 18, 10), 3.0, 3.0)
        p.drawLine(QPointF(7, 12), QPointF(12, 12))
        p.drawLine(QPointF(15, 12), QPointF(17, 12))
    elif name == "trainer":
        path = QPainterPath()
        path.moveTo(13, 2.5)
        path.lineTo(5.5, 13)
        path.lineTo(11.5, 13)
        path.lineTo(10.5, 21.5)
        path.lineTo(18.5, 11)
        path.lineTo(12.5, 11)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "scanner":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5)
        p.drawLine(QPointF(15.4, 15.4), QPointF(20.5, 20.5))
    elif name == "save":
        p.drawRoundedRect(QRectF(4, 3.5, 16, 17), 2.0, 2.0)
        p.drawRect(QRectF(7.5, 3.5, 9, 5.5))
        p.drawRect(QRectF(7, 13.5, 10, 7))
    elif name == "mod":
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 2.5, 2.5)
        p.drawLine(QPointF(4, 10), QPointF(20, 10))
        p.drawLine(QPointF(12, 10), QPointF(12, 20))
    elif name == "map":
        path = QPainterPath()
        path.moveTo(3, 6)
        path.lineTo(9, 4)
        path.lineTo(15, 6)
        path.lineTo(21, 4)
        path.lineTo(21, 18)
        path.lineTo(15, 20)
        path.lineTo(9, 18)
        path.lineTo(3, 20)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(9, 4), QPointF(9, 18))
        p.drawLine(QPointF(15, 6), QPointF(15, 20))
    elif name == "clock":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawLine(QPointF(12, 7.2), QPointF(12, 12.2))
        p.drawLine(QPointF(12, 12.2), QPointF(15.5, 14.2))
    elif name == "play":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        path = QPainterPath()
        path.moveTo(7, 4.5)
        path.lineTo(19.5, 12)
        path.lineTo(7, 19.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "warning":
        path = QPainterPath()
        path.moveTo(12, 3.5)
        path.lineTo(21, 19.5)
        path.lineTo(3, 19.5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12, 9.5), QPointF(12, 14))
        p.drawPoint(QPointF(12, 16.8))
    elif name == "cpu":
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 1.8, 1.8)
        p.drawRect(QRectF(9.5, 9.5, 5, 5))
        for pos in (9, 12, 15):
            p.drawLine(QPointF(pos, 3), QPointF(pos, 6))
            p.drawLine(QPointF(pos, 18), QPointF(pos, 21))
            p.drawLine(QPointF(3, pos), QPointF(6, pos))
            p.drawLine(QPointF(18, pos), QPointF(21, pos))
    elif name == "zoom_in":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5)
        p.drawLine(QPointF(15.4, 15.4), QPointF(20.5, 20.5))
        p.drawLine(QPointF(10.5, 7.6), QPointF(10.5, 13.4))
        p.drawLine(QPointF(7.6, 10.5), QPointF(13.4, 10.5))
    elif name == "zoom_out":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5)
        p.drawLine(QPointF(15.4, 15.4), QPointF(20.5, 20.5))
        p.drawLine(QPointF(7.6, 10.5), QPointF(13.4, 10.5))
    elif name == "studio":
        p.drawRoundedRect(QRectF(3, 4.5, 18, 15), 2.5, 2.5)
        p.drawLine(QPointF(7, 9.5), QPointF(10.5, 12))
        p.drawLine(QPointF(10.5, 12), QPointF(7, 14.5))
        p.drawLine(QPointF(12.5, 14.5), QPointF(17, 14.5))
    elif name == "fit":
        p.drawLine(QPointF(3.5, 9), QPointF(3.5, 3.5))
        p.drawLine(QPointF(3.5, 3.5), QPointF(9, 3.5))
        p.drawLine(QPointF(15, 3.5), QPointF(20.5, 3.5))
        p.drawLine(QPointF(20.5, 3.5), QPointF(20.5, 9))
        p.drawLine(QPointF(20.5, 15), QPointF(20.5, 20.5))
        p.drawLine(QPointF(20.5, 20.5), QPointF(15, 20.5))
        p.drawLine(QPointF(9, 20.5), QPointF(3.5, 20.5))
        p.drawLine(QPointF(3.5, 20.5), QPointF(3.5, 15))
    else:
        p.drawEllipse(QPointF(12, 12), 7.0, 7.0)

    p.end()
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def make_icon(name: str, color: str = "#B4ADBF", size: int = 18) -> QIcon:
    return QIcon(make_pixmap(name, color=color, size=size))
