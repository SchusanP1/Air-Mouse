"""
Minimalistic 2-Column Nothing-UI Desktop Dashboard for Air Mouse.
Features:
  - Spacious non-overlapping 2-column layout (900x660)
  - Dedicated WI-FI | BLUETOOTH (NO WI-FI) | FIX 'NOT SECURE' tabs
  - Confirmation dialog before Generating New QR (prevents accidental disconnects!)
  - Scrollable Devices List right below "Generate New QR" showing ALL pending
    (with ✓ ALLOW / ✕ DENY) and connected (#1, #2... with ✕ REMOVE) phones!
  - Whiteboard Protection (ALLOW CLICKING: OFF/ON) + Quit & Stop Server lockdown
"""

from __future__ import annotations

from typing import Dict, List, Optional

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
    QMessageBox,
    QPushButton,
    QScrollArea,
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
QFrame#DeviceRow {
    background-color: #181820;
    border: 1px solid #2A2A36;
    border-radius: 11px;
}
QFrame#DeviceRowPending {
    background-color: #241B0B;
    border: 1px solid #FFD60A;
    border-radius: 11px;
}
QScrollArea#DevicesScroll {
    background-color: #0E0E13;
    border: 1px solid #24242E;
    border-radius: 12px;
}
QWidget#DevicesInner {
    background: transparent;
}
QScrollBar:vertical {
    background: #121218;
    width: 7px;
    border-radius: 3px;
}
QScrollBar::handle:vertical {
    background: #363646;
    border-radius: 3px;
    min-height: 20px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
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
    letter-spacing: 1.5px;
    color: #8A8A98;
}
QLabel#UrlLabel {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 11.5px;
    font-weight: 600;
    color: #FFFFFF;
    background-color: #191920;
    border: 1px solid #2C2C36;
    border-radius: 10px;
    padding: 7px 10px;
}
QLabel#HintLabel {
    font-size: 10.5px;
    color: #9A9AA8;
}
QComboBox {
    background-color: #191920;
    color: #F4F4F6;
    border: 1px solid #2D2D38;
    border-radius: 10px;
    padding: 6px 10px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 11px;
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
QPushButton#AllowBtn {
    background-color: #30D158;
    border-color: #30D158;
    color: #08080A;
    padding: 5px 8px;
    font-size: 9px;
    border-radius: 8px;
}
QPushButton#DenyBtn {
    background-color: #D71921;
    border-color: #D71921;
    color: #FFFFFF;
    padding: 5px 8px;
    font-size: 9px;
    border-radius: 8px;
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
QMessageBox {
    background-color: #121216;
    color: #F4F4F6;
}
QMessageBox QLabel {
    color: #F4F4F6;
    font-size: 12px;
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
    p.end()
    return QIcon(pix)


class DashboardWindow(QMainWindow):
    """Spacious 2-column PC companion window with scrollable Devices list below Generate New QR."""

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
        self.setMinimumSize(920, 700)
        self.resize(960, 735)
        self.setStyleSheet(NOTHING_QSS)

        self._icon = _make_app_icon()
        self.setWindowIcon(self._icon)

        self._interfaces: List[NetworkInterface] = []
        self._bt_status = BluetoothStatus(False, False, None, [])
        self._https_port: int = 8443
        self._http_port: int = 8080
        self._session_token: str = ""
        self._overlay_on: bool = True
        self._allow_clicking: bool = False
        self._tool_cursor_on: bool = True
        self._backdrop_mode: str = "transparent"
        self._active_tab: str = "wifi"
        self._force_quit: bool = False

        self._build_ui()
        self._setup_tray()

        self._net_poll = QTimer(self)
        self._net_poll.setInterval(3000)
        self._net_poll.timeout.connect(self.request_refresh_networks.emit)
        self._net_poll.start()

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("Root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(12)

        # Header Bar
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        brand = QLabel("AIR MOUSE")
        brand.setObjectName("BrandTitle")
        sub = QLabel("GYRO AIR POINTER · MULTI-DISPLAY WHITEBOARD")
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

        # Main 2-Column Content Row
        cols = QHBoxLayout()
        cols.setSpacing(14)

        # ==================== LEFT COLUMN: QR + GENERATE NEW QR + SCROLLABLE DEVICES LIST ====================
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_l = QVBoxLayout(left_card)
        left_l.setContentsMargins(16, 14, 16, 14)
        left_l.setSpacing(10)

        # Mode Tabs
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_btns = {}
        for tid, tlabel in [("wifi", "WI-FI"), ("bt", "BLUETOOTH"), ("trust", "FIX 'NOT SECURE'")]:
            b = QPushButton(tlabel)
            b.clicked.connect(lambda _c=False, t=tid: self._select_tab(t))
            tab_row.addWidget(b)
            self._tab_btns[tid] = b
        left_l.addLayout(tab_row)

        # Compact Tab Selector Area
        self._tab_stack = QStackedWidget()
        self._tab_stack.setMaximumHeight(96)

        wifi_page = QWidget()
        wp_l = QVBoxLayout(wifi_page)
        wp_l.setContentsMargins(0, 2, 0, 0)
        wp_l.setSpacing(5)
        w_hdr = QHBoxLayout()
        w_tag = QLabel("ACTIVE NETWORK ADAPTER")
        w_tag.setObjectName("SectionTag")
        w_hdr.addWidget(w_tag)
        w_hdr.addStretch()
        refresh_btn = QPushButton("↻ REFRESH")
        refresh_btn.setStyleSheet("padding: 3px 8px; font-size: 9px; border-radius: 7px;")
        refresh_btn.clicked.connect(self.request_refresh_networks.emit)
        w_hdr.addWidget(refresh_btn)
        wp_l.addLayout(w_hdr)
        self._iface_combo = QComboBox()
        self._iface_combo.currentIndexChanged.connect(lambda _i: self._update_qr())
        wp_l.addWidget(self._iface_combo)
        self._tab_stack.addWidget(wifi_page)

        bt_page = QWidget()
        bp_l = QVBoxLayout(bt_page)
        bp_l.setContentsMargins(0, 2, 0, 0)
        bp_l.setSpacing(5)
        self._bt_badge = QLabel("● BLUETOOTH PAN: CHECKING...")
        self._bt_badge.setStyleSheet("font-family: Consolas, monospace; font-size: 9.5px; font-weight: 700; color: #FFD60A;")
        bp_l.addWidget(self._bt_badge)
        self._bt_phone_combo = QComboBox()
        bp_l.addWidget(self._bt_phone_combo)
        bt_row = QHBoxLayout()
        bt_row.setSpacing(6)
        self._bt_open_btn = QPushButton("⚡ CONNECT BLUETOOTH PAN")
        self._bt_open_btn.setObjectName("PrimaryBtn")
        self._bt_open_btn.setStyleSheet("padding: 5px 10px; font-size: 9.5px;")
        self._bt_open_btn.clicked.connect(self._on_connect_bt_pan)
        bt_row.addWidget(self._bt_open_btn, 1)
        bt_ref = QPushButton("↻ SCAN")
        bt_ref.setStyleSheet("padding: 5px 10px; font-size: 9.5px;")
        bt_ref.clicked.connect(self.request_refresh_networks.emit)
        bt_row.addWidget(bt_ref)
        bp_l.addLayout(bt_row)
        self._tab_stack.addWidget(bt_page)

        trust_page = QWidget()
        tp_l = QVBoxLayout(trust_page)
        tp_l.setContentsMargins(0, 2, 0, 0)
        tp_l.setSpacing(4)
        tp_tag = QLabel("REMOVE 'NOT SECURE' WARNING (ONE-TIME)")
        tp_tag.setObjectName("SectionTag")
        tp_l.addWidget(tp_tag)
        tp_hint = QLabel(
            "Scan the QR below on your phone to install Air Mouse Local Root CA.\n"
            "iPhone: Settings → VPN & Device Mgmt → Install, then About → Certificate Trust → ON."
        )
        tp_hint.setObjectName("HintLabel")
        tp_hint.setWordWrap(True)
        tp_l.addWidget(tp_hint)
        self._tab_stack.addWidget(trust_page)
        left_l.addWidget(self._tab_stack)

        # Dedicated Unobstructed QR Code Container
        qr_holder = QHBoxLayout()
        qr_holder.addStretch()
        qr_frame = QFrame()
        qr_frame.setObjectName("QrFrame")
        qr_frame.setFixedSize(184, 184)
        qf_l = QVBoxLayout(qr_frame)
        qf_l.setContentsMargins(8, 8, 8, 8)
        self._qr_label = QLabel("Starting...")
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setWordWrap(True)
        self._qr_label.setStyleSheet("color: #111114; font-family: Consolas, monospace; font-size: 10px;")
        qf_l.addWidget(self._qr_label)
        qr_holder.addWidget(qr_frame)
        qr_holder.addStretch()
        left_l.addLayout(qr_holder)

        # URL Row
        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self._url_label = QLabel("https://...")
        self._url_label.setObjectName("UrlLabel")
        self._url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_row.addWidget(self._url_label, 1)
        copy_btn = QPushButton("COPY")
        copy_btn.setFixedWidth(56)
        copy_btn.clicked.connect(self._copy_url)
        url_row.addWidget(copy_btn)
        left_l.addLayout(url_row)

        # Generate New QR Button (with Confirmation Popup Dialog!)
        regen_btn = QPushButton("↻ GENERATE NEW QR (REVOKE OLD)")
        regen_btn.setToolTip("Asks confirmation, then creates a fresh QR code and disconnects old devices")
        regen_btn.clicked.connect(self._confirm_regenerate_qr)
        left_l.addWidget(regen_btn)

        # Scrollable Devices List RIGHT BELOW Generate New QR (Inline Accept/Decline + Horizontal Bar + Connected!)
        dev_hdr = QLabel("DEVICES")
        dev_hdr.setObjectName("SectionTag")
        left_l.addWidget(dev_hdr)

        self._devices_scroll = QScrollArea()
        self._devices_scroll.setObjectName("DevicesScroll")
        self._devices_scroll.setWidgetResizable(True)
        self._devices_scroll.setMinimumHeight(148)
        self._devices_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._devices_container = QWidget()
        self._devices_container.setObjectName("DevicesInner")
        self._devices_layout = QVBoxLayout(self._devices_container)
        self._devices_layout.setContentsMargins(8, 8, 8, 8)
        self._devices_layout.setSpacing(7)
        self._devices_layout.addStretch()
        self._devices_scroll.setWidget(self._devices_container)
        left_l.addWidget(self._devices_scroll, 1)

        cols.addWidget(left_card, 13)

        # ==================== RIGHT COLUMN: DESKTOP CONTROLS ====================
        right_card = QFrame()
        right_card.setObjectName("Card")
        right_l = QVBoxLayout(right_card)
        right_l.setContentsMargins(16, 14, 16, 14)
        right_l.setSpacing(13)

        ctrl_tag = QLabel("DESKTOP CONTROLS")
        ctrl_tag.setObjectName("SectionTag")
        right_l.addWidget(ctrl_tag)

        # Toggle Buttons
        t_row1 = QHBoxLayout()
        t_row1.setSpacing(8)
        self._click_btn = QPushButton("ALLOW CLICKING: OFF")
        self._click_btn.setObjectName("ToggleOff")
        self._click_btn.setToolTip("OFF = Safe Whiteboard Mode. ON = Phone controls OS mouse clicks.")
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

        # Sensitivity slider
        sens_box = QVBoxLayout()
        sens_box.setSpacing(6)
        sens_row = QHBoxLayout()
        sens_lbl = QLabel("POINTER SPEED")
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

        self._qr_footer_hint = QLabel(
            "New phones appear on the left under Generate New QR with inline ✓ ACCEPT / ✕ DECLINE controls."
        )
        self._qr_footer_hint.setObjectName("HintLabel")
        self._qr_footer_hint.setWordWrap(True)
        right_l.addWidget(self._qr_footer_hint)

        right_l.addStretch()

        self._activity_lbl = QLabel("Ready — multi-display whiteboard overlay active")
        self._activity_lbl.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 10.5px; color: #8A8A98; "
            "background-color: #17171D; border: 1px solid #24242E; border-radius: 10px; padding: 8px 10px;"
        )
        right_l.addWidget(self._activity_lbl)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        tray_btn = QPushButton("HIDE TO TRAY")
        tray_btn.clicked.connect(self.hide)
        foot.addWidget(tray_btn, 1)

        quit_btn = QPushButton("⏻ QUIT && STOP SERVER")
        quit_btn.setObjectName("PrimaryBtn")
        quit_btn.setToolTip("Stops the server, closes all ports, and exits so no one can connect via QR")
        quit_btn.clicked.connect(self._quit_app)
        foot.addWidget(quit_btn, 1)
        right_l.addLayout(foot)

        cols.addWidget(right_card, 10)
        outer.addLayout(cols, 1)

        self.set_connected_devices([])
        self._select_tab("wifi")

    def _confirm_regenerate_qr(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Generate New QR Code?")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Generate a brand-new QR code?")
        box.setInformativeText(
            "This will invalidate the current QR code and disconnect all currently connected phones."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.request_regenerate_qr.emit()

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
        act_undo = QAction("Undo Last Item", self)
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

    def set_connected_devices(self, devices: List[Dict]) -> None:
        """Render scrollable left-side list: CONNECT NEW DEVICE (above horizontal bar) + CONNECTED DEVICES (below)."""
        while self._devices_layout.count():
            item = self._devices_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        pending = [d for d in devices if not bool(d.get("approved", True))]
        connected = [d for d in devices if bool(d.get("approved", True))]

        if not pending and not connected:
            empty = QLabel("No connected devices — scan the QR code above.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #6E6E7C; font-family: Consolas, monospace; font-size: 10.5px; padding: 22px;")
            self._devices_layout.addWidget(empty)
            self._devices_layout.addStretch()
            return

        def _make_device_row(d: Dict, is_approved: bool) -> QFrame:
            cid = str(d.get("conn_id", ""))
            num = d.get("device_num", 0)
            name = d.get("device_name") or d.get("label", "Phone")
            ip = d.get("peer_ip", "")

            row = QFrame()
            row.setObjectName("DeviceRow" if is_approved else "DeviceRowPending")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(9, 7, 9, 7)
            rl.setSpacing(6)

            badge = QLabel(f"#{num}")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(28, 24)
            badge.setStyleSheet(
                "font-family: Consolas, monospace; font-size: 10px; font-weight: 700; border-radius: 7px; "
                + ("background: #D71921; color: #FFFFFF;" if is_approved else "background: #FFD60A; color: #08080A;")
            )
            rl.addWidget(badge)

            info_col = QVBoxLayout()
            info_col.setSpacing(1)
            short_name = name if len(name) <= 18 else (name[:17] + "…")
            lbl_name = QLabel(short_name)
            lbl_name.setToolTip(name)
            lbl_name.setStyleSheet("font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700; color: #FFFFFF;")
            lbl_sub = QLabel(f"{ip} · {'ACTIVE' if is_approved else 'PENDING'}")
            lbl_sub.setStyleSheet(
                "font-family: Consolas, monospace; font-size: 8.5px; color: "
                + ("#30D158;" if is_approved else "#FFD60A;")
            )
            info_col.addWidget(lbl_name)
            info_col.addWidget(lbl_sub)
            rl.addLayout(info_col, 1)

            if is_approved:
                rm_btn = QPushButton("✕ REMOVE")
                rm_btn.setObjectName("DenyBtn")
                rm_btn.clicked.connect(lambda _c=False, c=cid: self.request_kick_client.emit(c))
                rl.addWidget(rm_btn)
            else:
                allow_btn = QPushButton("✓ ACCEPT")
                allow_btn.setObjectName("AllowBtn")
                allow_btn.clicked.connect(lambda _c=False, c=cid: self.request_approve_client.emit(c))
                rl.addWidget(allow_btn)

                deny_btn = QPushButton("✕ DECLINE")
                deny_btn.setObjectName("DenyBtn")
                deny_btn.clicked.connect(lambda _c=False, c=cid: self.request_deny_client.emit(c))
                rl.addWidget(deny_btn)

            return row

        # --- TOP SECTION (when any new device arrives): CONNECT NEW DEVICE ---
        if pending:
            new_hdr = QLabel(f"CONNECT NEW DEVICE ({len(pending)})")
            new_hdr.setStyleSheet(
                "font-family: Consolas, monospace; font-size: 9.5px; font-weight: 700; "
                "letter-spacing: 1.4px; color: #FFD60A; padding: 2px 2px 1px;"
            )
            self._devices_layout.addWidget(new_hdr)
            for d in pending:
                self._devices_layout.addWidget(_make_device_row(d, False))

            # Crisp horizontal divider bar separating Connect New Device (above) & Connected Devices (below)
            hbar = QFrame()
            hbar.setFrameShape(QFrame.Shape.HLine)
            hbar.setFixedHeight(2)
            hbar.setStyleSheet("background-color: #2E2E3E; border: none; margin-top: 4px; margin-bottom: 4px;")
            self._devices_layout.addWidget(hbar)

        # --- BOTTOM SECTION: CONNECTED DEVICES ---
        conn_hdr = QLabel(f"CONNECTED DEVICES ({len(connected)})")
        conn_hdr.setStyleSheet(
            "font-family: Consolas, monospace; font-size: 9.5px; font-weight: 700; "
            "letter-spacing: 1.4px; color: #8A8A98; padding: 1px 2px;"
        )
        self._devices_layout.addWidget(conn_hdr)

        if connected:
            for d in connected:
                self._devices_layout.addWidget(_make_device_row(d, True))
        else:
            none_lbl = QLabel("No connected devices yet.")
            none_lbl.setStyleSheet("color: #6E6E7C; font-family: Consolas, monospace; font-size: 10px; padding: 4px 2px;")
            self._devices_layout.addWidget(none_lbl)

        self._devices_layout.addStretch()

    def show_approval_request(self, conn_id: str, device_name: str, peer_ip: str) -> None:
        # Never show an overlay/popup — pending device appears inline under Generate New QR.
        if not self.isVisible() or self.isMinimized():
            self._restore_window()

    def clear_approval_request(self, conn_id: str) -> None:
        pass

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
                self._bt_badge.setStyleSheet("font-family: Consolas, monospace; font-size: 9.5px; font-weight: 700; color: #30D158;")
            else:
                self._bt_badge.setText("● BLUETOOTH PAN: READY TO JOIN (NO WI-FI MODE)")
                self._bt_badge.setStyleSheet("font-family: Consolas, monospace; font-size: 9.5px; font-weight: 700; color: #FFD60A;")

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
                    "ANDROID / iPHONE BT\n\n"
                    "1. Turn ON Phone\n   Bluetooth Tethering\n"
                    "2. Click ⚡ CONNECT\n   → Connect using\n   → Access point"
                )
                self._url_label.setText("Waiting for Bluetooth PAN IP...")
                return
            tok_q = f"?token={self._session_token}" if self._session_token else ""
            url = f"https://{bt_ip}:{self._https_port}/{tok_q}"
        elif self._active_tab == "trust":
            ip = self._bt_status.pan_ip or self.current_wifi_ip()
            if not ip:
                return
            port = self._http_port if self._http_port else 8080
            url = f"http://{ip}:{port}/trust"
        else:
            ip = self.current_wifi_ip()
            if not ip:
                return
            tok_q = f"?token={self._session_token}" if self._session_token else ""
            url = f"https://{ip}:{self._https_port}/{tok_q}"

        self._url_label.setText(url)
        try:
            png_bytes = generate_qr_png_bytes(url)
            pix = QPixmap()
            pix.loadFromData(png_bytes)
            self._qr_label.setPixmap(
                pix.scaled(166, 166, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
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
            self._activity_lbl.setText(label if label != "Disconnected" else "Scan QR code on your phone to connect")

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
