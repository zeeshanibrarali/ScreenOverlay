"""
capture/window_snip.py — Click a window to capture it.

Flow:
  1. Caller hides the main window, waits 250 ms.
  2. Activates this overlay (fullscreen, semi-transparent).
  3. We cache all visible window rects BEFORE showing, so our
     own overlay doesn't interfere with win32 hit-testing.
  4. On mouse move → highlight the window under cursor.
  5. On click → capture the highlighted window rect from the
     pre-grabbed full-screen pixmap.
  6. Emits captured(QPixmap) or cancelled().
"""
from __future__ import annotations
from typing import List, Tuple, Optional

from PySide6.QtWidgets import QWidget, QApplication
from PySide6.QtCore import Qt, Signal, QRect, QPoint
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QFont

WIN32 = False
try:
    import win32gui  # type: ignore
    WIN32 = True
except ImportError:
    pass


class WindowSnipOverlay(QWidget):
    captured = Signal(QPixmap)
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self._screen_px: QPixmap = QPixmap()
        self._dpr: float = 1.0
        self._windows: List[Tuple[str, QRect]] = []
        self._hovered: Optional[QRect] = None

        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def activate(self):
        """Call AFTER the main window is hidden."""
        self._screen_px = QApplication.primaryScreen().grabWindow(0)
        self._dpr = QApplication.primaryScreen().devicePixelRatio()
        self._windows = self._enumerate_windows()
        self._hovered = None
        self.showFullScreen()
        self.raise_()
        self.activateWindow()

    def _enumerate_windows(self) -> List[Tuple[str, QRect]]:
        if not WIN32:
            return []
        result: List[Tuple[str, QRect]] = []
        screen_w = QApplication.primaryScreen().size().width()
        screen_h = QApplication.primaryScreen().size().height()

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not title or title == "SnipTool":
                return
            try:
                l, t, r, b = win32gui.GetWindowRect(hwnd)
            except Exception:
                return
            w, h = r - l, b - t
            if w < 60 or h < 60:
                return
            l = max(0, l); t = max(0, t)
            r = min(screen_w, r); b = min(screen_h, b)
            if r > l and b > t:
                result.append((title, QRect(l, t, r - l, b - t)))

        win32gui.EnumWindows(_cb, None)
        return list(reversed(result))

    def _window_at(self, pos: QPoint) -> Optional[QRect]:
        for _title, rect in self._windows:
            if rect.contains(pos):
                return rect
        return None

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._screen_px)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))

        if self._hovered and self._hovered.isValid():
            p.drawPixmap(self._hovered, self._screen_px, self._physical(self._hovered))
            pen = QPen(QColor(88, 166, 255), 3)
            p.setPen(pen)
            p.drawRect(self._hovered.adjusted(1, 1, -2, -2))
            self._draw_label(p, self._hovered)

        if not WIN32:
            p.setPen(QColor(245, 81, 73, 220))
            f = QFont("Segoe UI", 14)
            p.setFont(f)
            p.drawText(
                self.rect(), Qt.AlignCenter,
                "Window snip requires pywin32.\nRun: pip install pywin32"
            )
            return

        p.setPen(QColor(200, 200, 200, 160))
        f = QFont("Segoe UI", 12)
        p.setFont(f)
        p.drawText(
            self.rect().adjusted(0, self.height() - 50, 0, 0),
            Qt.AlignCenter,
            "Click a window to capture it   ·   Esc to cancel",
        )

    def _physical(self, rect: QRect) -> QRect:
        d = self._dpr
        return QRect(
            int(rect.x() * d), int(rect.y() * d),
            int(rect.width() * d), int(rect.height() * d)
        )

    def _draw_label(self, p: QPainter, r: QRect):
        f = QFont("Segoe UI", 10)
        p.setFont(f)
        text = f"{r.width()} × {r.height()}"
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 14
        th = fm.height() + 6
        p.fillRect(r.left(), r.top(), tw, th, QColor(88, 166, 255, 210))
        p.setPen(Qt.white)
        p.drawText(r.left() + 7, r.top() + th - 5, text)

    def mouseMoveEvent(self, event):
        self._hovered = self._window_at(event.pos())
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if not WIN32:
            self.hide()
            self.cancelled.emit()
            return
        hit = self._window_at(event.pos())
        if hit:
            cropped = self._screen_px.copy(self._physical(hit))
            self.hide()
            self.captured.emit(cropped)
        else:
            self.hide()
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            self.cancelled.emit()