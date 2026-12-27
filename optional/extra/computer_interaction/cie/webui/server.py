"""CIE Web UI panel subsystem (spec part 11.2 / stage 10).

A self-contained control panel served by the plugin itself: stdlib HTTP
server on localhost, zero external dependencies. The panel shows CIE state,
sessions, tasks, audit tail, pending approvals and model registry, and offers
emergency stop/reset and approval actions.

Per the spec the panel is NOT a runtime requirement: every function stays
available through MCP tools and the CLI. Binding defaults to 127.0.0.1.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

logger = logging.getLogger(__name__)


class PanelServer:
    """Threaded localhost HTTP panel for CIE."""

    def __init__(self, engine, *, host: str = "127.0.0.1", port: int = 8790) -> None:
        self._engine = engine
        self._host = host
        self._port = port
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def bound_port(self) -> int:
        if self._server is None:
            return 0
        return self._server.server_address[1]

    @property
    def running(self) -> bool:
        return self._server is not None

    # ---- lifecycle ------------------------------------------------------------------------

    def start(self) -> int:
        if self._server is not None:
            return self.bound_port
        engine = self._engine
        handler = _make_handler(engine)
        try:
            self._server = ThreadingHTTPServer((self._host, self._port), handler)
        except OSError as exc:
            logger.warning("CIE panel cannot bind %s:%s: %s", self._host, self._port, exc)
            raise
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="cie-panel", daemon=True
        )
        self._thread.start()
        logger.info("CIE panel listening on http://%s:%d", self._host, self.bound_port)
        return self.bound_port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


def _make_handler(engine):
    class PanelHandler(BaseHTTPRequestHandler):
        server_version = "CIE-Panel/0.3"

        def log_message(self, *args):  # keep quiet
            pass

        # ---- routing ------------------------------------------------------------------

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send_html(PANEL_HTML)
            elif path == "/api/status":
                self._send_json(_status(engine))
            elif path == "/api/tasks":
                self._send_json({"tasks": engine.task_list(limit=50)})
            elif path == "/api/sessions":
                self._send_json({"sessions": _sessions(engine)})
            elif path == "/api/audit":
                self._send_json({"entries": engine.audit.tail(100)})
            elif path == "/api/approvals":
                self._send_json({"pending": _pending_approvals(engine)})
            elif path == "/api/models":
                self._send_json({"models": _models(engine)})
            else:
                self._send_text(404, "not found")

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            body = self._read_body()
            if path == "/api/emergency/stop":
                engine.emergency.trigger(str(body.get("reason") or "panel"))
                self._send_json({"ok": True, "emergency_stop": True})
            elif path == "/api/emergency/reset":
                engine.emergency.reset()
                self._send_json({"ok": True, "emergency_stop": False})
            elif path == "/api/approval/resolve":
                request_id = str(body.get("request_id") or "")
                approve = bool(body.get("approve", False))
                if not request_id:
                    self._send_text(400, "request_id required")
                    return
                try:
                    engine.policy.resolve_approval(request_id, approve)
                    self._send_json({"ok": True})
                except KeyError:
                    self._send_text(404, "unknown or resolved request")
            elif path == "/api/task/cancel":
                task_id = str(body.get("task_id") or "")
                if not task_id:
                    self._send_text(400, "task_id required")
                    return
                engine.orchestrator.cancel(task_id)
                self._send_json({"ok": True})
            else:
                self._send_text(404, "not found")

        # ---- helpers --------------------------------------------------------------------

        def _read_body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > 65536:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {}

        def _send_json(self, obj: Any, code: int = 200):
            payload = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def _send_html(self, html: str, code: int = 200):
            payload = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def _send_text(self, code: int, text: str):
            payload = text.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return PanelHandler


# ---- data assembly ------------------------------------------------------------------------------------


def _status(engine) -> dict:
    state = engine.get_state()
    return {
        "autonomy_mode": state["autonomy_mode"],
        "emergency_stop": state["emergency_stop"],
        "windows": len(state["windows"]),
        "displays": len(state["displays"]),
        "cursor": state["cursor"],
        "held_keys": state["held_keys"],
        "held_mouse_buttons": state["held_mouse_buttons"],
        "active_sessions": state["active_sessions"],
        "pending_approvals": len(engine.policy.pending_approvals()),
        "models": len(engine.model_registry.all()),
        "ocr_available": bool(engine.ocr.backend_name() != "none"),
        "uia_available": _uia_available(),
    }


def _uia_available() -> bool:
    try:
        from cie.perception.uia import is_available

        return is_available()
    except Exception:
        return False


def _sessions(engine) -> list:
    return [
        {
            "session_id": s.session_id,
            "state": s.state.value,
            "goal": s.goal,
            "created_at": s.created_at,
            "last_activity": s.last_activity,
            "actions": len(s.action_history),
        }
        for s in engine.sessions.list()
    ]


def _pending_approvals(engine) -> list:
    return [
        {
            "request_id": r.request_id,
            "action_type": r.action_type,
            "risk": r.risk,
            "created_at": r.created_at,
        }
        for r in engine.policy.pending_approvals()
    ]


def _models(engine) -> list:
    try:
        return engine.model_router.summary()
    except Exception:
        return []


# ---- the panel page -----------------------------------------------------------------------------------------

PANEL_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kerniq CIE Panel</title>
<style>
  :root { color-scheme: dark; }
  body { font-family: Consolas, monospace; background:#14161a; color:#d7dae0; margin:0; padding:16px; }
  h1 { font-size:18px; margin:0 0 12px; }
  h2 { font-size:14px; margin:16px 0 6px; color:#9aa3b2; text-transform:uppercase; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:10px; }
  .card { background:#1d2026; border:1px solid #2a2e37; border-radius:8px; padding:10px 12px; }
  .kv { display:flex; justify-content:space-between; gap:8px; padding:2px 0; font-size:13px; }
  .k { color:#8b93a3; } .v { color:#e6e9ef; text-align:right; max-width:60%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  th, td { text-align:left; padding:4px 6px; border-bottom:1px solid #262a33; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:220px; }
  th { color:#8b93a3; font-weight:normal; }
  button { background:#2b303b; color:#d7dae0; border:1px solid #3a4050; border-radius:6px; padding:6px 12px; cursor:pointer; font-family:inherit; }
  button:hover { background:#343a47; }
  button.danger { background:#5a2330; border-color:#7a3040; }
  button.ok { background:#234a2b; border-color:#2f6a3a; }
  .stop-flag { color:#ff6b6b; font-weight:bold; }
  .ok-flag { color:#69db7c; }
  .row { display:flex; gap:8px; flex-wrap:wrap; margin:8px 0; }
</style>
</head>
<body>
<h1>Kerniq CIE — Computer Interaction Engine</h1>
<div class="row">
  <button id="btn-stop" class="danger">EMERGENCY STOP</button>
  <button id="btn-reset" class="ok">Reset stop</button>
  <span id="estop" class="ok-flag">emergency stop: false</span>
</div>
<h2>Status</h2>
<div class="grid" id="status"></div>
<h2>Tasks</h2>
<table id="tasks"><thead><tr><th>id</th><th>state</th><th>goal</th><th>steps</th><th>error</th></tr></thead><tbody></tbody></table>
<h2>Sessions</h2>
<table id="sessions"><thead><tr><th>id</th><th>state</th><th>goal</th><th>actions</th></tr></thead><tbody></tbody></table>
<h2>Pending approvals</h2>
<table id="approvals"><thead><tr><th>request</th><th>action</th><th>risk</th><th></th></tr></thead><tbody></tbody></table>
<h2>Audit (tail)</h2>
<table id="audit"><thead><tr><th>ts</th><th>event</th><th>action</th><th>risk</th><th>allowed</th></tr></thead><tbody></tbody></table>
<h2>Models</h2>
<table id="models"><thead><tr><th>model</th><th>backend</th><th>image</th><th>tools</th><th>status</th></tr></thead><tbody></tbody></table>
<script>
async function j(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(r.status);
  return r.json();
}
function kv(k, v) { return `<div class="kv"><span class="k">${k}</span><span class="v" title="${v}">${v}</span></div>`; }
function cell(v) { const s = String(v ?? ''); return `<td title="${s}">${s}</td>`; }
async function refresh() {
  try {
    const st = await j('/api/status');
    document.getElementById('status').innerHTML =
      kv('autonomy', st.autonomy_mode) +
      kv('emergency stop', st.emergency_stop ? 'TRUE' : 'false') +
      kv('windows', st.windows) + kv('displays', st.displays) +
      kv('cursor', `${st.cursor.x}, ${st.cursor.y}`) +
      kv('held keys', (st.held_keys||[]).join(',') || '—') +
      kv('mouse buttons', (st.held_mouse_buttons||[]).join(',') || '—') +
      kv('active sessions', st.active_sessions) +
      kv('pending approvals', st.pending_approvals) +
      kv('models', st.models) + kv('OCR', st.ocr_available) + kv('UIA', st.uia_available);
    const ef = document.getElementById('estop');
    ef.textContent = 'emergency stop: ' + st.emergency_stop;
    ef.className = st.emergency_stop ? 'stop-flag' : 'ok-flag';

    const tasks = (await j('/api/tasks')).tasks;
    document.querySelector('#tasks tbody').innerHTML = tasks.map(t =>
      `<tr>${cell(t.task_id)}${cell(t.state)}${cell(t.goal)}${cell(t.steps)}${cell(t.error||'')}</tr>`).join('');

    const sessions = (await j('/api/sessions')).sessions;
    document.querySelector('#sessions tbody').innerHTML = sessions.map(s =>
      `<tr>${cell(s.session_id)}${cell(s.state)}${cell(s.goal)}${cell(s.actions)}</tr>`).join('');

    const appr = (await j('/api/approvals')).pending;
    document.querySelector('#approvals tbody').innerHTML = appr.map(a =>
      `<tr>${cell(a.request_id)}${cell(a.action_type)}${cell(a.risk)}<td><button class="ok" onclick="resolve('${a.request_id}',true)">approve</button> <button class="danger" onclick="resolve('${a.request_id}',false)">deny</button></td></tr>`).join('');

    const audit = (await j('/api/audit')).entries;
    document.querySelector('#audit tbody').innerHTML = audit.slice(-30).reverse().map(e =>
      `<tr>${cell(new Date(e.ts*1000).toLocaleTimeString())}${cell(e.event)}${cell(e.action_type||'')}${cell(e.risk||'')}${cell(e.allowed)}</tr>`).join('');

    const models = (await j('/api/models')).models;
    document.querySelector('#models tbody').innerHTML = models.map(m =>
      `<tr>${cell(m.model_id)}${cell(m.backend)}${cell(m.image_input)}${cell(m.tool_calling)}${cell(m.runtime_status)}</tr>`).join('');
  } catch (e) { /* server restarting */ }
}
async function resolve(id, approve) {
  await j('/api/approval/resolve', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({request_id:id, approve})});
  refresh();
}
document.getElementById('btn-stop').onclick = () => j('/api/emergency/stop', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'}).then(refresh);
document.getElementById('btn-reset').onclick = () => j('/api/emergency/reset', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'}).then(refresh);
setInterval(refresh, 2000);
refresh();
</script>
</body>
</html>
"""