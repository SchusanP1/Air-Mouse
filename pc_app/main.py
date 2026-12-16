"""
Main application entrypoint for Air Mouse PC Companion.
Wires together:
  - Native Windows MouseController (used ONLY when Allow Clicking is ON)
  - Shared lock-free stroke queue + Multi-Display Overlay with independent Phone Pointer
  - Per-phone ProfileStore (profiles.json)
  - Session-token secured HTTPS/WSS server with QR Revocation & Accept-Only Approval
  - Minimalistic 2-column Nothing-UI Dashboard + system tray + full Quit lockdown
"""

from __future__ import annotations

from collections import deque
import ctypes
from pathlib import Path
import sys
import threading
from typing import Any, Deque, Dict, Tuple

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication

from .dashboard import DashboardWindow
from .mouse_controller import MouseController
from .network_utils import (
    BluetoothStatus,
    discover_network_interfaces,
    ensure_self_signed_cert,
    inspect_bluetooth_pan,
)
from .overlay import WhiteboardOverlay
from .profiles import ProfileStore
from .server import AirMouseServer


class _NetRefreshWorker(QObject):
    finished = pyqtSignal(list, object)

    def __init__(self) -> None:
        super().__init__()
        self._busy = False

    def trigger(self) -> None:
        if self._busy:
            return
        self._busy = True

        def _work() -> None:
            try:
                ifaces = discover_network_interfaces()
                bt = inspect_bluetooth_pan()
                self.finished.emit(ifaces, bt)
            finally:
                self._busy = False

        threading.Thread(target=_work, name="NetRefresh", daemon=True).start()


def main() -> int:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AirMouse.DesktopApp.1")
    except Exception:
        pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("Air Mouse")
    app.setQuitOnLastWindowClosed(False)

    base_dir = Path(__file__).resolve().parent.parent
    web_dir = base_dir / "web"
    cert_dir = base_dir / "certs"
    profiles = ProfileStore(base_dir / "profiles.json")

    interfaces = discover_network_interfaces()
    bt_initial = BluetoothStatus(False, False, None, [])
    known_ips = set(i.ip for i in interfaces)
    cert_path, key_path = ensure_self_signed_cert(cert_dir, list(known_ips))

    stroke_queue: Deque[Tuple[str, Any]] = deque()
    mouse = MouseController()
    overlay = WhiteboardOverlay(stroke_queue=stroke_queue, mouse=mouse)
    overlay.show()

    server = AirMouseServer(
        web_dir=web_dir,
        cert_path=cert_path,
        key_path=key_path,
        mouse=mouse,
        stroke_queue=stroke_queue,
        profiles=profiles,
        https_port=8443,
        http_port=8080,
    )

    dashboard = DashboardWindow()
    dashboard.set_session_token(server.session_token)
    dashboard.set_interfaces(interfaces, bt_initial)

    net_worker = _NetRefreshWorker()

    def on_networks_refreshed(fresh_ifaces, bt_status: BluetoothStatus) -> None:
        nonlocal known_ips
        all_ips = {i.ip for i in fresh_ifaces}
        if bt_status.pan_ip:
            all_ips.add(bt_status.pan_ip)
        if all_ips != known_ips:
            known_ips = all_ips
            ensure_self_signed_cert(cert_dir, list(all_ips))
            server.reload_tls_cert()
        dashboard.set_interfaces(fresh_ifaces, bt_status)

    net_worker.finished.connect(on_networks_refreshed)

    def handle_overlay_event(evt: Dict[str, Any]) -> None:
        overlay.ensure_screen_geometry()
        if evt.get("type") == "backdrop":
            mode = str(evt.get("mode", "transparent"))
            overlay.set_backdrop_mode(mode)
            dashboard.set_backdrop_external(mode)

    def clear_from_pc() -> None:
        overlay.clear_all()
        server.broadcast_sync({"type": "sync_clear"})
        dashboard.set_activity("Erased all drawings")

    def undo_from_pc() -> None:
        overlay.undo()
        server.broadcast_sync({"type": "sync_undo"})
        dashboard.set_activity("Undid last item")

    def backdrop_from_pc(mode: str) -> None:
        overlay.set_backdrop_mode(mode)
        server.broadcast_sync({"type": "sync_backdrop", "mode": mode})

    def on_allow_clicking_from_pc(enabled: bool) -> None:
        overlay.allow_clicking = enabled
        server.set_allow_clicking_sync(enabled)

    def on_allow_clicking_from_server(enabled: bool) -> None:
        overlay.allow_clicking = enabled
        dashboard.set_allow_clicking_external(enabled)

    def on_sensitivity_change(val: float) -> None:
        mouse.sensitivity = val
        overlay.sensitivity = val

    def on_regenerate_qr() -> None:
        server.regenerate_qr_and_kick_all_sync()
        dashboard.set_activity("Generated new QR — old sessions revoked")

    shutting_down = {"flag": False}

    def shutdown_all() -> None:
        if shutting_down["flag"]:
            return
        shutting_down["flag"] = True
        dashboard.set_activity("Stopping server and closing all ports...")
        mouse.enabled = False
        server.stop()
        overlay.close()
        dashboard._force_quit = True
        dashboard._net_poll.stop()
        dashboard._tray.hide()
        dashboard.close()
        app.quit()

    server.server_started.connect(dashboard.set_ports)
    server.server_error.connect(lambda err: dashboard.set_activity(f"Server error: {err}"))
    server.client_changed.connect(dashboard.set_client_status)
    server.clients_list_changed.connect(dashboard.set_connected_devices)
    server.approval_requested.connect(dashboard.show_approval_request)
    server.approval_cleared.connect(dashboard.clear_approval_request)
    server.token_changed.connect(dashboard.set_session_token)
    server.allow_clicking_changed.connect(on_allow_clicking_from_server)
    server.overlay_event.connect(handle_overlay_event)
    server.activity_event.connect(dashboard.set_activity)
    server.remote_quit_requested.connect(shutdown_all)

    dashboard.request_refresh_networks.connect(net_worker.trigger)
    dashboard.request_clear_overlay.connect(clear_from_pc)
    dashboard.request_undo_overlay.connect(undo_from_pc)
    dashboard.request_toggle_overlay.connect(overlay.set_overlay_enabled)
    dashboard.request_toggle_allow_clicking.connect(on_allow_clicking_from_pc)
    dashboard.request_toggle_tool_cursor.connect(overlay.set_tool_cursor_enabled)
    dashboard.request_sensitivity_change.connect(on_sensitivity_change)
    dashboard.request_backdrop_change.connect(backdrop_from_pc)
    dashboard.request_regenerate_qr.connect(on_regenerate_qr)
    dashboard.request_kick_client.connect(server.kick_client_sync)
    dashboard.request_approve_client.connect(server.approve_client_sync)
    dashboard.request_deny_client.connect(server.deny_client_sync)
    dashboard.request_quit.connect(shutdown_all)

    server.start()
    dashboard.show()
    net_worker.trigger()

    rc = app.exec()
    server.stop()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
