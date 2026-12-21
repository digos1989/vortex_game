"""Real standalone target process for safe memory scanning, editing & freeze testing.

Can also be launched interactively from Settings -> Safety & Diagnostics -> Launch Sandbox Target.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys


def main() -> int:
    health = ctypes.c_int32(100)
    gold = ctypes.c_int32(5000)
    speed = ctypes.c_float(1.5)
    # Unique AoB signature for pattern scanning tests
    sig = ctypes.create_string_buffer(b"\xDE\xAD\xBE\xEF\x42\x77\x13\x37\xCA\xFE", 10)

    info = {
        "pid": os.getpid(),
        "health_addr": hex(ctypes.addressof(health)),
        "gold_addr": hex(ctypes.addressof(gold)),
        "speed_addr": hex(ctypes.addressof(speed)),
        "sig_addr": hex(ctypes.addressof(sig)),
    }
    print(json.dumps(info), flush=True)

    for line in sys.stdin:
        cmd = line.strip().lower()
        if cmd == "hit":
            health.value -= 10
            print(json.dumps({"health": health.value, "gold": gold.value, "speed": round(speed.value, 3)}), flush=True)
        elif cmd == "earn":
            gold.value += 250
            print(json.dumps({"health": health.value, "gold": gold.value, "speed": round(speed.value, 3)}), flush=True)
        elif cmd == "read":
            print(json.dumps({"health": health.value, "gold": gold.value, "speed": round(speed.value, 3)}), flush=True)
        elif cmd == "quit":
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
