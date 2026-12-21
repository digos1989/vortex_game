"""VORTEX — DARK FUSION Centralized Design System & Qt Stylesheet."""
from __future__ import annotations

# Official DARK FUSION Tokens
TOKENS = {
    # Backgrounds (layered obsidian & graphite depth)
    "bg_primary": "#08070D",
    "bg_secondary": "#100E18",
    "surface": "#15121E",
    "surface_elevated": "#1B1726",
    "surface_hover": "#241D32",
    # Neutral graphite borders
    "border": "#231F30",
    "border_strong": "#322B45",
    # Brand Identity (used strategically on actions, selection & progress)
    "purple_primary": "#8B5CF6",
    "violet_secondary": "#A78BFA",
    "neon_highlight": "#D8B4FE",
    "purple_deep": "#6D28D9",
    # Typography Hierarchy
    "text_primary": "#F5F3FA",
    "text_secondary": "#B4ADBF",
    "text_muted": "#827A8D",
    # Semantic States (independent from brand purple)
    "success": "#34D399",
    "warning": "#FBBF24",
    "error": "#F87171",
    "info": "#60A5FA",
}

# Backwards-compatible alias
PALETTE = {
    "bg": TOKENS["bg_primary"],
    "surface": TOKENS["bg_secondary"],
    "card": TOKENS["surface"],
    "card_elevated": TOKENS["surface_elevated"],
    "hover": TOKENS["surface_hover"],
    "border": TOKENS["border"],
    "border_hover": TOKENS["border_strong"],
    "accent": TOKENS["purple_primary"],
    "accent_deep": TOKENS["purple_deep"],
    "accent2": TOKENS["violet_secondary"],
    "glow": TOKENS["neon_highlight"],
    "success": TOKENS["success"],
    "warning": TOKENS["warning"],
    "danger": TOKENS["error"],
    "info": TOKENS["info"],
    "text": TOKENS["text_primary"],
    "text_secondary": TOKENS["text_secondary"],
    "muted": TOKENS["text_muted"],
}

QSS = f"""
QWidget {{
    background-color: {TOKENS["bg_primary"]};
    color: {TOKENS["text_primary"]};
    font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QMainWindow, QDialog {{
    background-color: {TOKENS["bg_primary"]};
}}

/* Sidebar shell */
QFrame#Sidebar {{
    background-color: {TOKENS["bg_secondary"]};
    border-right: 1px solid {TOKENS["border"]};
}}

QLabel#NavSection {{
    color: {TOKENS["text_muted"]};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.4px;
    padding: 10px 10px 4px 10px;
}}

/* Surfaces & Cards */
QFrame#Card {{
    background-color: {TOKENS["surface"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 12px;
}}

QFrame#Card:hover {{
    border-color: {TOKENS["border_strong"]};
}}

QFrame#CardElevated {{
    background-color: {TOKENS["surface_elevated"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 12px;
}}

QFrame#CardElevated:hover {{
    border-color: {TOKENS["border_strong"]};
}}

QFrame#CardActive {{
    background-color: {TOKENS["surface_elevated"]};
    border: 1px solid rgba(139, 92, 246, 0.55);
    border-radius: 12px;
}}

QFrame#StatusPill {{
    background-color: {TOKENS["surface"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 12px;
}}

QFrame#ToolbarCard {{
    background-color: {TOKENS["surface"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 12px;
}}

/* Typography */
QLabel {{
    background: transparent;
}}

QLabel#PageTitle {{
    font-size: 24px;
    font-weight: 800;
    letter-spacing: 0.2px;
    color: {TOKENS["text_primary"]};
}}

QLabel#PageSubtitle {{
    font-size: 13px;
    color: {TOKENS["text_secondary"]};
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {TOKENS["text_primary"]};
}}

QLabel#Muted {{
    color: {TOKENS["text_secondary"]};
    font-size: 12px;
}}

QLabel#Aux {{
    color: {TOKENS["text_muted"]};
    font-size: 11px;
}}

QLabel#Mono {{
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}}

QLabel#KpiValue {{
    font-size: 24px;
    font-weight: 800;
    color: {TOKENS["text_primary"]};
}}

/* Buttons */
QPushButton {{
    background-color: {TOKENS["surface_elevated"]};
    border: 1px solid {TOKENS["border_strong"]};
    border-radius: 8px;
    padding: 7px 14px;
    color: {TOKENS["text_primary"]};
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {TOKENS["surface_hover"]};
    border-color: #463C61;
}}

QPushButton:pressed {{
    background-color: {TOKENS["surface"]};
}}

QPushButton:disabled {{
    color: #5C546A;
    border-color: {TOKENS["border"]};
    background-color: {TOKENS["bg_secondary"]};
}}

QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {TOKENS["purple_primary"]}, stop:1 {TOKENS["purple_deep"]});
    color: #FFFFFF;
    border: 1px solid rgba(167, 139, 250, 0.45);
    font-weight: 700;
}}

QPushButton#PrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {TOKENS["violet_secondary"]}, stop:1 {TOKENS["purple_primary"]});
    border-color: rgba(216, 180, 254, 0.65);
}}

QPushButton#Accent2Btn {{
    background-color: rgba(139, 92, 246, 0.18);
    color: {TOKENS["neon_highlight"]};
    border: 1px solid rgba(139, 92, 246, 0.45);
    font-weight: 700;
}}

QPushButton#Accent2Btn:hover {{
    background-color: rgba(139, 92, 246, 0.30);
    border-color: {TOKENS["violet_secondary"]};
}}

QPushButton#GhostBtn {{
    background: transparent;
    border: 1px solid transparent;
    color: {TOKENS["text_secondary"]};
    padding: 6px 10px;
}}

QPushButton#GhostBtn:hover {{
    background-color: {TOKENS["surface_hover"]};
    color: {TOKENS["text_primary"]};
}}

QPushButton#DangerBtn {{
    background-color: rgba(248, 113, 113, 0.12);
    border: 1px solid rgba(248, 113, 113, 0.38);
    color: {TOKENS["error"]};
}}

QPushButton#DangerBtn:hover {{
    background-color: rgba(248, 113, 113, 0.24);
    border-color: {TOKENS["error"]};
}}

/* Sidebar Navigation */
QPushButton#NavBtn {{
    text-align: left;
    padding: 10px 14px;
    border-radius: 9px;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    background: transparent;
    color: {TOKENS["text_secondary"]};
    font-weight: 600;
    font-size: 13px;
}}

QPushButton#NavBtn:hover {{
    background-color: {TOKENS["surface"]};
    color: {TOKENS["text_primary"]};
}}

QPushButton#NavBtn[active="true"] {{
    background-color: rgba(139, 92, 246, 0.14);
    border: 1px solid rgba(139, 92, 246, 0.28);
    border-left: 3px solid {TOKENS["purple_primary"]};
    color: {TOKENS["text_primary"]};
    font-weight: 700;
}}

/* Filter Pills */
QPushButton#FilterPill {{
    padding: 5px 13px;
    border-radius: 15px;
    background-color: {TOKENS["surface"]};
    border: 1px solid {TOKENS["border"]};
    color: {TOKENS["text_secondary"]};
    font-size: 12px;
    font-weight: 600;
}}

QPushButton#FilterPill:hover {{
    background-color: {TOKENS["surface_hover"]};
    color: {TOKENS["text_primary"]};
}}

QPushButton#FilterPill[active="true"] {{
    background-color: rgba(139, 92, 246, 0.20);
    border-color: {TOKENS["purple_primary"]};
    color: {TOKENS["neon_highlight"]};
}}

/* Inputs */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {TOKENS["bg_secondary"]};
    border: 1px solid {TOKENS["border_strong"]};
    border-radius: 8px;
    padding: 7px 11px;
    color: {TOKENS["text_primary"]};
    selection-background-color: {TOKENS["purple_primary"]};
    selection-color: #FFFFFF;
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {TOKENS["purple_primary"]};
    background-color: {TOKENS["surface"]};
}}

QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {TOKENS["text_muted"]};
    background-color: {TOKENS["bg_primary"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {TOKENS["surface_elevated"]};
    border: 1px solid {TOKENS["border_strong"]};
    selection-background-color: {TOKENS["surface_hover"]};
    selection-color: {TOKENS["text_primary"]};
    color: {TOKENS["text_primary"]};
    padding: 4px;
}}

/* Tabs */
QTabWidget::pane {{
    border: none;
    background: transparent;
}}

QTabBar::tab {{
    background: transparent;
    color: {TOKENS["text_secondary"]};
    padding: 10px 16px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}}

QTabBar::tab:hover {{
    color: {TOKENS["text_primary"]};
}}

QTabBar::tab:selected {{
    color: {TOKENS["neon_highlight"]};
    border-bottom: 2px solid {TOKENS["purple_primary"]};
}}

/* Tables & Lists */
QTableWidget, QListWidget {{
    background-color: {TOKENS["bg_secondary"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 10px;
    gridline-color: #1A1626;
    alternate-background-color: #13101B;
    outline: none;
}}

QHeaderView::section {{
    background-color: {TOKENS["surface"]};
    color: {TOKENS["text_muted"]};
    border: none;
    border-bottom: 1px solid {TOKENS["border_strong"]};
    padding: 8px 10px;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
}}

QTableWidget::item {{
    padding: 4px 8px;
}}

QTableWidget::item:selected, QListWidget::item:selected {{
    background-color: rgba(139, 92, 246, 0.22);
    color: {TOKENS["text_primary"]};
}}

/* Sliders */
QSlider::groove:horizontal {{
    height: 6px;
    border-radius: 3px;
    background: {TOKENS["surface_hover"]};
}}

QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {TOKENS["purple_deep"]}, stop:1 {TOKENS["violet_secondary"]});
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
    background: {TOKENS["text_primary"]};
    border: 2px solid {TOKENS["purple_primary"]};
}}

/* Progress Bars */
QProgressBar {{
    background-color: {TOKENS["bg_secondary"]};
    border: 1px solid {TOKENS["border"]};
    border-radius: 5px;
    height: 10px;
    text-align: center;
    font-size: 10px;
    color: {TOKENS["text_primary"]};
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {TOKENS["purple_deep"]}, stop:1 {TOKENS["violet_secondary"]});
    border-radius: 4px;
}}

/* Scrollbars */
QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: #2C2540;
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: #423760;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: #2C2540;
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* Checkboxes */
QCheckBox {{
    spacing: 8px;
    background: transparent;
    color: {TOKENS["text_primary"]};
}}

QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid {TOKENS["border_strong"]};
    background: {TOKENS["bg_secondary"]};
}}

QCheckBox::indicator:checked {{
    background: {TOKENS["purple_primary"]};
    border-color: {TOKENS["violet_secondary"]};
}}

/* Splitter */
QSplitter::handle {{
    background-color: {TOKENS["border"]};
    width: 1px;
    height: 1px;
}}

/* Menus & Tooltips */
QMenu {{
    background-color: {TOKENS["surface_elevated"]};
    border: 1px solid {TOKENS["border_strong"]};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 5px;
    color: {TOKENS["text_primary"]};
}}

QMenu::item:selected {{
    background-color: {TOKENS["surface_hover"]};
}}

QToolTip {{
    background-color: {TOKENS["surface_elevated"]};
    color: {TOKENS["text_primary"]};
    border: 1px solid {TOKENS["border_strong"]};
    padding: 6px 9px;
    border-radius: 7px;
    font-size: 12px;
}}
"""


def format_playtime(seconds: int) -> str:
    if seconds < 60:
        return "< 1m"
    mins = seconds // 60
    if mins < 60:
        return f"{mins}m"
    hrs = mins // 60
    rem = mins % 60
    return f"{hrs}h {rem}m" if rem else f"{hrs}h"
