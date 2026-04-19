"""
capture/fullscreen.py — One-shot primary screen grab.
Returns a QPixmap. No overlay needed.
"""

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap


def capture_fullscreen() -> QPixmap:
    """Grab the entire primary screen and return as QPixmap."""
    screen = QApplication.primaryScreen()
    return screen.grabWindow(0)