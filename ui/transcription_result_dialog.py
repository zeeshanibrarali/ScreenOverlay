"""
ui/transcription_result_dialog.py

Polished dark-themed dialog showing AI transcription results:
  - Meeting Minutes  — bullet-point key topics discussed
  - Action Items     — checkable to-do list
  - Full Transcript  — timestamped, line-by-line in a scrollable area
"""
from __future__ import annotations

from typing import List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QLinearGradient
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QFrame, QTextEdit, QCheckBox,
    QApplication,
)

# ── Palette ───────────────────────────────────────────────────────────────────
_BG_DEEP    = "#0A0F1A"
_BG_CARD    = "#111827"
_BG_INPUT   = "#0D1521"
_BORDER     = "#1E2D42"
_AMBER      = "#F59E0B"
_AMBER_DIM  = "#78350F"
_TEAL       = "#14B8A6"
_TEAL_DIM   = "#0D7A73"
_PURPLE     = "#A78BFA"
_PURPLE_DIM = "#3B0764"
_TEXT_HI    = "#F1F5F9"
_TEXT_MID   = "#94A3B8"
_TEXT_LO    = "#475569"
_GREEN      = "#22C55E"

_DIALOG_SS = f"""
QDialog {{
    background: {_BG_DEEP};
    color: {_TEXT_HI};
}}
QLabel {{
    color: {_TEXT_HI};
    background: transparent;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: {_BG_CARD};
    width: 6px; margin: 0; border-radius: 3px;
}}
QScrollBar::handle:vertical {{
    background: {_BORDER}; border-radius: 3px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {_TEXT_LO}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QTextEdit {{
    background: {_BG_INPUT};
    color: {_TEXT_MID};
    border: 1px solid {_BORDER};
    border-radius: 6px;
    padding: 10px;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12px;
    selection-background-color: {_TEAL_DIM};
    line-height: 1.6;
}}
"""

_BTN_PRIMARY = f"""
QPushButton {{
    background: {_TEAL}; color: #000; border: none;
    border-radius: 6px; padding: 0 18px;
    font-weight: 700; font-size: 13px;
    font-family: 'Consolas', monospace; min-height: 34px;
}}
QPushButton:hover   {{ background: #1DD1BE; }}
QPushButton:pressed {{ background: {_TEAL_DIM}; color: #fff; }}
"""

_BTN_GHOST = f"""
QPushButton {{
    background: transparent; color: {_TEXT_MID};
    border: 1px solid {_BORDER}; border-radius: 6px;
    padding: 0 14px; font-size: 13px; min-height: 34px;
}}
QPushButton:hover   {{ border-color: {_TEXT_LO}; color: {_TEXT_HI}; }}
QPushButton:pressed {{ background: {_BG_CARD}; }}
"""

_CHECK_SS = f"""
QCheckBox {{
    color: {_TEXT_HI}; font-size: 13px; spacing: 10px;
}}
QCheckBox::indicator {{
    width: 18px; height: 18px;
    border: 1.5px solid {_BORDER};
    border-radius: 4px; background: {_BG_INPUT};
}}
QCheckBox::indicator:hover   {{ border-color: {_TEAL}; }}
QCheckBox::indicator:checked {{ background: {_TEAL}; border-color: {_TEAL}; }}
QCheckBox[done="true"] {{
    color: {_TEXT_LO}; text-decoration: line-through;
}}
"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _divider() -> QFrame:
    d = QFrame()
    d.setFrameShape(QFrame.HLine)
    d.setStyleSheet(
        f"background:{_BORDER}; border:none; min-height:1px; max-height:1px;"
    )
    return d


def _tag(text: str, fg: str, bg: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedHeight(20)
    lbl.setStyleSheet(
        f"background:{bg}; color:{fg}; border-radius:4px;"
        f" padding: 0 7px; font-size:10px; font-weight:700;"
        f" font-family:'Consolas',monospace;"
    )
    return lbl


def _section_header(title: str, color: str, tag_text: str,
                    tag_fg: str, tag_bg: str) -> QHBoxLayout:
    lo = QHBoxLayout()
    lbl = QLabel(title)
    lbl.setStyleSheet(
        f"color:{color}; font-size:13px; font-weight:700;"
        f" font-family:'Consolas',monospace; letter-spacing:1px;"
    )
    lo.addWidget(lbl)
    lo.addSpacing(8)
    lo.addWidget(_tag(tag_text, tag_fg, tag_bg))
    lo.addStretch()
    return lo


# ── Sub-widgets ───────────────────────────────────────────────────────────────

class _TodoRow(QWidget):
    def __init__(self, text: str, index: int, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        lo = QHBoxLayout(self)
        lo.setContentsMargins(12, 0, 12, 0)
        lo.setSpacing(10)

        num = QLabel(f"{index:02d}")
        num.setFixedWidth(24)
        num.setStyleSheet(
            f"color:{_TEXT_LO}; font-family:'Consolas',monospace;"
            f" font-size:11px; background:transparent;"
        )
        lo.addWidget(num)

        self._cb = QCheckBox(text)
        self._cb.setStyleSheet(_CHECK_SS)
        self._cb.stateChanged.connect(self._on_toggle)
        lo.addWidget(self._cb, 1)

        self.setStyleSheet(
            f"QWidget {{ background: {_BG_CARD}; border-radius: 6px; }}"
        )

    def _on_toggle(self, state: int):
        done = state == Qt.Checked
        self._cb.setProperty("done", "true" if done else "false")
        self._cb.style().unpolish(self._cb)
        self._cb.style().polish(self._cb)

    @property
    def text(self) -> str:
        return self._cb.text()

    @property
    def checked(self) -> bool:
        return self._cb.isChecked()


class _MinuteRow(QWidget):
    """Single bullet row for meeting minutes."""

    def __init__(self, text: str, index: int, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(36)
        lo = QHBoxLayout(self)
        lo.setContentsMargins(12, 6, 12, 6)
        lo.setSpacing(10)

        bullet = QLabel("•")
        bullet.setFixedWidth(14)
        bullet.setStyleSheet(
            f"color:{_PURPLE}; font-size:16px; background:transparent;"
        )
        lo.addWidget(bullet)

        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color:{_TEXT_HI}; font-size:13px; background:transparent;"
        )
        lo.addWidget(lbl, 1)

        self.setStyleSheet(
            f"QWidget {{ background: {_BG_CARD}; border-radius: 6px; }}"
        )


class _HeaderBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(64)

        lo = QHBoxLayout(self)
        lo.setContentsMargins(20, 0, 20, 0)

        icon_lbl = QLabel("◈")
        icon_lbl.setStyleSheet(
            f"color:{_TEAL}; font-size:22px; background:transparent;"
        )
        lo.addWidget(icon_lbl)
        lo.addSpacing(10)

        title = QLabel("AI Transcription")
        title.setStyleSheet(
            f"color:{_TEXT_HI}; font-size:17px; font-weight:700;"
            f" font-family:'Consolas',monospace; background:transparent;"
        )
        lo.addWidget(title)
        lo.addStretch()

        self._dot = QLabel("●")
        self._dot.setStyleSheet(
            f"color:{_GREEN}; font-size:10px; background:transparent;"
        )
        lo.addWidget(self._dot)
        lo.addSpacing(4)

        status = QLabel("COMPLETE")
        status.setStyleSheet(
            f"color:{_GREEN}; font-size:11px; font-weight:700;"
            f" font-family:'Consolas',monospace; background:transparent;"
            f" letter-spacing:2px;"
        )
        lo.addWidget(status)

        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(1200)
        self._blink_timer.timeout.connect(self._blink)
        self._blink_timer.start()
        self._dot_on = True

    def _blink(self):
        self._dot_on = not self._dot_on
        self._dot.setStyleSheet(
            f"color:{'#22C55E' if self._dot_on else '#14532D'};"
            f" font-size:10px; background:transparent;"
        )

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(_BG_CARD))
        grad = QLinearGradient(0, self.height() - 2, self.width(), self.height() - 2)
        grad.setColorAt(0.0,  QColor(0, 0, 0, 0))
        grad.setColorAt(0.35, QColor(_TEAL))
        grad.setColorAt(0.65, QColor(_AMBER))
        grad.setColorAt(1.0,  QColor(0, 0, 0, 0))
        p.fillRect(0, self.height() - 2, self.width(), 2, grad)


# ── Main dialog ───────────────────────────────────────────────────────────────

class TranscriptionResultDialog(QDialog):
    def __init__(
        self,
        transcript:      str,
        todos:           List[str],
        meeting_minutes: List[str],
        segments:        List[dict],
        json_path:       str,
        video_path:      str = "",
        parent=None,
    ):
        super().__init__(parent)
        self._transcript      = transcript
        self._todos           = todos
        self._minutes         = meeting_minutes
        self._segments        = segments   # [{"start_fmt": str, "text": str}, ...]
        self._json_path       = json_path
        self._video_path      = video_path
        self._todo_rows: list[_TodoRow] = []

        self.setWindowFlags(
            Qt.Dialog | Qt.WindowStaysOnTopHint | Qt.WindowCloseButtonHint
        )
        self.setWindowTitle("AI Transcription — SnipTool")
        self.setMinimumSize(720, 640)
        self.resize(800, 720)
        self.setStyleSheet(_DIALOG_SS)
        self._build()

    # ── Build ─────────────────────────────────────────────────────────────────

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(_HeaderBanner())

        # Scrollable body
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(f"background:{_BG_DEEP};")

        body = QWidget()
        body.setStyleSheet(f"background:{_BG_DEEP};")
        body_lo = QVBoxLayout(body)
        body_lo.setContentsMargins(20, 16, 20, 16)
        body_lo.setSpacing(16)

        # ── 1. Meeting Minutes ────────────────────────────────────────────────
        body_lo.addLayout(
            _section_header(
                "Meeting Minutes",
                _PURPLE,
                f" {len(self._minutes)} TOPICS ",
                _BG_DEEP,
                _PURPLE if self._minutes else _TEXT_LO,
            )
        )

        if self._minutes:
            for i, minute in enumerate(self._minutes, 1):
                body_lo.addWidget(_MinuteRow(minute, i))
        else:
            no_min = QLabel("  No key topics could be extracted.")
            no_min.setStyleSheet(
                f"color:{_TEXT_LO}; font-size:12px; font-style:italic;"
                f" background:{_BG_CARD}; border-radius:6px; padding:12px;"
            )
            body_lo.addWidget(no_min)

        body_lo.addWidget(_divider())

        # ── 2. Action Items ───────────────────────────────────────────────────
        body_lo.addLayout(
            _section_header(
                "Action Items",
                _AMBER,
                f" {len(self._todos)} FOUND ",
                _BG_DEEP,
                _AMBER if self._todos else _TEXT_LO,
            )
        )

        if self._todos:
            for i, item in enumerate(self._todos, 1):
                row = _TodoRow(item, i)
                self._todo_rows.append(row)
                body_lo.addWidget(row)
        else:
            no_items = QLabel("  No action items detected in this recording.")
            no_items.setStyleSheet(
                f"color:{_TEXT_LO}; font-size:12px; font-style:italic;"
                f" background:{_BG_CARD}; border-radius:6px; padding:12px;"
            )
            body_lo.addWidget(no_items)

        body_lo.addWidget(_divider())

        # ── 3. Full Transcript ────────────────────────────────────────────────
        word_count = len(self._transcript.split())
        body_lo.addLayout(
            _section_header(
                "Full Transcript",
                _TEAL,
                f" {word_count} WORDS ",
                _BG_DEEP,
                _TEAL_DIM,
            )
        )

        self._transcript_box = QTextEdit()
        self._transcript_box.setReadOnly(True)
        self._transcript_box.setMinimumHeight(160)

        # Build display text: timestamped lines if we have segments,
        # otherwise plain text
        if self._segments:
            lines = [
                f"[{seg['start_fmt']}]  {seg['text']}"
                for seg in self._segments
            ]
            display_text = "\n".join(lines)
        else:
            display_text = self._transcript

        self._transcript_box.setPlainText(display_text)
        body_lo.addWidget(self._transcript_box)

        body_lo.addStretch()

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # ── Footer ────────────────────────────────────────────────────────────
        footer = QWidget()
        footer.setFixedHeight(60)
        footer.setStyleSheet(
            f"background:{_BG_CARD}; border-top:1px solid {_BORDER};"
        )
        f_lo = QHBoxLayout(footer)
        f_lo.setContentsMargins(20, 0, 20, 0)
        f_lo.setSpacing(8)
        f_lo.addStretch()

        btn_copy_minutes = QPushButton("📋  Copy Minutes")
        btn_copy_minutes.setStyleSheet(_BTN_GHOST)
        btn_copy_minutes.clicked.connect(self._copy_minutes)
        f_lo.addWidget(btn_copy_minutes)

        btn_copy_todos = QPushButton("📋  Copy To-Dos")
        btn_copy_todos.setStyleSheet(_BTN_GHOST)
        btn_copy_todos.clicked.connect(self._copy_todos)
        f_lo.addWidget(btn_copy_todos)

        btn_copy_all = QPushButton("📋  Copy Transcript")
        btn_copy_all.setStyleSheet(_BTN_GHOST)
        btn_copy_all.clicked.connect(self._copy_transcript)
        f_lo.addWidget(btn_copy_all)

        btn_close = QPushButton("✓  Done")
        btn_close.setStyleSheet(_BTN_PRIMARY)
        btn_close.clicked.connect(self.accept)
        f_lo.addWidget(btn_close)

        root.addWidget(footer)

    # ── Copy helpers ──────────────────────────────────────────────────────────

    def _copy_minutes(self):
        if not self._minutes:
            return
        text = "\n".join(f"• {m}" for m in self._minutes)
        QApplication.clipboard().setText(text)

    def _copy_todos(self):
        if not self._todo_rows:
            return
        lines = "\n".join(
            f"{'[x]' if r.checked else '[ ]'} {r.text}"
            for r in self._todo_rows
        )
        QApplication.clipboard().setText(lines)

    def _copy_transcript(self):
        QApplication.clipboard().setText(self._transcript_box.toPlainText())