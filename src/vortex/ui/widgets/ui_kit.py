"""Reusable Dark Fusion Design System components: PageHeader, StatCard, StatusBadge, EmptyState."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..icons import make_pixmap
from ..theme import TOKENS

_BADGE_STYLES = {
    "success": (TOKENS["success"], "rgba(52, 211, 153, 0.13)", "rgba(52, 211, 153, 0.36)", "●"),
    "warning": (TOKENS["warning"], "rgba(251, 191, 36, 0.13)", "rgba(251, 191, 36, 0.36)", "▲"),
    "error": (TOKENS["error"], "rgba(248, 113, 113, 0.13)", "rgba(248, 113, 113, 0.36)", "✕"),
    "info": (TOKENS["info"], "rgba(96, 165, 250, 0.13)", "rgba(96, 165, 250, 0.36)", "ℹ"),
    "purple": (TOKENS["neon_highlight"], "rgba(139, 92, 246, 0.16)", "rgba(139, 92, 246, 0.40)", "◆"),
    "neutral": (TOKENS["text_secondary"], "rgba(130, 122, 141, 0.12)", TOKENS["border_strong"], "○"),
}


class StatusBadge(QLabel):
    """Accessible status pill combining symbol + text + semantic color (never color-only)."""

    def __init__(self, text: str = "", variant: str = "neutral", parent=None) -> None:
        super().__init__(parent)
        self.set_status(text, variant)

    def set_status(self, text: str, variant: str = "neutral") -> None:
        fg, bg, bd, symbol = _BADGE_STYLES.get(variant, _BADGE_STYLES["neutral"])
        self.setText(f"{symbol}  {text}" if text else symbol)
        self.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 10px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
        )


class PageHeader(QWidget):
    """Standardized contextual page header with title, subtitle, and right-aligned actions."""

    def __init__(self, title: str = "", subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(12)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("PageTitle")
        self.subtitle_lbl = QLabel(subtitle)
        self.subtitle_lbl.setObjectName("PageSubtitle")
        text_box.addWidget(self.title_lbl)
        text_box.addWidget(self.subtitle_lbl)
        lay.addLayout(text_box, 1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setSpacing(8)
        lay.addLayout(self.actions_layout)

    def set_text(self, title: str, subtitle: str = "") -> None:
        self.title_lbl.setText(title)
        self.subtitle_lbl.setText(subtitle)
        self.subtitle_lbl.setVisible(bool(subtitle))


class StatCard(QFrame):
    """Elevated KPI summary card for Dashboard and telemetry hubs."""

    def __init__(
        self,
        icon_name: str,
        label: str = "",
        value: str = "0",
        subtitle: str = "",
        accent_color: str = TOKENS["purple_primary"],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CardElevated")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        icon_wrap = QLabel()
        icon_wrap.setFixedSize(32, 32)
        icon_wrap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_wrap.setPixmap(make_pixmap(icon_name, color=accent_color, size=18))
        icon_wrap.setStyleSheet(
            f"background-color: {TOKENS['bg_secondary']}; border: 1px solid {TOKENS['border_strong']}; border-radius: 8px;"
        )
        self.label_lbl = QLabel(label.upper())
        self.label_lbl.setObjectName("Aux")
        self.label_lbl.setStyleSheet(
            f"color: {TOKENS['text_muted']}; font-size: 11px; font-weight: 700; letter-spacing: 0.8px;"
        )
        top.addWidget(icon_wrap)
        top.addWidget(self.label_lbl, 1)
        lay.addLayout(top)

        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("KpiValue")
        lay.addWidget(self.value_lbl)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setObjectName("Muted")
        lay.addWidget(self.sub_lbl)

    def update_content(self, label: str, value: str, subtitle: str = "") -> None:
        self.label_lbl.setText(label.upper())
        self.value_lbl.setText(value)
        self.sub_lbl.setText(subtitle)


class EmptyState(QFrame):
    """Refined empty state card with icon, title, helper text, and optional CTA button."""

    action_clicked = Signal()

    def __init__(
        self,
        icon_name: str,
        title: str = "",
        description: str = "",
        action_text: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 40, 32, 40)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(52, 52)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setPixmap(make_pixmap(icon_name, color=TOKENS["violet_secondary"], size=26))
        icon_lbl.setStyleSheet(
            f"background-color: {TOKENS['surface_elevated']}; border: 1px solid {TOKENS['border_strong']}; border-radius: 14px;"
        )
        lay.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        self.title_lbl = QLabel(title)
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_lbl.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {TOKENS['text_primary']};")
        lay.addWidget(self.title_lbl)

        self.desc_lbl = QLabel(description)
        self.desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.desc_lbl.setWordWrap(True)
        self.desc_lbl.setMaximumWidth(460)
        self.desc_lbl.setObjectName("Muted")
        lay.addWidget(self.desc_lbl)

        self.action_btn: Optional[QPushButton] = QPushButton(action_text)
        self.action_btn.setObjectName("PrimaryBtn")
        self.action_btn.clicked.connect(self.action_clicked.emit)
        self.action_btn.setVisible(bool(action_text))
        lay.addWidget(self.action_btn, 0, Qt.AlignmentFlag.AlignCenter)

    def set_text(self, title: str, description: str, action_text: str = "") -> None:
        self.title_lbl.setText(title)
        self.desc_lbl.setText(description)
        if self.action_btn:
            self.action_btn.setText(action_text)
            self.action_btn.setVisible(bool(action_text))
