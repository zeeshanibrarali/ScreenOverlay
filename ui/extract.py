"""
ui/extract.py — OcrWorker QThread + ExtractDialog.

Tesseract is bundled inside the app under:
  sniptool/tesseract/tesseract.exe
  sniptool/tesseract/tessdata/eng.traineddata

The path is resolved BEFORE pytesseract is imported so the package
finds the binary automatically — no user installation required.

Flow: caller passes a QPixmap → dialog shows thumbnail + starts OCR in background.
On finish: text populates the editable QPlainTextEdit.
save_image_requested(QPixmap) lets the main window save the region to DB.
"""

from __future__ import annotations

import io
import os
import sys

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QPlainTextEdit, QFrame, QApplication,
)
from PySide6.QtCore import Qt, Signal, QThread, QBuffer, QIODevice
from PySide6.QtGui import QPixmap


# ── resolve Tesseract path once at module load ────────────────────────────────

def _tesseract_base() -> str:
    """
    Return the directory that contains  tesseract/tesseract.exe.
    - Frozen (.exe via PyInstaller): directory of the executable.
    - Development (python main.py):  project root (two levels above this file).
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    # __file__ is  <project>/ui/extract.py  →  go up two levels
    return os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
    )


def _configure_tesseract():
    """
    Set pytesseract.tesseract_cmd and TESSDATA_PREFIX to the bundled binary.
    Called once inside OcrWorker.run() after confirming pytesseract is importable.
    """
    import pytesseract  # type: ignore  (only called when already confirmed importable)

    base      = _tesseract_base()
    tess_exe  = os.path.join(base, 'tesseract', 'tesseract.exe')
    tess_data = os.path.join(base, 'tesseract', 'tessdata')

    pytesseract.pytesseract.tesseract_cmd = tess_exe
    os.environ['TESSDATA_PREFIX']         = tess_data


# ── OCR worker ────────────────────────────────────────────────────────────────

class OcrWorker(QThread):
    finished = Signal(str)
    error    = Signal(str)   # "no_pytesseract" | "no_tesseract" | <message>

    def __init__(self, px: QPixmap):
        super().__init__()
        self._px = px

    def run(self):
        # 1 — confirm pytesseract package is available
        try:
            import pytesseract          # type: ignore
        except ImportError:
            self.error.emit("no_pytesseract")
            return

        # 2 — point pytesseract at our bundled binary BEFORE calling anything
        try:
            _configure_tesseract()
        except Exception as exc:
            self.error.emit(f"Tesseract config error: {exc}")
            return

        # 3 — convert QPixmap → PIL Image
        try:
            from PIL import Image       # type: ignore
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            self._px.save(buf, "PNG")
            buf.close()
            img = Image.open(io.BytesIO(bytes(buf.data())))
        except Exception as exc:
            self.error.emit(f"Image conversion error: {exc}")
            return

        # 4 — run OCR
        try:
            text = pytesseract.image_to_string(img)
            self.finished.emit(text.strip())
        except Exception as exc:
            name = type(exc).__name__
            if "TesseractNotFound" in name:
                self.error.emit("no_tesseract")
            else:
                self.error.emit(str(exc))


# ── Extract dialog ────────────────────────────────────────────────────────────

class ExtractDialog(QDialog):
    """
    Shows captured region thumbnail + OCR text result.
    Emits save_image_requested(QPixmap) when the user clicks Save Image.
    """
    save_image_requested = Signal(QPixmap)

    def __init__(self, px: QPixmap, parent=None):
        super().__init__(parent)
        self._px = px
        self.setWindowTitle("Extract — Text & Image")
        self.setMinimumWidth(520)
        self.setMinimumHeight(400)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowContextHelpButtonHint
        )
        self._build()
        self._start_ocr()

    # ── build ─────────────────────────────────────────────────────────────────

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(12)

        # Image thumbnail
        thumb_frame = QFrame()
        thumb_frame.setObjectName("extract-thumb")
        thumb_frame.setFixedHeight(180)
        tl = QVBoxLayout(thumb_frame)
        tl.setContentsMargins(0, 0, 0, 0)
        thumb_lbl = QLabel()
        scaled = self._px.scaled(488, 176, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        thumb_lbl.setPixmap(scaled)
        thumb_lbl.setAlignment(Qt.AlignCenter)
        tl.addWidget(thumb_lbl)
        layout.addWidget(thumb_frame)

        # Header row
        hdr = QHBoxLayout()
        txt_lbl = QLabel("Extracted text")
        txt_lbl.setObjectName("extract-section-title")
        hdr.addWidget(txt_lbl)
        hdr.addStretch()
        self._char_lbl = QLabel("Running OCR…")
        self._char_lbl.setObjectName("extract-meta")
        hdr.addWidget(self._char_lbl)
        layout.addLayout(hdr)

        # Text area
        self._text_edit = QPlainTextEdit()
        self._text_edit.setPlaceholderText("Extracting text from image…")
        self._text_edit.setMinimumHeight(110)
        self._text_edit.textChanged.connect(self._update_char_count)
        layout.addWidget(self._text_edit)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        b_copy = QPushButton("Copy Text")
        b_copy.setObjectName("extract-btn-accent")
        b_copy.setFixedHeight(32)
        b_copy.clicked.connect(self._copy_text)

        b_save = QPushButton("Save Image to Library")
        b_save.setObjectName("extract-btn-secondary")
        b_save.setFixedHeight(32)
        b_save.clicked.connect(self._save_image)

        b_close = QPushButton("Close")
        b_close.setObjectName("extract-btn-ghost")
        b_close.setFixedHeight(32)
        b_close.clicked.connect(self.accept)

        btn_row.addWidget(b_copy)
        btn_row.addWidget(b_save)
        btn_row.addStretch()
        btn_row.addWidget(b_close)
        layout.addLayout(btn_row)

    # ── OCR ───────────────────────────────────────────────────────────────────

    def _start_ocr(self):
        self._worker = OcrWorker(self._px)
        self._worker.finished.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_done(self, text: str):
        self._text_edit.setPlainText(text if text else "(No text found)")
        self._update_char_count()

    def _on_error(self, code: str):
        messages = {
            "no_pytesseract": (
                "pytesseract package not found.\n\n"
                "Run:  pip install pytesseract"
            ),
            "no_tesseract": (
                "Tesseract binary not found at the expected path.\n\n"
                "Expected location:\n"
                f"  {os.path.join(_tesseract_base(), 'tesseract', 'tesseract.exe')}\n\n"
                "Copy tesseract.exe and tessdata/ folder there."
            ),
        }
        self._text_edit.setPlainText(messages.get(code, f"OCR error: {code}"))
        self._char_lbl.setText("OCR unavailable")

    # ── slots ─────────────────────────────────────────────────────────────────

    def _update_char_count(self):
        n = len(self._text_edit.toPlainText())
        self._char_lbl.setText(f"{n} characters")

    def _copy_text(self):
        t = self._text_edit.toPlainText()
        if t:
            QApplication.clipboard().setText(t)

    def _save_image(self):
        self.save_image_requested.emit(self._px)
        self.accept()
