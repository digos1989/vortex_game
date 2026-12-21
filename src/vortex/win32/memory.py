"""64-bit safe user-mode Windows memory reader/writer and fast pattern scanner."""
from __future__ import annotations

import array
import ctypes
import re
import struct
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Iterator, List, Optional, Tuple, Union

from ..core.logger import get_logger
from ..core.safety import SafetyGuard
from ..localization import tr
from .process import list_process_modules

logger = get_logger("win32.memory")

PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400

MEM_COMMIT = 0x1000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
READABLE_WRITABLE_FLAGS = (
    PAGE_READWRITE | PAGE_WRITECOPY | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY
)


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
    assert ctypes.sizeof(MEMORY_BASIC_INFORMATION) == 48, (
        f"Unexpected MBI size: {ctypes.sizeof(MEMORY_BASIC_INFORMATION)}"
    )

if sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.VirtualQueryEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(MEMORY_BASIC_INFORMATION),
        ctypes.c_size_t,
    ]
    _k32.VirtualQueryEx.restype = ctypes.c_size_t
    _k32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _k32.ReadProcessMemory.restype = wintypes.BOOL
    _k32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _k32.WriteProcessMemory.restype = wintypes.BOOL
else:
    _k32 = None

_TYPE_FORMATS = {
    "int8": ("<b", 1),
    "int16": ("<h", 2),
    "int32": ("<i", 4),
    "int64": ("<q", 8),
    "float": ("<f", 4),
    "double": ("<d", 8),
}


def type_size(value_type: str) -> int:
    return _TYPE_FORMATS.get(value_type.lower(), ("<i", 4))[1]


def pack_value(value_type: str, value: Union[str, int, float, bytes]) -> bytes:
    vt = value_type.lower()
    if vt == "bytes":
        if isinstance(value, (bytes, bytearray)):
            return bytes(value)
        cleaned = str(value).replace(" ", "").replace("-", "")
        return bytes.fromhex(cleaned)
    fmt, _ = _TYPE_FORMATS[vt]
    if vt in ("float", "double"):
        return struct.pack(fmt, float(value))
    if isinstance(value, str):
        s = value.strip()
        return struct.pack(fmt, int(s, 0) if s.lower().startswith("0x") else int(float(s)))
    return struct.pack(fmt, int(value))


def unpack_value(value_type: str, raw: bytes) -> Union[int, float, str]:
    vt = value_type.lower()
    if vt == "bytes":
        return raw.hex(" ").upper()
    fmt, sz = _TYPE_FORMATS[vt]
    if len(raw) < sz:
        raise ValueError(f"Expected {sz} bytes for {vt}, got {len(raw)}")
    return struct.unpack(fmt, raw[:sz])[0]


def format_value(value_type: str, val: Union[int, float, str]) -> str:
    vt = value_type.lower()
    if vt in ("float", "double") and isinstance(val, (int, float)):
        return f"{val:.4f}".rstrip("0").rstrip(".") or "0"
    return str(val)


def compile_aob_pattern(pattern: str) -> Tuple[re.Pattern[bytes], int]:
    """Compile hex AoB pattern with '??' or '?' wildcards to bytes regex."""
    tokens = pattern.strip().split()
    if not tokens:
        raise ValueError("Empty AoB pattern")
    parts: List[bytes] = []
    for tok in tokens:
        if tok in ("?", "??", "*"):
            parts.append(b".")
        else:
            if len(tok) != 2:
                raise ValueError(f"Invalid AoB byte token: '{tok}'")
            b = int(tok, 16)
            parts.append(re.escape(bytes([b])))
    return re.compile(b"".join(parts), re.DOTALL), len(tokens)


class ProcessMemory:
    """User-mode ReadProcessMemory / WriteProcessMemory handle wrapper."""

    def __init__(self) -> None:
        self.handle: Optional[int] = None
        self.pid: int = 0
        self.exe_name: str = ""
        self._modules: dict[str, Tuple[int, int]] = {}

    @property
    def is_open(self) -> bool:
        return bool(self.handle)

    def open(self, pid: int, exe_name: str = "") -> Tuple[bool, str]:
        self.close()
        if _k32 is None:
            return False, tr("services.win_unavailable")

        allowed, reason = SafetyGuard.check_process(exe_name or f"pid_{pid}", pid)
        if not allowed:
            logger.warning(reason)
            return False, reason

        access = (
            PROCESS_VM_READ
            | PROCESS_VM_WRITE
            | PROCESS_VM_OPERATION
            | PROCESS_QUERY_INFORMATION
        )
        handle = _k32.OpenProcess(access, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            msg = tr("services.open_process_failed", pid=pid, err=err)
            logger.error(msg)
            return False, msg

        self.handle = int(handle)
        self.pid = int(pid)
        self.exe_name = exe_name
        self._modules = list_process_modules(pid)
        logger.info("Attached to PID %d (%s), %d modules", pid, exe_name, len(self._modules))
        return True, tr("services.attached_ok", name=exe_name or pid, pid=pid)

    def refresh_modules(self) -> None:
        if self.pid > 0:
            self._modules = list_process_modules(self.pid)

    def close(self) -> None:
        if self.handle and _k32 is not None:
            _k32.CloseHandle(wintypes.HANDLE(self.handle))
        self.handle = None
        self.pid = 0
        self.exe_name = ""
        self._modules = {}

    def __enter__(self) -> "ProcessMemory":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def iter_scannable_regions(self, writable_only: bool = True) -> Iterator[Tuple[int, int, int]]:
        """Yield (base_addr, region_size, protect) for committed accessible regions."""
        if not self.handle or _k32 is None:
            return
        mbi = MEMORY_BASIC_INFORMATION()
        mbi_size = ctypes.sizeof(mbi)
        addr = 0
        max_addr = 0x7FFFFFFF0000 if ctypes.sizeof(ctypes.c_void_p) == 8 else 0x7FFF0000

        while addr < max_addr:
            ret = _k32.VirtualQueryEx(
                wintypes.HANDLE(self.handle),
                ctypes.c_void_p(addr),
                ctypes.byref(mbi),
                mbi_size,
            )
            if ret == 0:
                break
            base = int(mbi.BaseAddress or 0)
            size = int(mbi.RegionSize)
            if size <= 0:
                break
            protect = int(mbi.Protect)
            if (
                mbi.State == MEM_COMMIT
                and not (protect & PAGE_GUARD)
                and not (protect & PAGE_NOACCESS)
            ):
                if (not writable_only) or (protect & READABLE_WRITABLE_FLAGS):
                    yield base, size, protect
            next_addr = base + size
            if next_addr <= addr:
                break
            addr = next_addr

    def read_bytes(self, address: int, size: int) -> Optional[bytes]:
        if not self.handle or _k32 is None or address <= 0 or size <= 0:
            return None
        buf = ctypes.create_string_buffer(size)
        read_count = ctypes.c_size_t(0)
        ok = _k32.ReadProcessMemory(
            wintypes.HANDLE(self.handle),
            ctypes.c_void_p(address),
            buf,
            size,
            ctypes.byref(read_count),
        )
        if not ok or read_count.value == 0:
            return None
        return buf.raw[: read_count.value]

    def write_bytes(self, address: int, data: bytes) -> bool:
        if not self.handle or _k32 is None or address <= 0 or not data:
            return False
        written = ctypes.c_size_t(0)
        ok = _k32.WriteProcessMemory(
            wintypes.HANDLE(self.handle),
            ctypes.c_void_p(address),
            ctypes.c_char_p(data),
            len(data),
            ctypes.byref(written),
        )
        return bool(ok and written.value == len(data))

    def read_value(self, address: int, value_type: str, byte_len: int = 4) -> Optional[Union[int, float, str]]:
        vt = value_type.lower()
        sz = byte_len if vt == "bytes" else type_size(vt)
        raw = self.read_bytes(address, sz)
        if raw is None or len(raw) < sz:
            return None
        return unpack_value(vt, raw)

    def write_value(self, address: int, value_type: str, value: Union[str, int, float, bytes]) -> bool:
        raw = pack_value(value_type, value)
        return self.write_bytes(address, raw)

    def resolve_address(self, expr: str) -> Optional[int]:
        """Resolve '0x7FF...', 'game.exe+0x1234', or 'game.exe+0x1234 -> 0x10, 0x24'."""
        s = (expr or "").strip()
        if not s:
            return None

        parts = [p.strip() for p in s.split("->")]
        base_part = parts[0]

        if "+" in base_part:
            mod_name, off_str = base_part.split("+", 1)
            mod_l = mod_name.strip().strip('"').lower()
            if mod_l not in self._modules:
                self.refresh_modules()
            if mod_l in self._modules:
                base_addr = self._modules[mod_l][0]
            else:
                try:
                    base_addr = int(mod_name.strip(), 16)
                except ValueError:
                    return None
            try:
                addr = base_addr + int(off_str.strip(), 16)
            except ValueError:
                return None
        else:
            try:
                addr = int(base_part, 16)
            except ValueError:
                if base_part.lower() in self._modules:
                    addr = self._modules[base_part.lower()][0]
                else:
                    return None

        if len(parts) == 1:
            return addr

        offsets: List[int] = []
        for seg in parts[1:]:
            for tok in seg.split(","):
                tok = tok.strip()
                if tok:
                    offsets.append(int(tok, 16))

        for off in offsets:
            ptr_raw = self.read_bytes(addr, 8)
            if ptr_raw is None or len(ptr_raw) < 8:
                return None
            ptr = struct.unpack("<Q", ptr_raw)[0]
            if ptr == 0:
                return None
            addr = ptr + off
        return addr


@dataclass
class ScanHit:
    address: int
    value: str
    previous: str


ProgressCB = Callable[[float, int], None]


class MemoryScanner:
    """Fast chunked value and AoB scanner using compact array('Q') storage."""

    def __init__(
        self,
        mem: ProcessMemory,
        max_results: int = 250000,
        chunk_mb: int = 32,
    ) -> None:
        self.mem = mem
        self.max_results = max_results
        self.chunk_bytes = max(1, chunk_mb) * 1024 * 1024
        self.value_type: str = "int32"
        self.aob_length: int = 4
        self.addresses: array.array = array.array("Q")
        self.prev_values: List[Union[int, float, str]] = []
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def reset(self) -> None:
        self.addresses = array.array("Q")
        self.prev_values = []

    @property
    def count(self) -> int:
        return len(self.addresses)

    def first_scan(
        self,
        value_type: str,
        scan_mode: str,
        target_val: str,
        target_val2: str = "",
        progress_cb: Optional[ProgressCB] = None,
    ) -> int:
        self.reset()
        self._cancelled = False
        self.value_type = value_type.lower()
        mode = scan_mode.lower()

        regions = list(self.mem.iter_scannable_regions(writable_only=(self.value_type != "bytes")))
        total_bytes = sum(sz for _, sz, _ in regions) or 1
        scanned_bytes = 0

        if mode == "aob" or self.value_type == "bytes":
            regex, pat_len = compile_aob_pattern(target_val)
            self.aob_length = pat_len
            self.value_type = "bytes"
            overlap = max(0, pat_len - 1)
            for base, size, _ in regions:
                if self._cancelled or len(self.addresses) >= self.max_results:
                    break
                offset = 0
                while offset < size and not self._cancelled and len(self.addresses) < self.max_results:
                    read_sz = min(self.chunk_bytes, size - offset)
                    data = self.mem.read_bytes(base + offset, read_sz)
                    if data:
                        for m in regex.finditer(data):
                            addr = base + offset + m.start()
                            self.addresses.append(addr)
                            self.prev_values.append(m.group(0).hex(" ").upper())
                            if len(self.addresses) >= self.max_results:
                                break
                    step = max(1, read_sz - overlap) if (offset + read_sz < size) else read_sz
                    offset += step
                    scanned_bytes += step
                    if progress_cb:
                        progress_cb(min(1.0, scanned_bytes / total_bytes), len(self.addresses))
            return len(self.addresses)

        sz = type_size(self.value_type)
        fmt, _ = _TYPE_FORMATS[self.value_type]
        is_float = self.value_type in ("float", "double")
        needle = pack_value(self.value_type, target_val) if mode == "exact" else b""
        val_float = float(target_val) if is_float and target_val else 0.0
        lo = float(target_val) if mode == "range" and target_val else 0.0
        hi = float(target_val2) if mode == "range" and target_val2 else 0.0

        for base, size, _ in regions:
            if self._cancelled or len(self.addresses) >= self.max_results:
                break
            offset = 0
            while offset < size and not self._cancelled and len(self.addresses) < self.max_results:
                read_sz = min(self.chunk_bytes, size - offset)
                data = self.mem.read_bytes(base + offset, read_sz)
                if data and len(data) >= sz:
                    if mode == "exact" and not is_float:
                        pos = data.find(needle)
                        while pos != -1:
                            if pos % 1 == 0:
                                self.addresses.append(base + offset + pos)
                                self.prev_values.append(unpack_value(self.value_type, needle))
                                if len(self.addresses) >= self.max_results:
                                    break
                            pos = data.find(needle, pos + 1)
                    elif mode == "exact" and is_float:
                        step = 4 if self.value_type == "float" else 8
                        eps = 1e-3 if self.value_type == "float" else 1e-6
                        end = len(data) - sz + 1
                        for pos in range(0, end, step):
                            v = struct.unpack_from(fmt, data, pos)[0]
                            if abs(v - val_float) <= eps:
                                self.addresses.append(base + offset + pos)
                                self.prev_values.append(v)
                                if len(self.addresses) >= self.max_results:
                                    break
                    elif mode == "range":
                        step = sz
                        end = len(data) - sz + 1
                        for pos in range(0, end, step):
                            v = struct.unpack_from(fmt, data, pos)[0]
                            if lo <= v <= hi:
                                self.addresses.append(base + offset + pos)
                                self.prev_values.append(v)
                                if len(self.addresses) >= self.max_results:
                                    break
                offset += read_sz
                scanned_bytes += read_sz
                if progress_cb:
                    progress_cb(min(1.0, scanned_bytes / total_bytes), len(self.addresses))
        return len(self.addresses)

    def next_scan(
        self,
        scan_mode: str,
        target_val: str = "",
        target_val2: str = "",
        progress_cb: Optional[ProgressCB] = None,
    ) -> int:
        self._cancelled = False
        mode = scan_mode.lower()
        new_addrs = array.array("Q")
        new_prevs: List[Union[int, float, str]] = []
        total = len(self.addresses) or 1
        sz = self.aob_length if self.value_type == "bytes" else type_size(self.value_type)
        is_float = self.value_type in ("float", "double")
        eps = 1e-3 if self.value_type == "float" else 1e-6

        t1 = float(target_val) if (target_val and mode in ("exact", "range")) else 0.0
        t1_int = int(float(target_val)) if (target_val and not is_float and mode in ("exact", "range") and self.value_type != "bytes") else 0
        t2 = float(target_val2) if (target_val2 and mode == "range") else 0.0

        for idx, addr in enumerate(self.addresses):
            if self._cancelled:
                break
            cur = self.mem.read_value(addr, self.value_type, byte_len=sz)
            if cur is None:
                continue
            prev = self.prev_values[idx]
            match = False
            if mode == "exact":
                if is_float and isinstance(cur, float):
                    match = abs(cur - t1) <= eps
                elif self.value_type == "bytes":
                    match = cur == target_val.strip().upper()
                else:
                    match = cur == t1_int
            elif mode == "range" and isinstance(cur, (int, float)):
                match = t1 <= cur <= t2
            elif mode == "changed":
                match = cur != prev
            elif mode == "unchanged":
                match = cur == prev
            elif mode == "increased" and isinstance(cur, (int, float)) and isinstance(prev, (int, float)):
                match = cur > prev
            elif mode == "decreased" and isinstance(cur, (int, float)) and isinstance(prev, (int, float)):
                match = cur < prev

            if match:
                new_addrs.append(addr)
                new_prevs.append(cur)

            if progress_cb and (idx % 1024 == 0 or idx == total - 1):
                progress_cb((idx + 1) / total, len(new_addrs))

        self.addresses = new_addrs
        self.prev_values = new_prevs
        return len(self.addresses)

    def get_preview_hits(self, limit: int = 200) -> List[ScanHit]:
        hits: List[ScanHit] = []
        sz = self.aob_length if self.value_type == "bytes" else type_size(self.value_type)
        for addr, prev in zip(self.addresses[:limit], self.prev_values[:limit]):
            cur = self.mem.read_value(addr, self.value_type, byte_len=sz)
            cur_s = format_value(self.value_type, cur) if cur is not None else "??"
            prev_s = format_value(self.value_type, prev)
            hits.append(ScanHit(address=addr, value=cur_s, previous=prev_s))
        return hits
