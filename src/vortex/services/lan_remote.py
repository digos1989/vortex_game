"""Optional 100% offline LAN mobile remote controller with QR code."""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional, Tuple

from PySide6.QtCore import QObject, Qt, Signal

from ..core.logger import get_logger
from ..localization import tr
from .trainer_engine import TrainerEngine

logger = get_logger("services.lan_remote")

_MOBILE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>VORTEX LAN Remote</title>
<style>
  :root{--bg:#08070D;--card:#15121E;--elev:#1B1726;--border:#231F30;--purple:#8B5CF6;--violet:#A78BFA;--neon:#D8B4FE;--ok:#34D399;--txt:#F5F3FA;--muted:#B4ADBF;}
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent;}
  body{margin:0;padding:16px;background:var(--bg);color:var(--txt);font-family:-apple-system,Segoe UI,Roboto,sans-serif;}
  header{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid var(--border);}
  .brand{font-weight:800;font-size:18px;letter-spacing:3px;color:var(--neon);}
  .badge{font-size:12px;font-weight:700;padding:6px 12px;border-radius:999px;background:var(--elev);color:var(--muted);border:1px solid var(--border);}
  .badge.on{background:rgba(52,211,153,.14);color:var(--ok);border-color:rgba(52,211,153,.42);}
  .card{background:var(--card);border:1px solid var(--border);border-radius:14px;padding:16px;margin-bottom:12px;}
  .row{display:flex;justify-content:space-between;align-items:center;gap:12px;}
  .name{font-weight:700;font-size:16px;color:var(--txt);}
  .meta{font-size:12px;color:var(--muted);margin-top:4px;}
  button.tgl{min-width:84px;min-height:46px;padding:10px 16px;border-radius:11px;border:1px solid #322B45;background:var(--elev);color:var(--txt);font-weight:800;font-size:13px;}
  button.tgl.on{background:linear-gradient(135deg,#8B5CF6,#6D28D9);color:#FFFFFF;border-color:rgba(216,180,254,.55);}
  button.act{min-height:46px;padding:10px 18px;border-radius:11px;border:1px solid rgba(167,139,250,.45);background:rgba(139,92,246,.22);color:var(--neon);font-weight:800;font-size:13px;}
  input[type=range]{width:100%;height:34px;margin-top:12px;accent-color:var(--purple);}
  .profs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px;}
  .profs button{min-height:42px;padding:8px 14px;border-radius:10px;border:1px solid #322B45;background:var(--elev);color:var(--txt);font-size:13px;font-weight:600;}
  .empty{text-align:center;color:var(--muted);padding:36px 14px;font-size:14px;}
</style>
</head>
<body>
<header>
  <div><div class="brand">VORTEX REMOTE</div><div id="game" class="meta">No game selected</div></div>
  <span id="status" class="badge">Detached</span>
</header>
<div id="profiles" class="profs"></div>
<div id="mods"></div>
<script>
async function fetchState(){
  try{
    const r = await fetch('/api/state');
    const d = await r.json();
    document.getElementById('game').textContent = d.game_title || (d.labels ? d.labels.no_game : 'No active game');
    const st = document.getElementById('status');
    st.textContent = d.attached ? ('PID ' + d.pid) : (d.labels ? d.labels.detached : 'Detached');
    st.className = 'badge' + (d.attached ? ' on' : '');
    const pdiv = document.getElementById('profiles');
    pdiv.innerHTML = '';
    (d.profiles || []).forEach(p=>{
      const b = document.createElement('button');
      b.textContent = p.name;
      b.onclick = async ()=>{await fetch('/api/profiles/'+p.id+'/apply',{method:'POST'});fetchState();};
      pdiv.appendChild(b);
    });
    const mdiv = document.getElementById('mods');
    if(!d.mods || !d.mods.length){
      mdiv.innerHTML = '<div class="card empty">' + (d.labels ? d.labels.empty : 'No trainer mods configured for the active game.') + '</div>';
      return;
    }
    mdiv.innerHTML = '';
    d.mods.forEach(m=>{
      const c = document.createElement('div');
      c.className = 'card';
      const top = document.createElement('div');
      top.className = 'row';
      const left = document.createElement('div');
      left.innerHTML = '<div class="name"></div><div class="meta"></div>';
      left.querySelector('.name').textContent = m.name;
      left.querySelector('.meta').textContent = m.category + ' · ' + m.value_type + ' · ' + m.target_value;
      top.appendChild(left);
      const btn = document.createElement('button');
      if(m.mod_type === 'set_value' || m.mod_type === 'increment'){
        btn.className = 'act';
        btn.textContent = m.mod_type === 'increment' ? ('+' + m.step) : (d.labels ? d.labels.apply : 'APPLY');
      } else {
        btn.className = 'tgl' + (m.enabled ? ' on' : '');
        btn.textContent = m.enabled ? (d.labels ? d.labels.on : 'ON') : (d.labels ? d.labels.off : 'OFF');
      }
      btn.onclick = async ()=>{await fetch('/api/mods/'+m.id+'/toggle',{method:'POST'});fetchState();};
      top.appendChild(btn);
      c.appendChild(top);
      if(m.mod_type === 'precision_slider'){
        const sl = document.createElement('input');
        sl.type = 'range';
        sl.min = m.min_value; sl.max = m.max_value; sl.step = m.step;
        sl.value = m.target_value;
        sl.onchange = async ()=>{
          await fetch('/api/mods/'+m.id+'/value',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value:parseFloat(sl.value)})});
          fetchState();
        };
        c.appendChild(sl);
      }
      mdiv.appendChild(c);
    });
  }catch(e){}
}
fetchState();
setInterval(fetchState, 2000);
</script>
</body>
</html>
"""


def get_local_lan_ip() -> str:
    """Detect local LAN IPv4 address without making external internet traffic."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


class LanRemoteServer(QObject):
    _req_toggle = Signal(str)
    _req_value = Signal(str, float)
    _req_profile = Signal(str)
    request_logged = Signal(str)
    state_changed = Signal(bool, str)  # (running, url)

    def __init__(
        self,
        engine: TrainerEngine,
        state_provider: Optional[Callable[[], dict]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self._state_provider = state_provider
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = 54321
        self.url: str = ""

        # Execute trainer mutations safely on the Qt main thread
        self._req_toggle.connect(self._on_toggle, Qt.ConnectionType.QueuedConnection)
        self._req_value.connect(self._on_value, Qt.ConnectionType.QueuedConnection)
        self._req_profile.connect(self._on_profile, Qt.ConnectionType.QueuedConnection)

    def _on_toggle(self, mod_id: str) -> None:
        self.engine.toggle_mod(mod_id)

    def _on_value(self, mod_id: str, value: float) -> None:
        self.engine.set_precision_value(mod_id, value)

    def _on_profile(self, profile_id: str) -> None:
        self.engine.apply_profile(profile_id)

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    def build_state_payload(self) -> dict:
        if self._state_provider:
            return self._state_provider()
        gid = self.engine.active_game_id
        game = self.engine.db.get_game(gid) if gid else None
        mods = self.engine.db.list_trainer_mods(gid) if gid else []
        profs = self.engine.db.list_profiles(gid) if gid else []
        return {
            "game_id": gid or "",
            "game_title": game.title if game else "",
            "attached": self.engine.is_attached,
            "pid": self.engine.attached_pid,
            "exe": self.engine.attached_exe,
            "labels": {
                "no_game": tr("remote.web_no_game"),
                "detached": tr("remote.web_detached"),
                "empty": tr("remote.web_empty"),
                "on": tr("common.on"),
                "off": tr("common.off"),
                "apply": tr("overlay.apply_btn"),
            },
            "profiles": [{"id": p.id, "name": p.name} for p in profs],
            "mods": [
                {
                    "id": m.id,
                    "name": m.name,
                    "category": m.category,
                    "mod_type": m.mod_type,
                    "value_type": m.value_type,
                    "target_value": m.target_value,
                    "min_value": m.min_value,
                    "max_value": m.max_value,
                    "step": m.step,
                    "enabled": m.enabled,
                }
                for m in mods
            ],
        }

    def start(self, host: str = "0.0.0.0", port: int = 54321) -> Tuple[bool, str]:
        self.stop()
        remote = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                remote.request_logged.emit(f"{self.client_address[0]} — {format % args}")

            def _send_json(self, code: int, obj: dict) -> None:
                data = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/" or self.path.startswith("/index"):
                    body = _MOBILE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/api/state":
                    self._send_json(200, remote.build_state_payload())
                else:
                    self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                parts = [p for p in self.path.split("/") if p]
                if len(parts) == 4 and parts[0] == "api" and parts[1] == "mods" and parts[3] == "toggle":
                    remote._req_toggle.emit(parts[2])
                    self._send_json(200, {"ok": True, "mod_id": parts[2]})
                elif len(parts) == 4 and parts[0] == "api" and parts[1] == "mods" and parts[3] == "value":
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length) if length > 0 else b"{}"
                    try:
                        val = float(json.loads(raw.decode("utf-8")).get("value", 0))
                    except Exception:
                        self._send_json(400, {"error": "invalid value"})
                        return
                    remote._req_value.emit(parts[2], val)
                    self._send_json(200, {"ok": True, "mod_id": parts[2], "value": val})
                elif len(parts) == 4 and parts[0] == "api" and parts[1] == "profiles" and parts[3] == "apply":
                    remote._req_profile.emit(parts[2])
                    self._send_json(200, {"ok": True, "profile_id": parts[2]})
                else:
                    self._send_json(404, {"error": "not found"})

        try:
            self._httpd = ThreadingHTTPServer((host, port), Handler)
            self.port = self._httpd.server_address[1]
            ip = "127.0.0.1" if host == "127.0.0.1" else get_local_lan_ip()
            self.url = f"http://{ip}:{self.port}"
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
            logger.info("LAN Remote started at %s", self.url)
            self.state_changed.emit(True, self.url)
            return True, self.url
        except Exception as exc:
            self._httpd = None
            msg = tr("services.remote_start_failed", port=port, error=exc)
            logger.error(msg)
            return False, msg

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
            self._thread = None
            self.url = ""
            logger.info("LAN Remote stopped")
            self.state_changed.emit(False, "")
