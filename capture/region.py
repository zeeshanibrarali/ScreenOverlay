"""
capture/region.py — Fullscreen rubber-band region selector.

Flow:
  1. Grabs current screen pixels before showing overlay.
  2. Displays fullscreen dimmed screenshot so user sees context.
  3. User click-drags to define a rectangle.
  4. On release → emits captured(QPixmap) with the cropped region.
  5. Esc → emits cancelled().
"""
from __future__ import annotations
from typing import Optional

from PySide6.QtWidgets import QWidget, QApplication
from PySide6.QtCore import Qt, Signal, QRect, QPoint
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QFont


class RegionCaptureOverlay(QWidget):
    captured = Signal(QPixmap)
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self._screen_px: QPixmap = QApplication.primaryScreen().grabWindow(0)
        self._dpr: float = QApplication.primaryScreen().devicePixelRatio()

        self._start: Optional[QPoint] = None
        self._end: Optional[QPoint] = None
        self._selecting = False
        self._sel = QRect()

        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setCursor(Qt.CrossCursor)

    def activate(self):
        """Re-grab screen and show overlay. Call this each time."""
        self._screen_px = QApplication.primaryScreen().grabWindow(0)
        self._dpr = QApplication.primaryScreen().devicePixelRatio()
        self._sel = QRect()
        self._start = self._end = None
        self._selecting = False
        self.showFullScreen()
        self.raise_()
        self.activateWindow()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._screen_px)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))

        if self._sel.isValid() and self._sel.width() > 2:
            p.drawPixmap(self._sel, self._screen_px, self._physical(self._sel))
            pen = QPen(QColor(88, 166, 255), 2)
            p.setPen(pen)
            p.drawRect(self._sel.adjusted(0, 0, -1, -1))
            self._draw_handles(p, self._sel)
            label = f"{self._sel.width()} × {self._sel.height()}"
            self._draw_label(p, self._sel, label)

        if not self._selecting and self._sel.isEmpty():
            p.setPen(QColor(200, 200, 200, 180))
            f = QFont("Segoe UI", 13)
            p.setFont(f)
            p.drawText(
                self.rect(), Qt.AlignCenter,
                "Click and drag to select a region   ·   Esc to cancel"
            )

    def _physical(self, rect: QRect) -> QRect:
        d = self._dpr
        return QRect(
            int(rect.x() * d), int(rect.y() * d),
            int(rect.width() * d), int(rect.height() * d)
        )

    def _draw_handles(self, p: QPainter, r: QRect):
        sz = 8
        corners = [r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()]
        p.setBrush(QColor(88, 166, 255))
        p.setPen(Qt.NoPen)
        for pt in corners:
            p.drawRect(QRect(pt.x() - sz // 2, pt.y() - sz // 2, sz, sz))

    def _draw_label(self, p: QPainter, r: QRect, text: str):
        f = QFont("Segoe UI", 11)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 16
        th = fm.height() + 8
        lx = r.left()
        ly = r.top() - th - 4 if r.top() > th + 8 else r.top() + 4
        p.fillRect(lx, ly, tw, th, QColor(88, 166, 255, 220))
        p.setPen(Qt.white)
        p.drawText(lx + 8, ly + th - 6, text)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start = event.pos()
            self._selecting = True
            self._sel = QRect()

    def mouseMoveEvent(self, event):
        if self._selecting and self._start:
            self._end = event.pos()
            self._sel = QRect(self._start, self._end).normalized()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._selecting:
            self._selecting = False
            if self._sel.width() > 4 and self._sel.height() > 4:
                cropped = self._screen_px.copy(self._physical(self._sel))
                self.hide()
                self.captured.emit(cropped)
            else:
                self.hide()
                self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            self.cancelled.emit()