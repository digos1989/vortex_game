"""Interactive keyboard shortcut capture widget."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from ...localization import get_language_manager, tr


class HotkeyEdit(QWidget):
    hotkey_changed = Signal(str)

    def __init__(self, initial: str = "", parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self._edit = _CaptureLineEdit(initial)
        self._edit.setMinimumWidth(110)
        self._edit.captured.connect(self._on_captured)

        self._clear_btn = QPushButton("×")
        self._clear_btn.setFixedWidth(26)
        self._clear_btn.clicked.connect(self.clear)

        lay.addWidget(self._edit, 1)
        lay.addWidget(self._clear_btn)
        self.retranslate_ui()
        get_language_manager().language_changed.connect(self._on_lang_changed)

    def _on_lang_changed(self, _code: str) -> None:
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._edit.setPlaceholderText(tr("hotkeys.placeholder"))
        self._clear_btn.setToolTip(tr("hotkeys.clear_tooltip"))

    def hotkey(self) -> str:
        return self._edit.text().strip()

    def setHotkey(self, spec: str) -> None:
        self._edit.setText(spec.strip())

    def clear(self) -> None:
        self._edit.clear()
        self.hotkey_changed.emit("")

    def _on_captured(self, spec: str) -> None:
        self._edit.setText(spec)
        self.hotkey_changed.emit(spec)


class _CaptureLineEdit(QLineEdit):
    captured = Signal(str)

    def __init__(self, initial: str = "") -> None:
        super().__init__(initial)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Meta):
            return
        if key == Qt.Key.Key_Escape:
            self.clearFocus()
            return
        if key == Qt.Key.Key_Backspace:
            self.setText("")
            self.captured.emit("")
            return

        parts: list[str] = []
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("Alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("Shift")

        key_name = self._key_to_name(key, bool(mods & Qt.KeyboardModifier.KeypadModifier))
        if not key_name:
            return
        parts.append(key_name)
        spec = "+".join(parts)
        self.captured.emit(spec)

    @staticmethod
    def _key_to_name(key: int, is_keypad: bool) -> str:
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            return f"F{key - Qt.Key.Key_F1 + 1}"
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            d = chr(key)
            return f"Num{d}" if is_keypad else d
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return chr(key)
        special = {
            Qt.Key.Key_Space: "Space",
            Qt.Key.Key_Insert: "Ins",
            Qt.Key.Key_Delete: "Del",
            Qt.Key.Key_Home: "Home",
            Qt.Key.Key_End: "End",
            Qt.Key.Key_PageUp: "PgUp",
            Qt.Key.Key_PageDown: "PgDn",
            Qt.Key.Key_Up: "Up",
            Qt.Key.Key_Down: "Down",
            Qt.Key.Key_Left: "Left",
            Qt.Key.Key_Right: "Right",
            Qt.Key.Key_Plus: "Add" if is_keypad else "+",
            Qt.Key.Key_Minus: "Sub" if is_keypad else "-",
            Qt.Key.Key_QuoteLeft: "`",
            Qt.Key.Key_Apostrophe: "'",
            Qt.Key.Key_Semicolon: ";",
        }
        return special.get(key, "")
