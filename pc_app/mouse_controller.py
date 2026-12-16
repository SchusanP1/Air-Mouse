"""
Native Windows OS-level mouse and keyboard controller using Win32 SendInput.
Provides ultra-low-latency cursor movement, clicks, scroll, and presentation slide keys
with zero third-party input library overhead and full DPI awareness.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
from typing import Tuple

# Make process Per-Monitor DPI Aware v2 so screen coordinates match exact pixels
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32

# Win32 Constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_ESCAPE = 0x1B
VK_F5 = 0x74
VK_PRIOR = 0x21  # Page Up
VK_NEXT = 0x22   # Page Down

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MouseController:
    """Thread-safe Windows cursor & presentation controller with sub-pixel accumulation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.enabled: bool = True
        self.sensitivity: float = 1.0
        self._frac_x: float = 0.0
        self._frac_y: float = 0.0

    @staticmethod
    def get_primary_screen_size() -> Tuple[int, int]:
        return (
            user32.GetSystemMetrics(SM_CXSCREEN),
            user32.GetSystemMetrics(SM_CYSCREEN),
        )

    @staticmethod
    def get_virtual_screen_rect() -> Tuple[int, int, int, int]:
        return (
            user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )

    @staticmethod
    def get_cursor_pos() -> Tuple[int, int]:
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _send_input(self, *inputs: INPUT) -> None:
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def move_relative(self, dx: float, dy: float) -> Tuple[int, int]:
        """Move OS mouse cursor by relative floating-point pixels (sub-pixel accurate)."""
        if not self.enabled:
            return self.get_cursor_pos()

        with self._lock:
            self._frac_x += dx * self.sensitivity
            self._frac_y += dy * self.sensitivity
            ix = int(self._frac_x)
            iy = int(self._frac_y)
            self._frac_x -= ix
            self._frac_y -= iy

            if ix != 0 or iy != 0:
                inp = INPUT(
                    type=INPUT_MOUSE,
                    mi=MOUSEINPUT(
                        dx=ix,
                        dy=iy,
                        mouseData=0,
                        dwFlags=MOUSEEVENTF_MOVE,
                        time=0,
                        dwExtraInfo=0,
                    ),
                )
                self._send_input(inp)
        return self.get_cursor_pos()

    def move_absolute(self, x: int, y: int) -> Tuple[int, int]:
        """Move OS mouse cursor to exact screen pixel coordinates."""
        if not self.enabled:
            return self.get_cursor_pos()
        with self._lock:
            self._frac_x = 0.0
            self._frac_y = 0.0
            user32.SetCursorPos(int(x), int(y))
        return self.get_cursor_pos()

    def center_cursor(self) -> Tuple[int, int]:
        """Recenter cursor to the middle of the primary display."""
        w, h = self.get_primary_screen_size()
        return self.move_absolute(w // 2, h // 2)

    def left_click(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            down = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))
            up = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0))
            self._send_input(down, up)

    def double_click(self) -> None:
        self.left_click()
        self.left_click()

    def left_down(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            down = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))
            self._send_input(down)

    def left_up(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            up = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0))
            self._send_input(up)

    def right_click(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            down = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_RIGHTDOWN, 0, 0))
            up = INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_RIGHTUP, 0, 0))
            self._send_input(down, up)

    def scroll(self, delta: int) -> None:
        """Scroll vertically. Positive = up, negative = down."""
        if not self.enabled or delta == 0:
            return
        with self._lock:
            wheel_data = ctypes.c_uint32(int(delta)).value
            inp = INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(0, 0, wheel_data, MOUSEEVENTF_WHEEL, 0, 0),
            )
            self._send_input(inp)

    def scroll_horizontal(self, delta: int) -> None:
        """Scroll horizontally (side scroll). Positive = right, negative = left."""
        if not self.enabled or delta == 0:
            return
        with self._lock:
            wheel_data = ctypes.c_uint32(int(delta)).value
            inp = INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(0, 0, wheel_data, MOUSEEVENTF_HWHEEL, 0, 0),
            )
            self._send_input(inp)

    def press_key(self, vk_code: int, extended: bool = False) -> None:
        if not self.enabled:
            return
        flags_down = KEYEVENTF_EXTENDEDKEY if extended else 0
        flags_up = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if extended else 0)
        with self._lock:
            down = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk_code, 0, flags_down, 0, 0))
            up = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk_code, 0, flags_up, 0, 0))
            self._send_input(down, up)

    def next_slide(self) -> None:
        self.press_key(VK_RIGHT, extended=True)

    def prev_slide(self) -> None:
        self.press_key(VK_LEFT, extended=True)
