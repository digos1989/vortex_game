"""Rotating file logger with in-memory ring buffer and UI listener hooks."""
from __future__ import annotations

import logging
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Deque, List

from .config import get_data_dir

LogListener = Callable[[str], None]


class _RingBufferHandler(logging.Handler):
    def __init__(self, maxlen: int = 500) -> None:
        super().__init__()
        self.buffer: Deque[str] = deque(maxlen=maxlen)
        self._listeners: List[LogListener] = []

    def add_listener(self, cb: LogListener) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def remove_listener(self, cb: LogListener) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.buffer.append(msg)
            for cb in list(self._listeners):
                try:
                    cb(msg)
                except Exception:
                    pass
        except Exception:
            pass


_ring_handler = _RingBufferHandler(maxlen=500)
_initialized = False


def get_log_dir() -> Path:
    d = get_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    global _initialized
    logger = logging.getLogger("vortex")
    if _initialized:
        return logger

    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    log_file = get_log_dir() / "vortex.log"
    fh = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    _ring_handler.setFormatter(fmt)
    logger.addHandler(_ring_handler)

    _initialized = True
    logger.info("VORTEX logging initialized (%s)", log_file)
    return logger


def get_logger(name: str = "vortex") -> logging.Logger:
    setup_logging()
    return logging.getLogger(name if name.startswith("vortex") else f"vortex.{name}")


def get_recent_logs() -> List[str]:
    return list(_ring_handler.buffer)


def add_log_listener(cb: LogListener) -> None:
    _ring_handler.add_listener(cb)


def remove_log_listener(cb: LogListener) -> None:
    _ring_handler.remove_listener(cb)
