"""Native Windows executable icon extraction using QFileIconProvider."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileInfo, QSize
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileIconProvider

_provider: Optional[QFileIconProvider] = None


def get_exe_pixmap(exe_path: str, size: int = 48) -> Optional[QPixmap]:
    global _provider
    if not exe_path or not Path(exe_path).exists():
        return None
    try:
        if _provider is None:
            _provider = QFileIconProvider()
        icon = _provider.icon(QFileInfo(exe_path))
        if icon.isNull():
            return None
        pm = icon.pixmap(QSize(size, size))
        return pm if not pm.isNull() else None
    except Exception:
        return None
