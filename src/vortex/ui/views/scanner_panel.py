"""Interactive Memory Scanner panel with live i18n running scans asynchronously on a worker QThread."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.database import new_id
from ...core.models import TrainerMod
from ...localization import fmt_int, tr
from ...services.trainer_engine import TrainerEngine
from ...win32.memory import MemoryScanner
from ..theme import TOKENS
from ..widgets.ui_kit import StatusBadge

_SCAN_MODES = (
    ("exact", "scanner.mode_exact"),
    ("range", "scanner.mode_range"),
    ("changed", "scanner.mode_changed"),
    ("unchanged", "scanner.mode_unchanged"),
    ("increased", "scanner.mode_increased"),
    ("decreased", "scanner.mode_decreased"),
    ("aob", "scanner.mode_aob"),
)


class _ScanWorker(QThread):
    progress = Signal(float, int)
    finished_scan = Signal(int, str)

    def __init__(
        self,
        scanner: MemoryScanner,
        is_first: bool,
        value_type: str,
        scan_mode: str,
        val1: str,
        val2: str,
    ) -> None:
        super().__init__()
        self.scanner = scanner
        self.is_first = is_first
        self.value_type = value_type
        self.scan_mode = scan_mode
        self.val1 = val1
        self.val2 = val2

    def run(self) -> None:
        try:
            cb = lambda frac, cnt: self.progress.emit(frac, cnt)
            if self.is_first:
                cnt = self.scanner.first_scan(self.value_type, self.scan_mode, self.val1, self.val2, cb)
            else:
                cnt = self.scanner.next_scan(self.scan_mode, self.val1, self.val2, cb)
            self.finished_scan.emit(cnt, "")
        except Exception as exc:
            self.finished_scan.emit(0, str(exc))


class ScannerPanel(QWidget):
    trainer_added = Signal()
    status_toast = Signal(str, str)

    def __init__(self, engine: TrainerEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self.scanner = MemoryScanner(engine.mem)
        self._worker: Optional[_ScanWorker] = None
        self._game_id: Optional[str] = None
        self._last_count: Optional[int] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)

        tb = QFrame()
        tb.setObjectName("ToolbarCard")
        row1 = QHBoxLayout(tb)
        row1.setContentsMargins(12, 10, 12, 10)
        row1.setSpacing(8)

        self.type_lbl = QLabel()
        self.type_combo = QComboBox()
        self.type_combo.addItems(["int32", "int64", "float", "double", "int16", "int8", "bytes"])
        self.type_combo.setFixedWidth(92)

        self.mode_lbl = QLabel()
        self.mode_combo = QComboBox()
        self.mode_combo.setMinimumWidth(118)
        for mode_id, _tkey in _SCAN_MODES:
            self.mode_combo.addItem("", mode_id)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)

        self.val_edit = QLineEdit()
        self.val2_edit = QLineEdit()
        self.val2_edit.setFixedWidth(110)
        self.val2_edit.hide()

        self.first_btn = QPushButton()
        self.first_btn.setObjectName("PrimaryBtn")
        self.first_btn.clicked.connect(lambda: self._start_scan(True))

        self.next_btn = QPushButton()
        self.next_btn.setEnabled(False)
        self.next_btn.clicked.connect(lambda: self._start_scan(False))

        self.reset_btn = QPushButton()
        self.reset_btn.clicked.connect(self._reset_scan)

        row1.addWidget(self.type_lbl)
        row1.addWidget(self.type_combo)
        row1.addWidget(self.mode_lbl)
        row1.addWidget(self.mode_combo)
        row1.addWidget(self.val_edit, 1)
        row1.addWidget(self.val2_edit)
        row1.addWidget(self.first_btn)
        row1.addWidget(self.next_btn)
        row1.addWidget(self.reset_btn)
        lay.addWidget(tb)

        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.count_badge = StatusBadge("", "neutral")
        self.count_lbl = QLabel()
        self.count_lbl.setObjectName("Muted")
        self.add_btn = QPushButton()
        self.add_btn.setObjectName("Accent2Btn")
        self.add_btn.clicked.connect(self._add_selected_to_trainer)
        prog_row.addWidget(self.progress, 1)
        prog_row.addWidget(self.count_badge)
        prog_row.addWidget(self.count_lbl)
        prog_row.addWidget(self.add_btn)
        lay.addLayout(prog_row)

        self.table = QTableWidget(0, 3)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._on_edit_cell)
        lay.addWidget(self.table, 1)

        self.hint_lbl = QLabel()
        self.hint_lbl.setObjectName("Muted")
        lay.addWidget(self.hint_lbl)

        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.type_lbl.setText(tr("scanner.type_label"))
        self.mode_lbl.setText(tr("scanner.mode_label"))
        for idx, (_mid, tkey) in enumerate(_SCAN_MODES):
            self.mode_combo.setItemText(idx, tr(tkey))
        self.val_edit.setPlaceholderText(tr("scanner.value_placeholder"))
        self.val2_edit.setPlaceholderText(tr("scanner.max_placeholder"))
        self.first_btn.setText(tr("scanner.first_scan"))
        self.next_btn.setText(tr("scanner.next_scan"))
        self.reset_btn.setText(tr("scanner.reset"))
        self.add_btn.setText(tr("scanner.add_to_trainer"))
        self.table.setHorizontalHeaderLabels([
            tr("scanner.col_address"),
            tr("scanner.col_current"),
            tr("scanner.col_previous"),
        ])
        self.hint_lbl.setText(tr("scanner.hint"))
        if self._last_count is None:
            self.count_lbl.setText(tr("scanner.status_idle"))
            self.count_badge.set_status("0", "neutral")
        else:
            key = "scanner.status_matches_one" if self._last_count == 1 else "scanner.status_matches_many"
            self.count_lbl.setText(tr(key, count=fmt_int(self._last_count)))
            self.count_badge.set_status(fmt_int(self._last_count), "success" if self._last_count > 0 else "neutral")

    def set_game_id(self, game_id: Optional[str]) -> None:
        self._game_id = game_id

    def _current_mode(self) -> str:
        return str(self.mode_combo.currentData() or "exact")

    def _on_mode_changed(self, _idx: int = 0) -> None:
        mode = self._current_mode()
        self.val2_edit.setVisible(mode == "range")
        self.val_edit.setEnabled(mode not in ("changed", "unchanged", "increased", "decreased"))
        if mode == "aob":
            self.type_combo.setCurrentText("bytes")

    def _start_scan(self, is_first: bool) -> None:
        if not self.engine.is_attached:
            self.status_toast.emit("warn", tr("scanner.warn_attach"))
            return
        if self._worker and self._worker.isRunning():
            return
        mode = self._current_mode()
        vtype = self.type_combo.currentText()
        val1 = self.val_edit.text().strip()
        val2 = self.val2_edit.text().strip()
        if mode in ("exact", "range", "aob") and not val1:
            self.status_toast.emit("warn", tr("scanner.warn_value"))
            return

        self.first_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        self.progress.setValue(0)
        self.count_lbl.setText(tr("scanner.status_scanning"))

        self._worker = _ScanWorker(self.scanner, is_first, vtype, mode, val1, val2)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_scan.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, frac: float, count: int) -> None:
        self.progress.setValue(int(frac * 1000))
        self.count_lbl.setText(tr("scanner.status_scanning_count", count=fmt_int(count)))

    def _on_finished(self, count: int, err: str) -> None:
        self.first_btn.setEnabled(True)
        self.next_btn.setEnabled(count > 0)
        self.progress.setValue(1000 if not err else 0)
        if err:
            self.count_lbl.setText(tr("scanner.status_error", error=err))
            self.status_toast.emit("error", tr("scanner.scan_failed", error=err))
            return
        self._last_count = count
        key = "scanner.status_matches_one" if count == 1 else "scanner.status_matches_many"
        self.count_lbl.setText(tr(key, count=fmt_int(count)))
        self._populate_table()

    def _populate_table(self) -> None:
        hits = self.scanner.get_preview_hits(200)
        self.table.setRowCount(len(hits))
        mono = QFont("Cascadia Code", 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        for r, h in enumerate(hits):
            a_item = QTableWidgetItem(f"0x{h.address:X}")
            a_item.setFont(mono)
            a_item.setForeground(QColor(TOKENS["neon_highlight"]))
            a_item.setData(Qt.ItemDataRole.UserRole, h.address)
            v_item = QTableWidgetItem(h.value)
            v_item.setFont(mono)
            p_item = QTableWidgetItem(h.previous)
            p_item.setFont(mono)
            p_item.setForeground(QColor(TOKENS["text_muted"]))
            self.table.setItem(r, 0, a_item)
            self.table.setItem(r, 1, v_item)
            self.table.setItem(r, 2, p_item)

    def _reset_scan(self) -> None:
        if self._worker and self._worker.isRunning():
            self.scanner.cancel()
            self._worker.wait(500)
        self.scanner.reset()
        self.table.setRowCount(0)
        self.next_btn.setEnabled(False)
        self.progress.setValue(0)
        self._last_count = None
        self.count_lbl.setText(tr("scanner.status_ready"))

    def _on_edit_cell(self, row: int, _col: int) -> None:
        addr_item = self.table.item(row, 0)
        cur_item = self.table.item(row, 1)
        if not addr_item or not self.engine.is_attached:
            return
        addr = int(addr_item.data(Qt.ItemDataRole.UserRole))
        addr_hex = f"0x{addr:X}"
        new_val, ok = QInputDialog.getText(
            self,
            tr("scanner.edit_title"),
            tr("scanner.edit_prompt", vtype=self.scanner.value_type, addr=addr_hex),
            text=cur_item.text() if cur_item else "",
        )
        if ok and new_val.strip():
            try:
                wrote = self.engine.mem.write_value(addr, self.scanner.value_type, new_val.strip())
                if wrote:
                    cur_item.setText(new_val.strip())
                    self.status_toast.emit("success", tr("scanner.edit_success", val=new_val.strip(), addr=addr_hex))
                else:
                    self.status_toast.emit("error", tr("scanner.edit_failed", addr=addr_hex))
            except Exception as exc:
                self.status_toast.emit("error", tr("scanner.edit_invalid", error=exc))

    def _add_selected_to_trainer(self) -> None:
        if not self._game_id:
            self.status_toast.emit("warn", tr("scanner.warn_open_game"))
            return
        row = self.table.currentRow()
        if row < 0:
            self.status_toast.emit("warn", tr("scanner.warn_select_row"))
            return
        addr = int(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
        cur_val = self.table.item(row, 1).text()
        name, ok = QInputDialog.getText(
            self, tr("scanner.add_title"), tr("scanner.add_prompt"), text=f"Mod 0x{addr:X}"
        )
        if not ok or not name.strip():
            return
        mod = TrainerMod(
            id=new_id(),
            game_id=self._game_id,
            name=name.strip(),
            category=tr("scanner.category_scanned"),
            mod_type="toggle_freeze",
            value_type=self.scanner.value_type,
            address_expr=f"0x{addr:X}",
            target_value=cur_val,
            min_value=0.0,
            max_value=9999.0,
            step=1.0,
            enabled=False,
        )
        self.engine.db.upsert_trainer_mod(mod)
        self.engine.reload_active_game()
        self.trainer_added.emit()
        self.status_toast.emit("success", tr("scanner.add_success", name=mod.name))
