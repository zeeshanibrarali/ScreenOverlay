<div align="center">

# ✂️ SnipTool
### Professional Screen Capture · Annotated Recording · AI Meeting Notes

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![PySide6](https://img.shields.io/badge/PySide6-Qt6-41CD52?style=flat-square&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython/)
[![Whisper.cpp](https://img.shields.io/badge/Whisper.cpp-Offline_STT-FF6B35?style=flat-square)](https://github.com/ggerganov/whisper.cpp)
[![OpenAI](https://img.shields.io/badge/GPT--4o--mini-AI_Notes-412991?style=flat-square&logo=openai&logoColor=white)](https://openai.com)
[![FFmpeg](https://img.shields.io/badge/FFmpeg-Video_Processing-007808?style=flat-square&logo=ffmpeg&logoColor=white)](https://ffmpeg.org)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D4?style=flat-square&logo=windows&logoColor=white)](https://microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

**Capture your screen. Annotate live. Let AI take your meeting notes.**  
A lightweight Windows desktop app that combines snipping, live-annotated recording, OCR extraction, and offline + AI-powered transcription — all in one dark-themed tool.

[📂 GitHub](https://github.com/zeeshanibrarali/SnipTool) · [🌐 Portfolio](https://zinov.pythonanywhere.com)

</div>

---

## 🎯 What Is SnipTool?

SnipTool is a Windows screen productivity tool built with PySide6. It replaces the need for Snipping Tool, OBS, Loom, and a note-taking app — all at once.

- **Snap** a region or fullscreen, annotate it, and copy or save in one step
- **Record** your screen with a live floating annotation layer (draw, highlight, add text while recording)
- **Extract** text from any screen region via OCR, or use Smart Extract to pull both images and text from complex screenshots
- **Transcribe** your recordings offline with Whisper.cpp, then let GPT-4o-mini generate structured meeting notes automatically
- **Sync** captures to AWS S3 with a single toggle

Everything is stored locally in `~/.sniptool/captures/` with a JSON index — no cloud dependency required.

---

## ✨ Features

### 📷 Screen Capture
- Fullscreen or region capture with a single hotkey
- Live annotation editor — pen, highlighter, eraser, shapes (rect, ellipse, arrow), text overlay
- Save annotated PNG or copy to clipboard instantly

### 🎬 Annotated Screen Recording
- Full-screen or selected-region recording at 15 FPS
- **Live floating toolbar** while recording — draw annotations directly onto the video as it records
- Mic audio recording with real-time level indicator
- System audio loopback capture (WASAPI)
- Choose output format on stop: Video only · Video + Mic · Mic only · All formats
- Thumbnail preview with play/seek controls in the main window

### 🔍 Text & Smart Extraction (OCR)
- **Text Extract** — select any region, pull all text via Tesseract OCR
- **Smart Extract** — automatically detects main image regions in a screenshot and associates nearby text with each image; exports structured JSON + image files

### 🤖 AI Meeting Notes (Whisper + GPT)
- **Offline transcription** via Whisper.cpp — no internet needed for speech-to-text
- Supports **mixed Urdu/English** audio with the multilingual `ggml-small` model (`-l ur -tr` for romanised output)
- **GPT-4o-mini powered note extraction** — structured meeting minutes (key topics discussed) + action item checklist
- Falls back to local regex extraction automatically if no OpenAI key is configured
- Timestamped transcript displayed line-by-line in the results dialog
- Copy minutes, copy to-dos, or copy full transcript — one click each
- All notes saved to a `_transcript.json` file alongside the video

### ☁️ S3 Sync
- One-click toggle in the toolbar to enable S3 sync
- Uploads the current capture immediately on enable, then all future captures automatically
- Animated spinner during upload, tray notification on success

### 🖥️ System Tray
- Minimize to tray — SnipTool stays running in the background
- Trigger any capture mode directly from the tray icon menu

### ⌨️ Global Hotkeys

| Hotkey | Action |
|--------|--------|
| `Ctrl+Shift+F` | Fullscreen capture |
| `Ctrl+Shift+S` | Region capture |
| `Ctrl+Shift+E` | Text extract (OCR) |
| `Ctrl+Shift+D` | Smart extract |
| `Ctrl+Shift+R` | Fullscreen recording |
| `Ctrl+Shift+T` | Region recording |

---

## 🏗️ Architecture

```
SnipTool/
├── main.py                          # Entry point, tray setup
├── ui/
│   ├── main_window.py               # Main window, toolbar, preview, all orchestration
│   ├── live_annotation_overlay.py   # Fullscreen drawing overlay + floating toolbar
│   ├── annotation/editor.py         # Post-capture annotation editor
│   ├── transcription_result_dialog.py  # AI notes result UI
│   ├── transcription_progress_dialog.py
│   ├── extract.py                   # OCR extract dialog
│   └── smart_extract.py             # Smart region + text extraction
├── capture/
│   ├── fullscreen.py                # Fullscreen screenshot
│   ├── region.py                    # Region selection overlay
│   └── region_select.py             # Region selection for recording
├── recording/
│   ├── annotated_recorder.py        # QThread: screen + mic + system audio capture
│   └── transcription_worker.py      # QThread: Whisper.cpp → GPT-4o-mini notes
├── storage/
│   ├── file_store.py                # Local filesystem store + JSON index
│   └── s3_sync.py                   # S3 upload thread
├── bin/
│   ├── ffmpeg.exe                   # Bundled FFmpeg
│   └── whisper-bin-x64/
│       └── whisper-cli.exe          # Bundled Whisper.cpp CLI
├── models/
│   └── whisper-cpp/
│       ├── ggml-distil-small.en.bin # English-only model (default)
│       └── ggml-small.bin           # Multilingual model (optional, ~244MB)
└── config/
    └── openai.key                   # OpenAI API key (one line, plain text)
```

---

## 🚀 Setup

### Prerequisites
- Windows 10/11
- Python 3.11+
- [FFmpeg](https://ffmpeg.org/download.html) (bundled in `bin/` or on PATH)

### 1. Clone
```bash
git clone https://github.com/zeeshanibrarali/SnipTool.git
cd SnipTool
```

### 2. Create virtual environment & install dependencies
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Download Whisper model
The English-only model is already included. For mixed Urdu/English support, download the multilingual model (~244 MB):
```
https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
```
Place it at: `models/whisper-cpp/ggml-small.bin`

SnipTool auto-detects the multilingual model — no config change needed.

### 4. (Optional) Add OpenAI key for AI meeting notes
Create `config/openai.key` and paste your key on a single line:
```
sk-proj-xxxxxxxxxxxxxxxx
```
Without this file, SnipTool uses local regex-based extraction as a fallback.

### 5. Run
```bash
python main.py
```

---

## 📦 Requirements

```
PySide6
opencv-python
mss
numpy
sounddevice
pytesseract
Pillow
scikit-learn
scipy
openai          # optional — for GPT-powered meeting notes
```

Install all at once:
```bash
pip install PySide6 opencv-python mss numpy sounddevice pytesseract Pillow scikit-learn scipy openai
```

> **Tesseract OCR** must also be installed separately for the Extract features:
> Download from [UB-Mannheim/tesseract](https://github.com/UB-Mannheim/tesseract/wiki) and place the executable at `tesseract/tesseract.exe` inside the project root, or add it to your system PATH.

---

## 🎙️ AI Meeting Notes — How It Works

```
Recording stopped
       │
       ▼
Mic audio (WAV) saved permanently
       │
       ▼
Whisper.cpp converts to 16kHz mono → transcribes
(offline, no internet needed)
       │
       ▼
If OpenAI key present:
  GPT-4o-mini → Meeting Minutes + Action Items (structured JSON)
Else:
  Local regex extraction (fallback)
       │
       ▼
Results dialog:
  ┌─ Meeting Minutes  (bullet points — key topics discussed)
  ├─ Action Items     (checkable to-do list)
  └─ Full Transcript  (timestamped, line by line)
       │
       ▼
Saved to _transcript.json alongside the video file
```

### Mixed Urdu/English Support
SnipTool uses `ggml-small.bin` (multilingual) with `-l ur -tr` flags — Whisper recognises Urdu phonemes and outputs everything in Latin/Roman script. Example output:

> *"Toh hum pehle is button ko click karenge, phir recording start ho jayegi"*

---

## ☁️ S3 Configuration

Create `config/s3_config.json`:
```json
{
  "bucket": "your-bucket-name",
  "region": "us-east-1",
  "access_key": "AKIA...",
  "secret_key": "your-secret",
  "prefix": "sniptool/"
}
```

Then toggle **☁ S3 Sync** in the toolbar. All future captures upload automatically.

---

## 📸 Screenshots

> *(Add screenshots here)*

| Main Window | Live Recording Overlay | AI Notes Dialog |
|-------------|----------------------|-----------------|
| ![main]()   | ![recording]()       | ![notes]()      |

---

## 🗺️ Roadmap

- [ ] Multi-monitor support
- [ ] GIF export from recordings
- [ ] Speaker diarization (who said what)
- [ ] Searchable capture history sidebar
- [ ] Windows installer (NSIS / PyInstaller)
- [ ] Hindi/Arabic model presets

---

## 🤝 Contributing

1. Fork the repo
2. Create a branch: `git checkout -b feature/your-feature`
3. Commit: `git commit -m 'feat: your feature'`
4. Push and open a PR

---

## 📄 License

MIT License — see [LICENSE](LICENSE)

---

## 👤 Author

**Zeeshan Ibrar** — Python Developer

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Connect-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/zeeshan-ibrar-6a3913256/)
[![Portfolio](https://img.shields.io/badge/Portfolio-Visit-1a1a2e?style=flat-square)](https://zinov.pythonanywhere.com)
[![Email](https://img.shields.io/badge/Email-Contact-EA4335?style=flat-square&logo=gmail)](mailto:inboxtozeeshanibrar@gmail.com)

---

<div align="center">
  <sub>PySide6 · Whisper.cpp · GPT-4o-mini · FFmpeg · Tesseract OCR · OpenCV · AWS S3</sub>
</div>
