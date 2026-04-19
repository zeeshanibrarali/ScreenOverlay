"""
main.py — SnipTool entry point.

Responsibilities:
  - Create QApplication with high-DPI support.
  - Instantiate Database, MainWindow, and SystemTray.
  - Wire tray signals to window actions.
  - Register a global hotkey (Win+Shift+S style) via keyboard if available.
  - Start the Qt event loop.
"""

import sys
if sys.platform == "win32":
    import pythoncom
    pythoncom.CoInitialize()
    
import sys
import os

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon

from ui.main_window import MainWindow
from ui.tray import SystemTray
from storage.file_store import FileStore


def _apply_app_icon(app: QApplication):
    """Set a programmatic app icon (reuses the tray icon painter)."""
    from ui.tray import _make_tray_icon
    app.setWindowIcon(_make_tray_icon(64))


def _register_hotkeys(window: MainWindow):
    """
    Optional: register a global hotkey for region capture.
    Requires 'keyboard' package (pip install keyboard).
    Silently skips if unavailable or on non-Windows.
    """
    try:
        import keyboard  # type: ignore
        # Win+Shift+S  →  region capture (mirrors Windows Snipping Tool)
        keyboard.add_hotkey("win+shift+s", lambda: QTimer.singleShot(0, window._on_capture_region))
    except Exception:
        pass


def main():
    # ── High-DPI ─────────────────────────────────────────────────────────────
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("SnipTool")
    app.setApplicationDisplayName("SnipTool")
    app.setOrganizationName("SnipTool")
    # Prevent quitting when the main window is hidden (tray mode)
    app.setQuitOnLastWindowClosed(False)

    _apply_app_icon(app)

    # ── Core objects ─────────────────────────────────────────────────────────
    tray = SystemTray()
    store = FileStore()          # creates ~/.sniptool/captures/ if needed
    win = MainWindow(store, tray=tray)

    # ── Tray → window wiring ─────────────────────────────────────────────────
    tray.show_window_requested.connect(lambda: (win.show(), win.raise_(), win.activateWindow()))
    tray.region_capture_requested.connect(win._on_capture_region)
    tray.fullscreen_capture_requested.connect(win._on_capture_fullscreen)
    tray.quit_requested.connect(_quit(app, win))

    # ── Optional global hotkeys ───────────────────────────────────────────────
    _register_hotkeys(win)

    # ── Show window ───────────────────────────────────────────────────────────
    win.show()
    sys.exit(app.exec())


def _quit(app: QApplication, win: MainWindow):
    """Returns a callable that cleans up and exits."""
    def _do_quit():
        win._cleanup()
        app.quit()
    return _do_quit


if __name__ == "__main__":
    main()
