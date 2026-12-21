"""Live System & Game Performance Monitor with live i18n, Sparklines and Process Manager."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.models import TelemetrySample
from ...localization import fmt_number, fmt_percent, fmt_playtime, tr
from ...win32.process import list_running_processes, set_process_priority
from ..theme import TOKENS
from ..widgets.sparkline import SparklineWidget
from ..widgets.ui_kit import PageHeader, StatusBadge

_PRIO_KEYS = (
    ("normal", "common.priority_normal"),
    ("above_normal", "common.priority_above_normal"),
    ("high", "common.priority_high"),
    ("below_normal", "common.priority_below_normal"),
)


class _MetricCard(QFrame):
    def __init__(self, title_key: str, color: str, parent=None) -> None:
        super().__init__(parent)
        self.title_key = title_key
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(6)

        top = QHBoxLayout()
        self.title_lbl = QLabel(tr(title_key))
        self.title_lbl.setObjectName("Muted")
        self.val_lbl = QLabel("--")
        self.val_lbl.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {color};")
        top.addWidget(self.title_lbl)
        top.addStretch(1)
        top.addWidget(self.val_lbl)
        lay.addLayout(top)

        self.sub_lbl = QLabel("")
        self.sub_lbl.setObjectName("Muted")
        lay.addWidget(self.sub_lbl)

        self.spark = SparklineWidget(color=color)
        lay.addWidget(self.spark)

    def retranslate(self) -> None:
        self.title_lbl.setText(tr(self.title_key))


class MonitorView(QWidget):
    attach_requested = Signal(int, str)
    status_toast = Signal(str, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_sample: Optional[TelemetrySample] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(16)

        self.header = PageHeader()
        self.session_badge = StatusBadge("", "neutral")
        self.header.actions_layout.addWidget(self.session_badge)
        root.addWidget(self.header)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.cpu_card = _MetricCard("monitor.cpu_usage", TOKENS["purple_primary"])
        self.ram_card = _MetricCard("monitor.ram_usage", TOKENS["info"])
        self.gpu_card = _MetricCard("monitor.gpu_usage", TOKENS["success"])
        cards.addWidget(self.cpu_card)
        cards.addWidget(self.ram_card)
        cards.addWidget(self.gpu_card)
        root.addLayout(cards)

        bar = QHBoxLayout()
        self.proc_lbl = QLabel()
        self.proc_lbl.setObjectName("SectionTitle")
        self.proc_search = QLineEdit()
        self.proc_search.setFixedWidth(220)
        self.proc_search.textChanged.connect(self._refresh_processes)

        self.prio_combo = QComboBox()
        for pk, _tk in _PRIO_KEYS:
            self.prio_combo.addItem("", pk)

        self.prio_btn = QPushButton()
        self.prio_btn.clicked.connect(self._apply_priority)

        self.attach_btn = QPushButton()
        self.attach_btn.setObjectName("PrimaryBtn")
        self.attach_btn.clicked.connect(self._attach_selected)

        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self._refresh_processes)

        bar.addWidget(self.proc_lbl)
        bar.addStretch(1)
        bar.addWidget(self.proc_search)
        bar.addWidget(self.prio_combo)
        bar.addWidget(self.prio_btn)
        bar.addWidget(self.attach_btn)
        bar.addWidget(self.refresh_btn)
        root.addLayout(bar)

        self.table = QTableWidget(0, 4)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.table, 1)

        self.retranslate_ui()
        self._refresh_processes()

    def retranslate_ui(self) -> None:
        self.header.set_text(tr("monitor.title"), tr("dashboard.quick_monitor_sub"))
        self.cpu_card.retranslate()
        self.ram_card.retranslate()
        self.gpu_card.retranslate()
        self.proc_lbl.setText(tr("monitor.running_processes"))
        self.proc_search.setPlaceholderText(tr("monitor.filter_placeholder"))
        for idx, (_pk, tk) in enumerate(_PRIO_KEYS):
            self.prio_combo.setItemText(idx, tr(tk))
        self.prio_btn.setText(tr("monitor.set_priority"))
        self.attach_btn.setText(tr("monitor.attach_scanner"))
        self.refresh_btn.setText(tr("common.refresh"))
        self.table.setHorizontalHeaderLabels([
            tr("monitor.col_pid"),
            tr("monitor.col_process"),
            tr("monitor.col_ram"),
            tr("monitor.col_exe"),
        ])
        if self._last_sample:
            self.update_sample(self._last_sample)
        else:
            self.session_badge.set_status(tr("monitor.no_session"), "neutral")
            self.gpu_card.sub_lbl.setText(tr("monitor.gpu_none"))

    def update_sample(self, s: TelemetrySample) -> None:
        self._last_sample = s
        self.cpu_card.val_lbl.setText(fmt_percent(s.cpu_percent, 0))
        self.cpu_card.sub_lbl.setText(
            tr("monitor.game_cpu_sub", cpu=fmt_percent(s.game_cpu_percent, 1), threads=s.game_threads)
            if s.game_pid
            else tr("monitor.system_total")
        )
        self.cpu_card.spark.push(s.cpu_percent)

        self.ram_card.val_lbl.setText(fmt_percent(s.ram_percent, 0))
        used_s = fmt_number(s.ram_used_gb, 1)
        tot_s = fmt_number(s.ram_total_gb, 1)
        self.ram_card.sub_lbl.setText(
            tr("monitor.ram_sub_game", used=used_s, total=tot_s, game_mb=fmt_number(s.game_ram_mb, 0))
            if s.game_pid
            else tr("monitor.ram_sub", used=used_s, total=tot_s)
        )
        self.ram_card.spark.push(s.ram_percent)

        if s.gpu_util is not None:
            self.gpu_card.val_lbl.setText(fmt_percent(s.gpu_util, 0))
            vram_txt = (
                f"{fmt_number(s.gpu_vram_used_mb, 0)}/{fmt_number(s.gpu_vram_total_mb, 0)} MB"
                if s.gpu_vram_used_mb is not None and s.gpu_vram_total_mb
                else tr("monitor.vram_na")
            )
            temp_txt = f" · {fmt_number(s.gpu_temp_c, 0)}°C" if s.gpu_temp_c is not None else ""
            self.gpu_card.sub_lbl.setText(f"{s.gpu_name} · {vram_txt}{temp_txt}")
            self.gpu_card.spark.push(s.gpu_util)
        else:
            self.gpu_card.val_lbl.setText(tr("common.na"))
            self.gpu_card.sub_lbl.setText(tr("monitor.gpu_none"))

        if s.game_pid:
            self.session_badge.set_status(
                tr(
                    "monitor.tracking_session",
                    name=s.game_name,
                    pid=s.game_pid,
                    duration=fmt_playtime(s.session_seconds),
                ),
                "success",
            )
        else:
            self.session_badge.set_status(tr("monitor.no_session"), "neutral")

    def _refresh_processes(self) -> None:
        q = self.proc_search.text().strip().lower()
        procs = [p for p in list_running_processes() if not q or q in p.name.lower() or q in p.exe.lower()]
        procs = procs[:120]
        self.table.setRowCount(len(procs))
        for r, p in enumerate(procs):
            it_pid = QTableWidgetItem(str(p.pid))
            it_pid.setData(Qt.ItemDataRole.UserRole, (p.pid, p.name))
            self.table.setItem(r, 0, it_pid)
            self.table.setItem(r, 1, QTableWidgetItem(p.name))
            self.table.setItem(r, 2, QTableWidgetItem(fmt_number(p.ram_mb, 1)))
            self.table.setItem(r, 3, QTableWidgetItem(p.exe))

    def _selected_proc(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        return self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _apply_priority(self) -> None:
        sel = self._selected_proc()
        if not sel:
            self.status_toast.emit("warn", tr("monitor.warn_select_proc"))
            return
        pid, name = sel
        ok, msg = set_process_priority(pid, str(self.prio_combo.currentData() or "normal"))
        self.status_toast.emit("success" if ok else "error", f"{name}: {msg}")

    def _attach_selected(self) -> None:
        sel = self._selected_proc()
        if not sel:
            self.status_toast.emit("warn", tr("monitor.warn_select_proc"))
            return
        pid, name = sel
        self.attach_requested.emit(pid, name)
