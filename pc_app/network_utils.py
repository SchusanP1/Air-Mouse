"""
Network & Bluetooth PAN discovery + Proper Local Root CA & Leaf TLS Certificate
generator (Apple iOS 13+ compliant <= 397-day leaf cert + iOS .mobileconfig profile)
so iPhone Safari & Android Chrome can trust Air Mouse with zero "Not Secure" warnings.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import datetime
import io
import ipaddress
import json
import re
import socket
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import qrcode


@dataclass
class NetworkInterface:
    name: str
    ip: str
    kind: str  # "Wi-Fi", "Bluetooth PAN", "Hotspot", "Ethernet", "Virtual", "Other"
    priority: int


@dataclass
class PairedBluetoothDevice:
    name: str
    address: int
    connected: bool
    is_phone: bool


@dataclass
class BluetoothStatus:
    adapter_present: bool
    pan_connected: bool
    pan_ip: Optional[str]
    paired_phones: List[str]
    devices: List[PairedBluetoothDevice] = field(default_factory=list)


def _classify_adapter(name: str, ip: str) -> Tuple[str, int]:
    low = name.lower()
    if any(k in low for k in ("vethernet", "wsl", "docker", "vmware", "virtualbox", "hyper-v", "loopback", "tailscale", "zerotier")):
        return ("Virtual", 90)
    if "bluetooth" in low:
        return ("Bluetooth PAN", 8)
    if "local area connection*" in low or "wi-fi direct" in low or "hotspot" in low:
        return ("Hotspot", 10)
    if "wi-fi" in low or "wifi" in low or "wireless" in low or "wlan" in low:
        return ("Wi-Fi", 5)
    if "ethernet" in low or "lan" in low:
        return ("Ethernet", 20)
    if ip.startswith("172.20.10."):
        return ("iPhone Hotspot", 7)
    if ip.startswith("192.168.44."):
        return ("Bluetooth PAN", 8)
    if ip.startswith("192.168.137."):
        return ("PC Hotspot", 10)
    return ("Network", 30)


def get_primary_outbound_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def discover_network_interfaces() -> List[NetworkInterface]:
    """Discover active Windows IPv4 adapters (Wi-Fi, Bluetooth PAN, Hotspot, Ethernet)."""
    interfaces: List[NetworkInterface] = []
    seen_ips = set()

    try:
        out = subprocess.check_output(
            ["ipconfig"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        current_adapter = "Network"
        for line in out.splitlines():
            if line and not line[0].isspace() and line.strip().endswith(":"):
                header = line.strip().rstrip(":")
                for prefix in (
                    "Wireless LAN adapter ",
                    "Ethernet adapter ",
                    "Unknown adapter ",
                    "Tunnel adapter ",
                ):
                    if header.startswith(prefix):
                        header = header[len(prefix):]
                        break
                current_adapter = header
                continue

            m = re.search(r"IPv4 Address[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", line)
            if m:
                ip = m.group(1)
                if ip.startswith("127.") or ip.startswith("169.254.") or ip in seen_ips:
                    continue
                seen_ips.add(ip)
                kind, prio = _classify_adapter(current_adapter, ip)
                interfaces.append(NetworkInterface(name=current_adapter, ip=ip, kind=kind, priority=prio))
    except Exception:
        pass

    primary_ip = get_primary_outbound_ip()
    if primary_ip and not primary_ip.startswith("127.") and primary_ip not in seen_ips:
        kind, prio = _classify_adapter("Primary", primary_ip)
        interfaces.append(NetworkInterface(name="Primary Network", ip=primary_ip, kind=kind, priority=prio))
        seen_ips.add(primary_ip)

    for iface in interfaces:
        if iface.ip == primary_ip and iface.kind != "Virtual":
            iface.priority = min(iface.priority, 3)

    interfaces.sort(key=lambda x: (x.priority, x.name))

    if not interfaces:
        interfaces.append(NetworkInterface(name="Localhost", ip="127.0.0.1", kind="Local", priority=99))

    return interfaces


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [(f, wintypes.WORD) for f in ("wYear", "wMonth", "wDayOfWeek", "wDay", "wHour", "wMinute", "wSecond", "wMilliseconds")]


class _BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("fReturnAuthenticated", wintypes.BOOL),
        ("fReturnRemembered", wintypes.BOOL),
        ("fReturnUnknown", wintypes.BOOL),
        ("fReturnConnected", wintypes.BOOL),
        ("fIssueInquiry", wintypes.BOOL),
        ("cTimeoutMultiplier", ctypes.c_ubyte),
        ("hRadio", wintypes.HANDLE),
    ]


class _BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("Address", ctypes.c_uint64),
        ("ulClassofDevice", wintypes.ULONG),
        ("fConnected", wintypes.BOOL),
        ("fRemembered", wintypes.BOOL),
        ("fAuthenticated", wintypes.BOOL),
        ("stLastSeen", _SYSTEMTIME),
        ("stLastUsed", _SYSTEMTIME),
        ("szName", wintypes.WCHAR * 248),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(guid_str: str) -> _GUID:
    u = uuid.UUID(guid_str)
    b = u.bytes_le
    return _GUID.from_buffer_copy(b)


def list_paired_bluetooth_devices() -> List[PairedBluetoothDevice]:
    """Fast 1ms native Win32 enumeration of paired Bluetooth devices (phones sorted first)."""
    devices: List[PairedBluetoothDevice] = []
    try:
        bth = ctypes.windll.LoadLibrary("BluetoothAPIs.dll")
        bth.BluetoothFindFirstDevice.restype = wintypes.HANDLE
        bth.BluetoothFindFirstDevice.argtypes = [
            ctypes.POINTER(_BLUETOOTH_DEVICE_SEARCH_PARAMS),
            ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
        ]
        bth.BluetoothFindNextDevice.restype = wintypes.BOOL
        bth.BluetoothFindNextDevice.argtypes = [wintypes.HANDLE, ctypes.POINTER(_BLUETOOTH_DEVICE_INFO)]
        bth.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]

        params = _BLUETOOTH_DEVICE_SEARCH_PARAMS()
        params.dwSize = ctypes.sizeof(params)
        params.fReturnAuthenticated = True
        params.fReturnRemembered = True
        params.fReturnConnected = True
        params.fIssueInquiry = False

        info = _BLUETOOTH_DEVICE_INFO()
        info.dwSize = ctypes.sizeof(info)

        h = bth.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
        if h:
            try:
                while True:
                    major_class = (info.ulClassofDevice >> 8) & 0x1F
                    is_phone = major_class == 0x02  # Bluetooth Major Device Class: Phone
                    devices.append(
                        PairedBluetoothDevice(
                            name=info.szName.strip() or f"{info.Address:012X}",
                            address=int(info.Address),
                            connected=bool(info.fConnected),
                            is_phone=is_phone,
                        )
                    )
                    if not bth.BluetoothFindNextDevice(h, ctypes.byref(info)):
                        break
            finally:
                bth.BluetoothFindDeviceClose(h)
    except Exception:
        pass

    # Sort phones first, then connected devices
    devices.sort(key=lambda d: (0 if d.is_phone else 1, 0 if d.connected else 1, d.name.lower()))
    return devices


def inspect_bluetooth_pan() -> BluetoothStatus:
    """Fast native inspection of Windows Bluetooth PAN adapter IP + paired phones."""
    devices = list_paired_bluetooth_devices()
    paired_names = [d.name for d in devices if d.is_phone] or [d.name for d in devices]

    adapter_present = False
    pan_ip: Optional[str] = None

    try:
        out = subprocess.check_output(
            ["ipconfig"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        in_bt = False
        for line in out.splitlines():
            if line and not line[0].isspace() and line.strip().endswith(":"):
                in_bt = "bluetooth" in line.lower()
                if in_bt:
                    adapter_present = True
                continue
            if in_bt:
                m = re.search(r"IPv4 Address[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", line)
                if m:
                    ip = m.group(1)
                    if not ip.startswith("169.254.") and not ip.startswith("127."):
                        pan_ip = ip
                        break
    except Exception:
        pass

    return BluetoothStatus(
        adapter_present=adapter_present,
        pan_connected=bool(pan_ip),
        pan_ip=pan_ip,
        paired_phones=paired_names,
        devices=devices,
    )


def connect_bluetooth_pan_device(address: Optional[int] = None) -> str:
    """
    Enable PAN NAP service via native BluetoothAPIs.dll for the selected Android/iPhone
    AND open Windows 11's REAL 'Bluetooth Network Devices' PAN window (CLSID 28803F59...)
    which actually exposes 'Connect using -> Access point' on Windows 11!
    """
    enabled_service = False
    if address:
        try:
            bth = ctypes.windll.LoadLibrary("BluetoothAPIs.dll")
            info = _BLUETOOTH_DEVICE_INFO()
            info.dwSize = ctypes.sizeof(info)
            info.Address = ctypes.c_uint64(address)
            # PAN Network Access Point (NAP = 0x1116) & Group Ad-hoc Network (GN = 0x1117)
            for svc_uuid in ("00001116-0000-1000-8000-00805F9B34FB", "00001115-0000-1000-8000-00805F9B34FB"):
                guid = _make_guid(svc_uuid)
                res = bth.BluetoothSetServiceState(None, ctypes.byref(info), ctypes.byref(guid), 1)
                if res == 0:
                    enabled_service = True
        except Exception:
            pass

    # Open Windows 11's REAL "Bluetooth Network Devices" folder (does NOT redirect to Settings!)
    open_windows_bluetooth_pan_ui()
    if enabled_service:
        return "PAN service enabled — click Connect using → Access point in the Bluetooth Network window."
    return "Opened Bluetooth Network Devices — right-click your phone → Connect using → Access point."


def open_windows_bluetooth_pan_ui() -> None:
    """Open Windows 11's true 'Bluetooth Network Devices' (Join Personal Area Network) window."""
    try:
        # CLSID {28803F59-3A75-4058-995F-4EE5503B023C} = "Bluetooth Network Devices" (works on Win10 & Win11!)
        subprocess.Popen(
            ["explorer.exe", "shell:::{28803F59-3A75-4058-995F-4EE5503B023C}"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        try:
            subprocess.Popen(["cmd", "/c", "start", "ncpa.cpl"])
        except Exception:
            pass


def _ensure_local_root_ca(cert_dir: Path) -> Tuple[Path, Path, x509.Certificate, rsa.RSAPrivateKey]:
    """Create or load persistent Air Mouse Local Root CA (install once on phone for permanent trust)."""
    ca_cert_path = cert_dir / "AirMouse-Root-CA.crt"
    ca_key_path = cert_dir / "AirMouse-Root-CA.key"

    if ca_cert_path.exists() and ca_key_path.exists():
        try:
            ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
            ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
            return ca_cert_path, ca_key_path, ca_cert, ca_key
        except Exception:
            pass

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Air Mouse Local"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Air Mouse Local Root CA"),
        ]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    ski = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(ski, critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    ca_key_path.write_bytes(
        ca_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    return ca_cert_path, ca_key_path, ca_cert, ca_key


def ensure_self_signed_cert(cert_dir: Path, ips: List[str]) -> Tuple[Path, Path]:
    """
    Generate or reuse an Apple-iOS-compliant (<=397-day) server leaf certificate signed by
    our persistent Air Mouse Local Root CA, covering all active LAN & Bluetooth IPs.
    """
    cert_dir.mkdir(parents=True, exist_ok=True)
    ca_cert_path, _ca_key_path, ca_cert, ca_key = _ensure_local_root_ca(cert_dir)

    cert_path = cert_dir / "airmouse.crt"
    key_path = cert_dir / "airmouse.key"
    meta_path = cert_dir / "cert_ips.json"

    normalized_ips = sorted(set(ips + ["127.0.0.1"]))

    if cert_path.exists() and key_path.exists() and meta_path.exists():
        try:
            saved = json.loads(meta_path.read_text(encoding="utf-8"))
            if saved.get("ips") == normalized_ips and saved.get("ca_v2") is True:
                return cert_path, key_path
        except Exception:
            pass

    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Air Mouse Local"),
            x509.NameAttribute(NameOID.COMMON_NAME, normalized_ips[0] if normalized_ips else "localhost"),
        ]
    )

    san_entries = [x509.DNSName("localhost")]
    try:
        hostname = socket.gethostname()
        if hostname:
            san_entries.append(x509.DNSName(hostname))
            san_entries.append(x509.DNSName(f"{hostname}.local"))
    except Exception:
        pass

    for ip_str in normalized_ips:
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
        except ValueError:
            pass

    now = datetime.datetime.now(datetime.timezone.utc)
    # Apple iOS 13+ strictly requires trusted leaf TLS certificates to be <= 398 days!
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=395))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    key_path.write_bytes(
        leaf_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    # Full chain (leaf + CA) so browsers can verify immediately when CA is trusted
    full_chain = (
        leaf_cert.public_bytes(serialization.Encoding.PEM)
        + ca_cert.public_bytes(serialization.Encoding.PEM)
    )
    cert_path.write_bytes(full_chain)
    meta_path.write_text(json.dumps({"ips": normalized_ips, "ca_v2": True}, indent=2), encoding="utf-8")

    return cert_path, key_path


def build_ios_mobileconfig(ca_cert_path: Path) -> bytes:
    """Build an iOS .mobileconfig profile that installs Air Mouse Local Root CA in 1 tap."""
    ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
    der_b64 = base64.b64encode(ca_cert.public_bytes(serialization.Encoding.DER)).decode("ascii")
    payload_uuid = str(uuid.uuid4()).upper()
    profile_uuid = str(uuid.uuid4()).upper()

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>PayloadContent</key>
  <array>
    <dict>
      <key>PayloadCertificateFileName</key>
      <string>AirMouse-Root-CA.cer</string>
      <key>PayloadContent</key>
      <data>{der_b64}</data>
      <key>PayloadDescription</key>
      <string>Allows Safari on iPhone to trust the local Air Mouse PC server without "Not Secure" warnings.</string>
      <key>PayloadDisplayName</key>
      <string>Air Mouse Local Root CA</string>
      <key>PayloadIdentifier</key>
      <string>local.airmouse.rootca.{payload_uuid}</string>
      <key>PayloadType</key>
      <string>com.apple.security.root</string>
      <key>PayloadUUID</key>
      <string>{payload_uuid}</string>
      <key>PayloadVersion</key>
      <integer>1</integer>
    </dict>
  </array>
  <key>PayloadDescription</key>
  <string>Installs the local HTTPS trust certificate for Air Mouse on your local network only.</string>
  <key>PayloadDisplayName</key>
  <string>Air Mouse Local HTTPS Trust</string>
  <key>PayloadIdentifier</key>
  <string>local.airmouse.profile</string>
  <key>PayloadOrganization</key>
  <string>Air Mouse Local</string>
  <key>PayloadRemovalDisallowed</key>
  <false/>
  <key>PayloadType</key>
  <string>Configuration</string>
  <key>PayloadUUID</key>
  <string>{profile_uuid}</string>
  <key>PayloadVersion</key>
  <integer>1</integer>
</dict>
</plist>
"""
    return xml.encode("utf-8")


def generate_qr_png_bytes(url: str) -> bytes:
    """Generate a high-contrast crisp QR code PNG as bytes."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0A0A0C", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
