"""
storage/s3_sync.py — S3 sync for SnipTool.

Credentials are loaded from a .env file at the project root:
    AWS_ACCESS_KEY_ID=...
    AWS_SECRET_ACCESS_KEY=...
    AWS_REGION=us-east-1
    S3_BUCKET_NAME=my-sniptool-bucket

Upload structure:
    s3://<bucket>/2026/04/16/<filename>
    s3://<bucket>/2026/04/16/<filename>.json   ← metadata sidecar
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal


def _load_env() -> dict:
    """
    Parse a .env file from the project root without requiring python-dotenv.
    Returns a dict of key→value pairs found in the file.
    """
    env: dict = {}
    root = Path(__file__).parent.parent  # SnipTool root
    env_path = root / ".env"
    if not env_path.exists():
        return env
    with open(env_path) as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            env[key.strip()] = val.strip().strip('"').strip("'")
    return env


def load_s3_config() -> dict:
    """
    Return S3 config dict.  Missing keys will be empty strings.
    Environment variables take precedence over .env file values.
    """
    defaults = _load_env()
    return {
        "access_key":  os.environ.get("AWS_ACCESS_KEY_ID",     defaults.get("AWS_ACCESS_KEY_ID",     "")),
        "secret_key":  os.environ.get("AWS_SECRET_ACCESS_KEY", defaults.get("AWS_SECRET_ACCESS_KEY", "")),
        "region":      os.environ.get("AWS_REGION",            defaults.get("AWS_REGION",            "us-east-1")),
        "bucket":      os.environ.get("S3_BUCKET_NAME",        defaults.get("S3_BUCKET_NAME",        "")),
    }


def _s3_key(filename: str, dt: Optional[datetime] = None) -> str:
    """Build a date-based S3 key:  2026/04/16/filename"""
    d = dt or datetime.now()
    return f"{d.year}/{d.month:02d}/{d.day:02d}/{filename}"


def build_metadata(entry: dict) -> dict:
    """Extract the fields that land in the JSON sidecar."""
    meta: dict = {
        "filename":     entry.get("file_name", ""),
        "timestamp":    entry.get("timestamp", ""),
        "capture_type": entry.get("capture_mode", ""),
        "media_type":   entry.get("media_type", ""),
        "size_bytes":   entry.get("size_bytes", 0),
    }
    if "width" in entry and "height" in entry:
        meta["width"]  = entry["width"]
        meta["height"] = entry["height"]
    if "duration_secs" in entry:
        meta["duration_secs"] = entry["duration_secs"]
    return meta


# ---------------------------------------------------------------------------
# Background upload thread
# ---------------------------------------------------------------------------

class S3UploadThread(QThread):
    """
    Uploads one file + its metadata sidecar to S3 on a background thread.

    Signals
    -------
    succeeded(s3_uri)   – emitted on success with the s3:// URI of the file
    failed(error_msg)   – emitted when any step raises an exception
    """
    succeeded = Signal(str)   # s3 URI of the uploaded file
    failed    = Signal(str)   # human-readable error message

    def __init__(self, entry: dict, config: dict, parent=None):
        super().__init__(parent)
        self._entry  = entry
        self._config = config

    # ------------------------------------------------------------------
    def run(self):
        try:
            import boto3  # imported here so the rest of the app doesn't
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError:
            self.failed.emit(
                "boto3 is not installed.\n"
                "Run:  pip install boto3"
            )
            return

        cfg = self._config
        if not cfg["bucket"]:
            self.failed.emit(
                "S3_BUCKET_NAME is not set.\n"
                "Check your .env file."
            )
            return
        if not cfg["access_key"] or not cfg["secret_key"]:
            self.failed.emit(
                "AWS credentials are missing.\n"
                "Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in your .env file."
            )
            return

        try:
            s3 = boto3.client(
                "s3",
                aws_access_key_id=cfg["access_key"],
                aws_secret_access_key=cfg["secret_key"],
                region_name=cfg["region"],
            )
        except Exception as exc:
            self.failed.emit(f"Could not create S3 client:\n{exc}")
            return

        entry    = self._entry
        file_path = Path(entry["path"])
        filename  = file_path.name

        # Parse the entry timestamp for the date-based key
        try:
            dt = datetime.fromisoformat(entry.get("timestamp", ""))
        except Exception:
            dt = datetime.now()

        file_key = _s3_key(filename, dt)
        meta_key = file_key + ".json"
        bucket   = cfg["bucket"]

        # 1. Upload the media file
        try:
            s3.upload_file(str(file_path), bucket, file_key)
        except FileNotFoundError:
            self.failed.emit(f"Local file not found:\n{file_path}")
            return
        except Exception as exc:
            self.failed.emit(f"Upload failed:\n{exc}")
            return

        # 2. Upload the metadata sidecar
        meta_bytes = json.dumps(build_metadata(entry), indent=2).encode()
        try:
            s3.put_object(
                Bucket=bucket,
                Key=meta_key,
                Body=meta_bytes,
                ContentType="application/json",
            )
        except Exception as exc:
            # Non-fatal: file is uploaded, just warn
            self.failed.emit(
                f"File uploaded but metadata sidecar failed:\n{exc}"
            )
            return

        self.succeeded.emit(f"s3://{bucket}/{file_key}")