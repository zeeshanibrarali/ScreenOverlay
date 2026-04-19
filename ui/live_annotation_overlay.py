"""
ui/live_annotation_overlay.py — Full‑featured annotation overlay.
- Drawing tools: pen, highlighter, eraser, shapes (rect, ellipse, arrow), text
- Undo/redo (undo only, step‑by‑step)
- Hideable toolbar (excluded from screen capture)
- Smooth eraser preview
- Post‑recording format popup
- Separate Mic, System Audio, and AI Transcription toggle buttons
"""
from __future__ import annotations

import threading
from typing import List, Optional, Dict, Any

import numpy as np

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QToolButton, QApplication, QColorDialog,
    QDialog, QVBoxLayout, QPushButton, QInputDialog
)
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QSize, QPoint, QRect
from PySide6.QtGui import (
    QColor, QPainter, QPainterPath, QPen, QPixmap, QImage,
    QBrush, QFont, QIcon, QPolygonF
)

# ----------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------
PEN      = "pen"
HI       = "hi"
ERASE    = "erase"
TEXT     = "text"
RECT     = "rect"
ELLIPSE  = "ellipse"
ARROW    = "arrow"

_OVERLAY_FLAGS_DRAW = (
    Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window
)
_OVERLAY_FLAGS_INTERACT = (
    Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window
    | Qt.WindowTransparentForInput
)

# ----------------------------------------------------------------------
# Windows API for excluding window from screen capture
# ----------------------------------------------------------------------
def _exclude_window_from_capture(win_id: int) -> None:
    """Exclude a window from screen capture (Windows 10 2004+)."""
    try:
        import ctypes
        WDA_EXCLUDEFROMCAPTURE = 0x00000011
        ctypes.windll.user32.SetWindowDisplayAffinity(win_id, WDA_EXCLUDEFROMCAPTURE)
    except (ImportError, AttributeError, OSError):
        pass  # Non‑Windows or unsupported version

# ----------------------------------------------------------------------
# Helper functions
# ----------------------------------------------------------------------
def _qimage_to_bgra_np(img: QImage) -> np.ndarray:
    """Convert QImage to BGRA numpy array for annotation export."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    raw = img.bits()
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4).copy()

def _smooth_path(pts: List[QPointF]) -> QPainterPath:
    """Create a smooth QPainterPath from a list of points (quadratic beziers)."""
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(pts[0])
    if len(pts) < 3:
        for pt in pts[1:]:
            path.lineTo(pt)
        return path
    for i in range(1, len(pts) - 1):
        c = QPointF((pts[i].x() + pts[i+1].x()) / 2,
                    (pts[i].y() + pts[i+1].y()) / 2)
        path.quadTo(pts[i], c)
    path.lineTo(pts[-1])
    return path

def _mk_icon(ch: str, color: str = "#CBD5E1") -> QIcon:
    """Create a simple icon with a character."""
    px = QPixmap(20, 20)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setFont(QFont("Segoe UI Symbol", 13))
    p.setPen(QColor(color))
    p.drawText(px.rect(), Qt.AlignCenter, ch)
    p.end()
    return QIcon(px)

# ----------------------------------------------------------------------
# Styling and widget factories
# ----------------------------------------------------------------------
_BTN_SS = """
    QToolButton {
        background: rgba(15,23,42,0.95);
        border: 1px solid rgba(148,163,184,0.25);
        border-radius: 6px;
    }
    QToolButton:hover   { background: rgba(51,65,85,0.97); border-color: rgba(148,163,184,0.6); }
    QToolButton:checked { background: rgba(14,165,233,0.3); border-color: #0EA5E9; }
"""

def _tb(ch: str, tip: str, color: str = "#CBD5E1",
        w: int = 34, h: int = 34, checkable: bool = False) -> QToolButton:
    """Create a styled toolbar button."""
    btn = QToolButton()
    btn.setFixedSize(w, h)
    btn.setToolTip(tip)
    btn.setIcon(_mk_icon(ch, color))
    btn.setIconSize(QSize(20, 20))
    btn.setCheckable(checkable)
    btn.setStyleSheet(_BTN_SS)
    return btn

class _Swatch(QToolButton):
    """Color swatch button."""
    picked = Signal(QColor)

    def __init__(self, c: QColor, parent=None):
        super().__init__(parent)
        self.setFixedSize(28, 28)
        self._c = c
        self._refresh()
        self.setToolTip("Pen colour")
        self.clicked.connect(self._pick)
        self.setStyleSheet("QToolButton{border:none;background:transparent;}")

    def set_color(self, c: QColor):
        self._c = c
        self._refresh()

    @property
    def color(self) -> QColor:
        return self._c

    def _refresh(self):
        px = QPixmap(22, 22)
        px.fill(self._c)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 80), 1.5))
        p.drawRoundedRect(QRectF(.75, .75, 20.5, 20.5), 4, 4)
        p.end()
        self.setIcon(QIcon(px))
        self.setIconSize(QSize(22, 22))

    def _pick(self):
        c = QColorDialog.getColor(self._c, self, "Pen colour")
        if c.isValid():
            self._c = c
            self._refresh()
            self.picked.emit(c)

class _SizeDot(QWidget):
    """Visual indicator of current stroke size."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(28, 28)
        self._d = 6
        self._c = QColor("#F03E3E")

    def update_state(self, diam: int, color: QColor):
        self._d = max(2, min(diam, 22))
        self._c = color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QBrush(self._c))
        p.setPen(Qt.NoPen)
        o = (28 - self._d) // 2
        p.drawEllipse(o, o, self._d, self._d)

# ----------------------------------------------------------------------
# Restore button (appears when toolbar is hidden)
# ----------------------------------------------------------------------
class _RestoreButton(QPushButton):
    def __init__(self, toolbar, parent=None):
        super().__init__(parent)
        self._toolbar = toolbar
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setText("🖌 Show Toolbar")
        self.setFixedSize(130, 32)
        self.setStyleSheet("""
            QPushButton {
                background: rgba(15,23,42,0.95);
                color: #CBD5E1;
                border: 1px solid #0EA5E9;
                border-radius: 8px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover {
                background: #1E293B;
                border-color: #38BDF8;
            }
        """)
        self.clicked.connect(self._restore)
        self.hide()
        self._exclude_from_capture()

    def _exclude_from_capture(self):
        if self.winId():
            _exclude_window_from_capture(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        self._exclude_from_capture()

    def _restore(self):
        self._toolbar.show()
        self._toolbar.raise_()
        self.hide()

    def show_at(self, pos: QPoint):
        self.move(pos)
        self.show()
        self.raise_()
        self._exclude_from_capture()

# ----------------------------------------------------------------------
# Mini floating toolbar
# ----------------------------------------------------------------------
class _MiniToolbar(QWidget):
    tool_changed           = Signal(str)
    color_changed          = Signal(QColor)
    size_changed           = Signal(int)
    clear_all              = Signal()
    undo                   = Signal()
    stop_clicked           = Signal()
    discard_clicked        = Signal()
    mic_toggled            = Signal(bool)
    system_audio_toggled   = Signal(bool)
    interact_toggled       = Signal(bool)
    transcription_toggled  = Signal(bool)   # ← NEW

    _TOOL_DEF = {
        PEN: 3,  HI: 14,  ERASE: 18,
        RECT: 2, ELLIPSE: 2, ARROW: 3,
        TEXT: 24
    }
    _TOOL_MAX = {
        PEN: 20, HI: 30,  ERASE: 40,
        RECT: 20, ELLIPSE: 20, ARROW: 20,
        TEXT: 72
    }
    _TOOL_MIN = {
        PEN: 1,  HI: 8,   ERASE: 8,
        RECT: 1,  ELLIPSE: 1,  ARROW: 1,
        TEXT: 8
    }

    def __init__(self):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._drag     = False
        self._drag_off = QPoint()
        self._tool     = PEN
        self._size     = 3
        self._mic_on   = True
        self._sys_audio_on = True
        self._interact = False
        self._transcription_on = False   # ← NEW
        self._restore_btn = _RestoreButton(self)
        self._build()
        self.adjustSize()
        self._exclude_from_capture()

    def _exclude_from_capture(self):
        if self.winId():
            _exclude_window_from_capture(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        self._restore_btn.hide()
        self._exclude_from_capture()

    def _hide_toolbar(self):
        pos = self.pos() + QPoint(10, 10)
        self.hide()
        self._restore_btn.show_at(pos)

    def _build(self):
        lo = QHBoxLayout(self)
        lo.setContentsMargins(10, 7, 10, 7)
        lo.setSpacing(4)

        # Drawing tools
        self._btn_pen = _tb("✏", "Pen", "#FDA4AF", checkable=True)
        self._btn_pen.setChecked(True)
        self._btn_hi  = _tb("▌", "Highlighter", "#FDE68A", checkable=True)
        self._btn_era = _tb("⌫", "Eraser", "#94A3B8", checkable=True)
        self._btn_pen.clicked.connect(lambda: self._pick_tool(PEN))
        self._btn_hi.clicked.connect(lambda: self._pick_tool(HI))
        self._btn_era.clicked.connect(lambda: self._pick_tool(ERASE))
        for b in (self._btn_pen, self._btn_hi, self._btn_era):
            lo.addWidget(b)

        lo.addSpacing(4)

        # Shape tools
        self._btn_rect = _tb("□", "Rectangle", "#60A5FA", checkable=True)
        self._btn_ellipse = _tb("○", "Ellipse", "#60A5FA", checkable=True)
        self._btn_arrow = _tb("→", "Arrow", "#60A5FA", checkable=True)
        self._btn_rect.clicked.connect(lambda: self._pick_tool(RECT))
        self._btn_ellipse.clicked.connect(lambda: self._pick_tool(ELLIPSE))
        self._btn_arrow.clicked.connect(lambda: self._pick_tool(ARROW))
        lo.addWidget(self._btn_rect)
        lo.addWidget(self._btn_ellipse)
        lo.addWidget(self._btn_arrow)

        # Text tool
        self._btn_text = _tb("T", "Text", "#A78BFA", checkable=True)
        self._btn_text.clicked.connect(lambda: self._pick_tool(TEXT))
        lo.addWidget(self._btn_text)

        lo.addSpacing(4)

        self._swatch = _Swatch(QColor("#F03E3E"))
        self._swatch.picked.connect(self._on_color)
        lo.addWidget(self._swatch)

        self._dot = _SizeDot()
        self._dot.update_state(6, QColor("#F03E3E"))
        lo.addWidget(self._dot)

        bsm = _tb("−", "Smaller", w=26, h=26)
        bsm.clicked.connect(self._size_down)
        blg = _tb("+", "Larger",  w=26, h=26)
        blg.clicked.connect(self._size_up)
        lo.addWidget(bsm)
        lo.addWidget(blg)

        lo.addSpacing(4)

        bundo = _tb("↩", "Undo last", "#FBBF24")
        bundo.clicked.connect(self.undo)
        lo.addWidget(bundo)

        bclr = _tb("🗑", "Clear all", "#F87171")
        bclr.clicked.connect(self.clear_all)
        lo.addWidget(bclr)

        lo.addSpacing(8)

        self._timer = QLabel("00:00")
        self._timer.setStyleSheet(
            "color:#F87171;font-family:'Consolas';font-size:13px;"
            "font-weight:600;background:transparent;"
        )
        lo.addWidget(self._timer)

        lo.addSpacing(4)

        # Microphone button
        self._btn_mic = QToolButton()
        self._btn_mic.setFixedSize(32, 32)
        self._btn_mic.setCheckable(True)
        self._btn_mic.setChecked(False)
        self._btn_mic.setStyleSheet(_BTN_SS)
        self._btn_mic.clicked.connect(self._on_mic)
        self._refresh_mic()
        lo.addWidget(self._btn_mic)

        # System audio button
        self._btn_sys_audio = QToolButton()
        self._btn_sys_audio.setFixedSize(32, 32)
        self._btn_sys_audio.setCheckable(True)
        self._btn_sys_audio.setChecked(False)
        self._btn_sys_audio.setStyleSheet(_BTN_SS)
        self._btn_sys_audio.clicked.connect(self._on_system_audio)
        self._refresh_system_audio()
        lo.addWidget(self._btn_sys_audio)

        # ── AI Transcription button ── ← NEW
        self._btn_transcription = QToolButton()
        self._btn_transcription.setFixedSize(32, 32)
        self._btn_transcription.setCheckable(True)
        self._btn_transcription.setChecked(False)
        # self._btn_transcription.setStyleSheet(_BTN_SS)
        self._btn_transcription.clicked.connect(self._on_transcription)
        self._refresh_transcription()
        lo.addWidget(self._btn_transcription)
        # ── END AI Transcription button ──

        lo.addSpacing(4)

        self._btn_interact = QToolButton()
        self._btn_interact.setFixedSize(32, 32)
        self._btn_interact.setCheckable(True)
        self._btn_interact.setChecked(False)
        self._btn_interact.setStyleSheet(_BTN_SS)
        self._btn_interact.clicked.connect(self._on_interact)
        self._refresh_interact()
        lo.addWidget(self._btn_interact)

        lo.addSpacing(4)

        self._btn_hide = QToolButton()
        self._btn_hide.setFixedSize(32, 32)
        self._btn_hide.setIcon(_mk_icon("👁", "#94A3B8"))
        self._btn_hide.setToolTip("Hide toolbar (click restore button to show again)")
        self._btn_hide.setStyleSheet(_BTN_SS)
        self._btn_hide.clicked.connect(self._hide_toolbar)
        lo.addWidget(self._btn_hide)

        lo.addSpacing(4)

        bstop = QToolButton()
        bstop.setText("⏹  Stop")
        bstop.setFixedHeight(32)
        bstop.setStyleSheet("""
            QToolButton{background:#DC2626;color:white;border:none;
                border-radius:6px;padding:0 14px;font-weight:600;font-size:13px;}
            QToolButton:hover{background:#EF4444;}
            QToolButton:pressed{background:#B91C1C;}
        """)
        bstop.clicked.connect(self.stop_clicked)
        lo.addWidget(bstop)

        bdis = QToolButton()
        bdis.setText("✕ Discard")
        bdis.setFixedHeight(32)
        bdis.setStyleSheet("""
            QToolButton{background:rgba(15,23,42,0.95);color:#F87171;
                border:1px solid #F87171;border-radius:6px;
                padding:0 12px;font-weight:600;font-size:13px;}
            QToolButton:hover{background:#F87171;color:white;}
        """)
        bdis.clicked.connect(self.discard_clicked)
        lo.addWidget(bdis)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QBrush(QColor(15, 23, 42, 235)))
        p.setPen(QPen(QColor(148, 163, 184, 55), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)

    def set_elapsed(self, secs: int):
        m, s = divmod(secs, 60)
        self._timer.setText(f"{m:02d}:{s:02d}")

    def _pick_tool(self, tool: str):
        self._tool = tool
        self._btn_pen.setChecked(tool == PEN)
        self._btn_hi.setChecked(tool == HI)
        self._btn_era.setChecked(tool == ERASE)
        self._btn_rect.setChecked(tool == RECT)
        self._btn_ellipse.setChecked(tool == ELLIPSE)
        self._btn_arrow.setChecked(tool == ARROW)
        self._btn_text.setChecked(tool == TEXT)
        self._size = self._TOOL_DEF[tool]
        self.size_changed.emit(self._size)
        self._refresh_dot()
        self.tool_changed.emit(tool)

    def _on_color(self, c: QColor):
        self.color_changed.emit(c)
        self._refresh_dot()

    def _size_up(self):
        self._size = min(self._size + 2, self._TOOL_MAX[self._tool])
        self.size_changed.emit(self._size)
        self._refresh_dot()

    def _size_down(self):
        self._size = max(self._size - 2, self._TOOL_MIN[self._tool])
        self.size_changed.emit(self._size)
        self._refresh_dot()

    def _refresh_dot(self):
        self._dot.update_state(self._size * 2, self._swatch.color)

    # ---- Mic ----
    def _on_mic(self, checked: bool):
        self._mic_on = not checked
        self._refresh_mic()
        self.mic_toggled.emit(self._mic_on)

    def _refresh_mic(self):
        if self._mic_on:
            self._btn_mic.setIcon(_mk_icon("🎤", "#10B981"))
            self._btn_mic.setToolTip("Microphone on — click to mute")
        else:
            self._btn_mic.setIcon(_mk_icon("🔇", "#EF4444"))
            self._btn_mic.setToolTip("Microphone muted — click to unmute")
        self._btn_mic.setIconSize(QSize(18, 18))

    # ---- System Audio ----
    def _on_system_audio(self, checked: bool):
        self._sys_audio_on = not checked
        self._refresh_system_audio()
        self.system_audio_toggled.emit(self._sys_audio_on)

    def _refresh_system_audio(self):
        if self._sys_audio_on:
            self._btn_sys_audio.setIcon(_mk_icon("🔊", "#10B981"))
            self._btn_sys_audio.setToolTip("System audio on — click to mute")
        else:
            self._btn_sys_audio.setIcon(_mk_icon("🔇", "#EF4444"))
            self._btn_sys_audio.setToolTip("System audio muted — click to unmute")
        self._btn_sys_audio.setIconSize(QSize(18, 18))

    # ---- AI Transcription ---- ← NEW SECTION
    def _on_transcription(self, checked: bool):
        self._transcription_on = checked
        self._refresh_transcription()
        self.transcription_toggled.emit(self._transcription_on)

    # def _refresh_transcription(self):
    #     if self._transcription_on:
    #         self._btn_transcription.setIcon(_mk_icon("✦", "#A78BFA"))
    #         self._btn_transcription.setToolTip(
    #             "AI Transcription ON — will transcribe mic audio after recording stops"
    #         )
    #     else:
    #         self._btn_transcription.setIcon(_mk_icon("✦", "#475569"))
    #         self._btn_transcription.setToolTip(
    #             "AI Transcription OFF — click to enable (requires faster-whisper)"
    #         )
    #     self._btn_transcription.setIconSize(QSize(18, 18))


    def _refresh_transcription(self):
        if self._transcription_on:
            self._btn_transcription.setIcon(_mk_icon("✦", "#FFFFFF"))
            self._btn_transcription.setToolTip("AI Notes ON — will summarise after recording")
            self._btn_transcription.setStyleSheet("""
                QToolButton {
                    background: #DC2626;
                    border: 1px solid #EF4444;
                    border-radius: 6px;
                }
                QToolButton:hover { background: #EF4444; }
                QToolButton:checked { background: #DC2626; }
            """)
        else:
            self._btn_transcription.setIcon(_mk_icon("✦", "#475569"))
            self._btn_transcription.setToolTip("AI Notes OFF — click to enable (requires faster-whisper)")
            self._btn_transcription.setStyleSheet(_BTN_SS)
        self._btn_transcription.setIconSize(QSize(18, 18))
    # ---- END AI Transcription ----

    # ---- Interact ----
    def _on_interact(self, checked: bool):
        self._interact = checked
        self._refresh_interact()
        self.interact_toggled.emit(self._interact)

    def _refresh_interact(self):
        if self._interact:
            self._btn_interact.setIcon(_mk_icon("🖱", "#7DD3FC"))
            self._btn_interact.setToolTip("Interact mode — click to draw")
        else:
            self._btn_interact.setIcon(_mk_icon("✏", "#FDA4AF"))
            self._btn_interact.setToolTip("Draw mode — click to interact")
        self._btn_interact.setIconSize(QSize(18, 18))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = True
            self._drag_off = e.pos()

    def mouseMoveEvent(self, e):
        if self._drag:
            self.move(self.mapToGlobal(e.pos() - self._drag_off))

    def mouseReleaseEvent(self, e):
        self._drag = False

# ----------------------------------------------------------------------
# Save format dialog
# ----------------------------------------------------------------------

class SaveFormatDialog(QDialog):
    format_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Save Recording")
        self.setModal(True)
        self.setFixedSize(320, 220)
        self.setStyleSheet("""
            QDialog { background: #1E1E2E; color: #CDD6F4; }
            QLabel { font-size: 14px; font-weight: bold; }
            QPushButton {
                background: #313244; color: #CDD6F4;
                border: 1px solid #45475A; border-radius: 6px;
                padding: 8px; font-size: 13px; font-weight: 600;
            }
            QPushButton:hover { background: #45475A; }
            QPushButton:pressed { background: #585B70; }
        """)
        self._setup_ui()
        self._exclude_from_capture()

    def _exclude_from_capture(self):
        # Need to do it after the window is shown to have a valid winId
        if self.winId():
            _exclude_window_from_capture(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        self._exclude_from_capture()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        label = QLabel("Choose output format:")
        label.setAlignment(Qt.AlignCenter)
        layout.addWidget(label)

        self.btn_video = QPushButton("🎥 Video only")
        self.btn_video_mic = QPushButton("🎥🎤 Video + Mic")
        self.btn_mic = QPushButton("🎤 Mic only")
        self.btn_all = QPushButton("📦 All three formats")

        for btn in (self.btn_video, self.btn_video_mic, self.btn_mic, self.btn_all):
            layout.addWidget(btn)
            btn.clicked.connect(self._on_choice)

    def _on_choice(self):
        sender = self.sender()
        if sender == self.btn_video:
            fmt = "video"
        elif sender == self.btn_video_mic:
            fmt = "video_mic"
        elif sender == self.btn_mic:
            fmt = "mic"
        else:
            fmt = "all"
        self.format_selected.emit(fmt)
        self.accept()

# ----------------------------------------------------------------------
# Main annotation overlay
# ----------------------------------------------------------------------
class LiveAnnotationOverlay(QWidget):
    stop_requested            = Signal()
    discard_requested         = Signal()
    mic_toggled               = Signal(bool)
    system_audio_toggled      = Signal(bool)
    format_selected           = Signal(str)
    transcription_toggled     = Signal(bool)   # ← NEW

    def __init__(self, parent=None):
        super().__init__(parent, _OVERLAY_FLAGS_DRAW)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_AcceptTouchEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MouseNoMask, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

        screen = QApplication.primaryScreen()
        geo    = screen.geometry()
        self.setGeometry(geo)
        self._screen_w = geo.width()
        self._screen_h = geo.height()

        self._ann_px = QPixmap(self._screen_w, self._screen_h)
        self._ann_px.fill(Qt.transparent)
        self._lock   = threading.Lock()
        self._ann_np: Optional[np.ndarray] = None

        self._tool  = PEN
        self._color = QColor("#F03E3E")
        self._pen_w = 3
        self._hi_w  = 14
        self._era_w = 18
        self._shape_w = 2
        self._font_size = 24

        self._drawing = False
        self._pts:  List[QPointF] = []
        self._mpos: Optional[QPointF] = None

        self._current_shape: Optional[Dict[str, Any]] = None
        self._shape_start: Optional[QPointF] = None

        self._crop_rect: Optional[QRect] = None
        self._interact_mode = False

        self._undo_stack: List[Dict[str, Any]] = []

        self._toolbar = _MiniToolbar()
        self._toolbar.tool_changed.connect(self._on_tool)
        self._toolbar.color_changed.connect(lambda c: setattr(self, "_color", c))
        self._toolbar.size_changed.connect(self._on_size)
        self._toolbar.clear_all.connect(self._clear_all)
        self._toolbar.undo.connect(self._undo)
        self._toolbar.stop_clicked.connect(self._on_stop)
        self._toolbar.discard_clicked.connect(self.discard_requested)
        self._toolbar.mic_toggled.connect(self.mic_toggled)
        self._toolbar.system_audio_toggled.connect(self.system_audio_toggled)
        self._toolbar.interact_toggled.connect(self._on_interact_toggled)
        self._toolbar.transcription_toggled.connect(self.transcription_toggled)   # ← NEW

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def activate(self, crop_rect: Optional[QRect] = None):
        self._crop_rect = crop_rect

        screen = QApplication.primaryScreen()
        geo    = screen.geometry()
        self._screen_w = geo.width()
        self._screen_h = geo.height()
        self.setGeometry(geo)

        self._ann_px = QPixmap(self._screen_w, self._screen_h)
        self._ann_px.fill(Qt.transparent)
        with self._lock:
            self._ann_np = None
        self._undo_stack.clear()
        self._current_shape = None

        tb_hint = self._toolbar.sizeHint()
        tb_w    = tb_hint.width()
        tb_h    = tb_hint.height() + 6

        if crop_rect:
            cx = crop_rect.x() + (crop_rect.width() - tb_w) // 2
            cx = max(0, min(cx, self._screen_w - tb_w))
            if crop_rect.y() >= tb_h + 10:
                cy = crop_rect.y() - tb_h - 6
            else:
                cy = crop_rect.y() + crop_rect.height() + 6
                cy = min(cy, self._screen_h - tb_h - 6)
        else:
            cx = (self._screen_w - tb_w) // 2
            cy = 20

        self._toolbar.move(cx, cy)
        self._toolbar.show()

        self.showFullScreen()
        self._toolbar.raise_()
        self.activateWindow()
        self.setFocus()

    def deactivate(self):
        self._toolbar.hide()
        self._toolbar._restore_btn.hide()
        self.hide()

    def set_elapsed(self, secs: int):
        self._toolbar.set_elapsed(secs)

    def get_annotation_np(self) -> Optional[np.ndarray]:
        with self._lock:
            return self._ann_np.copy() if self._ann_np is not None else None

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
    def _on_interact_toggled(self, enabled: bool):
        self._interact_mode = enabled
        self.hide()
        self.setWindowFlag(Qt.WindowTransparentForInput, enabled)
        if enabled:
            self.setCursor(Qt.ArrowCursor)
        else:
            self.setCursor(Qt.CrossCursor)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_MouseNoMask, True)
        self.showFullScreen()
        self._toolbar.raise_()
        self.activateWindow()
        self.setFocus()

    def _on_stop(self):
        dialog = SaveFormatDialog(self)
        dialog.format_selected.connect(self.format_selected)
        dialog.exec()
        self.stop_requested.emit()

    def _on_tool(self, tool: str):
        self._tool = tool
        if not self._interact_mode:
            cursors = {
                PEN: Qt.CrossCursor,
                HI: Qt.CrossCursor,
                ERASE: Qt.BlankCursor,
                RECT: Qt.CrossCursor,
                ELLIPSE: Qt.CrossCursor,
                ARROW: Qt.CrossCursor,
                TEXT: Qt.IBeamCursor,
            }
            self.setCursor(cursors.get(tool, Qt.CrossCursor))

    def _on_size(self, v: int):
        if self._tool == TEXT:
            self._font_size = v
        elif self._tool in (PEN, RECT, ELLIPSE, ARROW):
            self._pen_w = v
            self._shape_w = v
        elif self._tool == HI:
            self._hi_w = v
        elif self._tool == ERASE:
            self._era_w = v

    def _clear_all(self):
        self._ann_px.fill(Qt.transparent)
        with self._lock:
            self._ann_np = None
        self._undo_stack.clear()
        self._current_shape = None
        self.update()

    def _undo(self):
        if not self._undo_stack:
            return
        self._undo_stack.pop()
        self._redraw_from_stack()

    def _redraw_from_stack(self):
        self._ann_px.fill(Qt.transparent)
        for action in self._undo_stack:
            typ = action["type"]
            if typ == "freehand":
                self._paint_freehand_action(action)
            elif typ == "shape":
                self._paint_shape_action(action)
            elif typ == "text":
                self._paint_text_action(action)
        self.update()
        arr = _qimage_to_bgra_np(self._ann_px.toImage())
        with self._lock:
            self._ann_np = arr

    def _paint_freehand_action(self, action: dict):
        path = _smooth_path(action["points"])
        p = QPainter(self._ann_px)
        p.setRenderHint(QPainter.Antialiasing)
        tool = action["tool"]
        color = action["color"]
        width = action["width"]
        if tool == HI:
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            p.setOpacity(.45)
            pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        elif tool == ERASE:
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            pen = QPen(Qt.transparent, width, Qt.SolidLine, Qt.RoundCap)
        else:
            pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()

    def _paint_shape_action(self, action: dict):
        shape = action["shape"]
        p = QPainter(self._ann_px)
        p.setRenderHint(QPainter.Antialiasing)
        self._paint_shape(p, shape)
        p.end()

    def _paint_text_action(self, action: dict):
        p = QPainter(self._ann_px)
        p.setRenderHint(QPainter.Antialiasing)
        font = QFont("Segoe UI", action["font_size"])
        p.setFont(font)
        fm = p.fontMetrics()
        text = action["text"]
        pos = action["pos"]
        color = action["color"]
        text_rect = fm.boundingRect(text)
        draw_pos = QPointF(pos.x(), pos.y() + text_rect.height())
        padding = 4
        bg_rect = QRectF(pos.x() - padding,
                         pos.y() - padding,
                         text_rect.width() + 2*padding,
                         text_rect.height() + 2*padding)
        p.setBrush(QBrush(QColor(0, 0, 0, 150)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(bg_rect, 6, 6)
        p.setPen(QPen(color))
        p.drawText(draw_pos, text)
        p.end()

    # ------------------------------------------------------------------
    # Clamp to crop
    # ------------------------------------------------------------------
    def _clamp_to_crop(self, pos: QPointF) -> QPointF:
        if self._crop_rect and self._crop_rect.isValid() and not self._crop_rect.isEmpty():
            rect = self._crop_rect
            x = max(rect.left(), min(pos.x(), rect.right()))
            y = max(rect.top(), min(pos.y(), rect.bottom()))
            return QPointF(x, y)
        return pos

    # ------------------------------------------------------------------
    # Mouse events
    # ------------------------------------------------------------------
    def mousePressEvent(self, e):
        if self._toolbar.geometry().contains(e.globalPosition().toPoint()):
            e.ignore()
            return
        if e.button() == Qt.LeftButton and not self._interact_mode:
            pos = self._clamp_to_crop(QPointF(e.position()))
            self._drawing = True
            if self._tool in (PEN, HI, ERASE):
                self._pts = [pos]
            elif self._tool in (RECT, ELLIPSE, ARROW):
                self._shape_start = pos
                self._current_shape = None
            elif self._tool == TEXT:
                self._add_text_at(pos)
                self._drawing = False
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        self._mpos = self._clamp_to_crop(QPointF(e.position()))
        if not self._interact_mode and self._tool == ERASE:
            self.update()
        if self._drawing and not self._interact_mode:
            if self._tool in (PEN, HI, ERASE):
                self._pts.append(self._mpos)
            elif self._tool in (RECT, ELLIPSE, ARROW) and self._shape_start:
                self._current_shape = {
                    "type": self._tool,
                    "start": self._shape_start,
                    "end": self._mpos,
                    "color": self._color,
                    "width": self._shape_w,
                }
            self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drawing:
            if self._tool in (PEN, HI, ERASE):
                if len(self._pts) >= 2:
                    action = {
                        "type": "freehand",
                        "tool": self._tool,
                        "points": self._pts.copy(),
                        "color": self._color,
                        "width": self._pen_w if self._tool == PEN else (self._hi_w if self._tool == HI else self._era_w)
                    }
                    self._undo_stack.append(action)
                    self._flatten_freehand()
                self._pts = []
            elif self._tool in (RECT, ELLIPSE, ARROW) and self._current_shape:
                action = {
                    "type": "shape",
                    "shape": self._current_shape.copy()
                }
                self._undo_stack.append(action)
                self._flatten_shape(self._current_shape)
                self._current_shape = None
                self._shape_start = None
                self.update()
            self._drawing = False
            self.clearFocus()
            self._toolbar.raise_()
            self._toolbar.activateWindow()
        e.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.stop_requested.emit()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        if self._crop_rect:
            p.setClipRect(self._crop_rect)
        p.drawPixmap(0, 0, self._ann_px)
        if not self._interact_mode and self._drawing and self._tool in (PEN, HI, ERASE) and len(self._pts) >= 2:
            self._paint_preview_freehand(p)
        if not self._interact_mode and self._drawing and self._current_shape:
            self._paint_shape(p, self._current_shape, preview=True)
        if not self._interact_mode and self._tool == ERASE and self._mpos:
            r = self._era_w / 2
            p.setBrush(QBrush(QColor(255, 0, 0, 255)))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(self._mpos.x() - r, self._mpos.y() - r, r * 2, r * 2))
        p.setClipping(False)
        if self._crop_rect:
            p.setPen(QPen(QColor(0, 160, 255, 200), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self._crop_rect.adjusted(1, 1, -1, -1))
        p.end()

    def _paint_preview_freehand(self, p: QPainter):
        path = _smooth_path(self._pts)
        if self._tool == HI:
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            p.setOpacity(.45)
            pen = QPen(self._color, self._hi_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        elif self._tool == ERASE:
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setOpacity(1.0)
            pen = QPen(Qt.transparent, self._era_w, Qt.SolidLine, Qt.RoundCap)
        else:
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setOpacity(1.0)
            pen = QPen(self._color, self._pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

    def _paint_shape(self, p: QPainter, shape: dict, preview: bool = False):
        typ = shape["type"]
        start = shape["start"]
        end = shape["end"]
        color = shape["color"]
        width = max(1, shape["width"])
        pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if typ == RECT:
            rect = QRectF(start, end).normalized()
            p.drawRect(rect)
        elif typ == ELLIPSE:
            rect = QRectF(start, end).normalized()
            p.drawEllipse(rect)
        elif typ == ARROW:
            p.drawLine(start, end)
            line_vec = end - start
            length = (line_vec.x()**2 + line_vec.y()**2)**0.5
            if length < 5:
                return
            dx = line_vec.x() / length
            dy = line_vec.y() / length
            px = -dy
            py = dx
            arrow_size = 12 + width * 2
            base_center = QPointF(end.x() - dx * arrow_size, end.y() - dy * arrow_size)
            wing_offset = arrow_size * 0.6
            left_wing = QPointF(base_center.x() + px * wing_offset,
                                base_center.y() + py * wing_offset)
            right_wing = QPointF(base_center.x() - px * wing_offset,
                                 base_center.y() - py * wing_offset)
            arrow_poly = QPolygonF([end, left_wing, right_wing])
            old_brush = p.brush()
            p.setBrush(QBrush(color))
            p.drawPolygon(arrow_poly)
            p.setBrush(old_brush)

    # ------------------------------------------------------------------
    # Flattening
    # ------------------------------------------------------------------
    def _flatten_freehand(self):
        if len(self._pts) < 2:
            return
        path = _smooth_path(self._pts)
        p = QPainter(self._ann_px)
        p.setRenderHint(QPainter.Antialiasing)
        if self._tool == HI:
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            p.setOpacity(.45)
            pen = QPen(self._color, self._hi_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        elif self._tool == ERASE:
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            pen = QPen(Qt.transparent, self._era_w, Qt.SolidLine, Qt.RoundCap)
        else:
            pen = QPen(self._color, self._pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()
        arr = _qimage_to_bgra_np(self._ann_px.toImage())
        with self._lock:
            self._ann_np = arr

    def _flatten_shape(self, shape: dict):
        p = QPainter(self._ann_px)
        p.setRenderHint(QPainter.Antialiasing)
        self._paint_shape(p, shape)
        p.end()
        arr = _qimage_to_bgra_np(self._ann_px.toImage())
        with self._lock:
            self._ann_np = arr

    # ------------------------------------------------------------------
    # Text tool
    # ------------------------------------------------------------------
    def _add_text_at(self, pos: QPointF):
        text, ok = QInputDialog.getText(self, "Add Text", "Enter text:")
        if ok and text.strip():
            action = {
                "type": "text",
                "text": text,
                "pos": pos,
                "color": self._color,
                "font_size": self._font_size
            }
            self._undo_stack.append(action)
            p = QPainter(self._ann_px)
            p.setRenderHint(QPainter.Antialiasing)
            font = QFont("Segoe UI", self._font_size)
            p.setFont(font)
            fm = p.fontMetrics()
            text_rect = fm.boundingRect(text)
            draw_pos = QPointF(pos.x(), pos.y() + text_rect.height())
            padding = 4
            bg_rect = QRectF(pos.x() - padding,
                             pos.y() - padding,
                             text_rect.width() + 2*padding,
                             text_rect.height() + 2*padding)
            p.setBrush(QBrush(QColor(0, 0, 0, 150)))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(bg_rect, 6, 6)
            p.setPen(QPen(self._color))
            p.drawText(draw_pos, text)
            p.end()
            arr = _qimage_to_bgra_np(self._ann_px.toImage())
            with self._lock:
                self._ann_np = arr
            self.update()
            self.clearFocus()
            self._toolbar.raise_()
            self._toolbar.activateWindow()