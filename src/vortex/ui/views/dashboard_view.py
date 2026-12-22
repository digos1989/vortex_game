"""VORTEX Dark Fusion Dashboard — Central Control Hub pulling real library, mod, trainer & telemetry data."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.database import Database
from ...core.models import Game, TelemetrySample
from ...localization import fmt_int, fmt_number, fmt_percent, fmt_playtime, tr
from ...services.mod_manager import ModManager
from ...win32.icons import get_exe_pixmap
from ..icons import make_icon, make_pixmap
from ..theme import TOKENS
from ..widgets.ui_kit import EmptyState, PageHeader, StatCard, StatusBadge


def _make_thumb(game: Game, w: int = 84, h: int = 50) -> QPixmap:
    if game.cover_path and Path(game.cover_path).exists():
        pm = QPixmap(game.cover_path)
        if not pm.isNull():
            scaled = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            x = max(0, (scaled.width() - w) // 2)
            y = max(0, (scaled.height() - h) // 2)
            return scaled.copy(x, y, w, h)
    pm = QPixmap(w, h)
    p = QPainter(pm)
    grad = QLinearGradient(0, 0, w, h)
    hue = sum(ord(c) for c in game.title) % 360
    grad.setColorAt(0.0, QColor.fromHsv(hue, 90, 56))
    grad.setColorAt(1.0, QColor(TOKENS["bg_secondary"]))
    p.fillRect(pm.rect(), grad)
    ico = get_exe_pixmap(game.exe_path, 26) if game.exe_path else None
    if ico:
        p.drawPixmap((w - ico.width()) // 2, (h - ico.height()) // 2, ico)
    p.end()
    return pm


class _QuickActionCard(QFrame):
    clicked = Signal()

    def __init__(self, icon_name: str, color: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        ico = QLabel()
        ico.setFixedSize(36, 36)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico.setPixmap(make_pixmap(icon_name, color=color, size=18))
        ico.setStyleSheet(
            f"background-color: {TOKENS['surface_elevated']}; border: 1px solid {TOKENS['border_strong']}; border-radius: 9px;"
        )
        lay.addWidget(ico)

        tb = QVBoxLayout()
        tb.setSpacing(2)
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {TOKENS['text_primary']};")
        self.sub_lbl = QLabel()
        self.sub_lbl.setObjectName("Aux")
        tb.addWidget(self.title_lbl)
        tb.addWidget(self.sub_lbl)
        lay.addLayout(tb, 1)

    def set_text(self, title: str, sub: str) -> None:
        self.title_lbl.setText(title)
        self.sub_lbl.setText(sub)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class DashboardView(QWidget):
    navigate_requested = Signal(str)
    game_selected = Signal(str)
    game_launch_requested = Signal(str)
    scan_requested = Signal()

    def __init__(self, db: Database, mod_mgr: ModManager, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.mod_mgr = mod_mgr
        self._last_sample: Optional[TelemetrySample] = None

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        host = QWidget()
        host.setStyleSheet("background: transparent;")
        root = QVBoxLayout(host)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(20)

        # Contextual Header
        self.header = PageHeader()
        self.scan_btn = QPushButton()
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self.scan_requested.emit)
        self.lib_btn = QPushButton()
        self.lib_btn.clicked.connect(lambda: self.navigate_requested.emit("library"))
        self.header.actions_layout.addWidget(self.lib_btn)
        self.header.actions_layout.addWidget(self.scan_btn)
        root.addWidget(self.header)

        # KPI Strip (real live metrics)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(14)
        self.kpi_games = StatCard("library", accent_color=TOKENS["purple_primary"])
        self.kpi_trainers = StatCard("trainer", accent_color=TOKENS["neon_highlight"])
        self.kpi_mods = StatCard("mod", accent_color=TOKENS["info"])
        self.kpi_session = StatCard("clock", accent_color=TOKENS["success"])
        kpi_row.addWidget(self.kpi_games, 1)
        kpi_row.addWidget(self.kpi_trainers, 1)
        kpi_row.addWidget(self.kpi_mods, 1)
        kpi_row.addWidget(self.kpi_session, 1)
        root.addLayout(kpi_row)

        # Two-column workspace
        body = QHBoxLayout()
        body.setSpacing(18)

        # Left: Recent & Featured Games
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        rec_hdr = QHBoxLayout()
        self.recent_title = QLabel()
        self.recent_title.setObjectName("SectionTitle")
        self.view_all_btn = QPushButton()
        self.view_all_btn.setObjectName("GhostBtn")
        self.view_all_btn.clicked.connect(lambda: self.navigate_requested.emit("library"))
        rec_hdr.addWidget(self.recent_title)
        rec_hdr.addStretch(1)
        rec_hdr.addWidget(self.view_all_btn)
        left_col.addLayout(rec_hdr)

        self.recent_container = QVBoxLayout()
        self.recent_container.setSpacing(10)
        left_col.addLayout(self.recent_container)
        left_col.addStretch(1)
        body.addLayout(left_col, 3)

        # Right: Telemetry Snapshot + Quick Module Access
        right_col = QVBoxLayout()
        right_col.setSpacing(14)

        tel_card = QFrame()
        tel_card.setObjectName("CardElevated")
        tl = QVBoxLayout(tel_card)
        tl.setContentsMargins(16, 14, 16, 14)
        tl.setSpacing(10)
        self.tel_title = QLabel()
        self.tel_title.setObjectName("SectionTitle")
        tl.addWidget(self.tel_title)

        self._cpu_lbl, self._cpu_val, self._cpu_bar = self._make_meter_row(tl, "CPU", TOKENS["purple_primary"])
        self._ram_lbl, self._ram_val, self._ram_bar = self._make_meter_row(tl, "RAM", TOKENS["info"])
        self._gpu_lbl, self._gpu_val, self._gpu_bar = self._make_meter_row(tl, "GPU", TOKENS["success"])
        self.gpu_meta_lbl = QLabel()
        self.gpu_meta_lbl.setObjectName("Aux")
        tl.addWidget(self.gpu_meta_lbl)
        right_col.addWidget(tel_card)

        self.qa_title = QLabel()
        self.qa_title.setObjectName("SectionTitle")
        right_col.addWidget(self.qa_title)

        qa_grid = QGridLayout()
        qa_grid.setSpacing(10)
        self.qa_scanner = _QuickActionCard("scanner", TOKENS["neon_highlight"])
        self.qa_monitor = _QuickActionCard("monitor", TOKENS["success"])
        self.qa_remote = _QuickActionCard("remote", TOKENS["info"])
        self.qa_settings = _QuickActionCard("settings", TOKENS["violet_secondary"])

        self.qa_scanner.clicked.connect(lambda: self.navigate_requested.emit("studio"))
        self.qa_monitor.clicked.connect(lambda: self.navigate_requested.emit("monitor"))
        self.qa_remote.clicked.connect(lambda: self.navigate_requested.emit("remote"))
        self.qa_settings.clicked.connect(lambda: self.navigate_requested.emit("settings"))

        qa_grid.addWidget(self.qa_scanner, 0, 0)
        qa_grid.addWidget(self.qa_monitor, 0, 1)
        qa_grid.addWidget(self.qa_remote, 1, 0)
        qa_grid.addWidget(self.qa_settings, 1, 1)
        right_col.addLayout(qa_grid)
        right_col.addStretch(1)
        body.addLayout(right_col, 2)

        root.addLayout(body, 1)
        scroll.setWidget(host)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self.retranslate_ui()
        self.refresh()

    def _make_meter_row(self, parent_lay: QVBoxLayout, name: str, color: str):
        box = QVBoxLayout()
        box.setSpacing(4)
        top = QHBoxLayout()
        lbl = QLabel(name)
        lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {TOKENS['text_secondary']};")
        val = QLabel("--%")
        val.setObjectName("Mono")
        val.setStyleSheet(f"font-weight: 700; color: {color};")
        top.addWidget(lbl)
        top.addStretch(1)
        top.addWidget(val)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(7)
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: {TOKENS['bg_secondary']}; border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 3px; }}"
        )
        box.addLayout(top)
        box.addWidget(bar)
        parent_lay.addLayout(box)
        return lbl, val, bar

    def retranslate_ui(self) -> None:
        self.header.set_text(tr("dashboard.title"), tr("dashboard.subtitle"))
        self.scan_btn.setText(tr("library.scan_games"))
        self.lib_btn.setText(tr("nav.library"))
        self.recent_title.setText(tr("dashboard.recent_games"))
        self.view_all_btn.setText(tr("dashboard.view_all_library"))
        self.tel_title.setText(tr("dashboard.telemetry_title"))
        self.qa_title.setText(tr("dashboard.quick_access"))
        self.qa_scanner.set_text(tr("dashboard.quick_scanner"), tr("dashboard.quick_scanner_sub"))
        self.qa_monitor.set_text(tr("dashboard.quick_monitor"), tr("dashboard.quick_monitor_sub"))
        self.qa_remote.set_text(tr("dashboard.quick_remote"), tr("dashboard.quick_remote_sub"))
        self.qa_settings.set_text(tr("dashboard.quick_settings"), tr("dashboard.quick_settings_sub"))
        self.refresh()
        if self._last_sample:
            self.update_sample(self._last_sample)
        else:
            self.gpu_meta_lbl.setText(tr("monitor.gpu_none"))

    def refresh(self) -> None:
        games = self.db.list_games()
        favs = sum(1 for g in games if g.favorite)
        total_trainers = 0
        active_trainers = 0
        total_mods = 0
        conflict_mods = 0
        for g in games:
            t_mods = self.db.list_trainer_mods(g.id)
            total_trainers += len(t_mods)
            active_trainers += sum(1 for m in t_mods if m.enabled)
            l_mods = self.db.list_local_mods(g.id)
            total_mods += len(l_mods)
            if l_mods:
                conflict_mods += len(self.mod_mgr.detect_conflicts(g.id))

        self.kpi_games.update_content(
            tr("dashboard.kpi_games"),
            fmt_int(len(games)),
            tr("dashboard.kpi_games_sub", favorites=fmt_int(favs)),
        )
        self.kpi_trainers.update_content(
            tr("dashboard.kpi_trainers"),
            fmt_int(active_trainers),
            tr("dashboard.kpi_trainers_sub", total=fmt_int(total_trainers)),
        )
        self.kpi_mods.update_content(
            tr("dashboard.kpi_mods"),
            fmt_int(total_mods),
            tr("dashboard.kpi_mods_sub", conflicts=fmt_int(conflict_mods)),
        )

        if self._last_sample and self._last_sample.game_pid:
            self.kpi_session.update_content(
                tr("dashboard.kpi_session"),
                fmt_playtime(self._last_sample.session_seconds),
                f"{self._last_sample.game_name} (PID {self._last_sample.game_pid})",
            )
        else:
            total_pt = sum(g.playtime_seconds for g in games)
            self.kpi_session.update_content(
                tr("dashboard.kpi_session"),
                fmt_playtime(total_pt) if total_pt > 0 else "0m",
                tr("dashboard.kpi_session_idle"),
            )

        self._render_recent_games(games)

    def _render_recent_games(self, games: List[Game]) -> None:
        while self.recent_container.count():
            it = self.recent_container.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if not games:
            empty = EmptyState(
                "library",
                tr("dashboard.no_recent_title"),
                tr("dashboard.no_recent_desc"),
                tr("library.scan_games"),
            )
            empty.action_clicked.connect(self.scan_requested.emit)
            self.recent_container.addWidget(empty)
            return

        ordered = sorted(
            games,
            key=lambda g: (g.last_played or "", g.favorite, g.playtime_seconds),
            reverse=True,
        )[:4]

        for g in ordered:
            card = QFrame()
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 10, 14, 10)
            row.setSpacing(14)

            thumb = QLabel()
            thumb.setFixedSize(84, 50)
            thumb.setPixmap(_make_thumb(g, 84, 50))
            thumb.setStyleSheet(f"border-radius: 7px; border: 1px solid {TOKENS['border']};")
            row.addWidget(thumb)

            info = QVBoxLayout()
            info.setSpacing(3)
            title = QLabel(g.title)
            title.setStyleSheet(f"font-weight: 700; font-size: 14px; color: {TOKENS['text_primary']};")
            meta = QLabel(f"{g.platform}  ·  {fmt_playtime(g.playtime_seconds)}")
            meta.setObjectName("Aux")
            info.addWidget(title)
            info.addWidget(meta)
            row.addLayout(info, 1)

            installed = bool(g.exe_path and Path(g.exe_path).exists())
            badge = StatusBadge(
                tr("library.status_installed") if installed else tr("library.status_missing"),
                "success" if installed else "warning",
            )
            row.addWidget(badge)

            manage_btn = QPushButton(tr("dashboard.open_game"))
            manage_btn.clicked.connect(lambda _=False, gid=g.id: self.game_selected.emit(gid))
            row.addWidget(manage_btn)

            play_btn = QPushButton()
            play_btn.setIcon(make_icon("play", "#FFFFFF", 14))
            play_btn.setObjectName("PrimaryBtn")
            play_btn.setFixedSize(36, 32)
            play_btn.setToolTip(tr("library.launch_game"))
            play_btn.clicked.connect(lambda _=False, gid=g.id: self.game_launch_requested.emit(gid))
            row.addWidget(play_btn)

            self.recent_container.addWidget(card)

    def update_sample(self, s: TelemetrySample) -> None:
        self._last_sample = s
        self._cpu_val.setText(fmt_percent(s.cpu_percent, 0))
        self._cpu_bar.setValue(int(min(100, max(0, s.cpu_percent))))

        self._ram_val.setText(fmt_percent(s.ram_percent, 0))
        self._ram_bar.setValue(int(min(100, max(0, s.ram_percent))))

        if s.gpu_util is not None:
            self._gpu_val.setText(fmt_percent(s.gpu_util, 0))
            self._gpu_bar.setValue(int(min(100, max(0, s.gpu_util))))
            vram_s = (
                f"{fmt_number(s.gpu_vram_used_mb, 0)}/{fmt_number(s.gpu_vram_total_mb, 0)} MB"
                if s.gpu_vram_used_mb is not None and s.gpu_vram_total_mb
                else tr("monitor.vram_na")
            )
            temp_s = f" · {fmt_number(s.gpu_temp_c, 0)}°C" if s.gpu_temp_c is not None else ""
            self.gpu_meta_lbl.setText(f"{s.gpu_name} · {vram_s}{temp_s}")
        else:
            self._gpu_val.setText(tr("common.na"))
            self._gpu_bar.setValue(0)
            self.gpu_meta_lbl.setText(tr("monitor.gpu_none"))

        if s.game_pid:
            self.kpi_session.update_content(
                tr("dashboard.kpi_session"),
                fmt_playtime(s.session_seconds),
                f"{s.game_name} (PID {s.game_pid})",
            )
