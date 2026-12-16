"""
Minimalistic 2-Column Nothing-UI Desktop Dashboard for Air Mouse.
Fixes:
  - Spacious 2-column layout so the QR code NEVER overlaps or hides behind the URL!
  - Dedicated WI-FI | BLUETOOTH (NO WI-FI) | TRUST HTTPS tabs
  - Live Bluetooth PAN detection + 1-click "OPEN BLUETOOTH PAN" button + auto-polling
  - 1-tap "TRUST HTTPS" QR code to remove browser "Not Secure" warning permanently
  - Unified Tool Cursor toggle + prominent QUIT & STOP SERVER lockdown button
"""

from __future__ import annotations

from typing import List, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .network_utils import (
    BluetoothStatus,
    NetworkInterface,
    connect_bluetooth_pan_device,
    generate_qr_png_bytes,
)

NOTHING_QSS = """
QMainWindow, QWidget#Root {
    background-color: #09090B;
    color: #F4F4F6;
    font-family: "Segoe UI", "Inter", sans-serif;
}
QFrame#Card {
    background-color: #121216;
    border: 1px solid #25252C;
    border-radius: 18px;
}
QFrame#QrFrame {
    background-color: #FFFFFF;
    border-radius: 14px;
}
QLabel#BrandTitle {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 3px;
    color: #FFFFFF;
}
QLabel#BrandSub {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 10px;
    letter-spacing: 2px;
    color: #7E7E8C;
}
QLabel#SectionTag {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.6px;
    color: #8A8A98;
}
QLabel#UrlLabel {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 12px;
    font-weight: 600;
    color: #FFFFFF;
    background-color: #191920;
    border: 1px solid #2C2C36;
    border-radius: 10px;
    padding: 8px 10px;
}
QLabel#HintLabel {
    font-size: 11px;
    color: #9A9AA8;
}
QComboBox {
    background-color: #191920;
    color: #F4F4F6;
    border: 1px solid #2D2D38;
    border-radius: 10px;
    padding: 7px 10px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 11.5px;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #16161C;
    color: #F4F4F6;
    border: 1px solid #2D2D38;
    selection-background-color: #D71921;
    selection-color: #FFFFFF;
}
QPushButton {
    background-color: #1B1B22;
    color: #F4F4F6;
    border: 1px solid #2C2C36;
    border-radius: 11px;
    padding: 8px 12px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.9px;
}
QPushButton:hover {
    background-color: #252530;
    border-color: #40404E;
}
QPushButton:pressed {
    background-color: #141419;
}
QPushButton#PrimaryBtn {
    background-color: #D71921;
    border-color: #D71921;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #EE242D;
}
QPushButton#ToggleOn {
    background-color: #F4F4F6;
    color: #09090B;
    border-color: #F4F4F6;
}
QPushButton#ToggleOff {
    background-color: #18181F;
    color: #8A8A98;
    border-color: #282832;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #272732;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #D71921;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #FFFFFF;
    border: 2px solid #09090B;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
}
"""


def _make_app_icon() -> QIcon:
    from pathlib import Path
    ico_path = Path(__file__).resolve().parent.parent / "assets" / "AirMouse.ico"
    if ico_path.exists():
        return QIcon(str(ico_path))
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#09090B"))
    p.setPen(QColor("#2A2A34"))
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#D71921"))
    p.drawEllipse(22, 22, 20, 20)
    p.setBrush(QColor("#FFFFFF"))
    for (x, y) in [(30, 10), (30, 50), (10, 30), (50, 30)]:
        p.drawEllipse(x, y, 4, 4)
    p.end()
    return QIcon(pix)


class DashboardWindow(QMainWindow):
    """Spacious 2-column PC companion window with Wi-Fi, Bluetooth PAN, and HTTPS Trust."""

    request_refresh_networks = pyqtSignal()
    request_clear_overlay = pyqtSignal()
    request_undo_overlay = pyqtSignal()
    request_toggle_overlay = pyqtSignal(bool)
    request_toggle_allow_clicking = pyqtSignal(bool)
    request_toggle_tool_cursor = pyqtSignal(bool)
    request_sensitivity_change = pyqtSignal(float)
    request_backdrop_change = pyqtSignal(str)
    request_regenerate_qr = pyqtSignal()
    request_kick_client = pyqtSignal(str)
    request_approve_client = pyqtSignal(str)
    request_deny_client = pyqtSignal(str)
    request_quit = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AIR MOUSE — PC Companion")
        self.setMinimumSize(850, 610)
        self.resize(860, 625)
        self.setStyleSheet(NOTHING_QSS)

        self._icon = _make_app_icon()
        self.setWindowIcon(self._icon)

        self._interfaces: List[NetworkInterface] = []
        self._bt_status = BluetoothStatus(False, False, None, [])
        self._https_port: int = 8443
        self._http_port: int = 8080
        self._session_token: str = ""
        self._pending_queue: List[tuple] = []  # list of (conn_id, device_label, peer_ip)
        self._pending_conn_id: Optional[str] = None
        self._overlay_on: bool = True
        self._allow_clicking: bool = False
        self._tool_cursor_on: bool = True
        self._backdrop_mode: str = "transparent"
        self._active_tab: str = "wifi"
        self._force_quit: bool = False

        self._build_ui()
        self._setup_tray()

        # Auto-poll for Bluetooth PAN / Wi-Fi IP changes every 3 seconds
        self._net_poll = QTimer(self)
        self._net_poll.setInterval(3000)
        self._net_poll.timeout.connect(self.request_refresh_networks.emit)
        self._net_poll.start()

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("Root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(14)

        # Top Header Bar
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        brand = QLabel("AIR MOUSE")
        brand.setObjectName("BrandTitle")
        sub = QLabel("GYRO AIR POINTER · UNIFIED PEN & LASER")
        sub.setObjectName("BrandSub")
        title_box.addWidget(brand)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        self._status_pill = QLabel("● WAITING FOR PHONE")
        self._status_pill.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700; "
            "letter-spacing: 1.2px; padding: 7px 14px; border-radius: 13px; "
            "background-color: #1A1A22; color: #9A9AA8; border: 1px solid #2A2A36;"
        )
        header.addWidget(self._status_pill)
        outer.addLayout(header)

        # Inline Device Approval Banner (shown ONLY when a removed/old-QR device requests access)
        self._approval_frame = QFrame()
        self._approval_frame.setStyleSheet(
            "QFrame { background-color: #261B0A; border: 1.5px solid #FFD60A; border-radius: 14px; }"
        )
        ap_l = QHBoxLayout(self._approval_frame)
        ap_l.setContentsMargins(14, 10, 14, 10)
        ap_l.setSpacing(10)
        self._approval_lbl = QLabel("⚠ Connection request")
        self._approval_lbl.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; font-weight: 700; color: #FFD60A; border: none;")
        ap_l.addWidget(self._approval_lbl, 1)

        acc_btn = QPushButton("✓ ALLOW")
        acc_btn.setStyleSheet("background-color: #30D158; color: #08080A; border: none; padding: 6px 14px;")
        acc_btn.clicked.connect(self._on_approve_clicked)
        ap_l.addWidget(acc_btn)

        deny_btn = QPushButton("✕ DENY")
        deny_btn.setObjectName("PrimaryBtn")
        deny_btn.setStyleSheet("padding: 6px 14px;")
        deny_btn.clicked.connect(self._on_deny_clicked)
        ap_l.addWidget(deny_btn)

        self._approval_frame.hide()
        outer.addWidget(self._approval_frame)

        # Main 2-Column Content Row
        cols = QHBoxLayout()
        cols.setSpacing(16)

        # ==================== LEFT COLUMN: CONNECTION & QR ====================
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_l = QVBoxLayout(left_card)
        left_l.setContentsMargins(18, 16, 18, 16)
        left_l.setSpacing(12)

        # Mode Tabs: WI-FI | BLUETOOTH | TRUST HTTPS
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_btns = {}
        for tid, tlabel in [("wifi", "WI-FI"), ("bt", "BLUETOOTH"), ("trust", "FIX 'NOT SECURE'")]:
            b = QPushButton(tlabel)
            b.clicked.connect(lambda _c=False, t=tid: self._select_tab(t))
            tab_row.addWidget(b)
            self._tab_btns[tid] = b
        left_l.addLayout(tab_row)

        # Stacked controls per tab (top portion)
        self._tab_stack = QStackedWidget()
        self._tab_stack.setMaximumHeight(112)

        # Page 0: Wi-Fi selector
        wifi_page = QWidget()
        wp_l = QVBoxLayout(wifi_page)
        wp_l.setContentsMargins(0, 2, 0, 0)
        wp_l.setSpacing(6)
        w_hdr = QHBoxLayout()
        w_tag = QLabel("ACTIVE NETWORK ADAPTER")
        w_tag.setObjectName("SectionTag")
        w_hdr.addWidget(w_tag)
        w_hdr.addStretch()
        refresh_btn = QPushButton("↻ REFRESH")
        refresh_btn.setStyleSheet("padding: 4px 8px; font-size: 9.5px; border-radius: 8px;")
        refresh_btn.clicked.connect(self.request_refresh_networks.emit)
        w_hdr.addWidget(refresh_btn)
        wp_l.addLayout(w_hdr)
        self._iface_combo = QComboBox()
        self._iface_combo.currentIndexChanged.connect(lambda _i: self._update_qr())
        wp_l.addWidget(self._iface_combo)
        self._tab_stack.addWidget(wifi_page)

        # Page 1: Bluetooth PAN panel (Android & iPhone without Wi-Fi)
        bt_page = QWidget()
        bp_l = QVBoxLayout(bt_page)
        bp_l.setContentsMargins(0, 2, 0, 0)
        bp_l.setSpacing(6)
        self._bt_badge = QLabel("● BLUETOOTH PAN: CHECKING...")
        self._bt_badge.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 10px; font-weight: 700; color: #FFD60A;"
        )
        bp_l.addWidget(self._bt_badge)

        self._bt_phone_combo = QComboBox()
        bp_l.addWidget(self._bt_phone_combo)

        bt_row = QHBoxLayout()
        bt_row.setSpacing(8)
        self._bt_open_btn = QPushButton("⚡ CONNECT BLUETOOTH PAN")
        self._bt_open_btn.setObjectName("PrimaryBtn")
        self._bt_open_btn.clicked.connect(self._on_connect_bt_pan)
        bt_row.addWidget(self._bt_open_btn, 1)
        bt_ref = QPushButton("↻ SCAN")
        bt_ref.clicked.connect(self.request_refresh_networks.emit)
        bt_row.addWidget(bt_ref)
        bp_l.addLayout(bt_row)
        self._tab_stack.addWidget(bt_page)

        # Page 2: Trust HTTPS instructions
        trust_page = QWidget()
        tp_l = QVBoxLayout(trust_page)
        tp_l.setContentsMargins(0, 2, 0, 0)
        tp_l.setSpacing(4)
        tp_tag = QLabel("REMOVE BROWSER 'NOT SECURE' WARNING (ONE-TIME)")
        tp_tag.setObjectName("SectionTag")
        tp_l.addWidget(tp_tag)
        tp_hint = QLabel(
            "Scan the QR code below on your phone to install the local Air Mouse Root CA.\n"
            "iPhone: Settings → VPN & Device Mgmt → Install, then About → Certificate Trust → ON."
        )
        tp_hint.setObjectName("HintLabel")
        tp_hint.setWordWrap(True)
        tp_l.addWidget(tp_hint)
        self._tab_stack.addWidget(trust_page)

        left_l.addWidget(self._tab_stack)

        # Dedicated Unobstructed QR Code Container (guaranteed separation from URL bar!)
        qr_holder = QHBoxLayout()
        qr_holder.addStretch()
        qr_frame = QFrame()
        qr_frame.setObjectName("QrFrame")
        qr_frame.setFixedSize(216, 216)
        qf_l = QVBoxLayout(qr_frame)
        qf_l.setContentsMargins(10, 10, 10, 10)
        self._qr_label = QLabel("Starting...")
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setWordWrap(True)
        self._qr_label.setStyleSheet("color: #111114; font-family: Consolas, monospace; font-size: 11px;")
        qf_l.addWidget(self._qr_label)
        qr_holder.addWidget(qr_frame)
        qr_holder.addStretch()
        left_l.addLayout(qr_holder)

        # URL Bar cleanly BELOW the QR Code
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        self._url_label = QLabel("https://...")
        self._url_label.setObjectName("UrlLabel")
        self._url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_row.addWidget(self._url_label, 1)

        copy_btn = QPushButton("COPY")
        copy_btn.setFixedWidth(58)
        copy_btn.clicked.connect(self._copy_url)
        url_row.addWidget(copy_btn)
        left_l.addLayout(url_row)

        # New QR / Revoke Old Session Button
        regen_btn = QPushButton("↻ GENERATE NEW QR (REVOKE OLD DEVICES)")
        regen_btn.setToolTip("Invalidates the previous QR code and disconnects all currently connected phones")
        regen_btn.clicked.connect(self.request_regenerate_qr.emit)
        left_l.addWidget(regen_btn)

        self._qr_footer_hint = QLabel(
            "Scan with iPhone/Android camera. Hold phone upright (camera ahead) to point."
        )
        self._qr_footer_hint.setObjectName("HintLabel")
        self._qr_footer_hint.setWordWrap(True)
        left_l.addWidget(self._qr_footer_hint)

        cols.addWidget(left_card, 11)

        # ==================== RIGHT COLUMN: DESKTOP CONTROLS ====================
        right_card = QFrame()
        right_card.setObjectName("Card")
        right_l = QVBoxLayout(right_card)
        right_l.setContentsMargins(18, 16, 18, 16)
        right_l.setSpacing(14)

        ctrl_tag = QLabel("DESKTOP CONTROLS")
        ctrl_tag.setObjectName("SectionTag")
        right_l.addWidget(ctrl_tag)

        # Toggle Buttons
        t_row1 = QHBoxLayout()
        t_row1.setSpacing(8)
        self._click_btn = QPushButton("ALLOW CLICKING: OFF")
        self._click_btn.setObjectName("ToggleOff")
        self._click_btn.setToolTip("OFF = Safe Whiteboard Mode (apps behind cannot be clicked). ON = Phone controls OS mouse.")
        self._click_btn.clicked.connect(self._toggle_allow_clicking)
        t_row1.addWidget(self._click_btn)

        self._overlay_btn = QPushButton("OVERLAY: ON")
        self._overlay_btn.setObjectName("ToggleOn")
        self._overlay_btn.clicked.connect(self._toggle_overlay)
        t_row1.addWidget(self._overlay_btn)
        right_l.addLayout(t_row1)

        self._cursor_btn = QPushButton("PHONE RED DOT POINTER: ON")
        self._cursor_btn.setObjectName("ToggleOn")
        self._cursor_btn.clicked.connect(self._toggle_tool_cursor)
        right_l.addWidget(self._cursor_btn)

        # Connected Devices Manager (Remove specific device -> requires PC accept to reconnect)
        dev_tag = QLabel("CONNECTED DEVICES (REMOVE = ACCEPT-ONLY RECONNECT)")
        dev_tag.setObjectName("SectionTag")
        right_l.addWidget(dev_tag)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(8)
        self._devices_combo = QComboBox()
        self._devices_combo.addItem("No phone connected", None)
        dev_row.addWidget(self._devices_combo, 1)

        self._kick_btn = QPushButton("✕ REMOVE")
        self._kick_btn.setFixedWidth(86)
        self._kick_btn.clicked.connect(self._on_kick_clicked)
        dev_row.addWidget(self._kick_btn)
        right_l.addLayout(dev_row)

        # Sensitivity slider
        sens_box = QVBoxLayout()
        sens_box.setSpacing(6)
        sens_row = QHBoxLayout()
        sens_lbl = QLabel("CURSOR SPEED")
        sens_lbl.setObjectName("SectionTag")
        self._sens_val = QLabel("1.0x")
        self._sens_val.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #FFFFFF;")
        sens_row.addWidget(sens_lbl)
        sens_row.addStretch()
        sens_row.addWidget(self._sens_val)
        sens_box.addLayout(sens_row)

        self._sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._sens_slider.setMinimum(4)
        self._sens_slider.setMaximum(25)
        self._sens_slider.setValue(10)
        self._sens_slider.valueChanged.connect(self._on_sens_changed)
        sens_box.addWidget(self._sens_slider)
        right_l.addLayout(sens_box)

        # Screen Backdrop
        bg_tag = QLabel("SCREEN BACKDROP")
        bg_tag.setObjectName("SectionTag")
        right_l.addWidget(bg_tag)

        bg_row = QHBoxLayout()
        bg_row.setSpacing(6)
        self._bg_buttons = {}
        for mode, label in [("transparent", "OVER APPS"), ("frosted_dark", "DARK"), ("whiteboard", "WHITE")]:
            b = QPushButton(label)
            b.clicked.connect(lambda _c=False, m=mode: self._select_backdrop(m))
            bg_row.addWidget(b)
            self._bg_buttons[mode] = b
        self._refresh_backdrop_styles()
        right_l.addLayout(bg_row)

        # Undo / Erase
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        undo_btn = QPushButton("UNDO")
        undo_btn.clicked.connect(self.request_undo_overlay.emit)
        act_row.addWidget(undo_btn)

        clear_btn = QPushButton("ERASE ALL")
        clear_btn.clicked.connect(self.request_clear_overlay.emit)
        act_row.addWidget(clear_btn)
        right_l.addLayout(act_row)

        right_l.addStretch()

        # Live Activity Status
        self._activity_lbl = QLabel("Ready — unified pen & laser overlay active")
        self._activity_lbl.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 10.5px; color: #8A8A98; "
            "background-color: #17171D; border: 1px solid #24242E; border-radius: 10px; padding: 8px 10px;"
        )
        right_l.addWidget(self._activity_lbl)

        # Bottom Power Row: Hide to Tray + Prominent QUIT & STOP SERVER
        foot = QHBoxLayout()
        foot.setSpacing(8)
        tray_btn = QPushButton("HIDE TO TRAY")
        tray_btn.clicked.connect(self.hide)
        foot.addWidget(tray_btn, 1)

        quit_btn = QPushButton("⏻ QUIT & STOP SERVER")
        quit_btn.setObjectName("PrimaryBtn")
        quit_btn.setToolTip("Stops the server, closes all ports, and exits so no one can connect via QR")
        quit_btn.clicked.connect(self._quit_app)
        foot.addWidget(quit_btn, 1)
        right_l.addLayout(foot)

        cols.addWidget(right_card, 10)
        outer.addLayout(cols, 1)

        self._select_tab("wifi")

    def _select_tab(self, tab: str) -> None:
        self._active_tab = tab
        idx_map = {"wifi": 0, "bt": 1, "trust": 2}
        self._tab_stack.setCurrentIndex(idx_map.get(tab, 0))
        for tid, btn in self._tab_btns.items():
            btn.setObjectName("ToggleOn" if tid == tab else "ToggleOff")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._update_qr()

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self._icon, self)
        self._tray.setToolTip("Air Mouse — Running")
        menu = QMenu()
        act_show = QAction("Open Air Mouse Dashboard", self)
        act_show.triggered.connect(self._restore_window)
        act_clear = QAction("Erase All Drawings", self)
        act_clear.triggered.connect(self.request_clear_overlay.emit)
        act_undo = QAction("Undo Last Stroke", self)
        act_undo.triggered.connect(self.request_undo_overlay.emit)
        act_quit = QAction("Quit & Stop Server", self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_undo)
        menu.addAction(act_clear)
        menu.addSeparator()
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_window()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._force_quit = True
        self._net_poll.stop()
        self._tray.hide()
        self.request_quit.emit()

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._tray.isVisible():
            event.ignore()
            self.hide()
            self._tray.showMessage(
                "Air Mouse Running",
                "Still running in System Tray. Click 'Quit & Stop Server' to shut down completely.",
                QSystemTrayIcon.MessageIcon.Information,
                2200,
            )
            return
        self._tray.hide()
        event.accept()

    def set_ports(self, https_port: int, http_port: int) -> None:
        self._https_port = https_port
        self._http_port = http_port
        self._update_qr()

    def set_session_token(self, token: str) -> None:
        self._session_token = token
        self._update_qr()

    def set_connected_devices(self, devices: list) -> None:
        self._devices_combo.blockSignals(True)
        self._devices_combo.clear()
        if devices:
            for item in devices:
                self._devices_combo.addItem(item["label"], item["conn_id"])
            self._kick_btn.setEnabled(True)
        else:
            self._devices_combo.addItem("No phone connected", None)
            self._kick_btn.setEnabled(False)
        self._devices_combo.blockSignals(False)

    def _refresh_approval_banner(self) -> None:
        if self._pending_queue:
            cid, label, peer_ip = self._pending_queue[0]
            self._pending_conn_id = cid
            extra = f" (+{len(self._pending_queue) - 1} waiting)" if len(self._pending_queue) > 1 else ""
            self._approval_lbl.setText(f"⚠ {label} ({peer_ip}) wants to connect{extra}")
            self._approval_frame.show()
        else:
            self._pending_conn_id = None
            self._approval_frame.hide()

    def show_approval_request(self, conn_id: str, device_name: str, peer_ip: str) -> None:
        self._pending_queue = [x for x in self._pending_queue if x[0] != conn_id]
        self._pending_queue.append((conn_id, device_name, peer_ip))
        self._refresh_approval_banner()
        self._restore_window()

    def clear_approval_request(self, conn_id: str) -> None:
        self._pending_queue = [x for x in self._pending_queue if x[0] != conn_id]
        self._refresh_approval_banner()

    def _on_approve_clicked(self) -> None:
        if self._pending_conn_id:
            self.request_approve_client.emit(self._pending_conn_id)

    def _on_deny_clicked(self) -> None:
        if self._pending_conn_id:
            self.request_deny_client.emit(self._pending_conn_id)

    def _on_kick_clicked(self) -> None:
        cid = self._devices_combo.currentData()
        if cid:
            self.request_kick_client.emit(str(cid))

    def set_interfaces(self, interfaces: List[NetworkInterface], bt_status: Optional[BluetoothStatus] = None) -> None:
        prev_ip = self.current_wifi_ip()
        self._interfaces = interfaces
        self._iface_combo.blockSignals(True)
        self._iface_combo.clear()
        selected_idx = 0
        for idx, iface in enumerate(interfaces):
            self._iface_combo.addItem(f"[{iface.kind}] {iface.ip} — {iface.name}", iface.ip)
            if prev_ip and iface.ip == prev_ip:
                selected_idx = idx
        self._iface_combo.setCurrentIndex(selected_idx)
        self._iface_combo.blockSignals(False)

        if bt_status is not None:
            self._bt_status = bt_status
            if bt_status.pan_ip:
                self._bt_badge.setText(f"● BLUETOOTH PAN CONNECTED · {bt_status.pan_ip}")
                self._bt_badge.setStyleSheet("font-family: Consolas, monospace; font-size: 10px; font-weight: 700; color: #30D158;")
            else:
                self._bt_badge.setText("● BLUETOOTH PAN: READY TO JOIN (NO WI-FI MODE)")
                self._bt_badge.setStyleSheet("font-family: Consolas, monospace; font-size: 10px; font-weight: 700; color: #FFD60A;")

            prev_addr = self._bt_phone_combo.currentData()
            self._bt_phone_combo.blockSignals(True)
            self._bt_phone_combo.clear()
            sel_bt = 0
            if bt_status.devices:
                for idx, dev in enumerate(bt_status.devices):
                    tag = "PHONE" if dev.is_phone else "BT"
                    dot = "●" if dev.connected else "○"
                    self._bt_phone_combo.addItem(f"{dot} [{tag}] {dev.name}", dev.address)
                    if prev_addr and dev.address == prev_addr:
                        sel_bt = idx
                self._bt_phone_combo.setCurrentIndex(sel_bt)
            else:
                self._bt_phone_combo.addItem("No paired Bluetooth phones found", None)
            self._bt_phone_combo.blockSignals(False)

        self._update_qr()

    def _on_connect_bt_pan(self) -> None:
        addr = self._bt_phone_combo.currentData()
        msg = connect_bluetooth_pan_device(addr)
        self.set_activity(msg)
        QTimer.singleShot(1800, self.request_refresh_networks.emit)

    def current_wifi_ip(self) -> Optional[str]:
        idx = self._iface_combo.currentIndex()
        if 0 <= idx < len(self._interfaces):
            return self._interfaces[idx].ip
        return None

    def _active_ip_for_tab(self) -> Optional[str]:
        if self._active_tab == "bt":
            if self._bt_status.pan_ip:
                return self._bt_status.pan_ip
            for iface in self._interfaces:
                if "bluetooth" in iface.kind.lower() or "bluetooth" in iface.name.lower():
                    return iface.ip
            return None
        return self.current_wifi_ip()

    def _update_qr(self) -> None:
        if self._active_tab == "bt":
            bt_ip = self._active_ip_for_tab()
            if not bt_ip:
                self._qr_label.setPixmap(QPixmap())
                self._qr_label.setText(
                    "ANDROID / iPHONE BLUETOOTH\n\n"
                    "1. On Phone: Turn ON\n"
                    "   Bluetooth Tethering\n"
                    "   (or iPhone Hotspot)\n\n"
                    "2. Click ⚡ CONNECT BLUETOOTH\n"
                    "   → Right-click Phone\n"
                    "   → Connect using\n"
                    "   → Access point"
                )
                self._url_label.setText("Waiting for Bluetooth PAN IP...")
                self._qr_footer_hint.setText(
                    "Once joined, your Bluetooth QR code appears here automatically — works with Wi-Fi OFF!"
                )
                return
            tok_q = f"?token={self._session_token}" if self._session_token else ""
            url = f"https://{bt_ip}:{self._https_port}/{tok_q}"
            self._qr_footer_hint.setText("Bluetooth PAN active! Scan to control PC over pure Bluetooth (Wi-Fi not needed).")
        elif self._active_tab == "trust":
            ip = self._bt_status.pan_ip or self.current_wifi_ip()
            if not ip:
                return
            port = self._http_port if self._http_port else 8080
            url = f"http://{ip}:{port}/trust"
            self._qr_footer_hint.setText("Scan to open the 1-tap Certificate Trust page & remove 'Not Secure' permanently.")
        else:
            ip = self.current_wifi_ip()
            if not ip:
                return
            tok_q = f"?token={self._session_token}" if self._session_token else ""
            url = f"https://{ip}:{self._https_port}/{tok_q}"
            self._qr_footer_hint.setText("Scan with phone camera. Click 'Generate New QR' anytime to revoke old sessions.")

        self._url_label.setText(url)
        try:
            png_bytes = generate_qr_png_bytes(url)
            pix = QPixmap()
            pix.loadFromData(png_bytes)
            self._qr_label.setPixmap(
                pix.scaled(194, 194, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        except Exception as exc:
            self._qr_label.setText(f"QR Error:\n{exc}")

    def _copy_url(self) -> None:
        QApplication.clipboard().setText(self._url_label.text())
        self.set_activity("URL copied to clipboard")

    def set_client_status(self, count: int, label: str) -> None:
        if count > 0:
            self._status_pill.setText(f"● LIVE ({count})")
            self._status_pill.setStyleSheet(
                "font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700; "
                "letter-spacing: 1.2px; padding: 7px 14px; border-radius: 13px; "
                "background-color: #2A0F12; color: #FF4D55; border: 1px solid #D71921;"
            )
            self._activity_lbl.setText(label)
        else:
            self._status_pill.setText("● WAITING FOR PHONE")
            self._status_pill.setStyleSheet(
                "font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700; "
                "letter-spacing: 1.2px; padding: 7px 14px; border-radius: 13px; "
                "background-color: #1A1A22; color: #9A9AA8; border: 1px solid #2A2A36;"
            )
            self._activity_lbl.setText("Scan QR code on your phone to connect")

    def set_activity(self, text: str) -> None:
        self._activity_lbl.setText(text)

    def _toggle_allow_clicking(self) -> None:
        self.set_allow_clicking_external(not self._allow_clicking)
        self.request_toggle_allow_clicking.emit(self._allow_clicking)

    def set_allow_clicking_external(self, enabled: bool) -> None:
        self._allow_clicking = bool(enabled)
        self._click_btn.setText("ALLOW CLICKING: ON" if self._allow_clicking else "ALLOW CLICKING: OFF")
        self._click_btn.setObjectName("ToggleOn" if self._allow_clicking else "ToggleOff")
        self._click_btn.style().unpolish(self._click_btn)
        self._click_btn.style().polish(self._click_btn)

    def _toggle_overlay(self) -> None:
        self._overlay_on = not self._overlay_on
        self._overlay_btn.setText("OVERLAY: ON" if self._overlay_on else "OVERLAY: OFF")
        self._overlay_btn.setObjectName("ToggleOn" if self._overlay_on else "ToggleOff")
        self._overlay_btn.style().unpolish(self._overlay_btn)
        self._overlay_btn.style().polish(self._overlay_btn)
        self.request_toggle_overlay.emit(self._overlay_on)

    def _toggle_tool_cursor(self) -> None:
        self._tool_cursor_on = not self._tool_cursor_on
        self._cursor_btn.setText("PHONE RED DOT POINTER: ON" if self._tool_cursor_on else "PHONE RED DOT POINTER: OFF")
        self._cursor_btn.setObjectName("ToggleOn" if self._tool_cursor_on else "ToggleOff")
        self._cursor_btn.style().unpolish(self._cursor_btn)
        self._cursor_btn.style().polish(self._cursor_btn)
        self.request_toggle_tool_cursor.emit(self._tool_cursor_on)

    def _on_sens_changed(self, value: int) -> None:
        mult = value / 10.0
        self._sens_val.setText(f"{mult:.1f}x")
        self.request_sensitivity_change.emit(mult)

    def _select_backdrop(self, mode: str) -> None:
        self._backdrop_mode = mode
        self._refresh_backdrop_styles()
        self.request_backdrop_change.emit(mode)

    def set_backdrop_external(self, mode: str) -> None:
        if mode in self._bg_buttons:
            self._backdrop_mode = mode
            self._refresh_backdrop_styles()

    def _refresh_backdrop_styles(self) -> None:
        for mode, btn in self._bg_buttons.items():
            btn.setObjectName("ToggleOn" if mode == self._backdrop_mode else "ToggleOff")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
