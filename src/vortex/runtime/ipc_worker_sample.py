"""Standalone isolated JSON-RPC trainer worker (stdin/stdout) for lab & timeout/crash verification."""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, Dict


def _reply(req_id: Any, ok: bool, result: Any = None, error: str = "") -> None:
    payload = {"id": req_id, "ok": ok, "result": result, "error": error}
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main() -> int:
    ap = argparse.ArgumentParser(description="VORTEX Isolated IPC Trainer Worker")
    ap.add_argument("--simulate-hang", action="store_true", help="Hang on enable_feature to test timeout.")
    ap.add_argument("--simulate-crash", action="store_true", help="Exit abruptly on enable_feature to test recovery.")
    args = ap.parse_args()

    state: Dict[str, Any] = {
        "initialized": False,
        "pid": 0,
        "exe": "",
        "features": {
            "ipc_hp": {
                "feature_id": "ipc_hp",
                "name": "Isolated HP Lock",
                "description": "Controlled IPC worker toggle feature (lab only).",
                "category": "Player",
                "control_type": "toggle",
                "hotkey": "F1",
                "state": "disabled",
                "target_value": "100",
            },
            "ipc_mult": {
                "feature_id": "ipc_mult",
                "name": "Isolated XP Multiplier",
                "description": "Controlled IPC worker multiplier parameter (lab only).",
                "category": "Stats",
                "control_type": "multiplier",
                "hotkey": "F2",
                "state": "disabled",
                "target_value": "2.0",
                "min_value": 1.0,
                "max_value": 10.0,
                "step": 0.5,
            },
        },
    }

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _reply(None, False, error=f"Invalid JSON: {exc}")
            continue

        req_id = req.get("id")
        method = str(req.get("method", ""))
        params = req.get("params") or {}

        if method == "initialize":
            state["initialized"] = True
            _reply(req_id, True, {"message": "IPC worker initialized.", "state": "waiting_game"})
        elif method == "attach_game":
            state["pid"] = int(params.get("pid", 0))
            state["exe"] = str(params.get("exe_name", ""))
            _reply(req_id, True, {"message": f"Worker attached to {state['exe']} ({state['pid']}).", "state": "connected"})
        elif method == "get_status":
            _reply(
                req_id,
                True,
                {
                    "state": "connected" if state["pid"] > 0 else ("waiting_game" if state["initialized"] else "init_failed"),
                    "pid": state["pid"],
                    "exe_name": state["exe"],
                },
            )
        elif method == "get_features":
            _reply(req_id, True, {"features": list(state["features"].values())})
        elif method == "enable_feature":
            fid = str(params.get("feature_id", ""))
            if args.simulate_hang:
                time.sleep(10)
            if args.simulate_crash:
                return 42
            if fid not in state["features"]:
                _reply(req_id, False, error=f"Unknown feature '{fid}'.")
            else:
                state["features"][fid]["state"] = "enabled"
                _reply(req_id, True, {"feature_id": fid, "state": "enabled"})
        elif method == "disable_feature":
            fid = str(params.get("feature_id", ""))
            if fid not in state["features"]:
                _reply(req_id, False, error=f"Unknown feature '{fid}'.")
            else:
                state["features"][fid]["state"] = "disabled"
                _reply(req_id, True, {"feature_id": fid, "state": "disabled"})
        elif method == "set_parameter":
            fid = str(params.get("feature_id", ""))
            val = params.get("value", "")
            if fid not in state["features"]:
                _reply(req_id, False, error=f"Unknown feature '{fid}'.")
            else:
                state["features"][fid]["target_value"] = str(val)
                _reply(req_id, True, {"feature_id": fid, "target_value": str(val)})
        elif method == "get_feature_state":
            fid = str(params.get("feature_id", ""))
            feat = state["features"].get(fid)
            if not feat:
                _reply(req_id, False, error=f"Unknown feature '{fid}'.")
            else:
                _reply(req_id, True, {"feature_id": fid, "state": feat["state"]})
        elif method == "shutdown":
            _reply(req_id, True, {"message": "IPC worker shutting down."})
            return 0
        else:
            _reply(req_id, False, error=f"Unknown method '{method}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
