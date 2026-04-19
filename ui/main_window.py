"""
ui/main_window.py — SnipTool main application window.
- Lazy loading for overlays and video components.
- Snap default = fullscreen, Record default = fullscreen.
- Window capture removed.
- Optimized video preview with thumbnail.
- Background video processing.
- S3 sync toggle (toolbar) — uploads current item + all future captures.
- AI Transcription via Vosk (offline).
"""
from __future__ import annotations

import os
import sys
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QPushButton, QLabel, QStatusBar, QFrame, QFileDialog,
    QMenu, QToolButton, QMessageBox, QApplication, QSizePolicy,
    QSlider
)
from PySide6.QtCore import Qt, QTimer, QBuffer, QIODevice, QRect, QUrl, QThread, Signal
from PySide6.QtGui import QPixmap, QCloseEvent

from storage.file_store import FileStore
from storage.s3_sync import S3UploadThread, load_s3_config
from ui.style import STYLESHEET
from capture.fullscreen import capture_fullscreen
from ui.hotkeys import HotkeyManager
from capture.region import RegionCaptureOverlay
from ui.annotation.editor import AnnotationEditor
from ui.extract import ExtractDialog
from ui.live_annotation_overlay import LiveAnnotationOverlay
from recording.annotated_recorder import AnnotatedRecorder
from ui.smart_extract import SmartExtractDialog
from capture.region_select import RegionSelectOverlay
from recording.transcription_worker import TranscriptionWorker
from ui.transcription_result_dialog import TranscriptionResultDialog
from ui.transcription_progress_dialog import TranscriptionProgressDialog


def _fmt_ts(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso


def _fmt_size(nb: int) -> str:
    if nb < 1024:       return f"{nb} B"
    if nb < 1_048_576:  return f"{nb/1024:.1f} KB"
    return f"{nb/1_048_576:.1f} MB"


def _get_ffmpeg_path() -> str:
    """Return the path to bundled ffmpeg.exe or system ffmpeg."""
    if getattr(sys, 'frozen', False):
        base_dir = Path(sys.executable).parent
    else:
        base_dir = Path(__file__).parent.parent  # SnipTool root
    bundled = base_dir / "bin" / "ffmpeg.exe"
    if bundled.exists():
        return str(bundled)
    return "ffmpeg"   # fallback to PATH


_SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


class VideoProcessingThread(QThread):
    """Background thread for video post‑processing (FFmpeg and file I/O)."""
    finished = Signal(str, float, object)   # output_path, duration
    error = Signal(str)

    def __init__(self, video_path: str, mic_audio_path: Optional[str],
                 sys_audio_path: Optional[str], fmt: str,
                 output_dir: Path, base_name: str, duration: float):
        super().__init__()
        self.video_path = video_path
        self.mic_audio_path = mic_audio_path
        self.sys_audio_path = sys_audio_path
        self.fmt = fmt
        self.output_dir = output_dir
        self.base_name = base_name
        self.duration = duration

    def run(self):
        try:
            primary_out = None   # always a video (or audio-only for "mic" fmt)
            mic_wav_path = None
 
            # Save mic WAV for transcription (all formats except video-only)
            if self.mic_audio_path and self.fmt != "video":
                mic_wav_path = self.output_dir / f"{self.base_name}_mic.wav"
                shutil.copy2(self.mic_audio_path, mic_wav_path)
 
            if self.fmt == "video":
                out = self.output_dir / f"{self.base_name}_video.mp4"
                self._strip_audio(self.video_path, str(out))
                if out.exists():
                    primary_out = out
 
            elif self.fmt == "mic":
                # No video — primary display is the WAV itself
                primary_out = mic_wav_path
 
            elif self.fmt == "video_mic":
                out = self.output_dir / f"{self.base_name}_video_mic.mp4"
                if self.mic_audio_path:
                    self._mux_video_audio(self.video_path, self.mic_audio_path, str(out))
                else:
                    shutil.copy2(self.video_path, out)
                if out.exists():
                    primary_out = out
 
            elif self.fmt == "all":
                # Primary = video; mic + sys WAVs are side outputs
                vid_out = self.output_dir / f"{self.base_name}_video.mp4"
                self._strip_audio(self.video_path, str(vid_out))
                if vid_out.exists():
                    primary_out = vid_out
                if self.sys_audio_path:
                    sys_out = self.output_dir / f"{self.base_name}_system.wav"
                    shutil.copy2(self.sys_audio_path, sys_out)
 
            if primary_out:
                self.finished.emit(str(primary_out), self.duration, mic_wav_path)
            else:
                self.error.emit("No output files were created.")
        except Exception as e:
            self.error.emit(str(e))

    def _strip_audio(self, input_path: str, output_path: str) -> bool:
        try:
            cmd = [
                _get_ffmpeg_path(), "-y", "-i", input_path,
                "-c:v", "copy", "-an", output_path
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            shutil.copy2(input_path, output_path)
            return False

    def _mux_video_audio(self, video_path: str, audio_path: str, output_path: str) -> bool:
        try:
            cmd = [
                _get_ffmpeg_path(), "-y",
                "-i", video_path,
                "-i", audio_path,
                "-c:v", "copy",
                "-c:a", "aac",
                "-shortest",
                output_path
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False


class MainWindow(QMainWindow):
    def __init__(self, store: FileStore, tray=None):
        super().__init__()
        self._store = store
        self.tray = tray

        if self.tray:
            self.tray.extract_requested.connect(self._on_extract)
            self.tray.smart_extract_requested.connect(self._on_smart_extract)
            self.tray.ann_full_requested.connect(self._on_fullscreen_annotate)
            self.tray.ann_region_requested.connect(self._on_region_annotate)

        self._current_entry: Optional[dict] = None
        self._current_px: Optional[QPixmap] = None

        self._region_overlay: Optional[RegionCaptureOverlay] = None
        self._extract_overlay: Optional[RegionCaptureOverlay] = None
        self._smart_extract_overlay: Optional[RegionCaptureOverlay] = None
        self._region_annotate_overlay: Optional[RegionSelectOverlay] = None

        self._active_editors: list[AnnotationEditor] = []
        self._active_extract: Optional[ExtractDialog] = None
        self._discard_ann_record = False
        self._ann_recorder: Optional[AnnotatedRecorder] = None

        self._ann_overlay = LiveAnnotationOverlay()
        self._ann_overlay.stop_requested.connect(self._stop_annotated_record)
        self._ann_overlay.discard_requested.connect(self._on_discard_annotated)
        self._ann_overlay.mic_toggled.connect(self._toggle_mic)
        self._ann_overlay.system_audio_toggled.connect(self._toggle_system_audio)
        self._ann_overlay.format_selected.connect(self._on_format_selected)
        self._ann_overlay.transcription_toggled.connect(self._toggle_transcription)

        self._ann_elapsed = 0
        self._ann_tick = QTimer(self)
        self._ann_tick.setInterval(1000)
        self._ann_tick.timeout.connect(self._ann_tick_fn)

        self._mic_enabled = True
        self._system_audio_enabled = False
        self._transcription_enabled = False
        self._pending_ann_format: Optional[str] = None
        self._transcription_worker: Optional[TranscriptionWorker] = None

        # S3 sync state
        self._s3_enabled: bool = False
        self._s3_upload_thread: Optional[S3UploadThread] = None
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(100)
        self._spinner_timer.timeout.connect(self._spin_s3_button)
        self._spinner_frame: int = 0

        self._setup_window()
        self._build_ui()
        self.setStyleSheet(STYLESHEET)
        self._show_empty_state()

        self._hotkeys = HotkeyManager(self)
        self._hotkeys.region_triggered.connect(self._on_capture_region)
        self._hotkeys.fullscreen_triggered.connect(self._on_capture_fullscreen)
        self._hotkeys.extract_triggered.connect(self._on_extract)
        self._hotkeys.smart_extract_triggered.connect(self._on_smart_extract)
        self._hotkeys.ann_full_triggered.connect(self._on_fullscreen_annotate)
        self._hotkeys.ann_region_triggered.connect(self._on_region_annotate)
        self._hotkeys_started = False

    # ----------------------------------------------------------------------
    # Lazy initialisation helpers
    # ----------------------------------------------------------------------
    def _get_region_overlay(self) -> RegionCaptureOverlay:
        if self._region_overlay is None:
            self._region_overlay = RegionCaptureOverlay()
            self._region_overlay.captured.connect(self._on_region_captured)
            self._region_overlay.cancelled.connect(self.show)
        return self._region_overlay

    def _get_extract_overlay(self) -> RegionCaptureOverlay:
        if self._extract_overlay is None:
            self._extract_overlay = RegionCaptureOverlay()
            self._extract_overlay.captured.connect(self._on_extract_captured)
            self._extract_overlay.cancelled.connect(self.show)
        return self._extract_overlay

    def _get_smart_extract_overlay(self) -> RegionCaptureOverlay:
        if self._smart_extract_overlay is None:
            self._smart_extract_overlay = RegionCaptureOverlay()
            self._smart_extract_overlay.captured.connect(self._on_smart_extract_captured)
            self._smart_extract_overlay.cancelled.connect(self.show)
        return self._smart_extract_overlay

    def _get_region_annotate_overlay(self) -> RegionSelectOverlay:
        if self._region_annotate_overlay is None:
            self._region_annotate_overlay = RegionSelectOverlay()
            self._region_annotate_overlay.region_confirmed.connect(self._on_region_annotate_selected)
            self._region_annotate_overlay.cancelled.connect(self._on_region_annotate_cancelled)
        return self._region_annotate_overlay

    # ----------------------------------------------------------------------
    # UI Setup
    # ----------------------------------------------------------------------
    def _setup_window(self):
        self.setWindowTitle("SnipTool")
        self.resize(900, 650)
        self.setMinimumSize(700, 500)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_toolbar())

        self._preview_container = QWidget()
        self._preview_container.setObjectName("preview-container")
        preview_layout = QVBoxLayout(self._preview_container)
        preview_layout.setContentsMargins(20, 20, 20, 20)
        preview_layout.setSpacing(10)
        root.addWidget(self._preview_container, 1)

        self._image_preview = QLabel()
        self._image_preview.setAlignment(Qt.AlignCenter)
        self._image_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._image_preview.setStyleSheet("background: #1E293B; border-radius: 8px;")
        preview_layout.addWidget(self._image_preview, 1)

        self._video_preview = None
        self._player = None
        self._audio_out = None

        self._video_controls = QWidget()
        controls_layout = QHBoxLayout(self._video_controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        self._btn_play = QPushButton("▶ Play")
        self._btn_play.setFixedHeight(28)
        self._btn_play.clicked.connect(self._toggle_play)
        self._seek = QSlider(Qt.Horizontal)
        self._seek.sliderMoved.connect(self._on_seek)
        controls_layout.addWidget(self._btn_play)
        controls_layout.addWidget(self._seek)
        self._video_controls.hide()
        preview_layout.addWidget(self._video_controls)

        self._info_bar = QWidget()
        self._info_bar.setObjectName("info-bar")
        self._info_bar.setFixedHeight(70)
        info_layout = QVBoxLayout(self._info_bar)
        info_layout.setContentsMargins(0, 8, 0, 8)
        info_layout.setSpacing(6)

        self._meta_label = QLabel()
        self._meta_label.setObjectName("meta-label")
        self._meta_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        info_layout.addWidget(self._meta_label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self._btn_copy = QPushButton("📋 Copy")
        self._btn_copy.setObjectName("btn-action-copy")
        self._btn_copy.setFixedHeight(28)
        self._btn_copy.clicked.connect(self._on_copy)

        self._btn_save = QPushButton("💾 Save As")
        self._btn_save.setObjectName("btn-action-save")
        self._btn_save.setFixedHeight(28)
        self._btn_save.clicked.connect(self._on_save)

        self._btn_folder = QPushButton("📂 Open Folder")
        self._btn_folder.setObjectName("btn-action-folder")
        self._btn_folder.setFixedHeight(28)
        self._btn_folder.clicked.connect(self._on_open_folder)

        self._btn_delete = QPushButton("🗑 Delete")
        self._btn_delete.setObjectName("btn-action-delete")
        self._btn_delete.setFixedHeight(28)
        self._btn_delete.clicked.connect(self._on_delete)

        btn_layout.addWidget(self._btn_copy)
        btn_layout.addWidget(self._btn_save)
        btn_layout.addWidget(self._btn_folder)
        btn_layout.addWidget(self._btn_delete)
        btn_layout.addStretch()
        info_layout.addLayout(btn_layout)

        preview_layout.addWidget(self._info_bar)

        self._status_lbl = QLabel("Ready")
        sb = QStatusBar()
        sb.addWidget(self._status_lbl)
        self.setStatusBar(sb)

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("toolbar")
        bar.setFixedHeight(56)

        lo = QHBoxLayout(bar)
        lo.setContentsMargins(20, 0, 16, 0)
        lo.setSpacing(6)

        brand = QLabel("SNIPTOOL")
        brand.setObjectName("toolbar-label")
        lo.addWidget(brand)
        lo.addSpacing(4)
        lo.addWidget(self._vsep())

        # Snap Dropdown
        self._btn_snap = QToolButton()
        self._btn_snap.setObjectName("btn-image-menu")
        self._btn_snap.setText("📷 Snap")
        self._btn_snap.setToolTip("Capture image — click for fullscreen, dropdown for options")
        self._btn_snap.setPopupMode(QToolButton.MenuButtonPopup)
        self._btn_snap.setFixedHeight(34)

        snap_menu = QMenu(self._btn_snap)
        snap_menu.setObjectName("toolbar-menu")
        act_fullscreen = snap_menu.addAction("🖥 Fullscreen capture")
        act_region = snap_menu.addAction("📷 Region capture")
        act_fullscreen.triggered.connect(self._on_capture_fullscreen)
        act_region.triggered.connect(self._on_capture_region)

        self._btn_snap.setMenu(snap_menu)
        self._btn_snap.clicked.connect(self._on_capture_fullscreen)
        lo.addWidget(self._btn_snap)

        lo.addWidget(self._vsep())

        # Record Dropdown
        self._btn_record = QToolButton()
        self._btn_record.setObjectName("btn-image-menu")
        self._btn_record.setText("🎬 Record")
        self._btn_record.setToolTip("Record screen with annotations")
        self._btn_record.setPopupMode(QToolButton.MenuButtonPopup)
        self._btn_record.setFixedHeight(34)

        rec_menu = QMenu(self._btn_record)
        rec_menu.setObjectName("toolbar-menu")
        act_full_ann = rec_menu.addAction("🎬 Full Screen")
        act_region_ann = rec_menu.addAction("🎬 Region")
        act_full_ann.triggered.connect(self._on_fullscreen_annotate)
        act_region_ann.triggered.connect(self._on_region_annotate)

        self._btn_record.setMenu(rec_menu)
        self._btn_record.clicked.connect(self._on_fullscreen_annotate)
        lo.addWidget(self._btn_record)

        lo.addWidget(self._vsep())

        # Extract Dropdown
        self._btn_extract = QToolButton()
        self._btn_extract.setObjectName("btn-extract-menu")
        self._btn_extract.setText("🔍 Extract")
        self._btn_extract.setToolTip("Extract text or text+images")
        self._btn_extract.setPopupMode(QToolButton.MenuButtonPopup)
        self._btn_extract.setFixedHeight(34)

        extract_menu = QMenu(self._btn_extract)
        extract_menu.setObjectName("toolbar-menu")
        act_text_extract = extract_menu.addAction("📝 Text Only")
        act_smart_extract = extract_menu.addAction("🧠 Smart (Text+Images)")
        act_text_extract.triggered.connect(self._on_extract)
        act_smart_extract.triggered.connect(self._on_smart_extract)

        self._btn_extract.setMenu(extract_menu)
        self._btn_extract.clicked.connect(self._on_extract)
        lo.addWidget(self._btn_extract)

        lo.addStretch()

        # S3 Sync Toggle
        self._btn_s3 = QToolButton()
        self._btn_s3.setObjectName("btn-s3-sync")
        self._btn_s3.setText("☁ S3 Sync: OFF")
        self._btn_s3.setToolTip(
            "Toggle S3 sync.\n"
            "When ON, the current item and all future captures\n"
            "are uploaded to your configured S3 bucket."
        )
        self._btn_s3.setCheckable(True)
        self._btn_s3.setChecked(False)
        self._btn_s3.setFixedHeight(34)
        self._btn_s3.clicked.connect(self._on_s3_toggle)
        lo.addWidget(self._btn_s3)
        lo.addWidget(self._vsep())

        # More options
        self._btn_more = QToolButton()
        self._btn_more.setObjectName("btn-more")
        self._btn_more.setText("⋮")
        self._btn_more.setToolTip("More options")
        self._btn_more.setFixedSize(36, 34)
        self._btn_more.setPopupMode(QToolButton.InstantPopup)

        more_menu = QMenu(self._btn_more)
        more_menu.setObjectName("toolbar-menu")
        act_upload = more_menu.addAction("📂 Upload file")
        act_upload.triggered.connect(self._on_upload)
        act_folder = more_menu.addAction("🗂 Open captures folder")
        act_folder.triggered.connect(lambda: self._store.open_folder("image"))

        self._btn_more.setMenu(more_menu)
        lo.addWidget(self._btn_more)

        return bar

    def _vsep(self) -> QFrame:
        sep = QFrame()
        sep.setObjectName("v-sep")
        sep.setFrameShape(QFrame.VLine)
        return sep

    # ----------------------------------------------------------------------
    # S3 Sync
    # ----------------------------------------------------------------------
    def _on_s3_toggle(self, checked: bool):
        self._s3_enabled = checked
        if checked:
            self._btn_s3.setText("☁ S3 Sync: ON")
            if self._current_entry:
                self._upload_entry_to_s3(self._current_entry)
        else:
            self._btn_s3.setText("☁ S3 Sync: OFF")

    def _maybe_sync_to_s3(self, entry: dict):
        if self._s3_enabled:
            self._upload_entry_to_s3(entry)

    def _upload_entry_to_s3(self, entry: dict):
        if self._s3_upload_thread and self._s3_upload_thread.isRunning():
            self._set_status("S3 upload already in progress — skipping.")
            return

        config = load_s3_config()
        self._s3_upload_thread = S3UploadThread(entry, config, parent=self)
        self._s3_upload_thread.succeeded.connect(self._on_s3_upload_succeeded)
        self._s3_upload_thread.failed.connect(self._on_s3_upload_failed)
        self._s3_upload_thread.start()

        self._spinner_frame = 0
        self._spinner_timer.start()
        self._set_status("Uploading to S3…", timeout_ms=0)

    def _spin_s3_button(self):
        frame = _SPINNER_FRAMES[self._spinner_frame % len(_SPINNER_FRAMES)]
        self._btn_s3.setText(f"{frame} S3 Sync: ON")
        self._spinner_frame += 1

    def _stop_s3_spinner(self):
        self._spinner_timer.stop()
        self._btn_s3.setText("☁ S3 Sync: ON")

    def _on_s3_upload_succeeded(self, s3_uri: str):
        self._stop_s3_spinner()
        self._set_status(f"Synced to S3 ✓  {s3_uri}")
        if self.tray:
            self.tray.notify("SnipTool", "File synced to S3")

    def _on_s3_upload_failed(self, error_msg: str):
        self._stop_s3_spinner()
        self._set_status("S3 upload failed — see error popup")

        dlg = QMessageBox(self)
        dlg.setWindowTitle("S3 Upload Failed")
        dlg.setIcon(QMessageBox.Critical)
        dlg.setText("The file could not be uploaded to S3.")
        dlg.setDetailedText(error_msg)
        dlg.setStandardButtons(QMessageBox.Ok)
        dlg.exec()

    # ----------------------------------------------------------------------
    # Lazy video components
    # ----------------------------------------------------------------------
    def _ensure_video_components(self):
        if self._video_preview is not None:
            return
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
            from PySide6.QtMultimediaWidgets import QVideoWidget

            self._video_preview = QVideoWidget()
            self._video_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self._video_preview.hide()
            layout = self._preview_container.layout()
            layout.insertWidget(1, self._video_preview, 1)

            self._player = QMediaPlayer()
            self._audio_out = QAudioOutput()
            self._player.setAudioOutput(self._audio_out)
            self._player.setVideoOutput(self._video_preview)
            self._player.positionChanged.connect(lambda pos: self._seek.setValue(pos))
            self._player.durationChanged.connect(lambda dur: self._seek.setRange(0, dur))
            self._player.playbackStateChanged.connect(self._on_player_state)
        except ImportError:
            pass

    # ----------------------------------------------------------------------
    # Display refresh
    # ----------------------------------------------------------------------
    def _show_empty_state(self):
        self._current_entry = None
        self._image_preview.show()
        if self._video_preview:
            self._video_preview.hide()
        hotkey_text = (
            "📷 No captures yet\n\n"
            "Use the toolbar or these hotkeys:\n\n"
            "Ctrl+Shift+F  →  Fullscreen Capture\n"
            "Ctrl+Shift+S  →  Region Capture\n"
            "Ctrl+Shift+E  →  Text Extract (OCR)\n"
            "Ctrl+Shift+D  →  Smart Extract\n"
            "Ctrl+Shift+R  →  Fullscreen Recording\n"
            "Ctrl+Shift+T  →  Region Recording"
        )
        self._image_preview.setText(hotkey_text)
        self._image_preview.setStyleSheet("color: #6B7280; font-size: 13px; background: transparent;padding: 20px;")
        self._meta_label.setText("")
        self._btn_copy.setEnabled(False)
        self._btn_save.setEnabled(False)
        self._btn_folder.setEnabled(False)
        self._btn_delete.setEnabled(False)
        self._video_controls.hide()
        if self._player:
            self._player.stop()

    def _display_entry(self, entry: dict):
        media_type = entry["media_type"]
        path = entry["path"]

        self._image_preview.hide()
        if self._video_preview:
            self._video_preview.hide()
        if self._player:
            self._player.stop()
        self._video_controls.hide()

        if media_type == "image":
            self._image_preview.show()
            QTimer.singleShot(0, lambda: self._load_image_async(path))
        elif media_type == "video":
            self._ensure_video_components()
            self._image_preview.show()
            self._image_preview.setText("🎬 Loading thumbnail...")
            QTimer.singleShot(0, lambda: self._load_video_thumbnail(path))
        elif media_type == "audio":
            self._ensure_video_components()
            self._image_preview.show()
            self._image_preview.setText(f"🎙 {entry.get('file_name', 'Audio')}\n\nClick play to listen")
            self._player.setSource(QUrl.fromLocalFile(path))
            self._video_controls.show()

        parts = [entry.get("file_name", os.path.basename(path)), _fmt_ts(entry.get("timestamp", ""))]
        if "width" in entry and "height" in entry:
            parts.append(f"{entry['width']}×{entry['height']}")
        if "duration_secs" in entry:
            m, s = divmod(int(entry["duration_secs"]), 60)
            parts.append(f"{m}:{s:02d}")
        parts.append(_fmt_size(entry.get("size_bytes", 0)))
        self._meta_label.setText("   ·   ".join(parts))

        self._btn_copy.setEnabled(True)
        self._btn_save.setEnabled(True)
        self._btn_folder.setEnabled(True)
        self._btn_delete.setEnabled(True)

    def _load_image_async(self, path: str):
        px = QPixmap(path)
        if px.isNull():
            self._image_preview.setText("⚠ Could not load image")
        else:
            self._image_preview.setPixmap(px.scaled(
                self._image_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            ))
            self._image_preview.setStyleSheet("background: transparent;")
            self._current_px = px

    def _load_video_thumbnail(self, path: str):
        thumb = self._extract_thumbnail(path)
        if thumb and not thumb.isNull():
            self._image_preview.setPixmap(thumb.scaled(
                self._image_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            ))
            self._image_preview.setStyleSheet("background: transparent;")
            self._image_preview.setToolTip("Click 'Play' to watch video")
        else:
            self._image_preview.setText("🎬 Video ready\n\nClick Play to watch")
        if self._player:
            self._player.setSource(QUrl.fromLocalFile(path))
        self._video_controls.show()
        self._btn_play.setText("▶ Play")

    def _extract_thumbnail(self, video_path: str) -> Optional[QPixmap]:
        try:
            fd, tmp_path = tempfile.mkstemp(suffix='.jpg')
            os.close(fd)
            cmd = [
                _get_ffmpeg_path(), "-y", "-i", video_path,
                "-vframes", "1", "-q:v", "2", tmp_path
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            px = QPixmap(tmp_path)
            os.unlink(tmp_path)
            return px if not px.isNull() else None
        except Exception:
            return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._current_entry and self._current_entry["media_type"] == "image" and self._current_px:
            if not self._current_px.isNull():
                self._image_preview.setPixmap(self._current_px.scaled(
                    self._image_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                ))

    # ----------------------------------------------------------------------
    # Capture methods
    # ----------------------------------------------------------------------
    def _on_capture_region(self):
        self.hide()
        QTimer.singleShot(350, self._get_region_overlay().activate)

    def _on_capture_fullscreen(self):
        self.hide()
        QTimer.singleShot(350, self._do_fullscreen_capture)

    def _do_fullscreen_capture(self):
        px = capture_fullscreen()
        self.show()
        if not px.isNull():
            self._open_annotation_editor(px, "fullscreen")

    def _on_region_captured(self, px: QPixmap):
        self.show()
        if not px.isNull():
            self._open_annotation_editor(px, "region")

    def _on_smart_extract_captured(self, px: QPixmap):
        self.show()
        if px.isNull():
            return
        dlg = SmartExtractDialog(px, self._store, self)
        dlg.save_image_requested.connect(lambda p: self._save_pixmap(p, "smart_extract"))
        dlg.show()
        dlg.raise_()

    def _open_annotation_editor(self, px: QPixmap, capture_mode: str):
        editor = AnnotationEditor(px, self)
        self._active_editors.append(editor)

        def _on_done(annotated: QPixmap):
            self._save_pixmap(annotated, capture_mode)
            self._cleanup_editor(editor)

        def _on_cancelled():
            dlg = QMessageBox(self)
            dlg.setWindowTitle("Discard capture?")
            dlg.setText("Do you want to save the original capture\nor discard it completely?")
            btn_save = dlg.addButton("Save Original", QMessageBox.AcceptRole)
            btn_discard = dlg.addButton("Discard", QMessageBox.DestructiveRole)
            dlg.addButton("Back to Editor", QMessageBox.RejectRole)
            dlg.setDefaultButton(btn_save)
            dlg.exec()

            clicked = dlg.clickedButton()
            if clicked == btn_save:
                self._save_pixmap(px, capture_mode)
                self._cleanup_editor(editor)
            elif clicked == btn_discard:
                self._cleanup_editor(editor)
                self._set_status("Capture discarded.")
            else:
                editor2 = AnnotationEditor(px, self)
                self._active_editors.append(editor2)
                editor2.done.connect(lambda ann: (
                    self._save_pixmap(ann, capture_mode),
                    self._cleanup_editor(editor2)
                ))
                editor2.cancelled.connect(lambda: _on_cancelled.__wrapped__(editor2))
                editor2.show()
                editor2.raise_()
                editor2.activateWindow()
                self._cleanup_editor(editor)

        editor.done.connect(_on_done)
        editor.cancelled.connect(_on_cancelled)
        editor.show()
        editor.raise_()
        editor.activateWindow()

    def _cleanup_editor(self, editor: AnnotationEditor):
        try:
            self._active_editors.remove(editor)
        except ValueError:
            pass

    def _save_pixmap(self, px: QPixmap, mode: str):
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        px.save(buf, "PNG")
        data = bytes(buf.data())
        buf.close()
        self._store.insert(
            media_type="image",
            capture_mode=mode,
            data=data,
            width=px.width(),
            height=px.height(),
        )
        entries = self._store.get_recent("image", count=1)
        if entries:
            self._current_entry = entries[0]
            self._display_entry(self._current_entry)
            self._maybe_sync_to_s3(self._current_entry)
        self._set_status(f"Saved  {mode}  —  {px.width()}×{px.height()}")
        if self.tray:
            self.tray.notify("SnipTool", f"{mode.title()} capture saved")

    def _on_extract(self):
        self.hide()
        QTimer.singleShot(350, self._get_extract_overlay().activate)

    def _on_extract_captured(self, px: QPixmap):
        self.show()
        if px.isNull():
            return
        dlg = ExtractDialog(px, self)
        dlg.save_image_requested.connect(lambda p: self._save_pixmap(p, "extract"))
        self._active_extract = dlg
        dlg.finished.connect(lambda _: setattr(self, "_active_extract", None))
        dlg.show()
        dlg.raise_()

    def _on_smart_extract(self):
        self.hide()
        QTimer.singleShot(350, self._get_smart_extract_overlay().activate)

    def _on_upload(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Upload Media", os.path.expanduser("~"),
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;"
            "Videos (*.mp4 *.mov *.avi *.mkv);;"
            "Audio (*.wav *.mp3 *.ogg *.flac);;"
            "All files (*.*)"
        )
        for path in paths:
            self._upload_file(path)

    def _upload_file(self, path: str):
        ext = os.path.splitext(path)[1].lower()
        type_map = {
            **dict.fromkeys([".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"], "image"),
            **dict.fromkeys([".mp4", ".mov", ".avi", ".mkv"], "video"),
            **dict.fromkeys([".wav", ".mp3", ".ogg", ".flac"], "audio"),
        }
        media_type = type_map.get(ext)
        if not media_type:
            self._set_status(f"Unsupported file type: {ext}")
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            self._set_status(f"Could not read file: {e}")
            return

        w = h = None
        if media_type == "image":
            px = QPixmap()
            px.loadFromData(data)
            if not px.isNull():
                w, h = px.width(), px.height()

        self._store.insert(
            media_type=media_type,
            capture_mode="upload",
            data=data,
            file_name=os.path.basename(path),
            width=w,
            height=h,
        )
        entries = self._store.get_recent(media_type, count=1)
        if entries:
            self._current_entry = entries[0]
            self._display_entry(self._current_entry)
            self._maybe_sync_to_s3(self._current_entry)
        self._set_status(f"Uploaded: {os.path.basename(path)}")

    # ----------------------------------------------------------------------
    # Annotated Recording
    # ----------------------------------------------------------------------
    def _on_fullscreen_annotate(self):
        self._start_annotated_record(crop_rect=None)

    def _on_region_annotate(self):
        self.hide()
        QTimer.singleShot(350, self._get_region_annotate_overlay().activate)

    def _on_region_annotate_selected(self, rect: QRect):
        self.show()
        if rect.width() > 10 and rect.height() > 10:
            self._start_annotated_record(crop_rect=rect)
        else:
            self._set_status("Selected region too small.")

    def _on_region_annotate_cancelled(self):
        self.show()
        self._set_status("Region selection cancelled.")

    def _start_annotated_record(self, crop_rect: Optional[QRect] = None):
        self._discard_ann_record = False
        self._pending_ann_format = None

        physical_rect = None
        if crop_rect is not None:
            dpr = QApplication.primaryScreen().devicePixelRatio()
            physical_rect = QRect(
                int(crop_rect.x() * dpr),
                int(crop_rect.y() * dpr),
                int(crop_rect.width() * dpr),
                int(crop_rect.height() * dpr),
            )

        self._ann_recorder = AnnotatedRecorder(
            self._ann_overlay,
            crop_rect=physical_rect,
            mic_enabled=self._mic_enabled,
            system_audio_enabled=self._system_audio_enabled,
            transcription_enabled=self._transcription_enabled,
        )
        self._ann_recorder.finished.connect(self._on_annotated_record_finished)
        self._ann_recorder.error.connect(lambda m: self._set_status(f"Record error: {m}"))
        self._ann_recorder.start()

        self.hide()
        if crop_rect:
            self._ann_overlay.activate(crop_rect)
        else:
            self._ann_overlay.activate()

        self._ann_elapsed = 0
        self._ann_tick.start()
        self._btn_record.setProperty("recording", "true")
        self._btn_record.style().unpolish(self._btn_record)
        self._btn_record.style().polish(self._btn_record)

    def _ann_tick_fn(self):
        self._ann_elapsed += 1
        self._ann_overlay.set_elapsed(self._ann_elapsed)

    def _stop_annotated_record(self):
        self._ann_tick.stop()
        self._btn_record.setProperty("recording", "false")
        self._btn_record.style().unpolish(self._btn_record)
        self._btn_record.style().polish(self._btn_record)

        if self._ann_recorder:
            self._ann_recorder.stop()

        self._ann_overlay.deactivate()


    def _toggle_mic(self, enabled: bool):
        self._mic_enabled = enabled
        if self._ann_recorder:
            self._ann_recorder.set_mic_enabled(enabled)

    def _toggle_system_audio(self, enabled: bool):
        self._system_audio_enabled = enabled
        if self._ann_recorder:
            self._ann_recorder.set_system_audio_enabled(enabled)

    def _toggle_transcription(self, enabled: bool):
        self._transcription_enabled = enabled
        if self._ann_recorder:
            self._ann_recorder.transcription_enabled = enabled

    def _on_format_selected(self, fmt: str):
        self._pending_ann_format = fmt
        # self._stop_annotated_record()

    def _on_discard_annotated(self):
        self._discard_ann_record = True
        self._stop_annotated_record()

    def _on_annotated_record_finished(
        self,
        video_path: str,
        mic_audio_path: Optional[str],
        sys_audio_path: Optional[str],
        duration: float,
    ):
        if self._discard_ann_record:
            self._discard_ann_record = False
            self._set_status("Recording discarded.")
            self._cleanup_temp_files(video_path, mic_audio_path, sys_audio_path)
            self._pending_ann_format = None
            return

        fmt = self._pending_ann_format or "video"
        self._pending_ann_format = None

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = f"annotated_{timestamp}"
        output_dir = Path(self._store.base_dir()) / "videos"
        output_dir.mkdir(exist_ok=True)

        wants_transcription = (
            self._transcription_enabled and fmt != "video" and bool(mic_audio_path)
        )

        self._processing_thread = VideoProcessingThread(
            video_path, mic_audio_path, sys_audio_path,
            fmt, output_dir, base_name, duration
        )
        self._processing_thread.finished.connect(
            lambda path, dur, mic_saved: self._on_video_processed(path, dur, mic_saved)
        )
        self._processing_thread.error.connect(
            lambda e: self._set_status(f"Processing error: {e}")
        )
        self._processing_thread.start()

        self._temp_video_path = video_path
        self._temp_mic_path = mic_audio_path
        self._temp_sys_path = sys_audio_path


    def _on_video_processed(
        self,
        output_path: str,
        duration: float,
        mic_wav_path: Optional[str] = None,
    ):
        media_type = "video" if output_path.endswith('.mp4') else "audio"
        with open(output_path, "rb") as f:
            data = f.read()
        size = len(data)
        self._store.insert(
            media_type=media_type,
            capture_mode="annotated_record",
            data=data,
            duration_secs=duration if media_type == "video" else None,
            size_bytes=size,
        )
        entries = self._store.get_recent(media_type, count=1)
        if entries:
            self._current_entry = entries[0]
            self._display_entry(self._current_entry)
            self._maybe_sync_to_s3(self._current_entry)

        # Launch transcription if we have a saved mic WAV file
        if self._transcription_enabled and mic_wav_path and os.path.exists(mic_wav_path):
            self._launch_transcription(str(mic_wav_path), output_path)
            # Main window stays hidden until transcription dialog is closed.
        else:
            # No transcription – show main window now.
            self.show_and_raise()

        # Clean up temporary files (video, system audio) but NOT the mic WAV (it's permanent)
        files_to_clean = [self._temp_video_path, self._temp_sys_path]
        self._cleanup_temp_files(*files_to_clean)

        m, s = divmod(int(duration), 60)
        self._set_status(f"Recording saved — {m}:{s:02d}")
        if self.tray:
            self.tray.notify("SnipTool", "Annotated recording saved")

    # ── Transcription ───────────────────────────────────────────────

    def _launch_transcription(self, audio_path: str, video_path: str):
        """Start the background TranscriptionWorker with a visible progress dialog."""
        # Create progress dialog
        self._progress_dialog = TranscriptionProgressDialog(self)
        self._progress_dialog.set_status("Preparing speech recognition...")
    
        # Create worker
        self._transcription_worker = TranscriptionWorker(
            audio_path=audio_path,
            video_path=video_path,
            model_size="base",
            parent=self,
        )
        self._transcription_worker.progress.connect(self._progress_dialog.set_status)
        self._transcription_worker.finished.connect(self._on_transcription_done)
        self._transcription_worker.error.connect(self._on_transcription_error)
        # Close dialog when finished or error
        self._transcription_worker.finished.connect(self._progress_dialog.accept)
        self._transcription_worker.error.connect(self._progress_dialog.reject)
        # Allow cancellation
        self._progress_dialog.cancelled.connect(self._transcription_worker.terminate)
        self._progress_dialog.cancelled.connect(self._transcription_worker.wait)
    
        self._transcription_worker.start()
        self._progress_dialog.exec()  # Modal – blocks until closed


    def _on_transcription_done(
        self,
        transcript:      str,
        todos:           list,
        meeting_minutes: list,
        segments:        list,
        json_path:       str,
    ):
        self._set_status(
            f"✦ Notes ready — {len(meeting_minutes)} topic(s), {len(todos)} action item(s)"
        )
        video_path = self._current_entry.get("path", "") if self._current_entry else ""

        if video_path:
            sentences = transcript.strip().split(".")
            summary = ".".join(sentences[:2]) + "." if len(sentences) > 1 else transcript[:200]
            self._store.update_entry(video_path, {
                "summary":         summary,
                "transcript":      transcript,
                "action_items":    todos,
                "meeting_minutes": meeting_minutes,
            })

        dlg = TranscriptionResultDialog(
            transcript=transcript,
            todos=todos,
            meeting_minutes=meeting_minutes,
            segments=segments,
            json_path=json_path,
            video_path=video_path,
            parent=self,
        )
        dlg.finished.connect(lambda _: self.show_and_raise())
        dlg.show()
        dlg.raise_()
        if self.tray:
            self.tray.notify(
                "SnipTool",
                f"Notes ready — {len(meeting_minutes)} topic(s), {len(todos)} action item(s)"
            )


    def _on_transcription_error(self, msg: str):
        self._set_status(f"Transcription error: {msg}")
        QMessageBox.warning(self, "Transcription Error", f"Speech-to-text failed:\n{msg}")
        self.show_and_raise()


    def _cleanup_temp_files(self, *paths):
        for p in paths:
            if p and os.path.exists(p):
                try:
                    os.unlink(p)
                except Exception:
                    pass

    # ----------------------------------------------------------------------
    # Action handlers
    # ----------------------------------------------------------------------
    def _on_copy(self):
        if not self._current_entry:
            return
        entry = self._current_entry
        if entry["media_type"] == "image":
            px = QPixmap(entry["path"])
            if not px.isNull():
                QApplication.clipboard().setPixmap(px)
        else:
            QApplication.clipboard().setText(entry["path"])

    def _on_save(self):
        if not self._current_entry:
            return
        src = Path(self._current_entry["path"])
        filter_str = "All files (*.*)"
        if self._current_entry["media_type"] == "image":
            filter_str = "PNG Image (*.png);;JPEG (*.jpg);;All files (*.*)"
        elif self._current_entry["media_type"] == "video":
            filter_str = "MP4 Video (*.mp4);;All files (*.*)"
        elif self._current_entry["media_type"] == "audio":
            filter_str = "WAV Audio (*.wav);;MP3 (*.mp3);;All files (*.*)"

        dest, _ = QFileDialog.getSaveFileName(
            self, "Save As", str(Path.home() / src.name), filter_str
        )
        if dest:
            shutil.copy2(src, dest)

    def _on_open_folder(self):
        if self._current_entry:
            media_type = self._current_entry["media_type"]
            self._store.open_folder(media_type)
        else:
            self._store.open_folder("image")

    def _on_delete(self):
        if not self._current_entry:
            return
        entry = self._current_entry
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Delete capture?")
        dlg.setText(f"Delete {entry['file_name']}?\nThis cannot be undone.")
        dlg.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        if dlg.exec() == QMessageBox.Yes:
            self._store.delete(entry["path"])
            self._show_empty_state()

    # ----------------------------------------------------------------------
    # Video player controls
    # ----------------------------------------------------------------------
    def _toggle_play(self):
        if not self._player:
            return
        from PySide6.QtMultimedia import QMediaPlayer
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
        else:
            self._image_preview.hide()
            if self._video_preview:
                self._video_preview.show()
            self._player.play()

    def _on_seek(self, pos: int):
        if self._player:
            self._player.setPosition(pos)

    def _on_player_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlayingState:
            self._btn_play.setText("⏸ Pause")
        else:
            self._btn_play.setText("▶ Play")

    # ----------------------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------------------
    def _set_status(self, msg: str, timeout_ms: int = 4000):
        self._status_lbl.setText(msg)
        if timeout_ms > 0:
            QTimer.singleShot(timeout_ms, lambda: self._status_lbl.setText("Ready"))

    def show_and_raise(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._hotkeys_started:
            QTimer.singleShot(100, self._start_hotkeys)
            self._hotkeys_started = True

    def _start_hotkeys(self):
        if self._hotkeys:
            self._hotkeys.start()

    def closeEvent(self, event: QCloseEvent):
        if self.tray:
            self.hide()
            event.ignore()
        else:
            self._cleanup()
            event.accept()

    def _cleanup(self):
        if self._ann_recorder and self._ann_recorder.isRunning():
            self._ann_recorder.stop()
            self._ann_recorder.wait(2000)
        self._ann_tick.stop()
        self._ann_overlay.deactivate()
        if self._s3_upload_thread and self._s3_upload_thread.isRunning():
            self._s3_upload_thread.wait(3000)
        if self._transcription_worker and self._transcription_worker.isRunning():
            self._transcription_worker.wait(5000)