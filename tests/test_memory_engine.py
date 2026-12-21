"""Real cross-process Win32 memory reading, writing, scanning, and SafetyGuard tests."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.safety import SafetyGuard
from vortex.win32.memory import MemoryScanner, ProcessMemory

DUMMY = Path(__file__).resolve().parent / "test_target_dummy.py"


@pytest.fixture
def dummy_proc():
    proc = subprocess.Popen(
        [sys.executable, str(DUMMY)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    meta = json.loads(proc.stdout.readline())
    yield proc, meta
    try:
        proc.stdin.write("quit\n")
        proc.stdin.flush()
        proc.wait(timeout=3)
    except Exception:
        proc.kill()


def test_safety_guard_blocks_anticheat_and_competitive():
    assert SafetyGuard.check_process("EasyAntiCheat_EOS.exe")[0] is False
    assert SafetyGuard.check_process("VALORANT-Win64-Shipping.exe")[0] is False
    assert SafetyGuard.check_process("BEService.exe")[0] is False
    assert SafetyGuard.check_process("cs2.exe")[0] is False
    assert SafetyGuard.check_process("vgk.sys")[0] is False
    assert SafetyGuard.check_process("HollowKnight.exe")[0] is True
    assert SafetyGuard.check_process("python.exe")[0] is True


def test_read_write_and_resolve_cross_process(dummy_proc):
    proc, meta = dummy_proc
    with ProcessMemory() as mem:
        ok, msg = mem.open(meta["pid"], "python.exe")
        assert ok, msg

        h_addr = int(meta["health_addr"], 16)
        g_addr = int(meta["gold_addr"], 16)
        s_addr = int(meta["speed_addr"], 16)

        assert mem.resolve_address(meta["health_addr"]) == h_addr
        assert mem.read_value(h_addr, "int32") == 100
        assert mem.read_value(g_addr, "int32") == 5000
        assert abs(mem.read_value(s_addr, "float") - 1.5) < 1e-4

        assert mem.write_value(h_addr, "int32", 999) is True
        assert mem.write_value(s_addr, "float", 2.75) is True

        proc.stdin.write("read\n")
        proc.stdin.flush()
        state = json.loads(proc.stdout.readline())
        assert state["health"] == 999
        assert abs(state["speed"] - 2.75) < 1e-3


def test_memory_scanner_exact_next_and_aob(dummy_proc):
    proc, meta = dummy_proc
    h_addr = int(meta["health_addr"], 16)
    sig_addr = int(meta["sig_addr"], 16)

    with ProcessMemory() as mem:
        ok, msg = mem.open(meta["pid"], "python.exe")
        assert ok, msg

        scanner = MemoryScanner(mem, max_results=250000, chunk_mb=16)
        # First scan for exact int32(100)
        count1 = scanner.first_scan("int32", "exact", "100")
        assert count1 > 0
        assert h_addr in scanner.addresses

        # Hit target -> health drops 100 -> 90
        proc.stdin.write("hit\n")
        proc.stdin.flush()
        state = json.loads(proc.stdout.readline())
        assert state["health"] == 90

        # Narrow with decreased + exact 90
        count2 = scanner.next_scan("decreased")
        assert count2 > 0
        assert h_addr in scanner.addresses

        count3 = scanner.next_scan("exact", "90")
        assert count3 >= 1
        assert h_addr in scanner.addresses

        # Wildcard AoB scan for unique signature
        aob_hits = scanner.first_scan("bytes", "aob", "DE AD BE EF ?? 77 13 37 CA FE")
        assert aob_hits >= 1
        assert sig_addr in scanner.addresses
