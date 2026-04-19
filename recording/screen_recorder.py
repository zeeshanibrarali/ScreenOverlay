"""
recording/screen_recorder.py — Captures primary screen to MP4 bytes.
Writes frames via mss at target FPS, encodes with OpenCV VideoWriter
to a temp file, reads bytes, deletes temp. Emits finished(bytes, float).
Limits: 5 minutes max to prevent runaway SQLite BLOBs.
"""
import os
import tempfile
import time
from typing import Optional

from PySide6.QtCore import QThread, Signal

MAX_DURATION_SECS = 300   # 5 minutes hard cap
TARGET_FPS = 15


class ScreenRecorder(QThread):
    frame_update = Signal(int, float)    # frame_count, elapsed_secs
    finished     = Signal(bytes, float)  # video_bytes, duration_secs
    error        = Signal(str)

    def __init__(self, fps: int = TARGET_FPS, max_secs: int = MAX_DURATION_SECS):
        super().__init__()
        self.fps      = fps
        self.max_secs = max_secs
        self._running = False
        self._tmp_path: Optional[str] = None

    def stop(self):
        self._running = False

    def run(self):
        try:
            import mss          # type: ignore
            import cv2          # type: ignore
            import numpy as np  # type: ignore
        except ImportError as exc:
            self.error.emit(
                f"Missing dependency: {exc}\n"
                "Run: pip install opencv-python mss numpy"
            )
            return

        self._running = True

        with mss.mss() as sct:
            mon    = sct.monitors[1]
            width  = mon["width"]
            height = mon["height"]

        fd, tmp_path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self._tmp_path = tmp_path

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(tmp_path, fourcc, self.fps, (width, height))

        if not writer.isOpened():
            self.error.emit(
                "Could not open video writer. Check OpenCV installation."
            )
            os.unlink(tmp_path)
            return

        frame_interval = 1.0 / self.fps
        frame_count    = 0
        start          = time.perf_counter()

        try:
            with mss.mss() as sct:
                mon = sct.monitors[1]
                while self._running:
                    t0      = time.perf_counter()
                    elapsed = t0 - start

                    if elapsed >= self.max_secs:
                        break

                    img   = np.array(sct.grab(mon))
                    frame = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
                    writer.write(frame)
                    frame_count += 1
                    self.frame_update.emit(frame_count, elapsed)

                    sleep = frame_interval - (time.perf_counter() - t0)
                    if sleep > 0:
                        self.msleep(int(sleep * 1000))

        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            writer.release()
            duration = time.perf_counter() - start
            self._export(tmp_path, duration)

    def _export(self, path: str, duration: float):
        try:
            with open(path, "rb") as f:
                data = f.read()
            os.unlink(path)
            self.finished.emit(data, duration)
        except Exception as exc:
            self.error.emit(f"Failed to read recording: {exc}")