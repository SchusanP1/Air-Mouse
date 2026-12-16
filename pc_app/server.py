"""
High-speed, ultra-low-latency dual HTTPS/WSS + HTTP trust server with:
  - Per-session QR token security + "Generate New QR (Revoke Old)"
  - Per-device kick/remove + Accept-Only approval gate when a removed or old-QR
    device attempts to reconnect
  - Whiteboard Protection ("Allow Clicking" OFF by default — phone pointer moves
    ONLY on overlay; never triggers accidental clicks on apps behind whiteboard)
  - Server-side Per-Phone Profile persistence (profiles.json) so multiple phones
    keep separate sensitivities, gyro orientations, layouts, and themes across IPs
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import math
import secrets
import socket
import ssl
import struct
import threading
import time
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from aiohttp import WSMsgType, web
from PyQt6.QtCore import QObject, pyqtSignal

from .mouse_controller import MouseController
from .network_utils import build_ios_mobileconfig
from .profiles import ProfileStore

OP_MOVE = 0x01       # <BffB : opcode, dx(f32), dy(f32), flags(u8: bit0=airDraw)
OP_SCROLL = 0x03     # <Bhh  : opcode, dy(i16 vertical), dx(i16 horizontal) [legacy <Bh also supported]


@dataclass
class ClientSession:
    conn_id: str
    device_num: int
    ws: web.WebSocketResponse
    peer_ip: str
    device_name: str
    device_id: str
    fingerprint: str
    approved: bool


class AirMouseServer(QObject):
    """Thread-safe asyncio HTTPS/WSS server with session security & per-phone profiles."""

    server_started = pyqtSignal(int, int)
    server_error = pyqtSignal(str)
    client_changed = pyqtSignal(int, str)
    clients_list_changed = pyqtSignal(list)           # list of dicts: {conn_id, label, peer_ip}
    approval_requested = pyqtSignal(str, str, str)    # (conn_id, device_name, peer_ip)
    approval_cleared = pyqtSignal(str)                # (conn_id)
    token_changed = pyqtSignal(str)                   # new session token for QR
    allow_clicking_changed = pyqtSignal(bool)
    overlay_event = pyqtSignal(dict)
    activity_event = pyqtSignal(str)
    remote_quit_requested = pyqtSignal()

    def __init__(
        self,
        web_dir: Path,
        cert_path: Path,
        key_path: Path,
        mouse: MouseController,
        stroke_queue: Deque[Tuple[str, Any]],
        profiles: ProfileStore,
        https_port: int = 8443,
        http_port: int = 8080,
    ) -> None:
        super().__init__()
        self.web_dir = web_dir
        self.cert_path = cert_path
        self.key_path = key_path
        self.ca_cert_path = cert_path.parent / "AirMouse-Root-CA.crt"
        self.mouse = mouse
        self.stroke_queue = stroke_queue
        self.profiles = profiles
        self.https_port = https_port
        self.http_port = http_port

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._ssl_ctx: Optional[ssl.SSLContext] = None

        # Session security & per-device numbering state
        self.session_token: str = secrets.token_urlsafe(7)
        self._sessions: Dict[str, ClientSession] = {}
        self._revoked_device_ids: Set[str] = set()
        self._device_numbers: Dict[str, int] = {}
        self._next_device_num: int = 1
        self.allow_clicking: bool = False  # Whiteboard protection: OFF by default!

        self._air_drawing: bool = False
        self._tool: str = "pen"
        self._color: str = "#FF2A2A"
        self._width: float = 5.0
        # Multi-device active-mover arbitration (prevents idle phone drift when 2+ devices are connected!)
        self._active_mover_id: Optional[str] = None
        self._active_mover_ts: float = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, name="AirMouseServer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._loop and not self._loop.is_closed() and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)

    def reload_tls_cert(self) -> None:
        if self._ssl_ctx is not None and self.cert_path.exists() and self.key_path.exists():
            try:
                self._ssl_ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
            except Exception:
                pass

    def set_allow_clicking_sync(self, enabled: bool) -> None:
        self.allow_clicking = bool(enabled)
        self.allow_clicking_changed.emit(self.allow_clicking)
        self.broadcast_sync({"type": "sync_allow_clicking", "enabled": self.allow_clicking})

    def regenerate_qr_and_kick_all_sync(self) -> str:
        """Generate a fresh QR token and disconnect all existing devices (requiring new QR or PC approval)."""
        new_tok = secrets.token_urlsafe(7)
        self.session_token = new_tok
        self.token_changed.emit(new_tok)
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._kick_all_sessions("New QR generated — old session revoked"), self._loop)
        return new_tok

    def kick_client_sync(self, conn_id: str) -> None:
        """Remove one specific device and require PC approval if it tries to reconnect."""
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._kick_one_session(conn_id, revoke=True), self._loop)

    def approve_client_sync(self, conn_id: str) -> None:
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._set_client_approval(conn_id, True), self._loop)

    def deny_client_sync(self, conn_id: str) -> None:
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._set_client_approval(conn_id, False), self._loop)

    def broadcast_sync(self, payload: Dict[str, Any]) -> None:
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._broadcast(payload), self._loop)

    async def _broadcast(self, payload: Dict[str, Any], only_approved: bool = True) -> None:
        if not self._sessions:
            return
        text = json.dumps(payload)
        for sess in list(self._sessions.values()):
            if only_approved and not sess.approved:
                continue
            try:
                await sess.ws.send_str(text)
            except Exception:
                pass

    async def _kick_all_sessions(self, reason: str) -> None:
        for sess in list(self._sessions.values()):
            if sess.device_id:
                self._revoked_device_ids.add(sess.device_id)
            try:
                await sess.ws.send_str(json.dumps({"type": "kicked", "reason": reason}))
                await sess.ws.close(code=4001, message=b"Revoked")
            except Exception:
                pass
        self._emit_clients_snapshot()

    async def _kick_one_session(self, conn_id: str, revoke: bool = True) -> None:
        sess = self._sessions.get(conn_id)
        if not sess:
            return
        if revoke and sess.device_id:
            self._revoked_device_ids.add(sess.device_id)
        try:
            await sess.ws.send_str(json.dumps({"type": "kicked", "reason": "Removed by PC — approval required to reconnect"}))
            await sess.ws.close(code=4001, message=b"Removed")
        except Exception:
            pass
        self._emit_clients_snapshot()

    def _assign_device_number(self, device_id: str, conn_id: str) -> int:
        key = device_id or conn_id
        if key in self._device_numbers:
            return self._device_numbers[key]
        num = self._next_device_num
        self._next_device_num += 1
        self._device_numbers[key] = num
        return num

    async def _set_client_approval(self, conn_id: str, accept: bool) -> None:
        sess = self._sessions.get(conn_id)
        self.approval_cleared.emit(conn_id)
        if not sess:
            return
        if accept:
            sess.approved = True
            if sess.device_id:
                self._revoked_device_ids.discard(sess.device_id)
            await sess.ws.send_str(json.dumps({
                "type": "approved",
                "deviceNumber": sess.device_num,
                "allowClicking": self.allow_clicking,
            }))
            self._push_profile_to_session(sess)
            self.stroke_queue.append(("indicator_show", None))
            self.activity_event.emit(f"Allowed #{sess.device_num} {sess.device_name}")
            self._emit_clients_snapshot()
        else:
            try:
                await sess.ws.send_str(json.dumps({"type": "denied", "reason": "Connection denied by PC"}))
                await sess.ws.close(code=4003, message=b"Denied")
            except Exception:
                pass
            self.activity_event.emit(f"Denied #{sess.device_num} {sess.device_name}")
            self._emit_clients_snapshot()

    def _push_profile_to_session(self, sess: ClientSession) -> None:
        prof = self.profiles.get_profile(sess.device_id, fallback_key=sess.fingerprint)
        if prof and self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(
                sess.ws.send_str(json.dumps({"type": "profile_data", "profile": prof})),
                self._loop,
            )

    def _emit_clients_snapshot(self) -> None:
        all_sessions = sorted(
            (s for s in self._sessions.values() if s.device_num > 0),
            key=lambda x: (0 if not x.approved else 1, x.device_num),
        )
        items = [
            {
                "conn_id": s.conn_id,
                "device_num": s.device_num,
                "device_name": s.device_name,
                "label": f"#{s.device_num} · {s.device_name} · {s.peer_ip}",
                "peer_ip": s.peer_ip,
                "approved": s.approved,
            }
            for s in all_sessions
        ]
        self.clients_list_changed.emit(items)
        approved = [s for s in all_sessions if s.approved]
        if approved:
            nums = ", ".join(f"#{s.device_num}" for s in approved)
            self.client_changed.emit(len(approved), f"Active: {nums} ({approved[-1].device_name})")
        else:
            pending_cnt = sum(1 for s in all_sessions if not s.approved)
            if pending_cnt > 0:
                self.client_changed.emit(0, f"{pending_cnt} device(s) waiting for Allow")
            else:
                self.client_changed.emit(0, "Disconnected")

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as exc:
            self.server_error.emit(str(exc))
        finally:
            try:
                self._loop.close()
            except Exception:
                pass

    async def _serve(self) -> None:
        self._stop_event = asyncio.Event()

        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/index.html", self._handle_index)
        app.router.add_get("/styles.css", self._handle_static("styles.css", "text/css"))
        app.router.add_get("/app.js", self._handle_static("app.js", "application/javascript"))
        app.router.add_get("/manifest.json", self._handle_static("manifest.json", "application/manifest+json"))
        app.router.add_get("/icon-192.png", self._handle_icon("icon-192.png"))
        app.router.add_get("/icon-512.png", self._handle_icon("icon-512.png"))
        app.router.add_get("/cert", self._handle_ca_download)
        app.router.add_get("/install-cert", self._handle_ios_profile)
        app.router.add_get("/trust", self._handle_trust_page)
        app.router.add_get("/health", self._handle_health)
        app.router.add_get("/ws", self._handle_ws)

        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(str(self.cert_path), str(self.key_path))
        self._ssl_ctx = ssl_ctx

        https_runner = web.AppRunner(app, access_log=None)
        await https_runner.setup()

        bound_https = self.https_port
        for port_try in (self.https_port, 8444, 8445, 9443):
            try:
                https_site = web.TCPSite(https_runner, "0.0.0.0", port_try, ssl_context=ssl_ctx, backlog=64)
                await https_site.start()
                bound_https = port_try
                break
            except OSError:
                continue
        else:
            raise OSError(f"Could not bind HTTPS port ({self.https_port}).")
        self.https_port = bound_https

        http_app = web.Application()
        http_app.router.add_get("/cert", self._handle_ca_download)
        http_app.router.add_get("/install-cert", self._handle_ios_profile)
        http_app.router.add_get("/trust", self._handle_trust_page)
        http_app.router.add_get("/{tail:.*}", self._handle_http_redirect)
        http_runner = web.AppRunner(http_app, access_log=None)
        await http_runner.setup()
        bound_http = 0
        for port_try in (self.http_port, 8081, 8082):
            try:
                http_site = web.TCPSite(http_runner, "0.0.0.0", port_try, backlog=32)
                await http_site.start()
                bound_http = port_try
                break
            except OSError:
                continue
        self.http_port = bound_http

        self.server_started.emit(self.https_port, self.http_port)

        await self._stop_event.wait()

        await self._broadcast({"type": "server_shutdown"}, only_approved=False)
        for sess in list(self._sessions.values()):
            try:
                await sess.ws.close(code=1001, message=b"Server stopped")
            except Exception:
                pass
        self._sessions.clear()
        await https_runner.cleanup()
        await http_runner.cleanup()

    async def _handle_http_redirect(self, request: web.Request) -> web.StreamResponse:
        host = request.host.split(":")[0]
        raise web.HTTPFound(location=f"https://{host}:{self.https_port}/?token={self.session_token}")

    async def _handle_trust_page(self, request: web.Request) -> web.Response:
        host = request.host.split(":")[0]
        https_url = f"https://{host}:{self.https_port}/?token={self.session_token}"
        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Air Mouse — Trust Local HTTPS</title>
<style>
  body{{background:#08080A;color:#F5F5F7;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;margin:0;padding:24px;max-width:480px;margin:auto;line-height:1.5;}}
  h1{{font-family:ui-monospace,Consolas,monospace;letter-spacing:2px;font-size:18px;margin-bottom:6px;}}
  p{{color:#9A9AA8;font-size:13px;}}
  .card{{background:#121216;border:1px solid #262630;border-radius:18px;padding:18px;margin:16px 0;}}
  .btn{{display:block;text-align:center;text-decoration:none;background:#D71921;color:#FFF;font-weight:700;padding:13px;border-radius:12px;margin:10px 0;font-family:ui-monospace,Consolas,monospace;letter-spacing:1px;font-size:13px;}}
  .btn.sec{{background:#F5F5F7;color:#08080A;}}
  ol{{padding-left:18px;font-size:13px;color:#D2D2DC;}}
  li{{margin-bottom:6px;}}
</style>
</head>
<body>
  <h1>AIR MOUSE · TRUST HTTPS</h1>
  <p>Install the local Air Mouse certificate once to remove the browser's "Not Secure" warning permanently.</p>
  <div class="card">
    <strong>iPhone / iPad (Safari)</strong>
    <a class="btn" href="/install-cert">1. INSTALL iPHONE TRUST PROFILE</a>
    <ol>
      <li>Tap <b>Allow</b> on the profile download popup.</li>
      <li>Open <b>Settings → General → VPN &amp; Device Management → Air Mouse Local HTTPS Trust → Install</b>.</li>
      <li>Open <b>Settings → General → About → Certificate Trust Settings</b> and turn ON <b>Air Mouse Local Root CA</b>.</li>
    </ol>
  </div>
  <div class="card">
    <strong>Android (Chrome)</strong>
    <a class="btn" href="/cert">1. DOWNLOAD ANDROID CA CERT</a>
    <ol>
      <li>Open <b>Settings → Security &amp; privacy → Encryption &amp; credentials → Install a certificate → CA certificate</b>.</li>
      <li>Select the downloaded <b>AirMouse-Root-CA.crt</b> file.</li>
    </ol>
  </div>
  <a class="btn sec" href="{https_url}">OPEN AIR MOUSE REMOTE →</a>
</body>
</html>"""
        return web.Response(text=html, content_type="text/html")

    async def _handle_ios_profile(self, request: web.Request) -> web.Response:
        if not self.ca_cert_path.exists():
            return web.Response(status=404, text="Root CA not found")
        profile = build_ios_mobileconfig(self.ca_cert_path)
        return web.Response(
            body=profile,
            headers={
                "Content-Type": "application/x-apple-aspen-config",
                "Content-Disposition": 'attachment; filename="AirMouse-Trust.mobileconfig"',
            },
        )

    async def _handle_ca_download(self, request: web.Request) -> web.Response:
        target = self.ca_cert_path if self.ca_cert_path.exists() else self.cert_path
        return web.Response(
            body=target.read_bytes(),
            headers={
                "Content-Type": "application/x-x509-ca-cert",
                "Content-Disposition": 'attachment; filename="AirMouse-Root-CA.crt"',
            },
        )

    async def _handle_index(self, request: web.Request) -> web.Response:
        path = self.web_dir / "index.html"
        return web.Response(
            text=path.read_text(encoding="utf-8"),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    def _handle_static(self, filename: str, content_type: str):
        async def handler(request: web.Request) -> web.Response:
            path = self.web_dir / filename
            return web.Response(
                text=path.read_text(encoding="utf-8"),
                content_type=content_type,
                headers={"Cache-Control": "no-store"},
            )
        return handler

    def _handle_icon(self, filename: str):
        async def handler(request: web.Request) -> web.Response:
            path = self.web_dir.parent / "assets" / filename
            if not path.exists():
                return web.Response(status=404)
            return web.Response(
                body=path.read_bytes(),
                content_type="image/png",
                headers={"Cache-Control": "public, max-age=86400"},
            )
        return handler

    async def _handle_health(self, request: web.Request) -> web.Response:
        w, h = self.mouse.get_primary_screen_size()
        approved_cnt = sum(1 for s in self._sessions.values() if s.approved)
        return web.json_response({"ok": True, "screen": {"w": w, "h": h}, "clients": approved_cnt})

    @staticmethod
    def _enable_tcp_nodelay(request: web.Request) -> None:
        try:
            transport = request.transport
            if transport is not None:
                sock = transport.get_extra_info("socket")
                if sock is not None:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        self._enable_tcp_nodelay(request)
        ws = web.WebSocketResponse(heartbeat=15.0, compress=False, max_msg_size=512 * 1024)
        await ws.prepare(request)

        peer_ip = request.remote or "Phone"
        token = request.query.get("token", "")
        conn_id = secrets.token_hex(6)
        token_valid = bool(token) and secrets.compare_digest(token, self.session_token)

        sess = ClientSession(
            conn_id=conn_id,
            device_num=0,
            ws=ws,
            peer_ip=peer_ip,
            device_name="Mobile",
            device_id="",
            fingerprint="",
            approved=False,  # Strict Allow-Only: NEVER moves or hovers until PC clicks ALLOW!
        )
        self._sessions[conn_id] = sess

        sw, sh = self.mouse.get_primary_screen_size()
        await ws.send_str(json.dumps({
            "type": "welcome",
            "screen": {"w": sw, "h": sh},
            "allowClicking": self.allow_clicking,
        }))

        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    if sess.approved:
                        self._dispatch_binary(sess.conn_id, msg.data)
                elif msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    await self._dispatch_json(sess, data, token_valid)
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._sessions.pop(conn_id, None)
            self.approval_cleared.emit(conn_id)
            if self._air_drawing:
                self._air_drawing = False
                self.stroke_queue.append(("air_end", None))
            self.stroke_queue.append(("text_commit", None))
            if not any(s.approved for s in self._sessions.values()):
                self.stroke_queue.append(("indicator_hide", None))
            self._emit_clients_snapshot()

        return ws

    def _dispatch_binary(self, conn_id: str, raw: bytes) -> None:
        if not raw:
            return
        op = raw[0]

        if op == OP_MOVE and len(raw) >= 10:
            dx, dy, flags = struct.unpack_from("<ffB", raw, 1)
            air_draw = bool(flags & 0x01)
            mag = math.hypot(dx, dy)
            now = time.monotonic()

            # Drop sub-pixel resting noise when not actively drawing
            if not air_draw and mag < 0.35:
                return

            # Multi-device arbitration: if another phone is actively steering/drawing,
            # ignore tiny resting drift from idle phones until they make a deliberate move!
            if self._active_mover_id and self._active_mover_id != conn_id:
                if (now - self._active_mover_ts) < 0.65 and not air_draw and mag < 4.0:
                    return
                if (now - self._active_mover_ts) < 0.65 and self._air_drawing and not air_draw:
                    return

            if air_draw or mag >= 1.8 or self._active_mover_id in (None, conn_id) or (now - self._active_mover_ts) >= 0.65:
                self._active_mover_id = conn_id
                self._active_mover_ts = now

            self._air_drawing = air_draw
            self.stroke_queue.append(("phone_move", (dx, dy, air_draw)))
            return

        if op == OP_SCROLL:
            if len(raw) >= 5:
                dy, dx = struct.unpack_from("<hh", raw, 1)
                if dy != 0:
                    self.mouse.scroll(dy)
                if dx != 0:
                    self.mouse.scroll_horizontal(dx)
            elif len(raw) >= 3:
                (dy,) = struct.unpack_from("<h", raw, 1)
                if dy != 0:
                    self.mouse.scroll(dy)
            return

    async def _dispatch_json(self, sess: ClientSession, data: Dict[str, Any], token_valid: bool) -> None:
        mtype = data.get("type")

        if mtype == "ping":
            await sess.ws.send_str(json.dumps({"type": "pong", "t": data.get("t", 0)}))
            return

        if mtype == "hello":
            sess.device_name = str(data.get("device") or "Mobile")[:42]
            sess.device_id = str(data.get("deviceId") or "")[:64]
            sess.fingerprint = str(data.get("fingerprint") or "")[:64]
            sess.device_num = self._assign_device_number(sess.device_id, sess.conn_id)

            # Strict security: ALWAYS require PC Allow click before any movement, hovering, or settings open!
            sess.approved = False
            await sess.ws.send_str(json.dumps({
                "type": "pending_approval",
                "deviceNumber": sess.device_num,
                "tokenValid": token_valid,
            }))
            self.approval_requested.emit(sess.conn_id, f"#{sess.device_num} · {sess.device_name}", sess.peer_ip)
            self.activity_event.emit(f"Waiting Allow: #{sess.device_num} {sess.device_name}")
            self._emit_clients_snapshot()
            return

        if mtype == "client_quit":
            # Phone chose Quit: forget/revoke this device so reconnecting requires PC Accept again (PC server stays running!)
            if sess.device_id:
                self._revoked_device_ids.add(sess.device_id)
            sess.approved = False
            try:
                await sess.ws.send_str(json.dumps({"type": "client_quit_ack"}))
                await sess.ws.close(code=1000, message=b"Client quit")
            except Exception:
                pass
            self.activity_event.emit(f"Phone #{sess.device_num} ({sess.device_name}) quit & disconnected")
            self._emit_clients_snapshot()
            return

        # Block ALL control packets until approved by PC!
        if not sess.approved:
            return

        if mtype == "save_profile":
            settings = data.get("profile")
            if isinstance(settings, dict):
                key = sess.device_id or sess.fingerprint or sess.device_name
                self.profiles.save_profile(key, settings, fallback_key=sess.fingerprint or None)
                await sess.ws.send_str(json.dumps({"type": "profile_saved"}))
                self.activity_event.emit(f"Saved settings for {sess.device_name}")
            return

        if mtype == "set_allow_clicking":
            self.allow_clicking = bool(data.get("enabled", False))
            self.allow_clicking_changed.emit(self.allow_clicking)
            await self._broadcast({"type": "sync_allow_clicking", "enabled": self.allow_clicking})
            self.activity_event.emit("Allow Clicking: ON" if self.allow_clicking else "Whiteboard Only (Clicking OFF)")
            return

        if mtype == "tool_cfg":
            self._tool = str(data.get("tool", self._tool))
            self._color = str(data.get("color", self._color))
            self._width = float(data.get("width", self._width))
            self.stroke_queue.append(("tool_cfg", (self._tool, self._color, self._width)))
            return

        if mtype == "air_stroke_start":
            self._tool = str(data.get("tool", self._tool))
            self._color = str(data.get("color", self._color))
            self._width = float(data.get("width", self._width))
            self._air_drawing = True
            self.stroke_queue.append(("air_start_at_phone", (self._tool, self._color, self._width)))
            self.activity_event.emit(f"Drawing · {self._tool.upper()}")
            return

        if mtype == "air_stroke_end":
            self._air_drawing = False
            self.stroke_queue.append(("air_end", None))
            self.activity_event.emit("Pointer Hover")
            return

        if mtype == "text_begin":
            color = str(data.get("color", self._color))
            size = int(data.get("fontSize", 36))
            self.stroke_queue.append(("text_begin_at_phone", (color, size)))
            self.activity_event.emit("Typing on Screen")
            return

        if mtype == "text_update":
            txt = str(data.get("text", ""))[:800]
            color = data.get("color")
            size = int(data["fontSize"]) if "fontSize" in data else None
            self.stroke_queue.append(("text_update", (txt, color, size)))
            return

        if mtype == "text_move_mode":
            moving = bool(data.get("moving", False))
            self.stroke_queue.append(("text_move_mode", moving))
            self.activity_event.emit("Moving Text (Drag to position)" if moving else "Typing on Screen")
            return

        if mtype == "text_commit":
            self.stroke_queue.append(("text_commit", None))
            self.activity_event.emit("Text Placed on Screen")
            return

        if mtype == "text_cancel":
            self.stroke_queue.append(("text_cancel", None))
            return

        if mtype == "click":
            if not self.allow_clicking:
                self.activity_event.emit("Click blocked (Whiteboard Mode)")
                return
            btn = str(data.get("button", "left"))
            # Click atomically at the virtual phone pointer without disturbing the physical laptop mouse!
            self.stroke_queue.append(("phone_click", btn))
            if btn == "double":
                self.activity_event.emit("Double Click (at Phone Pointer)")
            elif btn == "right":
                self.activity_event.emit("Right Click (at Phone Pointer)")
            else:
                self.activity_event.emit("Left Click (at Phone Pointer)")
            return

        if mtype == "scroll":
            dy = int(data.get("delta", data.get("dy", 0)))
            dx = int(data.get("dx", 0))
            if dy != 0:
                self.mouse.scroll(dy)
            if dx != 0:
                self.mouse.scroll_horizontal(dx)
            return

        if mtype == "recenter":
            self.stroke_queue.append(("phone_recenter", None))
            self.activity_event.emit("Pointer Recentered")
            return

        if mtype == "slide":
            if not self.allow_clicking:
                self.activity_event.emit("Slides work when Allow Clicking is ON")
                return
            if data.get("dir", "next") == "prev":
                self.mouse.prev_slide()
                self.activity_event.emit("Previous Slide")
            else:
                self.mouse.next_slide()
                self.activity_event.emit("Next Slide")
            return

        if mtype == "undo":
            self.stroke_queue.append(("undo", None))
            self.activity_event.emit("Undo")
            return

        if mtype == "redo":
            self.stroke_queue.append(("redo", None))
            self.activity_event.emit("Redo")
            return

        if mtype == "clear":
            self.stroke_queue.append(("clear", None))
            self.activity_event.emit("Erased All")
            return

        if mtype == "backdrop":
            mode = str(data.get("mode", "transparent"))
            self.overlay_event.emit({"type": "backdrop", "mode": mode})
            self.activity_event.emit(f"Backdrop: {mode}")
            return

        if mtype == "quit_server":
            # Phones cannot stop the PC server; treat legacy quit_server as disconnecting only this phone.
            if sess.device_id:
                self._revoked_device_ids.add(sess.device_id)
            sess.approved = False
            try:
                await sess.ws.close(code=1000, message=b"Client quit")
            except Exception:
                pass
            self._emit_clients_snapshot()
            return
