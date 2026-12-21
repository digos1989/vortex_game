"""Tests for TrainerEngine: Cheat Engine .CT import, JSON export/import, profiles & freeze loop."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from vortex.core.database import Database, new_id
from vortex.core.models import Game, TrainerMod
from vortex.services.trainer_engine import TrainerEngine

DUMMY = Path(__file__).resolve().parent / "test_target_dummy.py"


def test_cheat_table_import_and_json_roundtrip(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    g = Game(id=new_id(), title="CT Test Game")
    db.upsert_game(g)
    eng = TrainerEngine(db)

    ct_file = tmp_path / "sample.CT"
    ct_file.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<CheatTable>
  <CheatEntries>
    <CheatEntry>
      <Description>"Player Stats"</Description>
      <CheatEntries>
        <CheatEntry>
          <Description>"Health"</Description>
          <VariableType>4 Bytes</VariableType>
          <Address>"game.exe"+00123450</Address>
          <Offsets>
            <Offset>24</Offset>
            <Offset>10</Offset>
          </Offsets>
        </CheatEntry>
        <CheatEntry>
          <Description>"Move Speed"</Description>
          <VariableType>Float</VariableType>
          <Address>7FF610002000</Address>
        </CheatEntry>
      </CheatEntries>
    </CheatEntry>
  </CheatEntries>
</CheatTable>
""",
        encoding="utf-8",
    )

    cnt = eng.import_cheat_table(g.id, ct_file)
    assert cnt == 2
    mods = db.list_trainer_mods(g.id)
    by_name = {m.name: m for m in mods}
    # Offsets MUST be reversed from CE bottom-to-top order!
    assert by_name["Health"].address_expr == "game.exe+00123450 -> 0x10, 0x24"
    assert by_name["Health"].category == "Player Stats"
    assert by_name["Health"].value_type == "int32"
    assert by_name["Move Speed"].address_expr == "0x7FF610002000"
    assert by_name["Move Speed"].value_type == "float"

    # JSON export & re-import
    out_json = tmp_path / "trainer.json"
    assert eng.export_trainer_json(g.id, out_json) == 2
    assert eng.import_trainer_json(g.id, out_json) == 2
    assert len(db.list_trainer_mods(g.id)) == 4
    db.close()


def test_freeze_loop_and_profile_apply(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "freeze.db")
    g = Game(id=new_id(), title="Freeze Sandbox")
    db.upsert_game(g)
    eng = TrainerEngine(db, freeze_interval_ms=40)

    proc = subprocess.Popen(
        [sys.executable, str(DUMMY)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        meta = json.loads(proc.stdout.readline())
        ok, msg = eng.attach(meta["pid"], "python.exe")
        assert ok, msg

        mod = TrainerMod(
            id=new_id(),
            game_id=g.id,
            name="Freeze Health",
            mod_type="toggle_freeze",
            value_type="int32",
            address_expr=meta["health_addr"],
            target_value="777",
            enabled=False,
        )
        db.upsert_trainer_mod(mod)
        eng.load_game(g.id)

        # Toggle ON -> immediately writes 777 & starts freeze loop
        eng.toggle_mod(mod.id, True)
        prof = eng.save_current_as_profile(g.id, "GodMode", is_default=True)

        # Process takes damage -> freeze loop overwrites back to 777
        proc.stdin.write("hit\n")
        proc.stdin.flush()
        _ = proc.stdout.readline()

        deadline = time.time() + 0.4
        while time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)

        proc.stdin.write("read\n")
        proc.stdin.flush()
        state = json.loads(proc.stdout.readline())
        assert state["health"] == 777

        # Toggle OFF then apply profile
        eng.toggle_mod(mod.id, False)
        assert db.get_trainer_mod(mod.id).enabled is False
        ok, _ = eng.apply_profile(prof.id)
        assert ok
        assert db.get_trainer_mod(mod.id).enabled is True
    finally:
        eng.shutdown()
        db.close()
        proc.stdin.write("quit\n")
        proc.stdin.flush()
        proc.wait(timeout=3)
