"""
ui/tabs/base_tab.py — MediaCard widget + BaseTab grid with shared logic.

MediaCard: clickable card with thumbnail, metadata, and action buttons.
BaseTab:   QScrollArea + QGridLayout (4 cols), loads cards from DB row list.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, List, Dict, Any, Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QGridLayout,
    QFrame, QDialog, QApplication
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QPainter, QColor, QFont

CARD_W  = 220
CARD_H  = 230
THUMB_W = 220
THUMB_H = 140
COLS    = 4


# ── helpers ───────────────────────────────────────────────────────────────────

def _humanize_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _humanize_dt(iso: str) -> str:
    try:
        dt = datetime.strptime(iso, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso
    return dt.strftime("%b %d, %H:%M")


def _humanize_dur(secs: Optional[float]) -> str:
    if secs is None:
        return ""
    m, s = divmod(int(secs), 60)
    return f"{m}:{s:02d}"


def _placeholder_pixmap(
    w: int, h: int,
    icon: str = "?",
    color: QColor = None
) -> QPixmap:
    """Create a flat placeholder with centred icon text."""
    px = QPixmap(w, h)
    px.fill(color or QColor(33, 38, 45))
    p = QPainter(px)
    p.setPen(QColor(48, 54, 61))
    p.setFont(QFont("Segoe UI Emoji", 32))
    p.drawText(px.rect(), Qt.AlignCenter, icon)
    p.end()
    return px


# ── MediaCard ─────────────────────────────────────────────────────────────────

class MediaCard(QFrame):
    copy_requested   = Signal(int)
    save_requested   = Signal(int)
    delete_requested = Signal(int)
    view_requested   = Signal(int)

    def __init__(
        self,
        item_id: int,
        row: Dict[str, Any],
        thumbnail: QPixmap,
        parent=None,
    ):
        super().__init__(parent)
        self.item_id = item_id
        self.setFixedSize(CARD_W, CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        self._build(row, thumbnail)

    def _build(self, row: Dict[str, Any], thumb: QPixmap):
        layout = QVBoxLayout(self)
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Thumbnail ────────────────────────────────────────────────────────
        thumb_label = QLabel()
        thumb_label.setObjectName("card-thumb")
        thumb_label.setStyleSheet("background: transparent; border-radius: 12px;")
        thumb_label.setAttribute(Qt.WA_StyledBackground, True)
        thumb_label.setStyleSheet("""
            background: transparent;
            border-top-left-radius: 12px;
            border-top-right-radius: 12px;
        """)
        thumb_label.setFixedSize(THUMB_W, THUMB_H)
        thumb_label.setAlignment(Qt.AlignCenter)

        scaled = thumb.scaled(
            THUMB_W, THUMB_H,
            Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation
        )
        x_off = (scaled.width()  - THUMB_W) // 2
        y_off = (scaled.height() - THUMB_H) // 2
        
        # thumb_label.setPixmap(scaled.copy(x_off, y_off, THUMB_W, THUMB_H))
        from PySide6.QtGui import QPainterPath

        rounded = QPixmap(THUMB_W, THUMB_H)
        rounded.fill(Qt.transparent)

        p = QPainter(rounded)
        p.setRenderHint(QPainter.Antialiasing)

        path = QPainterPath()
        path.addRoundedRect(0, 0, THUMB_W, THUMB_H, 12, 12)
        p.setClipPath(path)

        p.drawPixmap(0, 0, scaled.copy(x_off, y_off, THUMB_W, THUMB_H))
        p.end()

        thumb_label.setPixmap(rounded)
        thumb_label.mousePressEvent = lambda _: self.view_requested.emit(self.item_id)
        layout.addWidget(thumb_label)

        # ── Metadata ─────────────────────────────────────────────────────────
        meta = QWidget()
        meta.setFixedHeight(CARD_H - THUMB_H)
        meta_layout = QVBoxLayout(meta)
        meta_layout.setContentsMargins(10, 6, 10, 6)
        meta_layout.setSpacing(2)

        # Mode badge + timestamp
        top_row = QHBoxLayout()
        mode_lbl = QLabel(row.get("capture_mode", "").replace("_", " ").title())
        mode_lbl.setObjectName("card-mode-label")
        top_row.addWidget(mode_lbl)
        top_row.addStretch()
        dt_lbl = QLabel(_humanize_dt(row.get("created_at", "")))
        dt_lbl.setObjectName("card-meta-label")
        top_row.addWidget(dt_lbl)
        meta_layout.addLayout(top_row)

        # Size / dimensions / duration
        size_str = _humanize_bytes(row.get("file_size") or 0)
        w, h = row.get("width"), row.get("height")
        if w and h:
            size_str = f"{w}×{h}  {size_str}"
        dur = row.get("duration_secs")
        if dur:
            size_str = f"{_humanize_dur(dur)}  {size_str}"
        info_lbl = QLabel(size_str)
        info_lbl.setObjectName("card-meta-label")
        meta_layout.addWidget(info_lbl)
        meta_layout.addStretch()

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)

        btn_copy = QPushButton("Copy")
        btn_copy.setObjectName("card-action-btn")
        btn_copy.setFixedHeight(24)
        btn_copy.clicked.connect(lambda: self.copy_requested.emit(self.item_id))

        btn_save = QPushButton("Save")
        btn_save.setObjectName("card-action-btn")
        btn_save.setFixedHeight(24)
        btn_save.clicked.connect(lambda: self.save_requested.emit(self.item_id))

        btn_del = QPushButton("✕")
        btn_del.setObjectName("card-delete-btn")
        btn_del.setFixedHeight(24)
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self.item_id))

        btn_row.addWidget(btn_copy)
        btn_row.addWidget(btn_save)
        btn_row.addStretch()
        btn_row.addWidget(btn_del)
        meta_layout.addLayout(btn_row)

        layout.addWidget(meta)


# ── BaseTab ───────────────────────────────────────────────────────────────────

class BaseTab(QWidget):
    """
    Shared grid tab.  Subclasses must implement:
      - media_type: str
      - _make_thumbnail(row, data) -> QPixmap
      - _on_copy(item_id, data)
      - _on_save(item_id, data, row)
      - _on_view(item_id, data, row)
    """

    count_changed = Signal(int)

    media_type: str = "image"
    empty_icon: str = "🖼"
    empty_hint: str = "Capture something to see it here."

    def __init__(
        self,
        db,
        get_data_fn: Callable[[int], Optional[bytes]],
        parent=None
    ):
        super().__init__(parent)
        self._db       = db
        self._get_data = get_data_fn
        self._cards: List[MediaCard] = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._grid = QGridLayout(self._container)
        self._grid.setContentsMargins(20, 20, 20, 20)
        self._grid.setSpacing(16)
        self._grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self._scroll.setWidget(self._container)
        root.addWidget(self._scroll)

        self._empty_widget = self._make_empty_state()
        root.addWidget(self._empty_widget)

    def _make_empty_state(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setAlignment(Qt.AlignCenter)

        icon = QLabel(self.empty_icon)
        icon.setObjectName("empty-icon")
        icon.setAlignment(Qt.AlignCenter)

        title = QLabel("Nothing here yet")
        title.setObjectName("empty-title")
        title.setAlignment(Qt.AlignCenter)

        hint = QLabel(self.empty_hint)
        hint.setObjectName("empty-hint")
        hint.setAlignment(Qt.AlignCenter)

        for w_ in (icon, title, hint):
            vl.addWidget(w_)
        vl.addSpacing(60)
        return w

    # ── public ────────────────────────────────────────────────────────────────

    def refresh(self):
        rows = self._db.list_by_type(self.media_type)
        self._rebuild_grid(rows)
        self.count_changed.emit(len(rows))

    # ── grid ──────────────────────────────────────────────────────────────────

    def _rebuild_grid(self, rows: List[Dict[str, Any]]):
        for card in self._cards:
            self._grid.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        if not rows:
            self._scroll.hide()
            self._empty_widget.show()
            return

        self._empty_widget.hide()
        self._scroll.show()

        for idx, row in enumerate(rows):
            thumb = self._load_thumbnail(row)
            card  = MediaCard(row["id"], row, thumb)
            card.copy_requested.connect(self._handle_copy)
            card.save_requested.connect(self._handle_save)
            card.delete_requested.connect(self._handle_delete)
            card.view_requested.connect(self._handle_view)
            self._grid.addWidget(card, idx // COLS, idx % COLS)
            self._cards.append(card)

    def _load_thumbnail(self, row: Dict[str, Any]) -> QPixmap:
        try:
            data = self._get_data(row["id"])
            if data:
                return self._make_thumbnail(row, data)
        except Exception:
            pass
        return _placeholder_pixmap(THUMB_W, THUMB_H, self.empty_icon)

    # ── handlers ──────────────────────────────────────────────────────────────

    def _handle_copy(self, item_id: int):
        data = self._get_data(item_id)
        if data:
            self._on_copy(item_id, data)

    def _handle_save(self, item_id: int):
        rows = self._db.list_by_type(self.media_type)
        row  = next((r for r in rows if r["id"] == item_id), None)
        data = self._get_data(item_id)
        if data and row:
            self._on_save(item_id, data, row)

    def _handle_delete(self, item_id: int):
        self._db.delete(item_id)
        self.refresh()

    def _handle_view(self, item_id: int):
        rows = self._db.list_by_type(self.media_type)
        row  = next((r for r in rows if r["id"] == item_id), None)
        data = self._get_data(item_id)
        if data and row:
            self._on_view(item_id, data, row)

    # ── subclass contract ─────────────────────────────────────────────────────

    def _make_thumbnail(self, row: Dict[str, Any], data: bytes) -> QPixmap:
        raise NotImplementedError

    def _on_copy(self, item_id: int, data: bytes):
        pass

    def _on_save(self, item_id: int, data: bytes, row: Dict[str, Any]):
        pass

    def _on_view(self, item_id: int, data: bytes, row: Dict[str, Any]):
        pass