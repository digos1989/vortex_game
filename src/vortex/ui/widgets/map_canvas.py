"""Interactive zoomable/pannable offline map canvas with categorized pins."""
from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from ...core.models import MapPin
from ...localization import tr

PIN_COLORS: Dict[str, str] = {
    "Collectible": "#A78BFA",
    "Boss": "#F87171",
    "Quest": "#FBBF24",
    "Waypoint": "#8B5CF6",
    "Secret": "#D8B4FE",
    "Resource": "#34D399",
}


class MapCanvas(QGraphicsView):
    pin_place_requested = Signal(float, float)  # (x_norm, y_norm)
    pin_clicked = Signal(str)  # pin_id

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor("#08070D")))
        self.setStyleSheet("border: 1px solid #231F30; border-radius: 10px;")

        self._pixmap_item: Optional[QGraphicsPixmapItem] = None
        self._img_w = 0.0
        self._img_h = 0.0
        self._pin_items: List[QGraphicsItem] = []
        self._place_mode = False
        self._active_filter = "All"

    def set_place_mode(self, enabled: bool) -> None:
        self._place_mode = enabled
        self.setDragMode(
            QGraphicsView.DragMode.NoDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag
        )
        self.viewport().setCursor(
            Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.OpenHandCursor
        )

    def load_image(self, image_path: str) -> bool:
        self._scene.clear()
        self._pin_items.clear()
        pm = QPixmap(image_path)
        if pm.isNull():
            self._pixmap_item = None
            self._img_w = 0.0
            self._img_h = 0.0
            return False
        self._pixmap_item = self._scene.addPixmap(pm)
        self._img_w = float(pm.width())
        self._img_h = float(pm.height())
        self._scene.setSceneRect(0, 0, self._img_w, self._img_h)
        self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        return True

    def clear_map(self) -> None:
        self._scene.clear()
        self._pin_items.clear()
        self._pixmap_item = None
        self._img_w = 0.0
        self._img_h = 0.0

    def set_pins(self, pins: List[MapPin], category_filter: str = "All") -> None:
        self._active_filter = category_filter
        for item in self._pin_items:
            self._scene.removeItem(item)
        self._pin_items.clear()
        if not self._pixmap_item or self._img_w <= 0 or self._img_h <= 0:
            return

        r = max(8.0, min(self._img_w, self._img_h) * 0.014)
        for pin in pins:
            if category_filter != "All" and pin.category != category_filter:
                continue
            cx = pin.x_norm * self._img_w
            cy = pin.y_norm * self._img_h
            color = QColor(PIN_COLORS.get(pin.category, "#A855F7"))
            if pin.completed:
                color.setAlpha(110)

            dot = _PinMarker(pin.id, cx - r, cy - r, r * 2, r * 2, self.pin_clicked.emit)
            dot.setBrush(QBrush(color))
            pen_col = QColor("#10B981") if pin.completed else QColor("#F8FAFC")
            dot.setPen(QPen(pen_col, max(1.5, r * 0.18)))
            cat_label = tr(f"maps.cat_{pin.category.lower()}")
            dot.setToolTip(f"{pin.title} ({cat_label}){' ✓' if pin.completed else ''}\n{pin.notes}")
            self._scene.addItem(dot)
            self._pin_items.append(dot)

            label = QGraphicsSimpleTextItem(pin.title[:20])
            font = QFont("Segoe UI", max(8, int(r * 0.85)), QFont.Weight.Bold)
            label.setFont(font)
            label.setBrush(QBrush(QColor("#F8FAFC") if not pin.completed else QColor("#94A3B8")))
            label.setPos(cx + r * 1.15, cy - r * 0.75)
            self._scene.addItem(label)
            self._pin_items.append(label)

    def fit_view(self) -> None:
        if self._pixmap_item:
            self.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)

    def zoom_in(self) -> None:
        self.scale(1.22, 1.22)

    def zoom_out(self) -> None:
        self.scale(1.0 / 1.22, 1.0 / 1.22)

    def wheelEvent(self, event) -> None:
        factor = 1.18 if event.angleDelta().y() > 0 else (1.0 / 1.18)
        self.scale(factor, factor)

    def mousePressEvent(self, event) -> None:
        if self._place_mode and event.button() == Qt.MouseButton.LeftButton and self._pixmap_item:
            pt: QPointF = self.mapToScene(event.position().toPoint())
            if 0 <= pt.x() <= self._img_w and 0 <= pt.y() <= self._img_h:
                self.pin_place_requested.emit(pt.x() / self._img_w, pt.y() / self._img_h)
                return
        super().mousePressEvent(event)


class _PinMarker(QGraphicsEllipseItem):
    def __init__(self, pin_id: str, x: float, y: float, w: float, h: float, cb) -> None:
        super().__init__(x, y, w, h)
        self._pin_id = pin_id
        self._cb = cb
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._cb(self._pin_id)
            event.accept()
            return
        super().mousePressEvent(event)
