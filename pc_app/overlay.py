"""
Multi-Display, Mixed-DPI, Click-Through Transparent Whiteboard & Text Overlay.
Key features:
  - Independent Virtual Phone Pointer (phone_x, phone_y): moves ONLY when the
    phone sensor/pad moves — moving your physical laptop mouse NEVER moves the red dot!
  - Whiteboard Protection (Allow Clicking OFF by default): phone draws & points
    purely on the overlay without touching or clicking apps behind the whiteboard.
  - When Allow Clicking is ON, syncs the real OS cursor via QCursor.setPos cleanly.
  - One native-DPI transparent ScreenOverlayWindow per connected monitor (supports
    mixed 100%/125%/150% DPI, negative coordinates, and dynamic monitor hotplug).
  - Unified chronological history (Strokes + TextItems) so Undo removes text or strokes!
"""

from __future__ import annotations

from collections import deque
import ctypes
from dataclasses import dataclass, field
import math
import time
from typing import Any, Deque, Dict, List, Optional, Tuple, Union

from PyQt6.QtCore import QObject, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QScreen,
)
from PyQt6.QtWidgets import QWidget

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080


@dataclass
class StrokePoint:
    x: float
    y: float
    t: float = 0.0
    width_scale: float = 1.0


@dataclass
class Stroke:
    tool: str
    color: str
    width: float
    points: List[StrokePoint] = field(default_factory=list)


@dataclass
class TextItem:
    x: float
    y: float
    text: str
    color: str
    font_size: int = 36


@dataclass
class LaserSegment:
    x1: float
    y1: float
    x2: float
    y2: float
    color: str
    created_at: float


CanvasItem = Union[Stroke, TextItem]


class ScreenOverlayWindow(QWidget):
    """Click-through transparent overlay window bound to a single QScreen."""

    def __init__(self, screen: QScreen, controller: "MultiScreenOverlay") -> None:
        super().__init__(None)
        self._screen = screen
        self._ctrl = controller

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._geo = QRect()
        self._dpr = 1.0
        self._canvas_img = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        self.sync_geometry()

    def sync_geometry(self) -> bool:
        geo = self._screen.geometry()
        dpr = self._screen.devicePixelRatio()
        if geo == self._geo and abs(dpr - self._dpr) < 0.01:
            return False
        self._geo = geo
        self._dpr = dpr
        self.setGeometry(geo)
        self._canvas_img = QImage(
            max(1, int(round(geo.width() * dpr))),
            max(1, int(round(geo.height() * dpr))),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        self._canvas_img.setDevicePixelRatio(dpr)
        self._canvas_img.fill(Qt.GlobalColor.transparent)
        return True

    @property
    def screen_geo(self) -> QRect:
        return self._geo

    def contains_global(self, x: float, y: float, margin: float = 48.0) -> bool:
        g = self._geo
        return (g.x() - margin) <= x <= (g.x() + g.width() + margin) and (g.y() - margin) <= y <= (g.y() + g.height() + margin)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_win32_clickthrough()

    def _apply_win32_clickthrough(self) -> None:
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        except Exception:
            pass

    def clear_buffer(self) -> None:
        self._canvas_img.fill(Qt.GlobalColor.transparent)

    def rebuild_buffer(self, items: List[CanvasItem], active_stroke: Optional[Stroke]) -> None:
        self._canvas_img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self._canvas_img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        ox, oy = float(self._geo.x()), float(self._geo.y())
        for item in items:
            if isinstance(item, Stroke):
                self._draw_full_stroke(painter, item, ox, oy)
            elif isinstance(item, TextItem):
                self._draw_text_item(painter, item, ox, oy, show_caret=False)
        if active_stroke is not None:
            self._draw_full_stroke(painter, active_stroke, ox, oy)
        painter.end()

    def draw_dot(self, stroke: Stroke, pt: StrokePoint) -> None:
        if not self.contains_global(pt.x, pt.y, margin=max(32.0, stroke.width * 3.0)):
            return
        ox, oy = float(self._geo.x()), float(self._geo.y())
        painter = QPainter(self._canvas_img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._configure_stroke_pen(painter, stroke)
        painter.drawPoint(QPointF(pt.x - ox, pt.y - oy))
        painter.end()

    def draw_latest_segment(self, stroke: Stroke) -> bool:
        pts = stroke.points
        n = len(pts)
        if n < 2:
            return False
        margin = max(36.0, stroke.width * 3.5)
        if not (self.contains_global(pts[-1].x, pts[-1].y, margin) or self.contains_global(pts[-2].x, pts[-2].y, margin)):
            return False

        ox, oy = float(self._geo.x()), float(self._geo.y())
        painter = QPainter(self._canvas_img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if stroke.tool == "calligraphy":
            p1, p2 = pts[-2], pts[-1]
            avg_w = stroke.width * 1.25 * (p1.width_scale + p2.width_scale) * 0.5
            self._configure_stroke_pen(painter, stroke, width_override=avg_w)
            painter.drawLine(QPointF(p1.x - ox, p1.y - oy), QPointF(p2.x - ox, p2.y - oy))
            painter.end()
            return True

        self._configure_stroke_pen(painter, stroke)
        if n == 2:
            painter.drawLine(QPointF(pts[0].x - ox, pts[0].y - oy), QPointF(pts[1].x - ox, pts[1].y - oy))
        else:
            p0, p1, p2 = pts[-3], pts[-2], pts[-1]
            mid1 = QPointF((p0.x + p1.x) * 0.5 - ox, (p0.y + p1.y) * 0.5 - oy)
            mid2 = QPointF((p1.x + p2.x) * 0.5 - ox, (p1.y + p2.y) * 0.5 - oy)
            path = QPainterPath(mid1)
            path.quadTo(QPointF(p1.x - ox, p1.y - oy), mid2)
            painter.drawPath(path)
        painter.end()
        return True

    @staticmethod
    def _configure_stroke_pen(painter: QPainter, stroke: Stroke, width_override: Optional[float] = None) -> None:
        w = width_override if width_override is not None else stroke.width
        if stroke.tool == "eraser":
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            pen = QPen(QColor(0, 0, 0, 255), max(18.0, w * 3.0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            return

        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        col = QColor(stroke.color)
        if stroke.tool == "highlighter":
            col.setAlpha(95)
            pen = QPen(col, max(16.0, w * 2.8), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        elif stroke.tool == "marker":
            col.setAlpha(235)
            pen = QPen(col, max(8.0, w * 1.65), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        elif stroke.tool == "calligraphy":
            col.setAlpha(255)
            pen = QPen(col, max(3.0, w * 1.25), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        else:
            col.setAlpha(255)
            pen = QPen(col, max(2.5, w), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

    def _draw_full_stroke(self, painter: QPainter, stroke: Stroke, ox: float, oy: float) -> None:
        pts = stroke.points
        if not pts:
            return
        if len(pts) == 1:
            self._configure_stroke_pen(painter, stroke)
            painter.drawPoint(QPointF(pts[0].x - ox, pts[0].y - oy))
            return

        if stroke.tool == "calligraphy":
            for i in range(1, len(pts)):
                p1, p2 = pts[i - 1], pts[i]
                avg_w = stroke.width * 1.25 * (p1.width_scale + p2.width_scale) * 0.5
                self._configure_stroke_pen(painter, stroke, width_override=avg_w)
                painter.drawLine(QPointF(p1.x - ox, p1.y - oy), QPointF(p2.x - ox, p2.y - oy))
            return

        self._configure_stroke_pen(painter, stroke)
        path = QPainterPath(QPointF(pts[0].x - ox, pts[0].y - oy))
        if len(pts) == 2:
            path.lineTo(QPointF(pts[1].x - ox, pts[1].y - oy))
        else:
            for i in range(1, len(pts) - 1):
                mid = QPointF((pts[i].x + pts[i + 1].x) * 0.5 - ox, (pts[i].y + pts[i + 1].y) * 0.5 - oy)
                path.quadTo(QPointF(pts[i].x - ox, pts[i].y - oy), mid)
            path.lineTo(QPointF(pts[-1].x - ox, pts[-1].y - oy))
        painter.drawPath(path)

    @staticmethod
    def _draw_text_item(
        painter: QPainter,
        item: TextItem,
        ox: float,
        oy: float,
        show_caret: bool = False,
        moving_box: bool = False,
    ) -> None:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        font = QFont("Segoe UI", max(14, int(item.font_size)), QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetricsF(font)
        line_h = fm.height() * 1.18

        lines = item.text.split("\n")
        lx = item.x - ox
        ly = item.y - oy

        # Subtle floating guide + MOVE badge directly above the text while moving it
        if moving_box:
            max_w = max((fm.horizontalAdvance(ln) for ln in lines), default=80.0)
            box_w = max(90.0, max_w + 20.0)
            box_h = max(fm.height() + 12.0, len(lines) * line_h + 10.0)
            top_y = ly - fm.ascent() * 0.65 - 6.0
            painter.setPen(QPen(QColor(255, 214, 10, 220), 1.8, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(15, 15, 20, 75))
            painter.drawRoundedRect(int(lx - 10), int(top_y), int(box_w), int(box_h), 10, 10)

            badge_font = QFont("Consolas", 9, QFont.Weight.Bold)
            painter.setFont(badge_font)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 214, 10, 235))
            painter.drawRoundedRect(int(lx - 10), int(top_y - 22), 92, 18, 6, 6)
            painter.setPen(QColor(10, 10, 14))
            painter.drawText(QPointF(lx - 4, top_y - 9), "✥ MOVE TEXT")
            painter.setFont(font)

        col = QColor(item.color)
        is_dark_ink = (col.red() * 0.299 + col.green() * 0.587 + col.blue() * 0.114) < 60
        shadow_col = QColor(255, 255, 255, 200) if is_dark_ink else QColor(0, 0, 0, 195)

        for idx, line in enumerate(lines):
            y_base = ly + fm.ascent() * 0.4 + idx * line_h
            painter.setPen(shadow_col)
            for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5), (1.5, 2.0)):
                painter.drawText(QPointF(lx + dx, y_base + dy), line)
            painter.setPen(col)
            painter.drawText(QPointF(lx, y_base), line)

        if show_caret and not moving_box:
            last_line = lines[-1] if lines else ""
            caret_x = lx + fm.horizontalAdvance(last_line) + 3.0
            caret_top = ly - fm.ascent() * 0.6 + (len(lines) - 1) * line_h
            caret_bot = caret_top + fm.height() * 0.92
            if int(time.monotonic() * 2.2) % 2 == 0:
                painter.setPen(QPen(col, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(caret_x, caret_top), QPointF(caret_x, caret_bot))

    def paintEvent(self, event) -> None:
        if not self._ctrl.overlay_enabled:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        mode = self._ctrl.backdrop_mode
        if mode == "frosted_dark":
            painter.fillRect(self.rect(), QColor(12, 12, 15, 220))
        elif mode == "whiteboard":
            painter.fillRect(self.rect(), QColor(248, 248, 250, 242))

        painter.drawImage(0, 0, self._canvas_img)

        ox, oy = float(self._geo.x()), float(self._geo.y())

        active_text = self._ctrl.active_text
        if active_text is not None and self.contains_global(active_text.x, active_text.y, margin=700.0):
            self._draw_text_item(
                painter,
                active_text,
                ox,
                oy,
                show_caret=True,
                moving_box=self._ctrl.text_moving,
            )

        segs = self._ctrl.laser_segments
        if segs:
            now = time.monotonic()
            ttl = 0.65
            for seg in segs:
                if not (self.contains_global(seg.x1, seg.y1, 24.0) or self.contains_global(seg.x2, seg.y2, 24.0)):
                    continue
                life = max(0.0, 1.0 - (now - seg.created_at) / ttl)
                c_outer = QColor(seg.color)
                c_outer.setAlpha(int(120 * life * life))
                painter.setPen(QPen(c_outer, 7.5 * life + 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(seg.x1 - ox, seg.y1 - oy), QPointF(seg.x2 - ox, seg.y2 - oy))
                c_core = QColor(255, 255, 255, int(235 * life))
                painter.setPen(QPen(c_core, 2.8 * life + 0.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(seg.x1 - ox, seg.y1 - oy), QPointF(seg.x2 - ox, seg.y2 - oy))

        if self._ctrl.indicator_visible and self._ctrl.tool_cursor_enabled:
            gx, gy = self._ctrl.indicator_pos
            if self.contains_global(gx, gy, margin=32.0):
                self._draw_unified_cursor(painter, QPointF(gx - ox, gy - oy))

        painter.end()

    def _draw_unified_cursor(self, painter: QPainter, pos: QPointF) -> None:
        tool = self._ctrl.indicator_tool
        col = QColor(self._ctrl.indicator_color)
        drawing = self._ctrl.indicator_drawing
        size = self._ctrl.indicator_size

        if tool == "laser":
            r_outer = 11.0 if drawing else 8.5
            grad = QRadialGradient(pos, r_outer)
            grad.setColorAt(0.0, QColor(255, 255, 255, 255))
            grad.setColorAt(0.38, QColor(col.red(), col.green(), col.blue(), 220))
            grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawEllipse(pos, r_outer, r_outer)
            return

        if tool == "eraser":
            r = max(11.0, size * 1.45)
            painter.setPen(QPen(QColor(255, 255, 255, 230), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(255, 255, 255, 45 if drawing else 20))
            painter.drawEllipse(pos, r, r)
            return

        if tool == "highlighter":
            r = max(9.0, size * 1.15)
            painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 220), 2.0))
            painter.setBrush(QColor(col.red(), col.green(), col.blue(), 110 if drawing else 55))
            painter.drawEllipse(pos, r, r)
            return

        r = max(4.5, min(12.0, size * (0.85 if tool == "marker" else 0.65)))
        painter.setPen(QPen(QColor(0, 0, 0, 175), 3.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(pos, r + 1.0, r + 1.0)

        painter.setPen(QPen(col, 2.0))
        painter.setBrush(QColor(col.red(), col.green(), col.blue(), 230 if drawing else 110))
        painter.drawEllipse(pos, r, r)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(pos, 1.8, 1.8)


class MultiScreenOverlay(QObject):
    """
    Manages one native-DPI ScreenOverlayWindow per connected monitor PLUS an
    independent virtual Phone Pointer that NEVER follows physical laptop mouse moves.
    """

    def __init__(self, stroke_queue: Optional[Deque[Tuple[str, Any]]] = None, mouse: Any = None) -> None:
        super().__init__()
        self._stroke_queue: Deque[Tuple[str, Any]] = stroke_queue if stroke_queue is not None else deque()
        self._mouse = mouse
        self._windows: Dict[QScreen, ScreenOverlayWindow] = {}

        self._items: List[CanvasItem] = []
        self._redo_stack: List[CanvasItem] = []
        self._active_stroke: Optional[Stroke] = None
        self.active_text: Optional[TextItem] = None
        self.text_moving: bool = False
        self._smooth_x: float = 0.0
        self._smooth_y: float = 0.0

        self.laser_segments: List[LaserSegment] = []
        self._laser_last_pt: Optional[Tuple[float, float]] = None

        self.overlay_enabled: bool = True
        self.tool_cursor_enabled: bool = True
        self.backdrop_mode: str = "transparent"
        self.sensitivity: float = 1.0
        self.allow_clicking: bool = False  # Whiteboard protection: OFF by default!

        # Independent virtual Phone Pointer (moves ONLY via phone sensor/pad!)
        self.indicator_visible: bool = False
        self.indicator_pos: Tuple[float, float] = (960.0, 540.0)
        self.indicator_color: str = "#FF2A2A"
        self.indicator_size: float = 5.0
        self.indicator_tool: str = "pen"
        self.indicator_drawing: bool = False

        # Physical mouse / laptop trackpad priority tracking (overrides phone OS cursor seamlessly!)
        self._last_os_cursor_pos: Tuple[int, int] = (0, 0)
        self._phys_mouse_override_until: float = 0.0
        try:
            p0 = QCursor.pos()
            self._last_os_cursor_pos = (p0.x(), p0.y())
        except Exception:
            pass

        self._dirty_screens: set[ScreenOverlayWindow] = set()
        self._last_cursor_screen: Optional[ScreenOverlayWindow] = None

        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_screen_added)
            app.screenRemoved.connect(self._on_screen_removed)
            for s in QGuiApplication.screens():
                self._add_screen(s)
            primary = QGuiApplication.primaryScreen()
            if primary:
                g = primary.geometry()
                self.indicator_pos = (g.x() + g.width() * 0.5, g.y() + g.height() * 0.5)

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(16)
        self._frame_timer.timeout.connect(self._on_frame_tick)
        self._frame_timer.start()

    @property
    def _strokes(self) -> List[CanvasItem]:
        return self._items

    def _add_screen(self, screen: QScreen) -> None:
        if screen in self._windows:
            return
        win = ScreenOverlayWindow(screen, self)
        win.rebuild_buffer(self._items, self._active_stroke)
        self._windows[screen] = win
        if self.overlay_enabled:
            win.show()

    def _on_screen_added(self, screen: QScreen) -> None:
        self._add_screen(screen)

    def _on_screen_removed(self, screen: QScreen) -> None:
        win = self._windows.pop(screen, None)
        if win is not None:
            self._dirty_screens.discard(win)
            if self._last_cursor_screen is win:
                self._last_cursor_screen = None
            win.close()
            win.deleteLater()

    def show(self) -> None:
        for win in self._windows.values():
            win.show()

    def close(self) -> None:
        self._frame_timer.stop()
        for win in list(self._windows.values()):
            win.close()
        self._windows.clear()

    def ensure_screen_geometry(self) -> None:
        for win in self._windows.values():
            if win.sync_geometry():
                win.rebuild_buffer(self._items, self._active_stroke)
                self._dirty_screens.add(win)

    def _clamp_to_virtual_screens(self, x: float, y: float) -> Tuple[float, float]:
        """Clamp virtual phone pointer cleanly onto the nearest connected monitor."""
        geos = [w.screen_geo for w in self._windows.values()]
        if not geos:
            return x, y
        # Fast path: inside any monitor
        for g in geos:
            if g.left() <= x <= g.right() and g.top() <= y <= g.bottom():
                return x, y
        # Otherwise snap to closest point on any monitor so pointer never gets lost in dead zones
        best_x, best_y = x, y
        best_dist = float("inf")
        for g in geos:
            cx = max(float(g.left()), min(float(g.right()), x))
            cy = max(float(g.top()), min(float(g.bottom()), y))
            d = (x - cx) ** 2 + (y - cy) ** 2
            if d < best_dist:
                best_dist = d
                best_x, best_y = cx, cy
        return best_x, best_y

    def _poll_physical_mouse_override(self) -> None:
        """Detect whenever the user physically moves their laptop trackpad or connected mouse."""
        try:
            p = QCursor.pos()
            cur = (p.x(), p.y())
        except Exception:
            return
        if cur != self._last_os_cursor_pos:
            # Physical mouse / trackpad moved on its own -> immediately grant full priority to the real mouse!
            self._last_os_cursor_pos = cur
            self._phys_mouse_override_until = time.monotonic() + 2.5

    def _set_os_cursor_tracked(self, x: int, y: int) -> None:
        """Move OS cursor and record the new position so we never mistake our own move for a physical mouse move."""
        try:
            QCursor.setPos(x, y)
            p = QCursor.pos()
            self._last_os_cursor_pos = (p.x(), p.y())
        except Exception:
            pass

    def move_phone_pointer(self, dx: float, dy: float, air_draw: bool) -> Tuple[float, float]:
        """
        Advance independent virtual phone pointer on overlay.
        When Allow Clicking is ON, syncs the real OS mouse ONLY when the user is NOT moving their
        physical mouse/trackpad (moving the physical mouse immediately overrides so it always moves freely!).
        """
        # Drop tiny resting sub-pixel drift when not actively drawing
        move_mag = math.hypot(dx, dy)
        if not air_draw and move_mag < 0.35:
            return self.indicator_pos

        self._poll_physical_mouse_override()
        nx = self.indicator_pos[0] + dx * self.sensitivity
        ny = self.indicator_pos[1] + dy * self.sensitivity
        nx, ny = self._clamp_to_virtual_screens(nx, ny)
        self.indicator_visible = True
        self._update_cursor_tracking(nx, ny)

        # If Allow Clicking is ON AND user is NOT using physical mouse/trackpad (override expired),
        # move real OS cursor ONLY on deliberate phone movement (never on tiny drift!)
        now = time.monotonic()
        if self.allow_clicking and not air_draw and now >= self._phys_mouse_override_until and move_mag >= 1.2:
            self._set_os_cursor_tracked(int(round(nx)), int(round(ny)))

        # In live Move Text mode, drag the uncommitted text cleanly across any monitor!
        if self.text_moving and self.active_text is not None:
            old_x, old_y = self.active_text.x, self.active_text.y
            self.active_text.x = nx
            self.active_text.y = ny
            self._mark_screens_near(old_x, old_y, 700.0)
            self._mark_screens_near(nx, ny, 700.0)
            return nx, ny

        if air_draw:
            if self._active_stroke is None and self.indicator_tool != "laser":
                self.begin_stroke(nx, ny, self.indicator_tool, self.indicator_color, self.indicator_size)
            else:
                self.extend_stroke(nx, ny)
        elif self._active_stroke is not None or self._laser_last_pt is not None:
            self.end_stroke()

        return nx, ny

    def click_at_phone_pointer(self, button: str) -> None:
        """Click at virtual phone pointer — unless physical mouse/trackpad was just moved (real mouse overrides!)."""
        if not self.allow_clicking or self._mouse is None:
            return
        self._poll_physical_mouse_override()
        # If user is actively moving physical mouse/trackpad, click at the real mouse without yanking it back!
        if time.monotonic() < self._phys_mouse_override_until:
            if button == "double":
                self._mouse.double_click()
            elif button == "right":
                self._mouse.right_click()
            else:
                self._mouse.left_click()
            return
        px, py = self.indicator_pos
        orig = QCursor.pos()
        try:
            self._set_os_cursor_tracked(int(round(px)), int(round(py)))
            if button == "double":
                self._mouse.double_click()
            elif button == "right":
                self._mouse.right_click()
            else:
                self._mouse.left_click()
        finally:
            self._set_os_cursor_tracked(orig.x(), orig.y())

    def recenter_phone_pointer(self) -> Tuple[float, float]:
        primary = QGuiApplication.primaryScreen()
        if primary:
            g = primary.geometry()
            cx, cy = g.x() + g.width() * 0.5, g.y() + g.height() * 0.5
        else:
            cx, cy = 960.0, 540.0
        self.indicator_visible = True
        self._update_cursor_tracking(cx, cy)
        return cx, cy

    def _mark_all_dirty(self) -> None:
        self._dirty_screens.update(self._windows.values())

    def _mark_screens_near(self, x: float, y: float, margin: float = 64.0) -> None:
        for win in self._windows.values():
            if win.contains_global(x, y, margin):
                self._dirty_screens.add(win)

    def set_overlay_enabled(self, enabled: bool) -> None:
        self.overlay_enabled = enabled
        for win in self._windows.values():
            win.setVisible(enabled)
            if enabled:
                win._apply_win32_clickthrough()
                win.update()

    def set_tool_cursor_enabled(self, enabled: bool) -> None:
        self.tool_cursor_enabled = enabled
        self._mark_all_dirty()

    def set_backdrop_mode(self, mode: str) -> None:
        if mode in ("transparent", "frosted_dark", "whiteboard"):
            self.backdrop_mode = mode
            self._mark_all_dirty()

    def _update_cursor_tracking(self, x: float, y: float) -> None:
        self.indicator_pos = (x, y)
        cur_win = None
        for win in self._windows.values():
            if win.contains_global(x, y, margin=32.0):
                self._dirty_screens.add(win)
                if win.screen_geo.contains(int(x), int(y)):
                    cur_win = win
        if self._last_cursor_screen is not None and self._last_cursor_screen is not cur_win:
            self._dirty_screens.add(self._last_cursor_screen)
        self._last_cursor_screen = cur_win

    def begin_stroke(self, x: float, y: float, tool: str, color: str, width: float) -> None:
        if not self.overlay_enabled:
            return
        now = time.monotonic()
        self.indicator_color = color
        self.indicator_size = width
        self.indicator_tool = tool
        self.indicator_drawing = True
        self.indicator_visible = True
        self._update_cursor_tracking(x, y)

        if tool == "laser":
            self._laser_last_pt = (x, y)
            return

        stroke = Stroke(
            tool=tool,
            color=color,
            width=max(2.0, float(width)),
            points=[StrokePoint(x=x, y=y, t=now, width_scale=1.0)],
        )
        self._smooth_x = x
        self._smooth_y = y
        self._active_stroke = stroke
        self._redo_stack.clear()
        for win in self._windows.values():
            if win.contains_global(x, y, margin=max(32.0, width * 3.0)):
                win.draw_dot(stroke, stroke.points[0])
                self._dirty_screens.add(win)

    def extend_stroke(self, x: float, y: float) -> None:
        if not self.overlay_enabled:
            return
        now = time.monotonic()
        self._update_cursor_tracking(x, y)

        if self.indicator_tool == "laser":
            if self._laser_last_pt is None:
                self._laser_last_pt = (x, y)
                return
            lx, ly = self._laser_last_pt
            dist = math.hypot(x - lx, y - ly)
            if dist > 220.0:
                self._laser_last_pt = (x, y)
                return
            if dist >= 1.8:
                sx = lx + (x - lx) * 0.62
                sy = ly + (y - ly) * 0.62
                self.laser_segments.append(LaserSegment(lx, ly, sx, sy, self.indicator_color, now))
                self._laser_last_pt = (sx, sy)
                self._mark_screens_near(sx, sy, 36.0)
            return

        stroke = self._active_stroke
        if stroke is None:
            return

        # Real-time adaptive EMA smoothing eliminates hand jiggle while staying snappy on fast moves
        raw_dist = math.hypot(x - self._smooth_x, y - self._smooth_y)
        alpha = min(0.72, max(0.28, raw_dist / 28.0))
        self._smooth_x += (x - self._smooth_x) * alpha
        self._smooth_y += (y - self._smooth_y) * alpha

        prev = stroke.points[-1]
        dist = math.hypot(self._smooth_x - prev.x, self._smooth_y - prev.y)
        if dist < 2.8:
            return

        dt = max(0.004, now - prev.t)
        speed = dist / dt
        w_scale = 1.0
        if stroke.tool == "calligraphy":
            w_scale = max(0.35, min(1.55, 1.45 - (speed / 2200.0)))

        stroke.points.append(StrokePoint(x=self._smooth_x, y=self._smooth_y, t=now, width_scale=w_scale))
        for win in self._windows.values():
            if win.draw_latest_segment(stroke):
                self._dirty_screens.add(win)

    @staticmethod
    def _polish_stroke_points(stroke: Stroke) -> None:
        """Fast 1-pass curve smoothing on stroke completion for silky-smooth lines."""
        pts = stroke.points
        n = len(pts)
        if n < 5 or stroke.tool == "eraser":
            return
        smoothed = [pts[0]]
        for i in range(1, n - 1):
            p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
            smoothed.append(
                StrokePoint(
                    x=p0.x * 0.22 + p1.x * 0.56 + p2.x * 0.22,
                    y=p0.y * 0.22 + p1.y * 0.56 + p2.y * 0.22,
                    t=p1.t,
                    width_scale=p1.width_scale,
                )
            )
        smoothed.append(pts[-1])
        stroke.points = smoothed

    def end_stroke(self) -> None:
        self.indicator_drawing = False
        self._laser_last_pt = None
        if self._active_stroke is not None:
            finished = self._active_stroke
            self._polish_stroke_points(finished)
            self._items.append(finished)
            self._active_stroke = None
            # Only rebuild monitors that this stroke actually touched (eliminates multi-monitor hitch on pen lift!)
            margin = max(48.0, finished.width * 4.0)
            for win in self._windows.values():
                if any(win.contains_global(p.x, p.y, margin) for p in finished.points):
                    win.rebuild_buffer(self._items, None)
                    self._dirty_screens.add(win)
        self._mark_screens_near(self.indicator_pos[0], self.indicator_pos[1], 40.0)

    def text_begin(self, x: float, y: float, color: str, font_size: int) -> None:
        self.text_commit()
        self.text_moving = False
        self.active_text = TextItem(x=x, y=y, text="", color=color, font_size=max(16, min(96, int(font_size))))
        self._mark_screens_near(x, y, 600.0)

    def text_set_moving(self, moving: bool) -> None:
        self.text_moving = bool(moving) and (self.active_text is not None)
        if self.active_text is not None:
            if self.text_moving:
                self.indicator_pos = (self.active_text.x, self.active_text.y)
            self._mark_screens_near(self.active_text.x, self.active_text.y, 700.0)

    def text_update(self, text: str, color: Optional[str] = None, font_size: Optional[int] = None) -> None:
        if self.active_text is None:
            px, py = self.indicator_pos
            self.active_text = TextItem(
                x=px,
                y=py,
                text=text,
                color=color or self.indicator_color,
                font_size=max(16, min(96, int(font_size or 36))),
            )
        else:
            self.active_text.text = text
            if color:
                self.active_text.color = color
            if font_size:
                self.active_text.font_size = max(16, min(96, int(font_size)))
        self._mark_screens_near(self.active_text.x, self.active_text.y, 700.0)

    def text_commit(self) -> None:
        self.text_moving = False
        if self.active_text is None:
            return
        item = self.active_text
        self.active_text = None
        if item.text.strip():
            self._items.append(item)
            self._redo_stack.clear()
            self._rebuild_all()
        else:
            self._mark_screens_near(item.x, item.y, 600.0)

    def text_cancel(self) -> None:
        self.text_moving = False
        if self.active_text is not None:
            ax, ay = self.active_text.x, self.active_text.y
            self.active_text = None
            self._mark_screens_near(ax, ay, 600.0)

    def _rebuild_all(self) -> None:
        for win in self._windows.values():
            win.rebuild_buffer(self._items, self._active_stroke)
            self._dirty_screens.add(win)

    def undo(self) -> bool:
        if self.active_text is not None and self.active_text.text:
            self.text_cancel()
            return True
        if self._active_stroke is not None:
            self._active_stroke = None
            self._rebuild_all()
            return True
        if not self._items:
            return False
        popped = self._items.pop()
        self._redo_stack.append(popped)
        self._rebuild_all()
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        item = self._redo_stack.pop()
        self._items.append(item)
        self._rebuild_all()
        return True

    def clear_all(self) -> None:
        self._active_stroke = None
        self.active_text = None
        self._items.clear()
        self._redo_stack.clear()
        self.laser_segments.clear()
        self._laser_last_pt = None
        for win in self._windows.values():
            win.clear_buffer()
            self._dirty_screens.add(win)

    def drain_queue_now(self) -> int:
        if not self._stroke_queue:
            return 0
        processed = 0
        while self._stroke_queue:
            cmd, payload = self._stroke_queue.popleft()
            processed += 1

            if cmd == "phone_move":
                dx, dy, air_draw = payload
                self.move_phone_pointer(dx, dy, air_draw)
            elif cmd == "phone_click":
                self.click_at_phone_pointer(str(payload))
            elif cmd == "phone_recenter":
                self.recenter_phone_pointer()
            elif cmd == "air_start_at_phone":
                tool, color, width = payload
                px, py = self.indicator_pos
                self.begin_stroke(px, py, tool, color, width)
            elif cmd == "air_end":
                self.end_stroke()
            elif cmd == "tool_cfg":
                tool, color, width = payload
                self.indicator_tool = tool
                self.indicator_color = color
                self.indicator_size = width
                if self.indicator_visible:
                    self._mark_screens_near(self.indicator_pos[0], self.indicator_pos[1], 40.0)
            elif cmd == "indicator_show":
                self.indicator_visible = True
                self._mark_screens_near(self.indicator_pos[0], self.indicator_pos[1], 40.0)
            elif cmd == "indicator_hide":
                if self.indicator_visible:
                    self.indicator_visible = False
                    self._mark_all_dirty()
            elif cmd == "text_begin_at_phone":
                color, font_size = payload
                px, py = self.indicator_pos
                self.text_begin(px, py, color, font_size)
            elif cmd == "text_update":
                text, color, font_size = payload
                self.text_update(text, color, font_size)
            elif cmd == "text_move_mode":
                self.text_set_moving(bool(payload))
            elif cmd == "text_commit":
                self.text_commit()
            elif cmd == "text_cancel":
                self.text_cancel()
            elif cmd == "undo":
                self.undo()
            elif cmd == "redo":
                self.redo()
            elif cmd == "clear":
                self.clear_all()
        return processed

    def _on_frame_tick(self) -> None:
        self._poll_physical_mouse_override()
        self.drain_queue_now()

        if self.laser_segments:
            now = time.monotonic()
            ttl = 0.65
            self.laser_segments = [s for s in self.laser_segments if (now - s.created_at) < ttl]
            self._mark_all_dirty()

        if self.active_text is not None:
            self._mark_screens_near(self.active_text.x, self.active_text.y, 600.0)

        if self._dirty_screens:
            for win in list(self._dirty_screens):
                win.update()
            self._dirty_screens.clear()


WhiteboardOverlay = MultiScreenOverlay
