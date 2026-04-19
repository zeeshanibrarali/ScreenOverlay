"""
ui/tabs/images_tab.py — Recent image viewer (Win11 Snipping Tool style).
ui/tabs/videos_tab.py — Recent video viewer.
ui/tabs/audio_tab.py  — Recent audio player.

All three are defined here to keep the import surface small.
Import them individually:
    from ui.tabs.images_tab import ImagesTab
    from ui.tabs.videos_tab import VideosTab
    from ui.tabs.audio_tab  import AudioTab
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QSlider,
    QPushButton, QSizePolicy, QApplication,
)
from PySide6.QtCore import Qt, QTimer, QUrl, QSize
from PySide6.QtGui import QPixmap, QImage, QClipboard

from ui.tabs.recent_tab import RecentTabBase
from storage.file_store import FileStore


# ─────────────────────────────────────────────────────────────────────────────
#  ImagesTab
# ─────────────────────────────────────────────────────────────────────────────

class ImagesTab(RecentTabBase):
    _MEDIA_TYPE = "image"
    _EMPTY_ICON = "📷"
    _EMPTY_TEXT = "No screenshots yet\nCapture one with the toolbar above"

    def __init__(self, store: FileStore, parent=None):
        self._px_label: Optional[QLabel] = None
        super().__init__(store, parent)

    def _build_preview(self) -> QWidget:
        w = QWidget()
        w.setObjectName("image-preview-area")
        lo = QVBoxLayout(w)
        lo.setContentsMargins(0, 0, 0, 0)

        self._px_label = QLabel()
        self._px_label.setAlignment(Qt.AlignCenter)
        self._px_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._px_label.setObjectName("px-label")
        lo.addWidget(self._px_label)
        return w

    def _populate(self, entry: dict) -> None:
        px = QPixmap(entry["path"])
        if px.isNull():
            self._px_label.setText("⚠ Could not load image")
            return
        self._px_label.setPixmap(
            px.scaled(
                self._px_label.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )
        self._current_px = px

    def _clear_preview(self) -> None:
        if self._px_label:
            self._px_label.clear()
        self._current_px = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._current and self._px_label and hasattr(self, "_current_px"):
            if self._current_px and not self._current_px.isNull():
                self._px_label.setPixmap(
                    self._current_px.scaled(
                        self._px_label.size(),
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                )

    def _copy_to_clipboard(self, entry: dict) -> None:
        px = QPixmap(entry["path"])
        if not px.isNull():
            QApplication.clipboard().setPixmap(px)

    def _ext_filter(self) -> str:
        return "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg);;All files (*.*)"

    # keep compat with old signature  ImagesTab(db, db.get_data)
    # — ignore the second positional arg if supplied
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

# Backwards-compat factory so existing `ImagesTab(db, db.get_data)` call
# sites work without touching main_window.py's import line.
_ImagesTab_real = ImagesTab
class ImagesTab(_ImagesTab_real):          # type: ignore[no-redef]
    def __init__(self, store_or_db, _get_data=None, parent=None):
        super().__init__(store_or_db, parent)


# ─────────────────────────────────────────────────────────────────────────────
#  VideosTab
# ─────────────────────────────────────────────────────────────────────────────

class VideosTab(RecentTabBase):
    _MEDIA_TYPE = "video"
    _EMPTY_ICON = "🎬"
    _EMPTY_TEXT = "No recordings yet\nRecord your screen with the toolbar above"

    def __init__(self, store: FileStore, parent=None):
        self._player = None
        super().__init__(store, parent)

    def _build_preview(self) -> QWidget:
        w = QWidget()
        lo = QVBoxLayout(w)
        lo.setContentsMargins(12, 12, 12, 12)
        lo.setSpacing(10)

        # Try to use Qt Multimedia; fall back to a "path ready" label
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
            from PySide6.QtMultimediaWidgets import QVideoWidget

            self._video_widget = QVideoWidget()
            self._video_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            lo.addWidget(self._video_widget)

            self._player = QMediaPlayer()
            self._audio_out = QAudioOutput()
            self._player.setAudioOutput(self._audio_out)
            self._player.setVideoOutput(self._video_widget)

            # Mini transport bar
            transport = QHBoxLayout()
            self._btn_play = QPushButton("▶  Play")
            self._btn_play.setObjectName("btn-action-copy")
            self._btn_play.setFixedHeight(28)
            self._btn_play.clicked.connect(self._toggle_play)
            transport.addWidget(self._btn_play)

            self._seek = QSlider(Qt.Horizontal)
            self._seek.setRange(0, 1000)
            self._seek.sliderMoved.connect(self._on_seek)
            transport.addWidget(self._seek, 1)
            lo.addLayout(transport)

            # Update slider
            self._player.positionChanged.connect(self._on_pos)
            self._player.durationChanged.connect(
                lambda d: self._seek.setRange(0, max(1, d))
            )
            self._player.playbackStateChanged.connect(self._on_state)

        except ImportError:
            # Qt Multimedia not available
            self._player = None
            self._lbl_path = QLabel()
            self._lbl_path.setAlignment(Qt.AlignCenter)
            self._lbl_path.setWordWrap(True)
            self._lbl_path.setStyleSheet("color:#94A3B8; font-size:13px;")
            lo.addWidget(self._lbl_path)

        return w

    def _populate(self, entry: dict) -> None:
        if self._player:
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(entry["path"]))
            self._btn_play.setText("▶  Play")
        else:
            self._lbl_path.setText(
                f"🎬  {entry['file_name']}\n\nOpen in your media player to preview."
            )

    def _clear_preview(self) -> None:
        if self._player:
            self._player.stop()

    def _toggle_play(self):
        if not self._player: return
        from PySide6.QtMultimedia import QMediaPlayer
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _on_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlayingState:
            self._btn_play.setText("⏸  Pause")
        else:
            self._btn_play.setText("▶  Play")

    def _on_pos(self, pos: int):
        if not self._seek.isSliderDown():
            self._seek.setValue(pos)

    def _on_seek(self, pos: int):
        if self._player:
            self._player.setPosition(pos)

    def _copy_to_clipboard(self, entry: dict) -> None:
        QApplication.clipboard().setText(entry["path"])

    def _ext_filter(self) -> str:
        return "MP4 Video (*.mp4);;All files (*.*)"

    # def __init__(self, store_or_db, _get_data=None, parent=None):
    #     self._player = None
    #     super(RecentTabBase, self).__init__(parent)
    #     self._store  = store_or_db
    #     self._current = None

    #     from PySide6.QtWidgets import QVBoxLayout, QFrame
    #     from ui.tabs.recent_tab import _EmptyState, _InfoBar

    #     root = QVBoxLayout(self)
    #     root.setContentsMargins(0, 0, 0, 0)
    #     root.setSpacing(0)

    #     self._preview_container = QWidget()
    #     self._preview_container.setObjectName("preview-container")
    #     from PySide6.QtWidgets import QVBoxLayout as _VBL
    #     self._preview_layout = _VBL(self._preview_container)
    #     self._preview_layout.setContentsMargins(0, 0, 0, 0)

    #     self._empty = _EmptyState(self._EMPTY_ICON, self._EMPTY_TEXT)
    #     self._preview_area = self._build_preview()
    #     self._preview_layout.addWidget(self._empty)
    #     self._preview_layout.addWidget(self._preview_area)
    #     self._preview_area.hide()
    #     root.addWidget(self._preview_container, 1)

    #     sep = QFrame(); sep.setFrameShape(QFrame.HLine); sep.setObjectName("tab-sep")
    #     root.addWidget(sep)

    #     self._info = _InfoBar()
    #     self._info.hide()
    #     self._info.copy_clicked.connect(self._on_copy)
    #     self._info.save_clicked.connect(self._on_save)
    #     self._info.folder_clicked.connect(self._on_open_folder)
    #     self._info.delete_clicked.connect(self._on_delete)
    #     root.addWidget(self._info)


# ─────────────────────────────────────────────────────────────────────────────
#  AudioTab
# ─────────────────────────────────────────────────────────────────────────────

class AudioTab(RecentTabBase):
    _MEDIA_TYPE = "audio"
    _EMPTY_ICON = "🎙"
    _EMPTY_TEXT = "No recordings yet\nRecord microphone audio with the toolbar above"

    # def __init__(self, store_or_db, _get_data=None, parent=None):
    #     self._aud_player = None
    #     super().__init__(store_or_db, parent)

    def _build_preview(self) -> QWidget:
        w = QWidget()
        lo = QVBoxLayout(w)
        lo.setContentsMargins(40, 30, 40, 30)
        lo.setSpacing(16)
        lo.setAlignment(Qt.AlignCenter)

        # Waveform placeholder
        self._wave_lbl = QLabel("🎙")
        self._wave_lbl.setAlignment(Qt.AlignCenter)
        self._wave_lbl.setStyleSheet("font-size:72px; color:#4B5563;")
        lo.addWidget(self._wave_lbl)

        self._name_lbl = QLabel()
        self._name_lbl.setAlignment(Qt.AlignCenter)
        self._name_lbl.setStyleSheet("color:#CBD5E1; font-size:14px; font-weight:600;")
        lo.addWidget(self._name_lbl)

        # Transport
        transport = QHBoxLayout()
        transport.setSpacing(10)
        transport.setAlignment(Qt.AlignCenter)

        try:
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

            self._aud_player   = QMediaPlayer()
            self._aud_out      = QAudioOutput()
            self._aud_player.setAudioOutput(self._aud_out)

            self._btn_aud_play = QPushButton("▶  Play")
            self._btn_aud_play.setObjectName("btn-action-copy")
            self._btn_aud_play.setFixedHeight(32)
            self._btn_aud_play.setFixedWidth(100)
            self._btn_aud_play.clicked.connect(self._toggle_aud_play)
            transport.addWidget(self._btn_aud_play)

            self._aud_seek = QSlider(Qt.Horizontal)
            self._aud_seek.setRange(0, 1000)
            self._aud_seek.setFixedWidth(260)
            self._aud_seek.sliderMoved.connect(
                lambda p: self._aud_player.setPosition(p)
            )
            transport.addWidget(self._aud_seek)

            self._aud_time = QLabel("0:00 / 0:00")
            self._aud_time.setStyleSheet("color:#94A3B8; font-size:12px;")
            transport.addWidget(self._aud_time)

            self._aud_player.positionChanged.connect(self._aud_pos)
            self._aud_player.durationChanged.connect(
                lambda d: self._aud_seek.setRange(0, max(1, d))
            )
            self._aud_player.playbackStateChanged.connect(self._aud_state)

        except ImportError:
            self._aud_player = None
            lbl = QLabel("Qt Multimedia not available.\nOpen folder to play audio.")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("color:#6B7280; font-size:13px;")
            transport.addWidget(lbl)

        lo.addLayout(transport)
        return w

    def _populate(self, entry: dict) -> None:
        self._name_lbl.setText(entry.get("file_name", ""))
        if self._aud_player:
            self._aud_player.stop()
            self._aud_player.setSource(QUrl.fromLocalFile(entry["path"]))
            self._btn_aud_play.setText("▶  Play")

    def _clear_preview(self) -> None:
        if self._aud_player:
            self._aud_player.stop()
        self._name_lbl.setText("")

    def _toggle_aud_play(self):
        if not self._aud_player: return
        from PySide6.QtMultimedia import QMediaPlayer
        if self._aud_player.playbackState() == QMediaPlayer.PlayingState:
            self._aud_player.pause()
        else:
            self._aud_player.play()

    def _aud_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        self._btn_aud_play.setText(
            "⏸  Pause" if state == QMediaPlayer.PlayingState else "▶  Play"
        )

    def _aud_pos(self, pos: int):
        if not self._aud_seek.isSliderDown():
            self._aud_seek.setValue(pos)
        dur = self._aud_player.duration()
        def _fmt(ms): m, s = divmod(ms // 1000, 60); return f"{m}:{s:02d}"
        self._aud_time.setText(f"{_fmt(pos)} / {_fmt(dur)}")

    def _copy_to_clipboard(self, entry: dict) -> None:
        QApplication.clipboard().setText(entry["path"])

    def _ext_filter(self) -> str:
        return "WAV Audio (*.wav);;MP3 Audio (*.mp3);;All files (*.*)"