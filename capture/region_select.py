"""
capture/region_select.py — Enhanced region selector with resizing and moving.

Features:
  - Semi-transparent overlay showing actual screen content.
  - Marching ants selection border.
  - Resize handles on corners.
  - Move by dragging inside the selection.
  - Confirm (✓) and Cancel (✕) floating buttons.
  - Esc to cancel.
  - Emits LOGICAL pixel rectangle (caller converts if needed).

Fixes:
  - DPI-aware pixmap drawing: overlay sized in logical pixels, pixmap
    scaled correctly so selection rect aligns with actual screen content.
  - Border NOT captured in video: overlay is hidden BEFORE emitting
    region_confirmed, giving mss time to grab a clean frame.
"""

from PySide6.QtWidgets import QWidget, QApplication, QPushButton
from PySide6.QtCore import Qt, Signal, QRect, QPoint, QTimer
from PySide6.QtGui import (
    QPainter, QColor, QPen, QPixmap, QFont, QFontMetrics
)


class RegionSelectOverlay(QWidget):
    region_confirmed = Signal(QRect)   # logical-pixel rect
    cancelled        = Signal()

    def __init__(self):
        super().__init__()
        self._screen_px:       QPixmap = QPixmap()
        self._dpr:             float   = 1.0
        self._screen_geometry: QRect   = QRect()

        self._start     = None
        self._end       = None
        self._selecting = False
        self._rect      = QRect()

        # Resize / move state
        self._drag_mode  = None   # 'move' | 'nw' | 'ne' | 'sw' | 'se'
        self._drag_start = QPoint()
        self._drag_rect  = QRect()
        self._handle_sz  = 10

        # Marching ants
        self._dash_offset = 0
        self._anim_timer  = QTimer(self)
        self._anim_timer.setInterval(50)
        self._anim_timer.timeout.connect(self._tick_dash)

        # Confirm / Cancel buttons
        self._confirm_btn = QPushButton("✓  Confirm", self)
        self._confirm_btn.setStyleSheet("""
            QPushButton {
                background:#0EA5E9; color:white; border:none;
                border-radius:6px; padding:6px 12px; font-weight:bold;
            }
            QPushButton:hover { background:#38BDF8; }
        """)
        self._confirm_btn.setFixedSize(110, 32)
        self._confirm_btn.clicked.connect(self._on_confirm)
        self._confirm_btn.hide()

        self._cancel_btn = QPushButton("✕  Cancel", self)
        self._cancel_btn.setStyleSheet("""
            QPushButton {
                background:#1E293B; color:#CBD5E1;
                border:1px solid #334155; border-radius:6px; padding:6px 12px;
            }
            QPushButton:hover { background:#334155; }
        """)
        self._cancel_btn.setFixedSize(100, 32)
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._cancel_btn.hide()

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    # ── activate ──────────────────────────────────────────────────────────────

    def activate(self):
        screen = QApplication.primaryScreen()
        self._screen_geometry = screen.geometry()
        self._dpr             = screen.devicePixelRatio()

        # Grab BEFORE showing so the overlay itself is not in the screenshot
        self._screen_px = screen.grabWindow(0)

        self._rect      = QRect()
        self._start     = self._end = None
        self._selecting = False
        self._drag_mode = None
        self._confirm_btn.hide()
        self._cancel_btn.hide()

        # Size overlay in LOGICAL pixels (matches mouse event coordinates)
        self.setGeometry(self._screen_geometry)
        self._anim_timer.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.update()

    # ── paint ─────────────────────────────────────────────────────────────────

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        if self._screen_px.isNull():
            p.fillRect(self.rect(), QColor(30, 30, 30))
            p.setPen(Qt.white)
            p.drawText(self.rect(), Qt.AlignCenter, "Loading…")
            p.end(); return

        # Draw screenshot scaled to logical widget size (handles DPI correctly)
        p.drawPixmap(self.rect(), self._screen_px, self._screen_px.rect())

        if not self._rect.isValid():
            # Instruction hint
            p.fillRect(self.rect(), QColor(0, 0, 0, 80))
            p.setPen(QColor(255, 255, 255, 200))
            p.setFont(QFont("Segoe UI", 13))
            p.drawText(
                self.rect(), Qt.AlignCenter,
                "Click and drag to select a region   ·   Esc to cancel"
            )
            p.end(); return

        # Dim outside selection
        r = self._rect
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 130))
        p.drawRect(QRect(0, 0, self.width(), r.top()))
        p.drawRect(QRect(0, r.bottom() + 1, self.width(), self.height() - r.bottom()))
        p.drawRect(QRect(0, r.top(), r.left(), r.height()))
        p.drawRect(QRect(r.right() + 1, r.top(), self.width() - r.right(), r.height()))

        # Clear (bright) selected region
        phys = self._to_physical(r)
        p.drawPixmap(r, self._screen_px, phys)

        # Marching ants border — drawn OUTSIDE the selection rect so it
        # does NOT overlap screen content inside the selection
        pen = QPen(QColor(0, 160, 255), 2)
        pen.setDashPattern([4, 4])
        pen.setDashOffset(self._dash_offset)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        # adjusted(−1,−1,+1,+1) expands by 1px so border is outside the rect
        p.drawRect(r.adjusted(-1, -1, 1, 1))

        # Size label
        self._draw_size_label(p, r)

        # Resize handles (only when not mid-drag-new-selection)
        if not self._selecting:
            self._draw_handles(p, r)

        # Position floating buttons
        self._position_buttons(r)
        p.end()

    def _to_physical(self, rect: QRect) -> QRect:
        d = self._dpr
        return QRect(
            int(rect.x()      * d), int(rect.y()      * d),
            int(rect.width()  * d), int(rect.height()  * d),
        )

    def _draw_size_label(self, p: QPainter, r: QRect):
        text = f"{r.width()} × {r.height()}"
        font = QFont("Segoe UI", 10)
        p.setFont(font)
        fm  = QFontMetrics(font)
        tw  = fm.horizontalAdvance(text) + 12
        th  = fm.height() + 6
        lx  = r.left()
        ly  = r.top() - th - 6 if r.top() > th + 10 else r.bottom() + 6
        p.fillRect(lx, ly, tw, th, QColor(0, 160, 255, 230))
        p.setPen(Qt.white)
        p.drawText(lx + 6, ly + th - 5, text)

    def _draw_handles(self, p: QPainter, r: QRect):
        sz   = self._handle_sz
        half = sz // 2
        p.setBrush(QColor(0, 160, 255))
        p.setPen(QPen(Qt.white, 1))
        for pt in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
            p.drawRect(pt.x() - half, pt.y() - half, sz, sz)

    def _position_buttons(self, r: QRect):
        by = r.bottom() + 10
        if by + 36 > self.height():
            by = max(0, r.top() - 42)
        bx = max(0, r.left())
        self._confirm_btn.move(bx, by)
        self._cancel_btn.move(bx + 116, by)
        self._confirm_btn.show()
        self._cancel_btn.show()

    def _tick_dash(self):
        self._dash_offset = (self._dash_offset + 1) % 8
        self.update()

    # ── confirm / cancel ──────────────────────────────────────────────────────

    def _on_confirm(self):
        if not self._rect.isValid():
            return
        self._anim_timer.stop()
        self._confirm_btn.hide()
        self._cancel_btn.hide()

        # HIDE OVERLAY FIRST — give Windows DWM one frame to composite
        # the clean desktop before the caller's mss grab runs.
        self.hide()
        QApplication.processEvents()

        self.region_confirmed.emit(QRect(self._rect))   # logical pixels

    def _on_cancel(self):
        self._anim_timer.stop()
        self.hide()
        self.cancelled.emit()

    # ── mouse ─────────────────────────────────────────────────────────────────

    def _handle_at(self, pos: QPoint):
        if not self._rect.isValid():
            return None
        r    = self._rect
        half = self._handle_sz // 2
        for mode, pt in (
            ('nw', r.topLeft()), ('ne', r.topRight()),
            ('sw', r.bottomLeft()), ('se', r.bottomRight()),
        ):
            if abs(pos.x() - pt.x()) <= half and abs(pos.y() - pt.y()) <= half:
                return mode
        if r.contains(pos):
            return 'move'
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.pos()
        if self._rect.isValid():
            mode = self._handle_at(pos)
            if mode:
                self._drag_mode  = mode
                self._drag_start = pos
                self._drag_rect  = QRect(self._rect)
                self.setCursor(self._mode_cursor(mode))
                return
        # Start new selection
        self._start     = pos
        self._selecting = True
        self._rect      = QRect()
        self._drag_mode = None
        self._confirm_btn.hide()
        self._cancel_btn.hide()

    def mouseMoveEvent(self, e):
        pos = e.pos()
        if self._selecting and self._start:
            self._rect = QRect(self._start, pos).normalized()
            self.update()
        elif self._drag_mode:
            delta    = pos - self._drag_start
            new_rect = QRect(self._drag_rect)
            W, H     = self.width(), self.height()
            if self._drag_mode == 'move':
                new_rect.translate(delta)
                new_rect = new_rect.intersected(QRect(0, 0, W, H))
            else:
                MIN = 20
                if 'n' in self._drag_mode:
                    new_rect.setTop(min(self._drag_rect.bottom() - MIN,
                                        self._drag_rect.top()  + delta.y()))
                if 's' in self._drag_mode:
                    new_rect.setBottom(max(self._drag_rect.top()    + MIN,
                                           self._drag_rect.bottom() + delta.y()))
                if 'w' in self._drag_mode:
                    new_rect.setLeft(min(self._drag_rect.right() - MIN,
                                         self._drag_rect.left()  + delta.x()))
                if 'e' in self._drag_mode:
                    new_rect.setRight(max(self._drag_rect.left()  + MIN,
                                          self._drag_rect.right() + delta.x()))
                new_rect = new_rect.normalized().intersected(QRect(0, 0, W, H))
            self._rect = new_rect
            self.update()
        else:
            if self._rect.isValid() and not self._selecting:
                self.setCursor(self._mode_cursor(self._handle_at(pos)))
            else:
                self.setCursor(Qt.CrossCursor)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self._selecting:
            self._selecting = False
            if self._rect.width() < 20 or self._rect.height() < 20:
                self._rect = QRect()
            self.update()
        elif self._drag_mode:
            self._drag_mode = None
            self.update()

    def _mode_cursor(self, mode):
        return {
            'nw': Qt.SizeFDiagCursor, 'se': Qt.SizeFDiagCursor,
            'ne': Qt.SizeBDiagCursor, 'sw': Qt.SizeBDiagCursor,
            'move': Qt.SizeAllCursor,
        }.get(mode, Qt.CrossCursor)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._on_cancel()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self._rect.isValid() and not self._selecting:
                self._on_confirm()