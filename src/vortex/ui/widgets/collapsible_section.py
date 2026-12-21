"""Reusable Dark Fusion collapsible accordion section widget."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..theme import TOKENS


class CollapsibleSection(QWidget):
    def __init__(
        self,
        title: str,
        active_count: int = 0,
        total_count: int = 0,
        expanded: bool = True,
        accent_color: str = TOKENS["purple_primary"],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._expanded = expanded
        self._title = title

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.header_btn = QPushButton()
        self.header_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {TOKENS["surface"]};
                border: 1px solid {TOKENS["border"]};
                border-left: 3px solid {accent_color};
                border-radius: 9px;
                padding: 8px 14px;
                text-align: left;
                color: {TOKENS["text_primary"]};
                font-weight: 700;
                font-size: 13px;
            }}
            QPushButton:hover {{
                background-color: {TOKENS["surface_elevated"]};
                border-color: {TOKENS["border_strong"]};
            }}
            """
        )
        hdr_lay = QHBoxLayout(self.header_btn)
        hdr_lay.setContentsMargins(10, 0, 12, 0)
        hdr_lay.setSpacing(8)
        self.chevron_lbl = QLabel()
        self.chevron_lbl.setStyleSheet(f"color: {TOKENS['violet_secondary']}; font-size: 12px; font-weight: 800;")
        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet(f"color: {TOKENS['text_primary']}; font-weight: 700; font-size: 13px;")
        self.count_lbl = QLabel()
        if active_count > 0:
            self.count_lbl.setText(f"{active_count}/{total_count}")
            self.count_lbl.setStyleSheet(
                f"color: {TOKENS['success']}; background: rgba(52,211,153,0.12); "
                f"border: 1px solid rgba(52,211,153,0.34); border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.count_lbl.setText(str(total_count))
            self.count_lbl.setStyleSheet(
                f"color: {TOKENS['text_muted']}; background: {TOKENS['bg_secondary']}; "
                f"border: 1px solid {TOKENS['border']}; border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 700;"
            )
        hdr_lay.addWidget(self.chevron_lbl)
        hdr_lay.addWidget(self.title_lbl)
        hdr_lay.addStretch(1)
        hdr_lay.addWidget(self.count_lbl)

        self.header_btn.clicked.connect(self.toggle)
        root.addWidget(self.header_btn)

        self.body = QFrame()
        self.body.setStyleSheet("QFrame { background: transparent; border: none; }")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(6, 2, 0, 4)
        self.body_layout.setSpacing(7)
        root.addWidget(self.body)

        self._apply_state()

    def set_title(self, title: str) -> None:
        self._title = title
        self.title_lbl.setText(title)

    def add_widget(self, w: QWidget) -> None:
        self.body_layout.addWidget(w)

    def is_expanded(self) -> bool:
        return self._expanded

    def toggle(self) -> None:
        self._expanded = not self._expanded
        self._apply_state()

    def _apply_state(self) -> None:
        self.chevron_lbl.setText("▾" if self._expanded else "▸")
        self.body.setVisible(self._expanded)
