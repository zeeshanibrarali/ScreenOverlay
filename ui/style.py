"""
ui/style.py — SnipTool QSS stylesheets.
Dark theme (default, Win11-inspired with blue accent + Fluent depth)
"""

STYLESHEET = """
* {
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #E6EDF3;
    outline: none;
}

QMainWindow, QDialog {
    background: #1E1E1E;
}

QWidget {
    background: transparent;
}

/* ───────────────── Toolbar ───────────────── */

#toolbar {
    background: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 #2B2F36,
        stop:1 #23272E
    );
    border-bottom: 1px solid #3A3F46;
}

#toolbar-label {
    font-size: 15px;
    font-weight: 600;
    color: #E6EDF3;
    letter-spacing: 1px;
}

/* ───────────────── Buttons ───────────────── */

/* ---------------- Text & Mixed Buttons ---------------- */
QPushButton {
    border-radius: 8px;
    background: transparent;
    border: 1px solid transparent;
    padding: 0 14px;
    min-height: 34px;
}

QPushButton:hover {
    background: rgba(255,255,255,0.06);
    border-color: rgba(76,194,255,0.4);
}

QPushButton:pressed {
    background: rgba(255,255,255,0.10);
}

/* Recording active state */
QPushButton[recording="true"] {
    background: rgba(248,81,73,0.15);
    border: 1px solid #F85149;
    color: #F85149;
}

/* Card delete button */
#card-delete-btn {
    color: #E6EDF3;
    background: rgba(255,255,255,0.04);
    border: 1px solid transparent;
    border-radius: 6px;
}

#card-delete-btn:hover {
    background: rgba(248,81,73,0.15);
    border: 1px solid #F85149;
    color: #F85149;
}

/* ---------------- Icon-only Buttons (Toolbars, Editors) ---------------- */
QToolButton {
    border-radius: 8px;
    background: transparent;
    border: none;
    padding: 0;
    min-height: 34px;
}

QToolButton:hover {
    background: rgba(255,255,255,0.06);
    border-color: rgba(76,194,255,0.4);
}

QToolButton:pressed {
    background: rgba(255,255,255,0.10);
}

/* Optional: scale icons consistently */
QToolButton::icon {
    width: 20px;
    height: 20px;
}

/* ───────────────── Dropdown Buttons (Snap, Record, Extract) ───────────────── */

#btn-image-menu,
#btn-extract-menu {
    background: #1F242B;
    border: 1px solid #30363D;
    color: #E6EDF3;
    min-width: 120px;
}

#btn-image-menu:hover,
#btn-extract-menu:hover {
    background: #2A3038;
    border-color: #4CC2FF;
    color: #4CC2FF;
}

#btn-image-menu::menu-button,
#btn-extract-menu::menu-button {
    border-left: 1px solid #30363D;
    width: 20px;
    background: transparent;
}

#btn-image-menu::menu-arrow,
#btn-extract-menu::menu-arrow {
    width: 12px;
    height: 12px;
}

/* Recording active state for Record button (special overrides) */
#btn-image-menu[recording="true"],
#btn-extract-menu[recording="true"] {
    background: rgba(248,81,73,0.15);
    border-color: #F85149;
    color: #F85149;
}

/* ───────────────── Extract Button (legacy, now unused but kept for safety) ───────────────── */
#btn-extract,
#btn-s3-sync {
    background: #1F242B;
    border: 1px solid #30363D;
    color: #E6EDF3;
}

#btn-extract:hover,
#btn-s3-sync:hover {
    background: rgba(76,194,255,0.12);
    border-color: #4CC2FF;
    color: #4CC2FF;
}

#btn-extract:pressed,
#btn-s3-sync:pressed {
    background: rgba(76,194,255,0.18);
}

/* ───────────────── More Button ───────────────── */
#btn-more {
    background: #21262d;
    border: 1px solid #30363d;
    border-radius: 8px;
    color: #7d8590;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 2px;
    min-width: 36px;
    max-width: 36px;
}

#btn-more:hover {
    background: #30363d;
    border-color: #58a6ff;
    color: #e6edf3;
}

#btn-more:pressed {
    background: #1f2428;
}

#btn-more::menu-indicator {
    image: none;
    width: 0;
}

/* ───────────────── Discard Button ───────────────── */
#btn-discard {
    background: transparent;
    border: 1px solid #f85149;
    border-radius: 8px;
    color: #f85149;
    padding: 0 12px;
    font-size: 12px;
}
#btn-discard:hover {
    background: #3d0d0d;
    border-color: #ff6b6b;
    color: #ff6b6b;
}

/* ───────────────── Menu ───────────────── */
#toolbar-menu {
    background: #161B22;
    border: 1px solid #30363D;
    border-radius: 8px;
    padding: 4px;
}

#toolbar-menu::item {
    padding: 8px 16px;
    border-radius: 6px;
}

#toolbar-menu::item:selected {
    background: rgba(76,194,255,0.15);
    color: #4CC2FF;
}

/* ───────────────── Separator ───────────────── */
QFrame#v-sep {
    background: #3A3F46;
    max-width: 1px;
    min-width: 1px;
    min-height: 22px;
    max-height: 22px;
    margin: 0 8px;
}

/* ───────────────── Live Recording Pill ───────────────── */
QFrame#rec-pill {
    background: #21262d;
    border: 1px solid #30363d;
    border-radius: 12px;
    padding: 2px 8px;
}

QLabel#rec-dot {
    color: #ff5f56;
    font-size: 10px;
}

QLabel#rec-timer {
    color: #e6edf3;
    font-family: "JetBrains Mono","Consolas",monospace;
    font-size: 12px;
    font-weight: 600;
}

/* ───────────────── Tabs ───────────────── */
QTabWidget::pane {
    border: none;
    background: #1E1E1E;
}

QTabBar {
    background: #2B2B2B;
    border-bottom: 1px solid #3A3A3A;
}

QTabBar::tab {
    background: transparent;
    color: #9D9D9D;
    padding: 10px 24px;
    border-bottom: 2px solid transparent;
}

QTabBar::tab:selected {
    color: #4CC2FF;
    border-bottom: 2px solid #4CC2FF;
}

QTabBar::tab:hover:!selected {
    color: #FFFFFF;
    background: rgba(255,255,255,0.08);
}

/* ───────────────── Cards ───────────────── */
MediaCard {
    background: #262B32;
    border: 1px solid #3A3F46;
    border-radius: 12px;
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
}

MediaCard:hover {
    border-color: #4CC2FF;
    background: #2F3540;
}

/* ───────────────── Scrollbar ───────────────── */
QScrollBar:vertical {
    background: transparent;
    width: 8px;
}

QScrollBar::handle:vertical {
    background: #444;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #555;
}

/* ───────────────── StatusBar ───────────────── */
QStatusBar {
    background: #2B2B2B;
    color: #7D8590;
    border-top: 1px solid #3A3A3A;
}

/* ───────────────── Tooltips ───────────────── */
QToolTip {
    background: #2B2B2B;
    border: 1px solid #444;
    border-radius: 6px;
    padding: 4px 10px;
}
"""