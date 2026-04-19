"""
ui/transcription_progress_dialog.py

A simple, modal progress dialog shown during AI transcription.
"""
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QProgressBar, QPushButton
from PySide6.QtCore import Qt, Signal


class TranscriptionProgressDialog(QDialog):
    """Modal dialog that shows transcription progress."""

    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Transcribing Audio")
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setModal(True)
        self.setFixedSize(320, 140)
        self.setStyleSheet("""
            QDialog {
                background: #1E1E2E;
                color: #CDD6F4;
                border: 1px solid #45475A;
                border-radius: 12px;
            }
            QLabel {
                font-size: 14px;
                font-weight: bold;
            }
            QProgressBar {
                border: 1px solid #45475A;
                border-radius: 6px;
                background: #313244;
                text-align: center;
                color: #CDD6F4;
            }
            QProgressBar::chunk {
                background: #14B8A6;
                border-radius: 6px;
            }
            QPushButton {
                background: #313244;
                color: #CDD6F4;
                border: 1px solid #45475A;
                border-radius: 6px;
                padding: 6px 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #45475A;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        self._status_label = QLabel("Preparing speech recognition...")
        self._status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._status_label)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 0)  # Indeterminate
        layout.addWidget(self._progress_bar)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self._on_cancel)
        layout.addWidget(self._cancel_btn, 0, Qt.AlignCenter)

        self._center()

    def _center(self):
        screen = self.screen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.center() - self.rect().center())

    def set_status(self, text: str):
        self._status_label.setText(text)

    def _on_cancel(self):
        self.cancelled.emit()
        self.reject()