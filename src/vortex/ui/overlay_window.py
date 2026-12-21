"""Native frameless translucent in-game overlays (Interactive Alt+W & Click-through HUD Alt+H)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..core.config import AppConfig, get_resource_path
from ..core.models import TelemetrySample
from ..localization import fmt_percent, tr
from ..services.trainer_engine import TrainerEngine
from ..win32.window_tracker import get_foreground_hwnd, restore_foreground_window
from .widgets.toggle_switch import ToggleSwitch


class InteractiveOverlay(QWidget):
    """Frameless topmost dark glass trainer overlay toggled with Alt+W."""

    def __init__(self, config: AppConfig, engine: TrainerEngine, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.engine = engine
        self._prev_hwnd: Optional[int] = None
        self._last_sample: Optional[TelemetrySample] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(400, 520)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.shell = QFrame()
        self.shell.setStyleSheet(
            "QFrame { background-color: rgba(16, 14, 24, 242); border: 1.5px solid #8B5CF6; border-radius: 16px; }"
        )
        lay = QVBoxLayout(self.shell)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        # Header with official VORTEX logo
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        logo_lbl = QLabel()
        logo_lbl.setStyleSheet("border: none; background: transparent;")
        lp = get_resource_path("assets", "vortex_mark_32.png")
        if lp.exists():
            pm = QPixmap(str(lp))
            if not pm.isNull():
                logo_lbl.setPixmap(pm.scaled(22, 22, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        hdr.addWidget(logo_lbl)
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet("color: #D8B4FE; font-weight: 800; font-size: 14px; letter-spacing: 1.5px; border: none; background: transparent;")
        self.close_btn = QPushButton()
        self.close_btn.setFixedHeight(26)
        self.close_btn.setStyleSheet("padding: 2px 10px; font-size: 11px;")
        self.close_btn.clicked.connect(self.hide_and_restore)
        hdr.addWidget(self.title_lbl)
        hdr.addStretch(1)
        hdr.addWidget(self.close_btn)
        lay.addLayout(hdr)

        self.game_lbl = QLabel()
        self.game_lbl.setStyleSheet("color: #F1F5F9; font-weight: 700; font-size: 14px; border: none; background: transparent;")
        self.tel_lbl = QLabel()
        self.tel_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        lay.addWidget(self.game_lbl)
        lay.addWidget(self.tel_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        self.list_host = QWidget()
        self.list_host.setStyleSheet("background: transparent; border: none;")
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 2, 2, 2)
        self.list_lay.setSpacing(8)
        self.list_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.list_host)
        lay.addWidget(scroll, 1)

        outer.addWidget(self.shell)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.title_lbl.setText(tr("overlay.title"))
        self.close_btn.setText(tr("overlay.esc_close"))
        if self._last_sample:
            self.update_telemetry(self._last_sample)
        else:
            self.tel_lbl.setText(tr("overlay.telemetry_line", cpu="--%", ram="--%", gpu="--%"))
        self.refresh_mods()

    def update_telemetry(self, s: TelemetrySample) -> None:
        self._last_sample = s
        gpu = fmt_percent(s.gpu_util, 0) if s.gpu_util is not None else tr("common.na")
        self.tel_lbl.setText(
            tr(
                "overlay.telemetry_line",
                cpu=fmt_percent(s.cpu_percent, 0),
                ram=fmt_percent(s.ram_percent, 0),
                gpu=gpu,
            )
        )

    def refresh_mods(self) -> None:
        while self.list_lay.count():
            it = self.list_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        gid = self.engine.active_game_id
        game = self.engine.db.get_game(gid) if gid else None
        if game:
            suffix = (
                tr("overlay.attached_suffix", pid=self.engine.attached_pid)
                if self.engine.is_attached
                else tr("overlay.detached_suffix")
            )
            self.game_lbl.setText(f"{game.title}{suffix}")
        else:
            self.game_lbl.setText(tr("overlay.no_game"))

        mods = self.engine.db.list_trainer_mods(gid) if gid else []
        if not mods:
            e = QLabel(tr("overlay.empty_mods"))
            e.setStyleSheet("color: #64748B; padding: 24px; border: none; background: transparent;")
            e.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list_lay.addWidget(e)
            return

        for m in mods:
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "QFrame { background-color: rgba(27, 23, 38, 232); border: 1px solid #322B45; border-radius: 10px; }"
            )
            rl = QVBoxLayout(row_frame)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(6)
            top = QHBoxLayout()
            nm = QLabel(m.name)
            nm.setStyleSheet("color: #F1F5F9; font-weight: 600; border: none; background: transparent;")
            top.addWidget(nm, 1)
            if m.mod_type in ("set_value", "increment"):
                b = QPushButton(tr("overlay.apply_btn"))
                b.setObjectName("Accent2Btn")
                b.clicked.connect(lambda _=False, mid=m.id: self.engine.toggle_mod(mid))
                top.addWidget(b)
            else:
                sw = ToggleSwitch(width=38, height=20)
                sw.setCheckedSilent(m.enabled)
                sw.toggled.connect(lambda checked, mid=m.id: self.engine.toggle_mod(mid, checked))
                top.addWidget(sw)
            rl.addLayout(top)
            if m.mod_type == "precision_slider":
                scale = 100 if m.value_type in ("float", "double") else 1
                sl = QSlider(Qt.Orientation.Horizontal)
                sl.setRange(int(m.min_value * scale), int(m.max_value * scale))
                try:
                    sl.setValue(int(float(m.target_value) * scale))
                except ValueError:
                    pass
                sl.sliderReleased.connect(lambda mid=m.id, s=sl, sc=scale: self.engine.set_precision_value(mid, s.value() / sc))
                rl.addWidget(sl)
            self.list_lay.addWidget(row_frame)

    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide_and_restore()
        else:
            self._prev_hwnd = get_foreground_hwnd()
            self.setWindowOpacity(max(0.4, min(1.0, self.config.overlay_opacity)))
            self.refresh_mods()
            screen = QGuiApplication.primaryScreen()
            if screen:
                geo = screen.availableGeometry()
                self.move(geo.right() - self.width() - 28, geo.top() + 60)
            self.show()
            self.raise_()
            self.activateWindow()

    def hide_and_restore(self) -> None:
        self.hide()
        if self._prev_hwnd:
            restore_foreground_window(self._prev_hwnd)
            self._prev_hwnd = None

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide_and_restore()
            return
        super().keyPressEvent(event)


class CompactHudOverlay(QWidget):
    """Click-through translucent performance HUD pill toggled with Alt+H."""

    def __init__(self, config: AppConfig, engine: TrainerEngine, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.engine = engine
        self._last_sample: Optional[TelemetrySample] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        pill = QFrame()
        pill.setStyleSheet(
            "QFrame { background-color: rgba(8, 7, 13, 220); border: 1px solid rgba(139, 92, 246, 0.72); border-radius: 10px; }"
        )
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(12, 6, 12, 6)
        self.lbl = QLabel()
        self.lbl.setStyleSheet(
            "color: #F8F7FF; font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 11px; font-weight: 600; border: none; background: transparent;"
        )
        pl.addWidget(self.lbl)
        lay.addWidget(pill)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        if self._last_sample:
            self.update_telemetry(self._last_sample)
        else:
            self.lbl.setText(tr("hud.line", cpu="--%", ram="--%", gpu="--%", mods=0))
            self.adjustSize()

    def update_telemetry(self, s: TelemetrySample) -> None:
        self._last_sample = s
        gpu = fmt_percent(s.gpu_util, 0) if s.gpu_util is not None else tr("common.na")
        mods_on = self.engine.get_enabled_count()
        self.lbl.setText(
            tr(
                "hud.line",
                cpu=fmt_percent(s.cpu_percent, 0),
                ram=fmt_percent(s.ram_percent, 0),
                gpu=gpu,
                mods=mods_on,
            )
        )
        self.adjustSize()
        self.reposition()

    def reposition(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        pad = 16
        pos = self.config.hud_position
        if pos == "Top-Left":
            self.move(geo.left() + pad, geo.top() + pad)
        elif pos == "Bottom-Left":
            self.move(geo.left() + pad, geo.bottom() - self.height() - pad)
        elif pos == "Bottom-Right":
            self.move(geo.right() - self.width() - pad, geo.bottom() - self.height() - pad)
        else:
            self.move(geo.right() - self.width() - pad, geo.top() + pad)

    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.setWindowOpacity(max(0.4, min(1.0, self.config.overlay_opacity)))
            self.reposition()
            self.show()
            self.raise_()
