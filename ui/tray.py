"""
ui/tray.py — System tray icon for SnipTool.
Creates a programmatic icon using QPainter — no external asset file needed.
Right‑click menu: compact with "More" submenu showing all actions & hotkeys.
"""
from PySide6.QtWidgets import QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen, QBrush
from PySide6.QtCore import Qt, Signal, QObject


def _make_tray_icon(size: int = 32) -> QIcon:
    """Draw a minimal scissors‑shape icon programmatically."""
    px = QPixmap(size, size)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)

    # Background circle
    p.setBrush(QBrush(QColor(88, 166, 255)))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)

    # X mark (scissors blades)
    p.setPen(QPen(Qt.white, 2.5, Qt.SolidLine, Qt.RoundCap))
    m = size // 4
    p.drawLine(m, m, size - m, size - m)
    p.drawLine(size - m, m, m, size - m)

    # Small circles at blade tips
    p.setBrush(QBrush(Qt.white))
    p.setPen(Qt.NoPen)
    r = max(2, size // 10)
    for pt in [(m, m), (size - m, size - m)]:
        p.drawEllipse(pt[0] - r, pt[1] - r, r * 2, r * 2)

    p.end()
    return QIcon(px)


class SystemTray(QObject):
    show_window_requested         = Signal()
    region_capture_requested      = Signal()
    fullscreen_capture_requested  = Signal()
    extract_requested             = Signal()
    smart_extract_requested       = Signal()
    ann_full_requested            = Signal()
    ann_region_requested          = Signal()
    quit_requested                = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tray = QSystemTrayIcon(parent)
        self._tray.setIcon(_make_tray_icon())
        self._tray.setToolTip("SnipTool")
        self._build_menu()
        self._tray.activated.connect(self._on_activated)
        self._tray.show()

    def _build_menu(self):
        menu = QMenu()

        # --- Main actions (always visible) ---
        act_show = menu.addAction("📂 Open SnipTool")
        act_show.triggered.connect(self.show_window_requested)

        menu.addSeparator()

        act_region = menu.addAction("📷 Capture Region  (Ctrl+Shift+S)")
        act_region.triggered.connect(self.region_capture_requested)

        act_full = menu.addAction("🖥 Fullscreen Capture  (Ctrl+Shift+F)")
        act_full.triggered.connect(self.fullscreen_capture_requested)

        menu.addSeparator()

        # --- More submenu (collapsible) ---
        more_menu = QMenu("More Actions", menu)
        more_menu.setIcon(QIcon.fromTheme("go-next"))


        more_menu.addSeparator()

        act_extract = more_menu.addAction("🔍 Text Extract (OCR)  (Ctrl+Shift+E)")
        act_extract.triggered.connect(self.extract_requested)

        act_smart = more_menu.addAction("🧠 Smart Extract  (Ctrl+Shift+D)")
        act_smart.triggered.connect(self.smart_extract_requested)

        more_menu.addSeparator()

        act_rec_full = more_menu.addAction("🎬 Record Fullscreen (Annotated)  (Ctrl+Shift+R)")
        act_rec_full.triggered.connect(self.ann_full_requested)

        act_rec_region = more_menu.addAction("🎬 Record Region (Annotated)  (Ctrl+Shift+T)")
        act_rec_region.triggered.connect(self.ann_region_requested)

        menu.addMenu(more_menu)

        menu.addSeparator()

        act_quit = menu.addAction("❌ Quit")
        act_quit.triggered.connect(self.quit_requested)

        self._tray.setContextMenu(menu)

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_window_requested.emit()

    def notify(self, title: str, message: str, duration_ms: int = 2500):
        self._tray.showMessage(
            title, message,
            QSystemTrayIcon.MessageIcon.Information,
            duration_ms
        )