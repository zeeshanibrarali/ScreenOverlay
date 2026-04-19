"""
storage/file_store.py — Filesystem-based media store (replaces Database).
...
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


CAPTURE_ROOT = Path.home() / ".sniptool" / "captures"

_SUBDIR: dict[str, str] = {
    "image": "images",
    "video": "videos",
    "audio": "audio",
}
_EXT: dict[str, str] = {
    "image": "png",
    "video": "mp4",
    "audio": "wav",
}


class FileStore:
    def __init__(self, base: Path = CAPTURE_ROOT) -> None:
        self._base = base
        for sub in _SUBDIR.values():
            (self._base / sub).mkdir(parents=True, exist_ok=True)
        self._index_path = self._base / "index.json"
        self._entries: list[dict[str, Any]] = self._load_index()

    # ── index I/O ─────────────────────────────────────────────────────────────
    def _load_index(self) -> list[dict]:
        if self._index_path.exists():
            try:
                return json.loads(self._index_path.read_text(encoding="utf-8"))
            except Exception:
                return []
        return []

    def _flush_index(self) -> None:
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._entries, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(self._index_path)

    # ── helpers ───────────────────────────────────────────────────────────────
    def _subdir(self, media_type: str) -> Path:
        return self._base / _SUBDIR[media_type]

    def _unique_path(self, media_type: str, capture_mode: str) -> Path:
        ext  = _EXT.get(media_type, "bin")
        ts   = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        stem = f"{ts}_{capture_mode}"
        path = self._subdir(media_type) / f"{stem}.{ext}"
        n = 1
        while path.exists():
            path = self._subdir(media_type) / f"{stem}_{n}.{ext}"
            n += 1
        return path

    # ── write ─────────────────────────────────────────────────────────────────
    def insert(
        self,
        *,
        media_type: str,
        capture_mode: str,
        data: bytes,
        file_name: Optional[str] = None,
        width:  Optional[int]   = None,
        height: Optional[int]   = None,
        duration_secs: Optional[float] = None,
        **kwargs,
    ) -> Path:
        path = self._unique_path(media_type, capture_mode)
        path.write_bytes(data)
    
        entry: dict[str, Any] = {
            "path":         str(path),
            "media_type":   media_type,
            "capture_mode": capture_mode,
            "timestamp":    datetime.now().isoformat(),
            "file_name":    file_name or path.name,
            "size_bytes":   len(data),
        }
        if width  is not None: entry["width"]  = width
        if height is not None: entry["height"] = height
        if duration_secs is not None: entry["duration_secs"] = duration_secs
        entry.update(kwargs)
    
        self._entries.append(entry)
        self._flush_index()
        return path

    # ── update existing entry ─────────────────────────────────────────────────
    def update_entry(self, file_path: str, updates: dict) -> bool:
        """Update the metadata for an existing entry. Returns True if updated."""
        for entry in self._entries:
            if entry.get("path") == file_path:
                entry.update(updates)
                self._flush_index()
                return True
        return False

    # ── read ──────────────────────────────────────────────────────────────────
    def get_recent(self, media_type: str, count: int = 1) -> list[dict]:
        items = self._live_entries(media_type)
        return items[:count]

    def get_all(self, media_type: str) -> list[dict]:
        return self._live_entries(media_type)

    def _live_entries(self, media_type: str) -> list[dict]:
        items = [
            e for e in self._entries
            if e["media_type"] == media_type and Path(e["path"]).exists()
        ]
        items.sort(key=lambda x: x["timestamp"], reverse=True)
        return items

    # ── delete ────────────────────────────────────────────────────────────────
    def delete(self, path_str: str) -> None:
        p = Path(path_str)
        try:
            p.unlink(missing_ok=True)
        except Exception:
            pass
        self._entries = [e for e in self._entries if e["path"] != path_str]
        self._flush_index()

    # ── open folder ───────────────────────────────────────────────────────────
    def open_folder(self, media_type: str) -> None:
        folder = self._subdir(media_type)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(folder)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def pending_sync_paths(self) -> list[Path]:
        return [
            Path(e["path"])
            for e in self._entries
            if Path(e["path"]).exists()
        ]

    def base_dir(self) -> Path:
        return self._base