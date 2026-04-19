"""
ui/hotkeys.py — Global hotkey manager.

Registers system‑wide hotkeys using pynput so captures work even when
the app is minimised to tray.

Default bindings:
  Ctrl+Shift+S   → region capture
  Ctrl+Shift+F   → fullscreen capture
  Ctrl+Shift+W   → window snip
  Ctrl+Shift+E   → text extract (OCR)
  Ctrl+Shift+D   → smart extract (detect + OCR)
  Ctrl+Shift+R   → fullscreen annotated recording
  Ctrl+Shift+T   → region annotated recording
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

HOTKEY_REGION        = "<ctrl>+<shift>+s"
HOTKEY_FULLSCREEN    = "<ctrl>+<shift>+f"
HOTKEY_WINDOW        = "<ctrl>+<shift>+w"
HOTKEY_EXTRACT       = "<ctrl>+<shift>+e"
HOTKEY_SMART_EXTRACT = "<ctrl>+<shift>+d"
HOTKEY_ANN_FULL      = "<ctrl>+<shift>+r"
HOTKEY_ANN_REGION    = "<ctrl>+<shift>+t"

PYNPUT_AVAILABLE = False
try:
    from pynput import keyboard as _kb  # type: ignore
    PYNPUT_AVAILABLE = True
except ImportError:
    pass


class HotkeyManager(QObject):
    region_triggered     = Signal()
    fullscreen_triggered = Signal()
    window_triggered     = Signal()
    extract_triggered    = Signal()
    smart_extract_triggered = Signal()
    ann_full_triggered   = Signal()
    ann_region_triggered = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._listener = None

    def start(self):
        if not PYNPUT_AVAILABLE:
            return
        bindings = {
            HOTKEY_REGION:        self.region_triggered.emit,
            HOTKEY_FULLSCREEN:    self.fullscreen_triggered.emit,
            HOTKEY_WINDOW:        self.window_triggered.emit,
            HOTKEY_EXTRACT:       self.extract_triggered.emit,
            HOTKEY_SMART_EXTRACT: self.smart_extract_triggered.emit,
            HOTKEY_ANN_FULL:      self.ann_full_triggered.emit,
            HOTKEY_ANN_REGION:    self.ann_region_triggered.emit,
        }
        try:
            self._listener = _kb.GlobalHotKeys(bindings)
            self._listener.start()
        except Exception:
            self._listener = None

    def stop(self):
        if self._listener:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None