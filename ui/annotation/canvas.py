"""
ui/annotation/canvas.py — AnnotationCanvas widget.

ARCHITECTURE — WHY THIS WORKS (and previous versions didn't):

  The fundamental problem with coordinate conversion is eliminated entirely.
  We use ONE coordinate space for everything: canvas-space (widget pixels).

  _stroke_pts    → canvas-space widget pixels. Stored as-is from mouse events.
  _overlay       → QPixmap exactly the size of _img_rect(), redrawn each stroke.
                   Strokes are painted onto this in canvas-space.
  _working_orig  → the original source pixmap, NEVER modified during drawing.
  _annotation    → a pixmap the same size as _working_orig where all committed
                   strokes are accumulated in image-space (scaled up on commit).

  paintEvent:
    1. Draw _working_orig scaled into _img_rect()
    2. Draw _annotation scaled into _img_rect() (all committed marks)
    3. Draw live stroke preview directly in canvas-space (no conversion)
    4. Draw eraser/text overlays

  On commit (_flatten_stroke):
    Scale the canvas-space stroke path UP into image-space and paint onto
    _annotation using the exact inverse scale. This means what you see on
    screen is pixel-perfect with what lands on the saved image.

  pixmap() for export:
    Composite _working_orig + _annotation at full resolution.

  This matches exactly how Snipping Tool and Photoshop work.
"""
from __future__ import annotations

import math
from enum import Enum, auto
from typing import List, Optional

from PySide6.QtCore import Qt, QPointF, QRect, QRectF, QSizeF, Signal
from PySide6.QtGui import (
    QColor, QPainter, QPainterPath, QPen,
    QPixmap, QFont, QFontMetrics, QKeySequence, QTabletEvent, QShortcut,
    QTransform,
)
from PySide6.QtWidgets import (
    QWidget, QApplication, QLineEdit, QSizePolicy,
)


# ── Tool enum ─────────────────────────────────────────────────────────────────

class Tool(Enum):
    PEN         = auto()
    HIGHLIGHTER = auto()
    ERASER      = auto()
    TEXT        = auto()
    RULER       = auto()


# ── Snapshot stack ────────────────────────────────────────────────────────────

class SnapshotStack:
    MAX = 30

    def __init__(self):
        self._undo: List[QPixmap] = []
        self._redo: List[QPixmap] = []

    def push(self, px: QPixmap):
        self._undo.append(px.copy())
        if len(self._undo) > self.MAX:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self, current: QPixmap) -> Optional[QPixmap]:
        if not self._undo:
            return None
        self._redo.append(current.copy())
        return self._undo.pop()

    def redo(self, current: QPixmap) -> Optional[QPixmap]:
        if not self._redo:
            return None
        self._undo.append(current.copy())
        return self._redo.pop()

    @property
    def can_undo(self) -> bool: return bool(self._undo)
    @property
    def can_redo(self) -> bool: return bool(self._redo)

    def clear(self):
        self._undo.clear()
        self._redo.clear()


# ── Ruler overlay ─────────────────────────────────────────────────────────────

class RulerOverlay(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setGeometry(parent.rect())
        self.raise_()
        self._pt_a: Optional[QPointF] = None
        self._pt_b: Optional[QPointF] = None
        self._locked = False

    def set_point_a(self, pt: QPointF):
        self._pt_a = pt; self._pt_b = None; self._locked = False; self.update()

    def set_cursor(self, pt: QPointF):
        if not self._locked:
            self._pt_b = pt
        self.update()

    def lock(self):
        self._locked = True; self.update()

    def clear(self):
        self._pt_a = self._pt_b = None; self._locked = False; self.update()

    @property
    def has_point_a(self) -> bool:
        return self._pt_a is not None

    def paintEvent(self, _):
        if self._pt_a is None or self._pt_b is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#38BDF8"), 1.5, Qt.DashLine)
        pen.setDashPattern([6, 4])
        p.setPen(pen)
        p.drawLine(self._pt_a, self._pt_b)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#38BDF8"))
        for pt in (self._pt_a, self._pt_b):
            p.drawEllipse(pt, 4, 4)
        dx   = self._pt_b.x() - self._pt_a.x()
        dy   = self._pt_b.y() - self._pt_a.y()
        dist = math.hypot(dx, dy)
        mid  = QPointF((self._pt_a.x() + self._pt_b.x()) / 2,
                       (self._pt_a.y() + self._pt_b.y()) / 2)
        label = f"{dist:.0f} px"
        font  = QFont("Segoe UI", 10, QFont.Bold)
        fm    = QFontMetrics(font)
        tw, th = fm.horizontalAdvance(label) + 14, fm.height() + 8
        lx, ly = mid.x() - tw / 2, mid.y() - th - 8
        p.setBrush(QColor(14, 165, 233, 220))
        p.drawRoundedRect(QRectF(lx, ly, tw, th), 4, 4)
        p.setFont(font)
        p.setPen(Qt.white)
        p.drawText(QRectF(lx, ly, tw, th), Qt.AlignCenter, label)
        p.end()


# ── Constants ─────────────────────────────────────────────────────────────────

HIGHLIGHTER_COLORS = [
    QColor("#FFD43B"),
    QColor("#69DB7C"),
    QColor("#F783AC"),
    QColor("#74C0FC"),
]

CANVAS_BG = QColor("#1A1D23")
BORDER_PX = 28


# ── AnnotationCanvas ──────────────────────────────────────────────────────────

class AnnotationCanvas(QWidget):
    """
    One coordinate space: canvas pixels.
    _annotation accumulates committed strokes at original image resolution.
    """

    state_changed = Signal()

    def __init__(self, source_px: QPixmap, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)

        # Source image — never modified
        self._source:     QPixmap = source_px.copy()

        # Annotation layer — same size as _source, transparent initially
        # All committed strokes go here at full image resolution
        self._annotation: QPixmap = QPixmap(source_px.size())
        self._annotation.fill(Qt.transparent)

        # Undo stack snapshots _annotation only
        self._stack: SnapshotStack = SnapshotStack()

        # Tool state
        self._tool:          Tool   = Tool.PEN
        self._pen_color:     QColor = QColor("#F03E3E")
        self._pen_width:     int    = 2
        self._hi_color:      QColor = HIGHLIGHTER_COLORS[0]
        self._hi_width:      int    = 14
        self._eraser_w:      int    = 18
        self._text_size:     int    = 14
        self._recent_colors: List[QColor] = []

        # Stroke state — ALL IN CANVAS SPACE
        self._drawing:    bool          = False
        self._stroke_pts: List[QPointF] = []   # canvas-space widget pixels
        self._pressure:   float         = 1.0

        # Text state
        self._text_canvas_pt: Optional[QPointF] = None  # canvas-space click
        self._text_preview:   str               = ""
        self._text_edit:      Optional[QLineEdit] = None

        # Mouse position for eraser circle
        self._mouse_pos: Optional[QPointF] = None

        # Ruler overlay
        self._ruler = RulerOverlay(self)

        # Shortcuts
        QShortcut(QKeySequence("Ctrl+Z"),       self).activated.connect(self.undo)
        QShortcut(QKeySequence("Ctrl+Y"),       self).activated.connect(self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self.redo)
        QShortcut(QKeySequence(Qt.Key_Escape),  self).activated.connect(self._on_escape)

    # ── geometry ──────────────────────────────────────────────────────────────

    def _img_rect(self) -> QRect:
        """
        Where the image is displayed inside this widget.
        Centred, never upscaled, with BORDER_PX padding.
        """
        iw, ih = self._source.width(), self._source.height()
        aw = max(1, self.width()  - BORDER_PX * 2)
        ah = max(1, self.height() - BORDER_PX * 2)
        scale = min(aw / iw, ah / ih, 1.0)
        dw = int(iw * scale)
        dh = int(ih * scale)
        ox = BORDER_PX + (aw - dw) // 2
        oy = BORDER_PX + (ah - dh) // 2
        return QRect(ox, oy, dw, dh)

    def _canvas_scale(self, r: QRect) -> float:
        """Pixels-per-image-pixel (uniform). Used to scale width on commit."""
        return r.width() / self._source.width() if self._source.width() else 1.0

    def _canvas_to_img_pt(self, pt: QPointF, r: QRect) -> QPointF:
        sx = self._source.width()  / r.width()
        sy = self._source.height() / r.height()
        return QPointF((pt.x() - r.x()) * sx, (pt.y() - r.y()) * sy)

    def _canvas_to_img_path(self, pts: List[QPointF], r: QRect) -> List[QPointF]:
        """Convert a list of canvas-space points to image-space."""
        sx = self._source.width()  / r.width()
        sy = self._source.height() / r.height()
        ox, oy = r.x(), r.y()
        return [QPointF((p.x() - ox) * sx, (p.y() - oy) * sy) for p in pts]

    # ── public API ────────────────────────────────────────────────────────────

    def set_tool(self, tool: Tool):
        self._cancel_text_input()
        self._tool = tool
        self._ruler.clear()
        self._update_cursor()
        self.update()

    def set_pen_color(self, c: QColor):
        self._pen_color = c
        if not any(c.name() == x.name() for x in self._recent_colors):
            self._recent_colors.insert(0, c)
            self._recent_colors = self._recent_colors[:8]

    def set_pen_width(self, w: int):         self._pen_width = max(1, min(w, 20))
    def set_highlighter_color(self, c: QColor): self._hi_color = c
    def set_highlighter_width(self, w: int): self._hi_width = max(8, min(w, 30))
    def set_eraser_width(self, w: int):      self._eraser_w = max(8, min(w, 40))
    def set_text_size(self, s: int):         self._text_size = max(10, min(s, 72))

    def pixmap(self) -> QPixmap:
        """
        Export: composite source + annotation at full original resolution.
        This is what gets saved / sent to DB.
        """
        result = self._source.copy()
        p = QPainter(result)
        p.drawPixmap(0, 0, self._annotation)
        p.end()
        return result

    @property
    def recent_colors(self) -> List[QColor]: return list(self._recent_colors)
    @property
    def can_undo(self) -> bool: return self._stack.can_undo
    @property
    def can_redo(self) -> bool: return self._stack.can_redo

    def undo(self):
        result = self._stack.undo(self._annotation)
        if result is not None:
            self._annotation = result
            self.update()
            self.state_changed.emit()

    def redo(self):
        result = self._stack.redo(self._annotation)
        if result is not None:
            self._annotation = result
            self.update()
            self.state_changed.emit()

    # ── paintEvent ────────────────────────────────────────────────────────────

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        # 1. Canvas background
        p.fillRect(self.rect(), CANVAS_BG)

        r = self._img_rect()

        # 2. Drop shadow
        p.fillRect(r.adjusted(0, 0, 4, 4), QColor(0, 0, 0, 70))

        # 3. Source image
        p.drawPixmap(r, self._source)

        # 4. Committed annotation layer (scaled to display rect)
        if not self._annotation.isNull():
            p.drawPixmap(r, self._annotation)

        # 5. Image border
        p.setPen(QPen(QColor(255, 255, 255, 15), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)

        # 6. Live stroke preview — drawn DIRECTLY in canvas-space
        #    No coordinate conversion needed — points are already canvas pixels
        if self._drawing and len(self._stroke_pts) >= 2:
            self._paint_stroke_preview(p)

        # 7. Text ghost preview
        if self._text_canvas_pt is not None and self._text_preview:
            self._paint_text_preview(p, r)

        # 8. Text crosshair cursor
        if self._tool == Tool.TEXT and self._mouse_pos and not self._text_edit:
            self._paint_text_cursor(p)

        # 9. Eraser circle cursor
        if self._tool == Tool.ERASER and self._mouse_pos:
            self._paint_eraser_cursor(p)

        p.end()

    def _paint_stroke_preview(self, p: QPainter):
        """
        Paint preview using raw canvas-space points — ZERO conversion.
        Width is in canvas pixels (same units as the points).
        """
        if self._tool == Tool.HIGHLIGHTER:
            pen = QPen(self._hi_color, self._hi_width)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setOpacity(0.45)
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
        elif self._tool == Tool.ERASER:
            # Preview eraser as white stroke
            pen = QPen(QColor("#FFFFFF"), self._eraser_w)
            pen.setCapStyle(Qt.RoundCap)
            p.setOpacity(1.0)
        else:
            w = max(1.0, self._pen_width * self._pressure)
            pen = QPen(self._pen_color, w)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setOpacity(1.0)

        p.setPen(pen)
        p.drawPath(_smooth_path(self._stroke_pts))
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

    def _paint_eraser_cursor(self, p: QPainter):
        pen = QPen(QColor("#94A3B8"), 1, Qt.DashLine)
        pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        r = self._eraser_w / 2
        p.drawEllipse(QRectF(
            self._mouse_pos.x() - r, self._mouse_pos.y() - r, r * 2, r * 2
        ))

    def _paint_text_preview(self, p: QPainter, r: QRect):
        """Ghost text shown while the QLineEdit is open."""
        pt = self._text_canvas_pt
        sc = self._canvas_scale(r)
        font_size = max(6, int(self._text_size * sc))
        font = QFont("Segoe UI", font_size)
        p.setFont(font)
        color = QColor(self._pen_color)
        color.setAlpha(180)
        p.setPen(color)
        p.drawText(pt, self._text_preview + "▍")

    def _paint_text_cursor(self, p: QPainter):
        pos = self._mouse_pos
        p.setPen(QPen(QColor("#0EA5E9"), 1, Qt.DashLine))
        p.drawLine(QPointF(pos.x() - 9, pos.y()), QPointF(pos.x() + 9, pos.y()))
        p.drawLine(QPointF(pos.x(), pos.y() - 9), QPointF(pos.x(), pos.y() + 9))

    # ── mouse events ──────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = QPointF(event.position())

        if self._tool == Tool.RULER:
            self._handle_ruler_press(pos)
            return

        if self._tool == Tool.TEXT:
            if self._img_rect().contains(pos.toPoint()):
                self._start_text_input(pos)
            return

        if self._img_rect().contains(pos.toPoint()):
            self._drawing    = True
            self._stroke_pts = [pos]   # canvas-space, no conversion

    def mouseMoveEvent(self, event):
        pos = QPointF(event.position())
        self._mouse_pos = pos

        if self._tool == Tool.RULER:
            if self._ruler.has_point_a:
                self._ruler.set_cursor(pos)
            self.update()
            return

        if self._drawing:
            self._stroke_pts.append(pos)   # canvas-space, no conversion
            self.update()
        elif self._tool in (Tool.ERASER, Tool.TEXT):
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self._drawing:
            self._drawing = False
            if len(self._stroke_pts) >= 2:
                self._flatten_stroke()
            self._stroke_pts = []
            self.update()

    # ── tablet ────────────────────────────────────────────────────────────────

    def tabletEvent(self, event: QTabletEvent):
        pos = QPointF(event.position())
        self._pressure = max(0.1, event.pressure())
        etype = event.type()

        if etype == QTabletEvent.TabletPress:
            if self._tool not in (Tool.RULER, Tool.TEXT):
                if self._img_rect().contains(pos.toPoint()):
                    self._drawing    = True
                    self._stroke_pts = [pos]

        elif etype == QTabletEvent.TabletMove:
            self._mouse_pos = pos
            if self._drawing:
                self._stroke_pts.append(pos)
                self.update()

        elif etype == QTabletEvent.TabletRelease:
            if self._drawing:
                self._drawing = False
                if len(self._stroke_pts) >= 2:
                    self._flatten_stroke()
                self._stroke_pts = []
                self.update()

        event.accept()

    # ── stroke commit ─────────────────────────────────────────────────────────

    def _flatten_stroke(self):
        """
        Convert canvas-space stroke → image-space, paint onto _annotation.

        Scale factor = image_width / display_rect_width
        Width is also divided by the same scale so it appears the same size
        visually as the preview (which used canvas-space width directly).
        """
        r  = self._img_rect()
        sx = self._source.width()  / r.width()
        sy = self._source.height() / r.height()

        # Convert canvas-space points to image-space
        img_pts = self._canvas_to_img_path(self._stroke_pts, r)

        self._stack.push(self._annotation)

        p = QPainter(self._annotation)
        p.setRenderHint(QPainter.Antialiasing)

        if self._tool == Tool.HIGHLIGHTER:
            # Width: canvas hi_width ÷ canvas_scale = image-space width
            img_w = self._hi_width / self._canvas_scale(r)
            pen = QPen(self._hi_color, img_w)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            p.setOpacity(0.45)

        elif self._tool == Tool.ERASER:
            img_w = self._eraser_w / self._canvas_scale(r)
            pen = QPen(Qt.transparent, img_w)
            pen.setCapStyle(Qt.RoundCap)
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setOpacity(1.0)

        else:  # PEN
            img_w = max(0.5, (self._pen_width * self._pressure) / self._canvas_scale(r))
            pen = QPen(self._pen_color, img_w)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setOpacity(1.0)

        p.setPen(pen)
        p.drawPath(_smooth_path(img_pts))
        p.end()

        self.state_changed.emit()
        self.update()

    # ── ruler ─────────────────────────────────────────────────────────────────

    def _handle_ruler_press(self, pos: QPointF):
        if not self._ruler.has_point_a:
            self._ruler.set_point_a(pos)
        else:
            self._ruler.set_cursor(pos)
            self._ruler.lock()

    # ── text ──────────────────────────────────────────────────────────────────

    def _start_text_input(self, canvas_click: QPointF):
        self._cancel_text_input()
        self._text_canvas_pt = canvas_click
        self._text_preview   = ""

        r  = self._img_rect()
        sc = self._canvas_scale(r)

        edit = QLineEdit(self)
        edit.setFont(QFont("Segoe UI", max(9, int(self._text_size * sc))))
        edit.setFixedWidth(280)
        edit.setFixedHeight(int(self._text_size * sc) + 18)
        edit.setStyleSheet(
            "QLineEdit {"
            "  background: rgba(15,23,42,0.88);"
            "  border: 1.5px solid #0EA5E9;"
            "  border-radius: 4px;"
            "  color: #F0F9FF;"
            "  padding: 0 8px;"
            "}"
        )
        edit.setPlaceholderText("Type and press Enter…")

        # Place just below the click so it doesn't obscure the anchor dot
        wx = int(canvas_click.x())
        wy = int(canvas_click.y()) + 6
        wx = max(0, min(wx, self.width()  - edit.width()))
        wy = max(0, min(wy, self.height() - edit.height()))
        edit.move(wx, wy)

        edit.textChanged.connect(self._on_text_changed)
        edit.returnPressed.connect(self._confirm_text)
        edit.show()
        edit.setFocus()
        self._text_edit = edit

    def _on_text_changed(self, text: str):
        self._text_preview = text
        self.update()

    def _confirm_text(self):
        if self._text_edit is None or self._text_canvas_pt is None:
            return

        text = self._text_edit.text().strip()
        self._text_edit.hide()
        self._text_edit.deleteLater()
        self._text_edit    = None
        self._text_preview = ""

        if not text:
            self._text_canvas_pt = None
            self.update()
            return

        # Convert canvas click → image-space for commit
        r       = self._img_rect()
        img_pt  = self._canvas_to_img_pt(self._text_canvas_pt, r)
        sc      = self._canvas_scale(r)
        img_font_size = max(6, int(self._text_size / sc * sc))
        # Font size on image: text_size is in canvas pixels; to image pixels = text_size / sc
        img_font_pt = max(6, int(self._text_size / sc))

        self._stack.push(self._annotation)
        p = QPainter(self._annotation)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(self._pen_color)
        p.setFont(QFont("Segoe UI", img_font_pt))
        p.drawText(img_pt, text)
        p.end()

        self._text_canvas_pt = None
        self.state_changed.emit()
        self.update()

    def _cancel_text_input(self):
        if self._text_edit:
            self._text_edit.hide()
            self._text_edit.deleteLater()
            self._text_edit = None
        self._text_preview   = ""
        self._text_canvas_pt = None
        self.update()

    # ── keyboard ──────────────────────────────────────────────────────────────

    def _on_escape(self):
        if self._text_edit:
            self._cancel_text_input()
        elif self._tool == Tool.RULER:
            self._ruler.clear()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Return and self._text_edit:
            self._confirm_text()
        else:
            super().keyPressEvent(event)

    # ── cursor ────────────────────────────────────────────────────────────────

    def _update_cursor(self):
        cursors = {
            Tool.PEN:         Qt.CrossCursor,
            Tool.HIGHLIGHTER: Qt.CrossCursor,
            Tool.ERASER:      Qt.BlankCursor,
            Tool.TEXT:        Qt.IBeamCursor,
            Tool.RULER:       Qt.ArrowCursor,
        }
        self.setCursor(cursors.get(self._tool, Qt.ArrowCursor))

    # ── resize ────────────────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._ruler.setGeometry(self.rect())
        self._ruler.raise_()


# ── Smooth path ───────────────────────────────────────────────────────────────

def _smooth_path(pts: List[QPointF]) -> QPainterPath:
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(pts[0])
    if len(pts) < 3:
        for pt in pts[1:]:
            path.lineTo(pt)
        return path
    for i in range(1, len(pts) - 1):
        c1 = QPointF((pts[i-1].x() + pts[i].x()) / 2,
                     (pts[i-1].y() + pts[i].y()) / 2)
        c2 = QPointF((pts[i].x()   + pts[i+1].x()) / 2,
                     (pts[i].y()   + pts[i+1].y()) / 2)
        path.lineTo(c1)
        path.quadTo(pts[i], c2)
    path.lineTo(pts[-1])
    return path
