"""
recording/transcription_worker.py

Transcription worker using pre-built Whisper.cpp executable.
- Parses timestamped segments from stdout
- Extracts action items via regex
- Produces bullet-point meeting minutes (key topics discussed)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).parent.parent
WHISPER_EXE  = PROJECT_ROOT / "bin" / "whisper-bin-x64" / "whisper-cli.exe"
MODEL_PATH_EN   = PROJECT_ROOT / "models" / "whisper-cpp" / "ggml-distil-small.en.bin"
MODEL_PATH_MULTI = PROJECT_ROOT / "models" / "whisper-cpp" / "ggml-small.bin"
# Use multilingual model if available, otherwise fall back to English-only
MODEL_PATH = MODEL_PATH_MULTI if MODEL_PATH_MULTI.exists() else MODEL_PATH_EN
FFMPEG_EXE   = PROJECT_ROOT / "bin" / "ffmpeg.exe"


def _convert_to_16k(input_path: str) -> str:
    """Convert audio to 16 kHz mono PCM WAV using ffmpeg."""
    fd, tmp_path = tempfile.mkstemp(suffix="_16k.wav")
    os.close(fd)
    cmd = [
        str(FFMPEG_EXE), "-y", "-i", input_path,
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", tmp_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return tmp_path


# ---------------------------------------------------------------------------
# Timestamp parsing
# ---------------------------------------------------------------------------
# Matches lines like: [00:00:00.000 --> 00:00:05.120]   Some text here
_TS_LINE = re.compile(
    r"\[(\d{2}:\d{2}:\d{2}[.,]\d+)\s*-->\s*(\d{2}:\d{2}:\d{2}[.,]\d+)\]\s*(.*)"
)


def _ts_to_secs(ts: str) -> float:
    parts = ts.replace(",", ".").split(":")
    h, m, s = int(parts[0]), int(parts[1]), float(parts[2])
    return h * 3600 + m * 60 + s


def _secs_to_mmss(secs: float) -> str:
    m, s = divmod(int(secs), 60)
    return f"{m:02d}:{s:02d}"


def parse_whisper_output(raw: str) -> Tuple[List[dict], str]:
    """
    Parse whisper-cli stdout into timestamped segments + plain transcript.

    Returns:
        segments  : [{"start": float, "end": float, "start_fmt": str, "text": str}, ...]
        plain_text: full transcript joined into one string
    """
    segments: List[dict] = []
    plain_parts: List[str] = []

    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        # Skip whisper-cli diagnostic lines (timings, system_info, main:, etc.)
        if any(line.startswith(p) for p in (
            "whisper_", "main:", "system_info:", "output_",
            "ggml_", "operator()", "llama_",
        )):
            continue
        m = _TS_LINE.match(line)
        if m:
            start_s = _ts_to_secs(m.group(1))
            end_s   = _ts_to_secs(m.group(2))
            text    = m.group(3).strip()
            if text:
                segments.append({
                    "start":     start_s,
                    "end":       end_s,
                    "start_fmt": _secs_to_mmss(start_s),
                    "text":      text,
                })
                plain_parts.append(text)
        else:
            # Plain line without timestamps (fallback)
            if line:
                plain_parts.append(line)

    return segments, " ".join(plain_parts).strip()


# ---------------------------------------------------------------------------
# Action-item extraction
# ---------------------------------------------------------------------------
_ACTION_PATTERNS: list[re.Pattern] = [
    re.compile(r"\b(need(?:s)? to\s+\w[\w\s,]*)",           re.IGNORECASE),
    re.compile(r"\b(should\s+\w[\w\s,]*)",                   re.IGNORECASE),
    re.compile(r"\b(have to\s+\w[\w\s,]*)",                  re.IGNORECASE),
    re.compile(r"\b(must\s+\w[\w\s,]*)",                     re.IGNORECASE),
    re.compile(r"\b(don'?t forget\s+(?:to\s+)?\w[\w\s,]*)", re.IGNORECASE),
    re.compile(r"\b(remember to\s+\w[\w\s,]*)",              re.IGNORECASE),
    re.compile(r"\b(make sure\s+(?:to\s+)?\w[\w\s,]*)",     re.IGNORECASE),
    re.compile(r"\b(action item[:\s]+\w[\w\s,]*)",           re.IGNORECASE),
    re.compile(r"\b(to[- ]do[:\s]+\w[\w\s,]*)",              re.IGNORECASE),
    re.compile(r"\b(follow[\s-]up\s+(?:on\s+)?\w[\w\s,]*)", re.IGNORECASE),
    re.compile(r"\b(assign(?:ed)?\s+(?:to\s+)?\w[\w\s,]*)", re.IGNORECASE),
    re.compile(r"\b(will\s+(?:also\s+)?(?:need to\s+|have to\s+)?\w[\w\s,]*)", re.IGNORECASE),
    re.compile(r"\b(let'?s\s+\w[\w\s,]*)",                   re.IGNORECASE),
    re.compile(r"\b(going to\s+\w[\w\s,]*)",                 re.IGNORECASE),
    re.compile(r"\b(plan(?:ning)?\s+to\s+\w[\w\s,]*)",      re.IGNORECASE),
]

_STOP_WORDS = re.compile(
    r"\b(but|because|however|although|unless|if|when|where|which|that|so|and then)\b",
    re.IGNORECASE,
)
_MAX_MATCH_WORDS = 14


def _clean_phrase(phrase: str) -> str:
    m = _STOP_WORDS.search(phrase)
    if m and m.start() > 8:
        phrase = phrase[: m.start()]
    phrase = re.sub(r"[,;:\s]+$", "", phrase).strip()
    words = phrase.split()
    if len(words) > _MAX_MATCH_WORDS:
        phrase = " ".join(words[:_MAX_MATCH_WORDS]) + "…"
    return phrase


def extract_action_items(text: str) -> List[str]:
    sentences = re.split(r"(?<=[.!?])\s+|(?<=\n)", text)
    seen:  set[str] = set()
    items: List[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence) < 6:
            continue
        for pattern in _ACTION_PATTERNS:
            for match in pattern.finditer(sentence):
                phrase = _clean_phrase(match.group(1))
                normalised = phrase.lower()
                if normalised not in seen and len(phrase) > 5:
                    seen.add(normalised)
                    items.append(phrase[0].upper() + phrase[1:])
    return items


# ---------------------------------------------------------------------------
# Meeting-minutes extraction
# ---------------------------------------------------------------------------

_TOPIC_SIGNALS = re.compile(
    r"\b(talk(?:ing|ed)? about|discuss(?:ed|ing)?|mention(?:ed|ing)?|"
    r"cover(?:ed|ing)?|explain(?:ed|ing)?|show(?:ing|ed)?|present(?:ed|ing)?|"
    r"introduc(?:ed|ing)?|review(?:ed|ing)?|go(?:ing)? over|"
    r"focus(?:ed|ing)? on|highlight(?:ed|ing)?|demo(?:nstrat(?:ed|ing))?|"
    r"here(?:'s| is)|this is|we have|let me|i('m| am) going to)\b",
    re.IGNORECASE,
)

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")

_LEADING_FILLER = re.compile(
    r"^(so|well|okay|right|basically|you know|i mean|and|um+|uh+|like)\s+",
    re.IGNORECASE,
)

_MIN_WORDS = 5


def extract_meeting_minutes(segments: List[dict], plain_text: str) -> List[str]:
    """
    Produce bullet-point strings summarising the key topics discussed.
    Uses timestamped segments when available so each bullet maps to a
    distinct moment in the recording.
    """
    if segments:
        raw_sentences = [seg["text"].strip() for seg in segments]
    else:
        raw_sentences = _SENT_SPLIT.split(plain_text)

    # Score every sentence
    scored: List[Tuple[int, str, int]] = []
    for idx, sent in enumerate(raw_sentences):
        sent = sent.strip()
        if len(sent.split()) < _MIN_WORDS:
            continue
        score = len(_TOPIC_SIGNALS.findall(sent)) + (1 if len(sent.split()) >= 10 else 0)
        scored.append((idx, sent, score))

    if not scored:
        return []

    # Sort by score descending, pick top unique bullets (max 7)
    sorted_by_score = sorted(scored, key=lambda x: x[2], reverse=True)

    seen_words: set[str] = set()
    selected: List[Tuple[int, str]] = []

    for orig_idx, sent, _score in sorted_by_score:
        content = {w.lower() for w in sent.split() if len(w) > 3}
        overlap = len(content & seen_words) / max(len(content), 1)
        if overlap > 0.55:
            continue
        seen_words |= content
        bullet = _format_bullet(sent)
        if bullet:
            selected.append((orig_idx, bullet))
        if len(selected) >= 7:
            break

    # Restore transcript order
    selected.sort(key=lambda x: x[0])
    return [b for _, b in selected]


def _format_bullet(sentence: str) -> str:
    sentence = _LEADING_FILLER.sub("", sentence.strip())
    if not sentence:
        return ""
    sentence = sentence[0].upper() + sentence[1:]
    words = sentence.split()
    if len(words) > 15:
        sentence = " ".join(words[:15]) + "…"
    if sentence and sentence[-1] not in ".!?…":
        sentence += "."
    return sentence


# ---------------------------------------------------------------------------
# Worker thread
# ---------------------------------------------------------------------------

class TranscriptionWorker(QThread):
    progress = Signal(str)
    # plain_text, action_items, meeting_minutes, segments, json_path
    finished = Signal(str, list, list, list, str)
    error    = Signal(str)

    def __init__(
        self,
        audio_path: str,
        video_path: str,
        model_size: str = "small",
        language:   Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.audio_path = audio_path
        self.video_path = video_path
        self.language   = language or "en"
        self._stop_flag = False

    def terminate(self) -> None:
        self._stop_flag = True

    def run(self):
        try:
            self._run()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.error.emit(f"Transcription failed: {exc}")

    def _run(self):
        if not WHISPER_EXE.exists():
            self.error.emit(f"whisper-cli.exe not found at {WHISPER_EXE}")
            return
        if not MODEL_PATH.exists():
            self.error.emit(f"GGML model not found at {MODEL_PATH}")
            return

        self.progress.emit("Converting audio…")
        converted_audio = None
        try:
            converted_audio = _convert_to_16k(self.audio_path)
        except Exception as e:
            self.error.emit(f"Audio conversion failed: {e}")
            return

        # For mixed Urdu/English audio:
        # - Set language to "ur" so whisper recognises Urdu speech correctly.
        # - Add --translate so whisper renders everything in Latin/English script
        #   (Urdu words come out romanised, e.g. "hum pehle button click karenge").
        # - With the English-only model keep "en" and no translate flag.
        if MODEL_PATH == MODEL_PATH_MULTI:
            lang = "ur"
            extra = ["-tr"]   # --translate → Latin script output
        else:
            lang = self.language
            extra = []

        cmd = [
            str(WHISPER_EXE),
            "-m", str(MODEL_PATH),
            "-f", converted_audio,
            "-l", lang,
            "-t", "4",
        ] + extra

        self.progress.emit("Transcribing audio…")
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            stdout, stderr = process.communicate()

            if process.returncode != 0:
                self.error.emit(f"Whisper error:\n{stderr}")
                return

        except Exception as e:
            self.error.emit(f"Failed to run whisper-cli.exe: {e}")
            return
        finally:
            if converted_audio and os.path.exists(converted_audio):
                os.unlink(converted_audio)

        # This build of whisper-cli writes transcript lines to stdout.
        segments, plain_text = parse_whisper_output(stdout)

        if not plain_text:
            plain_text      = "[No speech detected]"
            action_items    = []
            meeting_minutes = []
            segments        = []
        else:
            self.progress.emit("Extracting action items…")
            action_items = extract_action_items(plain_text)

            self.progress.emit("Building meeting minutes…")
            meeting_minutes = extract_meeting_minutes(segments, plain_text)

        self.progress.emit("Saving notes…")
        json_path = self._save_json(plain_text, action_items, meeting_minutes, segments)

        self.finished.emit(plain_text, action_items, meeting_minutes, segments, json_path)

    def _save_json(
        self,
        transcript:      str,
        action_items:    list,
        meeting_minutes: list,
        segments:        list,
    ) -> str:
        base      = Path(self.video_path)
        json_path = base.with_suffix("").with_name(base.stem + "_transcript.json")
        sentences = re.split(r"(?<=[.!?])\s+", transcript.strip())
        summary   = " ".join(sentences[:3]) if sentences else transcript[:200]
        payload = {
            "video_file":      base.name,
            "audio_file":      Path(self.audio_path).name,
            "summary":         summary,
            "transcript":      transcript,
            "segments":        segments,
            "action_items":    action_items,
            "meeting_minutes": meeting_minutes,
            "engine":          "Whisper.cpp (Distil-Whisper small)",
        }
        json_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return str(json_path)