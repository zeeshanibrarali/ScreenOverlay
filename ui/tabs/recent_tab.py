"""
ui/tabs/recent_tab.py — Base class for Win11-style recent-item tabs.

Each tab shows:
  ┌──────────────────────────────────────────────────────────────────┐
  │                   [large preview / player]                       │
  │                                                                  │
  ├──────────────────────────────────────────────────────────────────┤
  │  filename.png   ·   2025-07-04 14:30   ·  1920×1080  ·  342 KB │
  │  [📋 Copy]  [💾 Save As]  [📂 Open Folder]  [🗑 Delete]        │
  └──────────────────────────────────────────────────────────────────┘

Empty state shows a centred placeholder icon + message.
The `count_changed` signal is emitted on every refresh so the parent tab
bar can update its badge (matches the old ImagesTab / VideosTab / AudioTab
contract that MainWindow expects).
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QFileDialog, QMessageBox, QFrame,
)
from PySide6.QtCore import Qt, Signal, QTimer, QBuffer, QIODevice, QSize
from PySide6.QtGui import QPixmap, QImage, QFont, QColor

from storage.file_store import FileStore


# ── tiny helpers ──────────────────────────────────────────────────────────────

def _fmt_ts(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d  %H:%M")
    except Exception:
        return iso

def _fmt_size(nb: int) -> str:
    if nb < 1024:       return f"{nb} B"
    if nb < 1_048_576:  return f"{nb/1024:.1f} KB"
    return f"{nb/1_048_576:.1f} MB"


# ── empty-state placeholder ───────────────────────────────────────────────────

class _EmptyState(QWidget):
    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(parent)
        lo = QVBoxLayout(self)
        lo.setAlignment(Qt.AlignCenter)
        lo.setSpacing(12)

        em = QLabel(icon)
        em.setAlignment(Qt.AlignCenter)
        em.setStyleSheet("font-size:52px; color:#4B5563;")
        lo.addWidget(em)

        lb = QLabel(text)
        lb.setAlignment(Qt.AlignCenter)
        lb.setStyleSheet("color:#6B7280; font-size:14px;")
        lo.addWidget(lb)


# ── info bar ──────────────────────────────────────────────────────────────────

class _InfoBar(QWidget):
    """Bottom strip: metadata labels + action buttons."""

    copy_clicked        = Signal()
    save_clicked        = Signal()
    folder_clicked      = Signal()
    delete_clicked      = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("info-bar")
        self.setFixedHeight(80)

        lo = QVBoxLayout(self)
        lo.setContentsMargins(18, 8, 18, 8)
        lo.setSpacing(6)

        # ── metadata row ──────────────────────────────────────────────────────
        self._meta = QLabel()
        self._meta.setObjectName("meta-label")
        self._meta.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lo.addWidget(self._meta)

        # ── action buttons ────────────────────────────────────────────────────
        btn_lo = QHBoxLayout()
        btn_lo.setSpacing(8)
        btn_lo.setContentsMargins(0, 0, 0, 0)

        self._btn_copy   = self._mk("📋  Copy",        "btn-action-copy")
        self._btn_save   = self._mk("💾  Save As",     "btn-action-save")
        self._btn_folder = self._mk("📂  Open Folder", "btn-action-folder")
        self._btn_delete = self._mk("🗑  Delete",      "btn-action-delete")

        self._btn_copy.clicked.connect(self.copy_clicked)
        self._btn_save.clicked.connect(self.save_clicked)
        self._btn_folder.clicked.connect(self.folder_clicked)
        self._btn_delete.clicked.connect(self.delete_clicked)

        for b in (self._btn_copy, self._btn_save, self._btn_folder, self._btn_delete):
            btn_lo.addWidget(b)
        btn_lo.addStretch()
        lo.addLayout(btn_lo)

    @staticmethod
    def _mk(text: str, obj: str) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(obj)
        b.setFixedHeight(28)
        return b

    def set_meta(self, entry: dict) -> None:
        parts = [entry.get("file_name", ""), _fmt_ts(entry.get("timestamp", ""))]
        if "width" in entry and "height" in entry:
            parts.append(f"{entry['width']}×{entry['height']}")
        if "duration_secs" in entry:
            m, s = divmod(int(entry["duration_secs"]), 60)
            parts.append(f"{m}:{s:02d}")
        parts.append(_fmt_size(entry.get("size_bytes", 0)))
        self._meta.setText("   ·   ".join(parts))


# ── RecentTabBase ─────────────────────────────────────────────────────────────

class RecentTabBase(QWidget):
    """
    Base for ImagesTab, VideosTab, AudioTab.

    Subclasses implement:
        _build_preview()  → QWidget   (the large preview area)
        _populate(entry)              (fill preview from a metadata dict)
        _clear_preview()              (reset preview to empty state)
        _copy_to_clipboard(entry)
        _ext_filter()     → str       (e.g. "PNG Images (*.png)")
    """
    count_changed = Signal(int)

    _MEDIA_TYPE:  str = ""           # set by subclass
    _EMPTY_ICON:  str = "📂"
    _EMPTY_TEXT:  str = "No captures yet"

    def __init__(self, store: FileStore, parent=None):
        super().__init__(parent)
        self._store   = store
        self._current: Optional[dict] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── preview area (fills remaining space) ──────────────────────────────
        self._preview_container = QWidget()
        self._preview_container.setObjectName("preview-container")
        self._preview_layout = QVBoxLayout(self._preview_container)
        self._preview_layout.setContentsMargins(0, 0, 0, 0)

        self._empty = _EmptyState(self._EMPTY_ICON, self._EMPTY_TEXT)
        self._preview_area = self._build_preview()

        self._preview_layout.addWidget(self._empty)
        self._preview_layout.addWidget(self._preview_area)
        self._preview_area.hide()

        root.addWidget(self._preview_container, 1)

        # ── separator ─────────────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setObjectName("tab-sep")
        root.addWidget(sep)

        # ── info bar ──────────────────────────────────────────────────────────
        self._info = _InfoBar()
        self._info.hide()
        self._info.copy_clicked.connect(self._on_copy)
        self._info.save_clicked.connect(self._on_save)
        self._info.folder_clicked.connect(self._on_open_folder)
        self._info.delete_clicked.connect(self._on_delete)
        root.addWidget(self._info)

    # ── subclass interface ────────────────────────────────────────────────────

    def _build_preview(self) -> QWidget:          raise NotImplementedError
    def _populate(self, entry: dict) -> None:     raise NotImplementedError
    def _clear_preview(self) -> None:             pass
    def _copy_to_clipboard(self, entry: dict):    pass
    def _ext_filter(self) -> str:                 return "All files (*.*)"

    # ── public ────────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        recents = self._store.get_recent(self._MEDIA_TYPE, count=1)
        total   = len(self._store.get_all(self._MEDIA_TYPE))
        self.count_changed.emit(total)

        if not recents:
            self._current = None
            self._empty.show()
            self._preview_area.hide()
            self._info.hide()
            return

        entry = recents[0]
        self._current = entry
        self._empty.hide()
        self._preview_area.show()
        self._info.show()
        self._populate(entry)
        self._info.set_meta(entry)

    # ── actions ───────────────────────────────────────────────────────────────

    def _on_copy(self):
        if self._current:
            self._copy_to_clipboard(self._current)

    def _on_save(self):
        if not self._current:
            return
        src  = Path(self._current["path"])
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save As", str(Path.home() / src.name), self._ext_filter()
        )
        if dest:
            import shutil
            shutil.copy2(src, dest)

    def _on_open_folder(self):
        self._store.open_folder(self._MEDIA_TYPE)

    def _on_delete(self):
        if not self._current:
            return
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Delete capture?")
        dlg.setText(f"Delete  {self._current['file_name']}?\nThis cannot be undone.")
        dlg.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        dlg.setDefaultButton(QMessageBox.Cancel)
        if dlg.exec() == QMessageBox.Yes:
            self._store.delete(self._current["path"])
            self._current = None
            self._clear_preview()
            self.refresh()