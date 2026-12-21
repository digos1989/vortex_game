"""Dark Fusion Game Library view with search, launcher filters, sorting, install status & cover art."""
from __future__ import annotations

from pathlib import Path
from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.database import Database, new_id
from ...core.models import Game
from ...localization import fmt_int, fmt_playtime, tr
from ...services.catalog_manager import CatalogManager
from ...services.compatibility import (
    COMPAT_COMPATIBLE,
    COMPAT_INCOMPATIBLE,
    COMPAT_OUTDATED,
    COMPAT_PARTIAL,
    COMPAT_UNCONFIRMED,
    COMPAT_UNDER_REVIEW,
    COMPAT_UPDATE_AVAILABLE,
    CompatibilityEngine,
)
from ...win32.icons import get_exe_pixmap
from ..icons import make_icon
from ..theme import TOKENS
from ..widgets.ui_kit import EmptyState, PageHeader, StatusBadge

_CARD_W = 204
_CARD_H = 312
_COVER_H = 186

_COMPAT_COLOR = {
    COMPAT_COMPATIBLE: "success",
    COMPAT_PARTIAL: "info",
    COMPAT_UNCONFIRMED: "warning",
    COMPAT_UPDATE_AVAILABLE: "info",
    COMPAT_OUTDATED: "warning",
    COMPAT_INCOMPATIBLE: "error",
    COMPAT_UNDER_REVIEW: "neutral",
}

_FILTER_KEYS = (
    ("All", "library.filter_all"),
    ("Favorites", "library.filter_favorites"),
    ("Steam", "library.filter_steam"),
    ("Epic", "library.filter_epic"),
    ("GOG", "library.filter_gog"),
    ("Custom", "library.filter_custom"),
)

_SORT_KEYS = (
    ("title", "library.sort_title"),
    ("recent", "library.sort_recent"),
    ("playtime", "library.sort_playtime"),
    ("favorites", "library.sort_favorites"),
)


def _make_cover_pixmap(game: Game) -> QPixmap:
    if game.cover_path and Path(game.cover_path).exists():
        pm = QPixmap(game.cover_path)
        if not pm.isNull():
            scaled = pm.scaled(
                _CARD_W - 2,
                _COVER_H,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = max(0, (scaled.width() - (_CARD_W - 2)) // 2)
            y = max(0, (scaled.height() - _COVER_H) // 2)
            return scaled.copy(x, y, _CARD_W - 2, _COVER_H)

    pm = QPixmap(_CARD_W - 2, _COVER_H)
    p = QPainter(pm)
    grad = QLinearGradient(0, 0, _CARD_W, _COVER_H)
    h = sum(ord(c) for c in game.title) % 360
    grad.setColorAt(0.0, QColor.fromHsv(h, 90, 56))
    grad.setColorAt(1.0, QColor(TOKENS["bg_secondary"]))
    p.fillRect(pm.rect(), grad)

    icon_pm = get_exe_pixmap(game.exe_path, 56) if game.exe_path else None
    if icon_pm:
        p.drawPixmap((pm.width() - icon_pm.width()) // 2, (pm.height() - icon_pm.height()) // 2, icon_pm)
    else:
        p.setPen(QColor(245, 243, 250, 95))
        font = p.font()
        font.setPointSize(28)
        font.setBold(True)
        p.setFont(font)
        initials = "".join(w[0] for w in game.title.split()[:2]).upper() or "G"
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, initials)
    p.end()
    return pm


class _GameCard(QFrame):
    opened = Signal(str)
    launched = Signal(str)
    fav_toggled = Signal(str)

    def __init__(
        self,
        game: Game,
        *,
        compat_status: str = "",
        mods_count: int = 0,
        trainers_count: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.game = game
        self.setObjectName("Card")
        self.setFixedSize(_CARD_W, _CARD_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 10)
        lay.setSpacing(6)

        cover = QLabel()
        cover.setFixedSize(_CARD_W - 2, _COVER_H)
        cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cover.setStyleSheet("border-top-left-radius: 11px; border-top-right-radius: 11px;")
        cover.setPixmap(_make_cover_pixmap(game))
        lay.addWidget(cover)

        title = QLabel()
        title.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {TOKENS['text_primary']}; padding: 0 10px;")
        title.setText(title.fontMetrics().elidedText(game.title, Qt.TextElideMode.ElideRight, _CARD_W - 24))
        lay.addWidget(title)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(10, 0, 10, 0)
        meta_row.setSpacing(6)
        plat = QLabel(f"{game.platform} · {fmt_playtime(game.playtime_seconds)}")
        plat.setObjectName("Aux")
        meta_row.addWidget(plat, 1)

        installed = bool(game.exe_path and Path(game.exe_path).exists())
        dot_color = TOKENS["success"] if installed else TOKENS["warning"]
        status_lbl = QLabel("●" if installed else "▲")
        status_lbl.setStyleSheet(f"color: {dot_color}; font-size: 10px;")
        status_lbl.setToolTip(tr("library.status_installed") if installed else tr("library.status_missing"))
        meta_row.addWidget(status_lbl)
        lay.addLayout(meta_row)

        info_row = QHBoxLayout()
        info_row.setContentsMargins(10, 0, 10, 0)
        info_row.setSpacing(6)
        cnt_lbl = QLabel(tr("library.card_counts", mods=mods_count, trainers=trainers_count))
        cnt_lbl.setObjectName("Aux")
        info_row.addWidget(cnt_lbl, 1)
        if compat_status:
            c_badge = StatusBadge(tr(f"compat.{compat_status}"), _COMPAT_COLOR.get(compat_status, "neutral"))
            info_row.addWidget(c_badge)
        lay.addLayout(info_row)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(10, 2, 10, 0)
        bottom.setSpacing(6)

        fav_btn = QPushButton("★" if game.favorite else "☆")
        fav_btn.setFixedSize(28, 28)
        fav_btn.setStyleSheet(
            f"padding: 0; border-radius: 7px; font-size: 14px; "
            f"background: {TOKENS['surface_elevated']}; border: 1px solid {TOKENS['border']}; "
            f"color: {TOKENS['warning'] if game.favorite else TOKENS['text_muted']};"
        )
        fav_btn.setToolTip(tr("library.toggle_favorite"))
        fav_btn.clicked.connect(lambda: self.fav_toggled.emit(self.game.id))
        bottom.addWidget(fav_btn)

        open_btn = QPushButton(tr("dashboard.open_game"))
        open_btn.setFixedHeight(28)
        open_btn.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        open_btn.clicked.connect(lambda: self.opened.emit(self.game.id))
        bottom.addWidget(open_btn, 1)

        play_btn = QPushButton()
        play_btn.setIcon(make_icon("play", "#FFFFFF", 12))
        play_btn.setObjectName("PrimaryBtn")
        play_btn.setFixedSize(32, 28)
        play_btn.setStyleSheet("padding: 0; border-radius: 7px;")
        play_btn.setToolTip(tr("library.launch_game"))
        play_btn.clicked.connect(lambda: self.launched.emit(self.game.id))
        bottom.addWidget(play_btn)

        lay.addLayout(bottom)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(self.game.id)
        super().mousePressEvent(event)


class AddGameDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("add_game.dialog_title"))
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(tr("add_game.title_placeholder"))

        exe_row = QHBoxLayout()
        self.exe_edit = QLineEdit()
        self.exe_edit.setPlaceholderText(tr("add_game.exe_placeholder"))
        browse_exe = QPushButton(tr("common.browse"))
        browse_exe.clicked.connect(self._pick_exe)
        exe_row.addWidget(self.exe_edit, 1)
        exe_row.addWidget(browse_exe)

        self.platform_combo = QComboBox()
        self.platform_combo.addItems(["Custom", "Steam", "Epic", "GOG", "EA", "Ubisoft"])

        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText(tr("add_game.args_placeholder"))

        cov_row = QHBoxLayout()
        self.cover_edit = QLineEdit()
        self.cover_edit.setPlaceholderText(tr("add_game.cover_placeholder"))
        browse_cov = QPushButton(tr("common.browse"))
        browse_cov.clicked.connect(self._pick_cover)
        cov_row.addWidget(self.cover_edit, 1)
        cov_row.addWidget(browse_cov)

        form.addRow(tr("add_game.title_label"), self.title_edit)
        form.addRow(tr("add_game.exe_label"), exe_row)
        form.addRow(tr("add_game.platform_label"), self.platform_combo)
        form.addRow(tr("add_game.args_label"), self.args_edit)
        form.addRow(tr("add_game.cover_label"), cov_row)
        lay.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        if buttons.button(QDialogButtonBox.StandardButton.Ok):
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("common.ok"))
        if buttons.button(QDialogButtonBox.StandardButton.Cancel):
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _pick_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("add_game.pick_exe_title"), "", tr("add_game.pick_exe_filter")
        )
        if path:
            self.exe_edit.setText(path)
            if not self.title_edit.text().strip():
                self.title_edit.setText(Path(path).stem)

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("add_game.pick_cover_title"), "", tr("add_game.pick_cover_filter")
        )
        if path:
            self.cover_edit.setText(path)

    def build_game(self) -> Game | None:
        title = self.title_edit.text().strip()
        if not title:
            return None
        exe = self.exe_edit.text().strip()
        install_dir = str(Path(exe).parent) if exe else ""
        return Game(
            id=new_id(),
            title=title,
            platform=self.platform_combo.currentText(),
            platform_id=exe.lower() or title.lower(),
            install_dir=install_dir,
            exe_path=exe,
            launch_args=self.args_edit.text().strip(),
            cover_path=self.cover_edit.text().strip(),
            hero_path=self.cover_edit.text().strip(),
        )


class LibraryView(QWidget):
    game_selected = Signal(str)
    game_launch_requested = Signal(str)
    scan_requested = Signal()
    status_toast = Signal(str, str)

    def __init__(
        self,
        db: Database,
        catalog_mgr: CatalogManager | None = None,
        compat_engine: CompatibilityEngine | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.catalog_mgr = catalog_mgr
        self.compat_engine = compat_engine
        self._filter = "All"
        self._games: List[Game] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 16)
        root.setSpacing(14)

        self.header = PageHeader()
        self.add_btn = QPushButton()
        self.add_btn.clicked.connect(self._on_add_game)
        self.scan_btn = QPushButton()
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self.scan_requested.emit)
        self.header.actions_layout.addWidget(self.add_btn)
        self.header.actions_layout.addWidget(self.scan_btn)
        root.addWidget(self.header)

        # Toolbar card: search, filters, sort
        tb = QFrame()
        tb.setObjectName("ToolbarCard")
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(12, 9, 12, 9)
        tbl.setSpacing(8)

        self._pill_btns: dict[str, QPushButton] = {}
        for f_id, _tkey in _FILTER_KEYS:
            btn = QPushButton()
            btn.setObjectName("FilterPill")
            btn.setProperty("active", f_id == "All")
            btn.clicked.connect(lambda _=False, f=f_id: self._set_filter(f))
            tbl.addWidget(btn)
            self._pill_btns[f_id] = btn

        tbl.addStretch(1)
        self.search_edit = QLineEdit()
        self.search_edit.setFixedWidth(210)
        self.search_edit.textChanged.connect(self._render_grid)
        tbl.addWidget(self.search_edit)

        self.sort_lbl = QLabel()
        self.sort_lbl.setObjectName("Aux")
        self.sort_combo = QComboBox()
        for s_id, _tk in _SORT_KEYS:
            self.sort_combo.addItem("", s_id)
        self.sort_combo.currentIndexChanged.connect(self._render_grid)
        tbl.addWidget(self.sort_lbl)
        tbl.addWidget(self.sort_combo)
        root.addWidget(tb)

        self.count_badge = StatusBadge("", "purple")
        count_row = QHBoxLayout()
        count_row.addWidget(self.count_badge)
        count_row.addStretch(1)
        root.addLayout(count_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.grid_host.setStyleSheet("background: transparent;")
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 4, 8, 12)
        self.grid.setSpacing(16)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)

        self.retranslate_ui()
        self.refresh()

    def retranslate_ui(self) -> None:
        self.header.set_text(tr("library.title"), tr("library.subtitle"))
        self.search_edit.setPlaceholderText(tr("library.search_placeholder"))
        self.add_btn.setText(tr("library.add_game"))
        self.scan_btn.setText(tr("library.scan_games"))
        self.sort_lbl.setText(tr("library.sort_label"))
        for idx, (_sid, tk) in enumerate(_SORT_KEYS):
            self.sort_combo.setItemText(idx, tr(tk))
        for f_id, tkey in _FILTER_KEYS:
            if f_id in self._pill_btns:
                self._pill_btns[f_id].setText(tr(tkey))
        self._update_count_label()
        self._render_grid()

    def _update_count_label(self) -> None:
        n = len(self._games)
        key = "library.count_one" if n == 1 else "library.count_many"
        self.count_badge.set_status(tr(key, count=fmt_int(n)), "purple")

    def _set_filter(self, name: str) -> None:
        self._filter = name
        for k, b in self._pill_btns.items():
            b.setProperty("active", k == name)
            b.style().unpolish(b)
            b.style().polish(b)
        self._render_grid()

    def refresh(self) -> None:
        self._games = self.db.list_games()
        self._update_count_label()
        self._render_grid()

    def _filtered_games(self) -> List[Game]:
        q = self.search_edit.text().strip().lower()
        out: List[Game] = []
        for g in self._games:
            if self._filter == "Favorites" and not g.favorite:
                continue
            if self._filter not in ("All", "Favorites") and g.platform.lower() != self._filter.lower():
                continue
            if q and q not in g.title.lower() and q not in g.platform.lower():
                continue
            out.append(g)

        sort_by = str(self.sort_combo.currentData() or "title")
        if sort_by == "recent":
            out.sort(key=lambda g: (g.last_played or "", g.title.lower()), reverse=True)
        elif sort_by == "playtime":
            out.sort(key=lambda g: (g.playtime_seconds, g.title.lower()), reverse=True)
        elif sort_by == "favorites":
            out.sort(key=lambda g: (not g.favorite, g.title.lower()))
        else:
            out.sort(key=lambda g: g.title.lower())
        return out

    def _render_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        games = self._filtered_games()
        if not games:
            empty = EmptyState(
                "library",
                tr("library.no_games_title"),
                tr("library.no_games_found"),
                tr("library.scan_games"),
            )
            empty.action_clicked.connect(self.scan_requested.emit)
            self.grid.addWidget(empty, 0, 0)
            return

        avail_w = max(420, self.scroll.viewport().width() or 920)
        cols = max(1, avail_w // (_CARD_W + 16))
        for idx, g in enumerate(games):
            mods_cnt = len(self.db.list_local_mods(g.id))
            trainers_cnt = 0
            compat_st = ""
            if self.catalog_mgr:
                matched = self.catalog_mgr.find_trainers_for_game(g)
                trainers_cnt = len(matched)
                if matched:
                    rec = self.db.get_compatibility_record(g.id, matched[0].id)
                    compat_st = rec.status if rec else "unconfirmed"
            card = _GameCard(
                g,
                compat_status=compat_st,
                mods_count=mods_cnt,
                trainers_count=trainers_cnt,
            )
            card.opened.connect(self.game_selected.emit)
            card.launched.connect(self.game_launch_requested.emit)
            card.fav_toggled.connect(self._toggle_fav)
            self.grid.addWidget(card, idx // cols, idx % cols)

    def _toggle_fav(self, game_id: str) -> None:
        g = self.db.get_game(game_id)
        if not g:
            return
        g.favorite = not g.favorite
        self.db.upsert_game(g)
        self.refresh()

    def _on_add_game(self) -> None:
        dlg = AddGameDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            g = dlg.build_game()
            if g:
                self.db.upsert_game(g)
                self.refresh()
                self.status_toast.emit("success", tr("library.added_toast", title=g.title))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_grid()
