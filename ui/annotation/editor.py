"""
ui/annotation/editor.py — AnnotationEditor window.

Redesigned UI: dark-mode professional editor.
  - Floating pill toolbar at top — clean, no visual clutter
  - Tool buttons with active glow state
  - Colour picker with live swatch
  - Width slider with live preview dot
  - Undo/Redo with keyboard hints
  - Done button with teal accent
"""
from __future__ import annotations

import os
from typing import List

from PySide6.QtCore import Qt, Signal, QSize, QRectF
from PySide6.QtGui import (
    QColor, QFont, QIcon, QPainter, QPen, QPixmap, QCloseEvent,
)
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QToolButton, QLabel, QSlider, QSpinBox,
    QFrame, QFileDialog, QApplication, QColorDialog, QSizePolicy,
)

from .canvas import AnnotationCanvas, Tool, HIGHLIGHTER_COLORS


# ── Icon builder ──────────────────────────────────────────────────────────────

# def _glyph_icon(glyph: str, size: int = 20, color: str = "#CBD5E1",
#                 font_size: int = 14, bold: bool = False) -> QIcon:
#     px = QPixmap(size, size)
#     px.fill(Qt.transparent)
#     p = QPainter(px)
#     if not p.isActive():
#         return QIcon()
#     try:
#         f = QFont("Segoe UI Emoji", font_size)
#         f.setBold(bold)
#         p.setFont(f)
#         p.setPen(QColor(color))
#         p.drawText(px.rect(), Qt.AlignCenter, glyph)
#     finally:
#         p.end()
#     return QIcon(px)

def _glyph_icon(glyph: str, size: int = 24, color: str = "#CBD5E1",
                font_size: int = 18, bold: bool = False) -> QIcon:
    px = QPixmap(size, size)
    px.fill(Qt.transparent)
    p = QPainter(px)
    if not p.isActive():
        return QIcon()
    try:
        p.setRenderHint(QPainter.Antialiasing)
        # Use a font family fallback list
        # f = QFont("Segoe UI Symbol, Segoe UI Emoji, Segoe UI", font_size)
        f = QFont("Segoe UI Symbol", font_size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(color))
        # p.drawText(px.rect(), Qt.AlignCenter, glyph)
        p.drawText(px.rect(), Qt.AlignCenter, glyph if glyph else "?")
    finally:
        p.end()
    return QIcon(px)


def _ic_back():      return _glyph_icon("←",  color="#64748B", font_size=15)
def _ic_pen():       return _glyph_icon("✏",  color="#FDA4AF", font_size=14)
def _ic_hi():        return _glyph_icon("▌",  color="#FDE68A", font_size=16)
def _ic_eraser():    return _glyph_icon("⌫",  color="#94A3B8", font_size=14)
def _ic_text():      return _glyph_icon("T",   color="#7DD3FC", font_size=15, bold=True)
def _ic_ruler():     return _glyph_icon("⊢",  color="#86EFAC", font_size=15)
def _ic_undo():      return _glyph_icon("↩",  color="#94A3B8", font_size=14)
def _ic_redo():      return _glyph_icon("↪",  color="#94A3B8", font_size=14)
def _ic_save():      return _glyph_icon("💾", color="#67E8F9", font_size=13)
def _ic_copy():      return _glyph_icon("⧉",  color="#94A3B8", font_size=13)
def _ic_done():      return _glyph_icon("✓",  color="#FFFFFF", font_size=14, bold=True)


# ── Colour swatch ─────────────────────────────────────────────────────────────

class _ColorSwatch(QToolButton):
    color_picked = Signal(QColor)

    def __init__(self, color: QColor, size: int = 28, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._color = color
        self._size  = size
        self._refresh()
        self.setToolTip("Pen colour — click to change")
        self.clicked.connect(self._pick)

    def set_color(self, c: QColor):
        self._color = c
        self._refresh()

    @property
    def color(self) -> QColor:
        return self._color

    def _refresh(self):
        s = self._size - 4
        px = QPixmap(s, s)
        px.fill(self._color)
        p = QPainter(px)
        # Rounded border
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.5))
        p.drawRoundedRect(QRectF(0.75, 0.75, s - 1.5, s - 1.5), 4, 4)
        p.end()
        self.setIcon(QIcon(px))
        self.setIconSize(QSize(s, s))

    def _pick(self):
        c = QColorDialog.getColor(
            self._color, self, "Pen colour",
            QColorDialog.ShowAlphaChannel,
        )
        if c.isValid():
            self._color = c
            self._refresh()
            self.color_picked.emit(c)


class _MiniSwatch(QToolButton):
    color_selected = Signal(QColor)

    def __init__(self, color: QColor, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 22)
        self._color = color
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh()

    def set_color(self, c: QColor):
        self._color = c
        self._refresh()

    def _refresh(self):
        px = QPixmap(16, 16)
        px.fill(self._color)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, 15, 15), 3, 3)
        p.end()
        self.setIcon(QIcon(px))
        self.setIconSize(QSize(16, 16))

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        self.color_selected.emit(self._color)


# ── Separator ─────────────────────────────────────────────────────────────────

def _sep() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.VLine)
    f.setObjectName("ann-sep")
    return f


def _lbl(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("ann-lbl")
    return l


# ── AnnotationEditor ──────────────────────────────────────────────────────────

class AnnotationEditor(QMainWindow):
    """
    Full annotation editor.
    Signals: done(QPixmap), cancelled()
    """

    done      = Signal(QPixmap)
    cancelled = Signal()
    _emitted  = False

    def __init__(self, source_px: QPixmap, parent=None):
        super().__init__(parent)
        self._emitted = False
        self.setWindowTitle("Annotate — SnipTool")
        self.resize(1240, 860)
        self.setMinimumSize(860, 600)

        self._canvas = AnnotationCanvas(source_px, self)
        self._canvas.state_changed.connect(self._sync_undo_redo)

        self._build_ui()
        self._apply_stylesheet()
        self._set_tool(Tool.PEN)

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        vl = QVBoxLayout(root)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        vl.addWidget(self._build_toolbar())
        vl.addWidget(self._canvas, stretch=1)

    # ── toolbar ───────────────────────────────────────────────────────────────

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("ann-toolbar")
        bar.setFixedHeight(56)

        lo = QHBoxLayout(bar)
        lo.setContentsMargins(14, 0, 14, 0)
        lo.setSpacing(4)

        # Back
        self._btn_back = self._tbtn(_ic_back(), "Back  (Esc)")
        self._btn_back.clicked.connect(self._on_cancel)
        lo.addWidget(self._btn_back)
        lo.addWidget(_sep())

        # Tools
        lo.addWidget(_lbl("TOOLS"))
        lo.addSpacing(2)

        self._btn_pen = self._tbtn(_ic_pen(),    "Pen",         checkable=True)
        self._btn_hi  = self._tbtn(_ic_hi(),     "Highlighter", checkable=True)
        self._btn_era = self._tbtn(_ic_eraser(), "Eraser",      checkable=True)
        self._btn_txt = self._tbtn(_ic_text(),   "Text",        checkable=True)
        self._btn_rul = self._tbtn(_ic_ruler(),  "Ruler",       checkable=True)

        self._tool_map = {
            Tool.PEN:         self._btn_pen,
            Tool.HIGHLIGHTER: self._btn_hi,
            Tool.ERASER:      self._btn_era,
            Tool.TEXT:        self._btn_txt,
            Tool.RULER:       self._btn_rul,
        }

        self._btn_pen.clicked.connect(lambda: self._set_tool(Tool.PEN))
        self._btn_hi.clicked.connect( lambda: self._set_tool(Tool.HIGHLIGHTER))
        self._btn_era.clicked.connect(lambda: self._set_tool(Tool.ERASER))
        self._btn_txt.clicked.connect(lambda: self._set_tool(Tool.TEXT))
        self._btn_rul.clicked.connect(lambda: self._set_tool(Tool.RULER))

        for btn in self._tool_map.values():
            lo.addWidget(btn)

        lo.addWidget(_sep())

        # Colour
        lo.addWidget(_lbl("COLOUR"))
        lo.addSpacing(4)

        self._pen_swatch = _ColorSwatch(QColor("#F03E3E"))
        self._pen_swatch.color_picked.connect(self._on_pen_color)
        lo.addWidget(self._pen_swatch)
        lo.addSpacing(4)

        # Recent colours row
        self._recent_row = QWidget()
        rlo = QHBoxLayout(self._recent_row)
        rlo.setContentsMargins(0, 0, 0, 0)
        rlo.setSpacing(3)
        self._recent_swatches: List[_MiniSwatch] = []
        for _ in range(8):
            sw = _MiniSwatch(QColor("#1E293B"))
            sw.hide()
            sw.color_selected.connect(self._on_recent_color)
            rlo.addWidget(sw)
            self._recent_swatches.append(sw)
        lo.addWidget(self._recent_row)

        # Highlighter presets
        self._hi_row = QWidget()
        hlo = QHBoxLayout(self._hi_row)
        hlo.setContentsMargins(0, 0, 0, 0)
        hlo.setSpacing(3)
        self._hi_swatches: List[_MiniSwatch] = []
        for c in HIGHLIGHTER_COLORS:
            sw = _MiniSwatch(c, tooltip=c.name())
            sw.color_selected.connect(self._on_hi_color)
            hlo.addWidget(sw)
            self._hi_swatches.append(sw)
        self._hi_row.hide()
        lo.addWidget(self._hi_row)

        lo.addWidget(_sep())

        # Width
        self._width_lbl = _lbl("SIZE")
        lo.addWidget(self._width_lbl)
        lo.addSpacing(4)

        self._width_slider = QSlider(Qt.Horizontal)
        self._width_slider.setFixedWidth(90)
        self._width_slider.setRange(1, 20)
        self._width_slider.setValue(2)
        self._width_slider.setToolTip("Stroke size")
        self._width_slider.valueChanged.connect(self._on_width_changed)
        lo.addWidget(self._width_slider)

        # Width preview dot
        self._width_dot = QLabel()
        self._width_dot.setFixedSize(24, 24)
        self._width_dot.setObjectName("ann-width-dot")
        lo.addWidget(self._width_dot)
        self._refresh_width_dot(2)

        # Font size (text tool only)
        self._font_spin = QSpinBox()
        self._font_spin.setRange(10, 72)
        self._font_spin.setValue(14)
        self._font_spin.setFixedWidth(64)
        self._font_spin.setSuffix(" pt")
        self._font_spin.setToolTip("Font size")
        self._font_spin.setObjectName("ann-spin")
        self._font_spin.valueChanged.connect(lambda v: self._canvas.set_text_size(v))
        self._font_spin.hide()
        lo.addWidget(self._font_spin)

        lo.addWidget(_sep())

        # Undo / Redo
        self._btn_undo = self._tbtn(_ic_undo(), "Undo  Ctrl+Z")
        self._btn_redo = self._tbtn(_ic_redo(), "Redo  Ctrl+Y")
        self._btn_undo.clicked.connect(self._canvas.undo)
        self._btn_redo.clicked.connect(self._canvas.redo)
        lo.addWidget(self._btn_undo)
        lo.addWidget(self._btn_redo)

        lo.addStretch()
        lo.addWidget(_sep())

        # Save / Copy / Done
        self._btn_save = self._tbtn(_ic_save(), "Save to file")
        self._btn_copy = self._tbtn(_ic_copy(), "Copy to clipboard")
        self._btn_done = self._tbtn(_ic_done(), "Done — save to library  (Enter)")
        self._btn_done.setObjectName("ann-btn-done")
        self._btn_done.setFixedWidth(72)

        self._btn_save.clicked.connect(self._on_save)
        self._btn_copy.clicked.connect(self._on_copy)
        self._btn_done.clicked.connect(self._on_done)

        lo.addWidget(self._btn_save)
        lo.addWidget(self._btn_copy)
        lo.addSpacing(6)
        lo.addWidget(self._btn_done)

        self._sync_undo_redo()
        return bar

    # ── helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _tbtn(icon: QIcon, tip: str = "", checkable: bool = False) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(icon)
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(36, 36)
        btn.setToolTip(tip)
        btn.setCheckable(checkable)
        btn.setObjectName("ann-tool-btn")
        return btn

    def _refresh_width_dot(self, v: int):
        """Draw a filled circle whose diameter reflects current width."""
        size  = 24
        diam  = max(3, min(v * 2, size - 4))
        px    = QPixmap(size, size)
        px.fill(Qt.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(self._canvas._pen_color if hasattr(self, '_canvas')
                   else QColor("#F03E3E"))
        p.setPen(Qt.NoPen)
        offset = (size - diam) // 2
        p.drawEllipse(offset, offset, diam, diam)
        p.end()
        self._width_dot.setPixmap(px)

    # ── tool switching ────────────────────────────────────────────────────────

    def _set_tool(self, tool: Tool):
        self._canvas.set_tool(tool)
        for t, btn in self._tool_map.items():
            btn.setChecked(t == tool)

        pen  = tool == Tool.PEN
        hi   = tool == Tool.HIGHLIGHTER
        draw = tool in (Tool.PEN, Tool.HIGHLIGHTER, Tool.ERASER)
        text = tool == Tool.TEXT

        self._pen_swatch.setVisible(pen)
        self._recent_row.setVisible(pen)
        self._hi_row.setVisible(hi)
        self._width_lbl.setVisible(draw)
        self._width_slider.setVisible(draw)
        self._width_dot.setVisible(draw)
        self._font_spin.setVisible(text)

        c = self._canvas
        if tool == Tool.PEN:
            self._width_slider.setRange(1, 20)
            self._width_slider.setValue(c._pen_width)
        elif tool == Tool.HIGHLIGHTER:
            self._width_slider.setRange(8, 30)
            self._width_slider.setValue(c._hi_width)
        elif tool == Tool.ERASER:
            self._width_slider.setRange(8, 40)
            self._width_slider.setValue(c._eraser_w)

    # ── colour ────────────────────────────────────────────────────────────────

    def _on_pen_color(self, c: QColor):
        self._canvas.set_pen_color(c)
        self._pen_swatch.set_color(c)
        self._refresh_width_dot(self._width_slider.value())
        self._sync_recent_swatches()

    def _on_recent_color(self, c: QColor):
        self._canvas.set_pen_color(c)
        self._pen_swatch.set_color(c)
        self._refresh_width_dot(self._width_slider.value())
        self._sync_recent_swatches()

    def _on_hi_color(self, c: QColor):
        self._canvas.set_highlighter_color(c)

    def _sync_recent_swatches(self):
        recent = self._canvas.recent_colors
        for i, sw in enumerate(self._recent_swatches):
            if i < len(recent):
                sw.set_color(recent[i])
                sw.show()
            else:
                sw.hide()

    # ── width ─────────────────────────────────────────────────────────────────

    def _on_width_changed(self, v: int):
        tool = self._canvas._tool
        if tool == Tool.PEN:
            self._canvas.set_pen_width(v)
        elif tool == Tool.HIGHLIGHTER:
            self._canvas.set_highlighter_width(v)
        elif tool == Tool.ERASER:
            self._canvas.set_eraser_width(v)
        self._refresh_width_dot(v)

    # ── undo/redo ─────────────────────────────────────────────────────────────

    def _sync_undo_redo(self):
        self._btn_undo.setEnabled(self._canvas.can_undo)
        self._btn_redo.setEnabled(self._canvas.can_redo)

    # ── actions ───────────────────────────────────────────────────────────────

    def _on_save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Annotated Image",
            os.path.expanduser("~/Desktop/annotation.png"),
            "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)",
        )
        if not path:
            return
        fmt = "JPEG" if path.lower().endswith((".jpg", ".jpeg")) else "PNG"
        self._canvas.pixmap().save(path, fmt)

    def _on_copy(self):
        QApplication.clipboard().setPixmap(self._canvas.pixmap())

    def _on_done(self):
        if not self._emitted:
            self._emitted = True
            self.done.emit(self._canvas.pixmap())
        self.close()

    def _on_cancel(self):
        if not self._emitted:
            self._emitted = True
            self.cancelled.emit()
        self.close()

    # ── keyboard ──────────────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._on_cancel()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not self._canvas._text_edit:
                self._on_done()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent):
        if not self._emitted:
            self._emitted = True
            self.cancelled.emit()
        event.accept()

    # ── stylesheet ────────────────────────────────────────────────────────────

    def _apply_stylesheet(self):
        self.setStyleSheet("""

QMainWindow {
    background: #0F172A;
}

/* ── Toolbar ── */
#ann-toolbar {
    background: #1E293B;
    border-bottom: 1px solid #334155;
}

/* ── Section labels ── */
#ann-lbl {
    color: #475569;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}

/* ── All tool buttons ── */
#ann-tool-btn {
    background: transparent;
    border: 1.5px solid transparent;
    border-radius: 8px;
    color: #CBD5E1;
}
#ann-tool-btn:hover {
    background: #263348;
    border-color: #334155;
}
#ann-tool-btn:checked {
    background: #0C4A6E;
    border-color: #0EA5E9;
}
#ann-tool-btn:disabled {
    opacity: 0.25;
}

/* ── Done button ── */
#ann-btn-done {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #0EA5E9, stop:1 #0284C7);
    border: 1px solid #0284C7;
    border-radius: 8px;
    color: white;
    font-weight: 600;
}
#ann-btn-done:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #38BDF8, stop:1 #0EA5E9);
}
#ann-btn-done:pressed {
    background: #0369A1;
}

/* ── Separator ── */
#ann-sep {
    background: #334155;
    max-width: 1px;
    min-width: 1px;
    margin: 12px 6px;
}

/* ── Width slider ── */
QSlider::groove:horizontal {
    background: #334155;
    height: 4px;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #0EA5E9;
    border: 2px solid #0F172A;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}
QSlider::sub-page:horizontal {
    background: #0EA5E9;
    border-radius: 2px;
}

/* ── Font spinbox ── */
#ann-spin {
    background: #0F172A;
    border: 1.5px solid #334155;
    border-radius: 6px;
    padding: 3px 5px;
    font-size: 12px;
    color: #CBD5E1;
    min-height: 28px;
}
#ann-spin:focus { border-color: #0EA5E9; }
#ann-spin::up-button, #ann-spin::down-button {
    width: 16px; border: none; background: transparent;
}

/* ── Tooltip ── */
QToolTip {
    background: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 12px;
}

        """)
