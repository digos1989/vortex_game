"""Integration tests for offline LAN Remote HTTP server."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.database import Database, new_id
from vortex.core.models import Game, TrainerMod
from vortex.services.lan_remote import LanRemoteServer
from vortex.services.trainer_engine import TrainerEngine


def test_lan_remote_endpoints(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "r.db")
    g = Game(id=new_id(), title="RemoteTest")
    db.upsert_game(g)
    mod = TrainerMod(
        id=new_id(),
        game_id=g.id,
        name="Damage Mult",
        mod_type="precision_slider",
        value_type="float",
        target_value="1.0",
        min_value=0.5,
        max_value=5.0,
        step=0.5,
        enabled=False,
    )
    db.upsert_trainer_mod(mod)

    eng = TrainerEngine(db)
    eng.load_game(g.id)
    remote = LanRemoteServer(eng)
    ok, url = remote.start(host="127.0.0.1", port=0)
    assert ok, url

    try:
        # GET /
        with urllib.request.urlopen(f"{url}/") as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "VORTEX REMOTE" in html

        # GET /api/state
        with urllib.request.urlopen(f"{url}/api/state") as resp:
            state = json.loads(resp.read().decode("utf-8"))
            assert state["game_title"] == "RemoteTest"
            assert len(state["mods"]) == 1

        # POST toggle
        req = urllib.request.Request(f"{url}/api/mods/{mod.id}/toggle", method="POST")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
        app.processEvents()
        assert db.get_trainer_mod(mod.id).enabled is True

        # POST slider value
        req2 = urllib.request.Request(
            f"{url}/api/mods/{mod.id}/value",
            data=json.dumps({"value": 3.5}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req2) as resp:
            assert resp.status == 200
        app.processEvents()
        assert float(db.get_trainer_mod(mod.id).target_value) == 3.5
    finally:
        remote.stop()
        eng.shutdown()
        db.close()
