"""
recording/annotated_recorder.py

Records screen + mic + system audio simultaneously, compositing the live annotation layer.
Emits temporary file paths for video, microphone, and system audio.
"""
from __future__ import annotations

import os
import tempfile
import time
import wave
import threading
from typing import Optional, TYPE_CHECKING

import numpy as np
import cv2
import mss

from PySide6.QtCore import QThread, Signal, QRect

if TYPE_CHECKING:
    from ui.live_annotation_overlay import LiveAnnotationOverlay

TARGET_FPS    = 15
MAX_SECS      = 300
SAMPLE_RATE   = 44100
CHANNELS_MIC  = 1
CHANNELS_SYS  = 2   # system loopback is stereo


class AnnotatedRecorder(QThread):
    frame_update = Signal(int, float, float)               # frame, elapsed, level
    finished     = Signal(str, object, object, float)      # video_path, mic_path, sys_path, duration
    error        = Signal(str)

    def __init__(
        self,
        overlay: "LiveAnnotationOverlay",
        crop_rect: Optional[QRect] = None,
        mic_enabled: bool = True,
        system_audio_enabled: bool = False,
        transcription_enabled: bool = False,   # ← NEW
        fps: int = TARGET_FPS,
        max_secs: int = MAX_SECS,
    ):
        super().__init__()
        self._overlay   = overlay
        self._crop_rect = crop_rect
        self.fps        = fps
        self.max_secs   = max_secs
        self._running   = False
        self._mic_enabled = mic_enabled
        self._system_audio_enabled = system_audio_enabled
        self.transcription_enabled = transcription_enabled   # ← NEW
        self._lock = threading.Lock()

    def stop(self):
        self._running = False

    def set_mic_enabled(self, enabled: bool):
        with self._lock:
            self._mic_enabled = enabled

    def set_system_audio_enabled(self, enabled: bool):
        with self._lock:
            self._system_audio_enabled = enabled

    def run(self):
        self._running = True

        # ---------- Determine capture region ----------
        with mss.mss() as sct:
            if self._crop_rect:
                mon = {
                    "left": self._crop_rect.x(),
                    "top": self._crop_rect.y(),
                    "width": self._crop_rect.width(),
                    "height": self._crop_rect.height(),
                }
                width, height = mon["width"], mon["height"]
            else:
                mon = sct.monitors[1]
                width, height = mon["width"], mon["height"]

        # ---------- Temp video file ----------
        fd_v, tmp_video = tempfile.mkstemp(suffix="_ann_vid.mp4")
        os.close(fd_v)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(tmp_video, fourcc, self.fps, (width, height))
        if not writer.isOpened():
            self.error.emit("Could not open video writer.")
            os.unlink(tmp_video)
            return

        # ---------- Audio setup ----------
        mic_stream = None
        sys_stream = None
        mic_frames = []
        sys_frames = []
        audio_level = [0.0]
        mic_ok = False
        sys_ok = False

        try:
            import sounddevice as sd

            # Microphone callback
            def mic_callback(indata, _f, _t, _status):
                if not self._running:
                    raise sd.CallbackStop
                with self._lock:
                    on = self._mic_enabled
                chunk = indata.copy() if on else np.zeros_like(indata)
                mic_frames.append(chunk)
                rms = float(np.sqrt(np.mean(chunk ** 2)))
                audio_level[0] = min(rms * 10, 1.0)

            if self._mic_enabled:
                mic_stream = sd.InputStream(
                    samplerate=SAMPLE_RATE, channels=CHANNELS_MIC,
                    dtype="float32", callback=mic_callback, blocksize=2048,
                )
                mic_stream.start()
                mic_ok = True

            # System audio (WASAPI loopback on Windows)
            if self._system_audio_enabled:
                devices = sd.query_devices()
                loopback_dev = None
                for i, dev in enumerate(devices):
                    if dev['max_input_channels'] > 0 and 'loopback' in dev['name'].lower():
                        loopback_dev = i
                        break
                if loopback_dev is not None:
                    def sys_callback(indata, _f, _t, _status):
                        if not self._running:
                            raise sd.CallbackStop
                        with self._lock:
                            on = self._system_audio_enabled
                        chunk = indata.copy() if on else np.zeros_like(indata)
                        sys_frames.append(chunk)

                    sys_stream = sd.InputStream(
                        device=loopback_dev,
                        samplerate=SAMPLE_RATE,
                        channels=CHANNELS_SYS,
                        dtype="float32",
                        callback=sys_callback,
                        blocksize=2048,
                    )
                    sys_stream.start()
                    sys_ok = True
        except ImportError:
            pass   # sounddevice not available
        except Exception as e:
            self.error.emit(f"Audio init error: {e}")

        # ---------- Capture loop ----------
        frame_interval = 1.0 / self.fps
        frame_count = 0
        start = time.perf_counter()

        try:
            with mss.mss() as sct:
                while self._running:
                    t0 = time.perf_counter()
                    elapsed = t0 - start
                    if elapsed >= self.max_secs:
                        break

                    # Grab screen
                    img_bgra = np.array(sct.grab(mon))

                    # Composite annotation layer
                    ann_np = self._overlay.get_annotation_np()
                    if ann_np is not None and ann_np.shape[:2] == img_bgra.shape[:2]:
                        img_bgra = _composite_bgra(img_bgra, ann_np)

                    frame_bgr = cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2BGR)
                    writer.write(frame_bgr)

                    frame_count += 1
                    self.frame_update.emit(frame_count, elapsed, audio_level[0])

                    spent = time.perf_counter() - t0
                    if frame_interval - spent > 0:
                        self.msleep(int((frame_interval - spent) * 1000))

        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            if mic_stream:
                mic_stream.stop()
                mic_stream.close()
            if sys_stream:
                sys_stream.stop()
                sys_stream.close()
            writer.release()

        duration = time.perf_counter() - start

        # ---------- Save audio to temp WAV files ----------
        mic_path = None
        sys_path = None
        if mic_ok and mic_frames:
            mic_path = self._save_audio(mic_frames, SAMPLE_RATE, CHANNELS_MIC, "_mic.wav")
        if sys_ok and sys_frames:
            sys_path = self._save_audio(sys_frames, SAMPLE_RATE, CHANNELS_SYS, "_sys.wav")

        self.finished.emit(tmp_video, mic_path, sys_path, duration)

    def _save_audio(self, frames, sr, ch, suffix):
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        audio = np.concatenate(frames, axis=0)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return path


def _composite_bgra(base: np.ndarray, over: np.ndarray) -> np.ndarray:
    result = base.astype(np.float32)
    alpha = over[:, :, 3:4].astype(np.float32) / 255.0
    result[:, :, :3] = result[:, :, :3] * (1.0 - alpha) + over[:, :, :3].astype(np.float32) * alpha
    return result.astype(np.uint8)