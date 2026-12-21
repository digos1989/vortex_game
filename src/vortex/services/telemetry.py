"""Hardware and game-process telemetry service with graceful NVIDIA GPU fallback."""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from typing import Optional

import psutil
from PySide6.QtCore import QObject, QTimer, Signal

from ..core.database import Database
from ..core.models import TelemetrySample

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class TelemetryService(QObject):
    sample_ready = Signal(object)  # TelemetrySample

    def __init__(
        self,
        db: Database,
        refresh_ms: int = 1000,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.refresh_ms = max(500, int(refresh_ms))
        self._has_nvidia_smi = bool(shutil.which("nvidia-smi"))
        self._tracked_pid: int = 0
        self._tracked_game_id: Optional[str] = None
        self._tracked_proc: Optional[psutil.Process] = None
        self._session_start: float = 0.0
        self._last_flush: float = 0.0
        self._gpu_tick = 0
        self._cached_gpu = ("", None, None, None, None)

        psutil.cpu_percent(interval=None)
        self._timer = QTimer(self)
        self._timer.setInterval(self.refresh_ms)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.flush_playtime()

    def set_refresh_ms(self, ms: int) -> None:
        self.refresh_ms = max(500, int(ms))
        self._timer.setInterval(self.refresh_ms)

    def track_process(self, pid: int, game_id: Optional[str] = None) -> None:
        self.flush_playtime()
        if pid <= 0:
            self._tracked_pid = 0
            self._tracked_game_id = None
            self._tracked_proc = None
            self._session_start = 0.0
            return
        try:
            proc = psutil.Process(pid)
            proc.cpu_percent(interval=None)
            self._tracked_pid = pid
            self._tracked_game_id = game_id
            self._tracked_proc = proc
            self._session_start = time.time()
            self._last_flush = self._session_start
        except Exception:
            self._tracked_pid = 0
            self._tracked_proc = None

    def flush_playtime(self) -> None:
        if self._tracked_game_id and self._last_flush > 0:
            now = time.time()
            delta = int(now - self._last_flush)
            if delta >= 1:
                self.db.add_playtime(self._tracked_game_id, delta)
                self._last_flush = now

    def _query_nvidia(self):
        if not self._has_nvidia_smi:
            return ("", None, None, None, None)
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                timeout=1.2,
                creationflags=_CREATE_NO_WINDOW,
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if not out:
                return self._cached_gpu
            line = out.splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                return (
                    parts[0],
                    float(parts[1]),
                    float(parts[2]),
                    float(parts[3]),
                    float(parts[4]),
                )
        except Exception:
            pass
        return self._cached_gpu

    def _poll(self) -> None:
        now = time.time()
        cpu = float(psutil.cpu_percent(interval=None))
        vm = psutil.virtual_memory()
        ram_used = (vm.total - vm.available) / (1024 ** 3)
        ram_total = vm.total / (1024 ** 3)

        # Query nvidia-smi every 2nd tick to minimize overhead
        if self._has_nvidia_smi and (self._gpu_tick % 2 == 0):
            self._cached_gpu = self._query_nvidia()
        self._gpu_tick += 1
        g_name, g_util, g_vused, g_vtot, g_temp = self._cached_gpu

        sample = TelemetrySample(
            timestamp=now,
            cpu_percent=cpu,
            ram_used_gb=ram_used,
            ram_total_gb=ram_total,
            ram_percent=float(vm.percent),
            gpu_name=g_name,
            gpu_util=g_util,
            gpu_vram_used_mb=g_vused,
            gpu_vram_total_mb=g_vtot,
            gpu_temp_c=g_temp,
        )

        if self._tracked_proc is not None:
            try:
                sample.game_pid = self._tracked_pid
                sample.game_name = self._tracked_proc.name()
                sample.game_cpu_percent = float(self._tracked_proc.cpu_percent(interval=None))
                sample.game_ram_mb = self._tracked_proc.memory_info().rss / (1024 * 1024)
                sample.game_threads = self._tracked_proc.num_threads()
                sample.session_seconds = int(now - self._session_start) if self._session_start else 0
                if self._tracked_game_id and (now - self._last_flush) >= 30.0:
                    self.flush_playtime()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                self.flush_playtime()
                self._tracked_pid = 0
                self._tracked_proc = None

        self.sample_ready.emit(sample)
