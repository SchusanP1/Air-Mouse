# AirMouse — Control PC Mouse with Phone (iPhone & Android) via Gyro, Wi-Fi & Bluetooth

Turn any **iPhone** or **Android** phone into an ultra-low-latency wireless **Air Mouse, Touch Controller, Multi-Display Whiteboard, Laser Pointer, 2D Scroller, and Live Screen Keyboard** for Windows — over **Wi-Fi** or **Bluetooth (no Wi-Fi needed)**.

![Air Mouse Desktop Companion](assets/screenshots/desktop-companion.png)

![Air Mouse Mobile Remote UI](assets/screenshots/mobile-remote.png)

---

## One-Click Installation (Windows 10 / 11)

1. Download **[Air Mouse Setup.exe](https://github.com/SchusanP1/Air-Mouse/releases/latest/download/Air.Mouse.Setup.exe)** (or download `Air Mouse Setup.exe` directly from the repo files).
2. Double-click **`Air Mouse Setup.exe`** and click **`INSTALL AIR MOUSE`**.
   - Automatically extracts into `%LOCALAPPDATA%\Air Mouse` (no manual file copying).
   - Sets up an isolated Python 3.12 environment (`.venv`) and installs all dependencies automatically.
   - Generates a local HTTPS Root CA certificate for your LAN/Bluetooth IPs.
   - Creates Start Menu & Desktop shortcuts so you can search **`Air Mouse`** in Windows Start and pin it to your Taskbar.
   - **Never modifies your Windows Wi-Fi, Bluetooth, DNS, or network settings.**
3. To repair, update, or cleanly uninstall everything at any time, open **`Air Mouse Setup.exe`** and click **`UNINSTALL`**.

---

## Key Features

- **Ultra-Low-Latency Binary Streaming**: 10-byte binary WebSocket frames with `TCP_NODELAY`, backpressure protection, and 60 FPS batched transparent overlay rendering.
- **True Multi-Display & Mixed-DPI Support**: One native-DPI click-through overlay per monitor (works seamlessly across 2, 3, or more monitors, mixed 100%/125%/150% scaling, negative coordinates, and HDMI projector hotplug).
- **Whiteboard Protection (`ALLOW CLICKING: OFF/ON`)**:
  - When **`OFF`** (default), your phone controls an independent overlay pointer/pen/laser so apps behind the whiteboard (File Explorer, slides, browser) **cannot be accidentally clicked** — and moving your physical laptop mouse never moves the phone's red dot.
  - Toggle **`ALLOW CLICKING: ON`** anytime (from phone or PC) to click, double-click, right-click, scroll, and advance slides.
- **Fast 1:1 Direct Draw Pad + Portrait Gyro**:
  - Slide your finger on the lower pad for instant 1:1 whiteboard-speed drawing & cursor movement, or point your phone upright (camera ahead) with the gyroscope.
  - Supports **Pen, Marker, Highlighter, Keynote-style Tight Laser Pointer, Calligraphy Brush, and Spot Eraser**, plus **Undo / Redo / Erase All**.
- **Live Screen Keyboard (`⌨`)**: Position the pointer anywhere on any monitor, tap `⌨`, and type directly onto the screen in real time — removable cleanly with **Undo**.
- **Customizable Layout (`✎`) & One-Hand Mode (`1H`)**:
  - Drag and drop tiles to rearrange buttons or reorder sections, and shrink into a smooth GPU-accelerated draggable One-Hand thumb console.
- **Per-Phone Saved Profiles**: Each connected phone (e.g., iPhone and Android) automatically keeps its own sensitivity, gyro axes, tile layout, theme (**Nothing UI** / **iPhone Glass**), and one-hand settings across QR rescans and IP changes.
- **Fullscreen Mode (`⛶`)**: Auto-enters fullscreen on Android Chrome (and supports bar-free PWA *Add to Home Screen* on iOS & Android) to hide browser search bars.
- **2D Touch & Gyro Scroll + Full iPhone & Android Haptics**: Press & hold **Recenter** to scroll vertically and horizontally (side scroll) by swiping your finger OR tilting your phone, with tactile iPhone Taptic Engine & Android haptic feedback across the entire UI.
- **Session Security & Approval Gate**:
  - Click **`↻ GENERATE NEW QR (REVOKE OLD)`** to immediately invalidate old QR codes and disconnect devices.
  - Click **`✕ REMOVE`** on any connected phone — if it tries to reconnect, your PC prompts **`✓ ACCEPT` / `✕ DENY`** before allowing control.
  - Click **`⏻ QUIT & STOP SERVER`** (on PC or remotely from phone Settings) to close all sockets and unbind all ports immediately.

---

## Connecting via Bluetooth (No Wi-Fi Needed)

1. Pair your Android phone or iPhone with Windows via Bluetooth.
2. On your phone, turn ON **Bluetooth Tethering** (Android) or **Personal Hotspot** (iPhone).
3. Open **Air Mouse** on Windows → click the **`BLUETOOTH`** tab → select your phone → click **`⚡ CONNECT BLUETOOTH PAN`** → right-click your phone in the Bluetooth Network Devices window → **Connect using → Access point**.
4. Air Mouse automatically detects the Bluetooth IP, updates the local TLS cert, and displays your Bluetooth QR code.

## Removing Browser "Not Secure" Warning (One-Time)

Because mobile browsers require HTTPS for gyroscope access, Air Mouse runs a local HTTPS server with its own Local Root CA:
1. Click the **`FIX 'NOT SECURE'`** tab in the PC app and scan its QR code.
2. **iPhone**: Tap **Install iPhone Trust Profile → Allow** → *Settings → General → VPN & Device Management → Install*, then *Settings → General → About → Certificate Trust Settings → Air Mouse Local Root CA (ON)*.
3. **Android**: Download **`AirMouse-Root-CA.crt`** → *Settings → Security → Install a certificate → CA certificate*.

---

## Running from Source

```powershell
# Clone repository, then run Install Air Mouse.exe (or setup manually):
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
.\.venv\Scripts\python.exe -m pc_app.main
```
