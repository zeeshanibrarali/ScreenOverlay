# SnipTool

> Professional screen capture, annotation, and media management for Windows 10/11  
> Built with Python · PySide6 · SQLite · FFmpeg · Tesseract OCR

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Screenshots / Workflow](#screenshots--workflow)
- [Requirements](#requirements)
- [Installation](#installation)
- [Building a Standalone Executable](#building-a-standalone-executable)
- [Global Hotkeys](#global-hotkeys)
- [Annotated Recording Workflow](#annotated-recording-workflow)
- [Project Structure](#project-structure)
- [Configuration & Storage](#configuration--storage)
- [Dependencies](#dependencies)
- [Notes & Limitations](#notes--limitations)
- [License](#license)
- [Acknowledgements](#acknowledgements)

---

## Overview

SnipTool is a desktop productivity application designed for dental and medical client-side environments. It provides instant screen capture, region selection, window snipping, live-annotated screen recording, and built-in OCR text extraction — all managed in a local SQLite media library with a dark-themed Qt interface.

All captures are saved automatically. No cloud account or internet connection is required.

---

## Features

### Capture

| Mode | Description |
|------|-------------|
| **Region Capture** | Click-and-drag rubber-band selector with live size readout |
| **Fullscreen Capture** | Instant screenshot of the primary monitor |
| **Window Snip** | Hover to highlight any open window, then click to capture |

### Annotated Screen Recording

- Record the full screen or a selected region.
- Draw live annotations (pen, highlighter, shapes, text, arrows) on top of the recording in real time.
- Simultaneously capture microphone audio and/or system audio.
- After stopping, choose your output format from a popup dialog:
  - **Video only** — silent MP4
  - **Mic only** — WAV audio from microphone
  - **Video + Mic** — MP4 muxed with microphone audio
  - **All formats** — video, mic audio, and system audio saved separately

### Annotation Overlay (Live Drawing)

- ✏️ Pen, highlighter, and eraser
- 🔲 Rectangle, ellipse, and arrow shapes
- 🔤 Text tool with adjustable font size
- ↩️ Undo last stroke / Clear all
- 🎤 Microphone toggle · 🔊 System audio toggle
- 🖱️ Interact mode — click through the overlay to interact with underlying windows
- 👁️ Hideable toolbar with a restore button (excluded from the screen capture)

### Text Extraction (OCR)

- **Text Extract** — Draw a region over any on-screen content to extract text.
- **Smart Extract** — Automatically detects image regions and runs OCR on each.

### Media Library

- Separate stores for **Images**, **Videos**, and **Audio**.
- Built-in image preview, video playback, and audio playback.
- Per-entry actions: Copy to clipboard · Save As · Open folder · Delete.

### System Integration

- **System Tray** — Minimize to tray; right-click for quick access to all capture and recording actions.
- **Global Hotkeys** — Trigger any capture or recording while the app is minimised (see [Global Hotkeys](#global-hotkeys)).
- **Upload from Disk** — Import existing image, video, or audio files into the media library.

---

## Screenshots / Workflow

```
Start recording  →  Annotate live  →  Stop  →  Choose format  →  Preview in library
     ↑                                                                      ↓
  Hotkey /                                                           Copy / Save /
 Tray menu                                                           Open folder
```

---

## Requirements

- **OS**: Windows 10 or Windows 11 (64-bit)
- **Python**: 3.11 or newer
- **FFmpeg**: Bundled in `bin/ffmpeg.exe` (no separate install needed)
- **Tesseract OCR**: Bundled in `tesseract/` (no separate install needed)
- **pywin32** *(optional)*: Recommended for accurate window detection in Window Snip mode

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/yourusername/SnipTool.git
cd SnipTool
```

### 2. Create and activate a virtual environment

```bash
python -m venv venv
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Run the application

```bash
python main.py
```

---

## Building a Standalone Executable

SnipTool ships with a ready-made PyInstaller spec file.

```bash
pip install pyinstaller
pyinstaller sniptool.spec
```

The compiled executable and all bundled assets (FFmpeg, Tesseract, Qt libraries) will be placed in the `dist/` directory. No Python installation is required on the target machine.

---

## Global Hotkeys

All hotkeys are active system-wide whenever SnipTool is running, even when minimised to the tray.

| Shortcut | Action |
|----------|--------|
| `Ctrl+Shift+S` | Region capture |
| `Ctrl+Shift+F` | Fullscreen capture |
| `Ctrl+Shift+W` | Window snip |
| `Ctrl+Shift+E` | Text extract (OCR) |
| `Ctrl+Shift+D` | Smart extract |
| `Ctrl+Shift+R` | Fullscreen annotated recording |
| `Ctrl+Shift+T` | Region annotated recording |

> **Note:** Hotkeys require the `pynput` package. If `pynput` fails to load, all hotkeys are silently disabled — the application remains fully functional through the UI and tray menu.

---

## Annotated Recording Workflow

1. Start a recording via the toolbar, the system tray menu, or a hotkey (`Ctrl+Shift+R` for fullscreen · `Ctrl+Shift+T` for a selected region).
2. A floating annotation toolbar appears at the top of the screen.
3. Draw, highlight, add shapes or text on the live recording at any time.
4. Toggle microphone and system audio independently as needed.
5. Click **Stop** — a format selection dialog appears.
6. Choose an output format:
   - **Video only** · **Mic only** · **Video + Mic** · **All formats**
7. The selected files are saved to the media library and can be previewed, copied, or exported immediately.

> Recordings are automatically stopped after **5 minutes** to prevent runaway file sizes.

---

## Project Structure

```
SnipTool/
├── main.py                          # Application entry point
├── requirements.txt                 # Python dependencies
├── sniptool.spec                    # PyInstaller build configuration
├── README.md
│
├── bin/
│   └── ffmpeg.exe                   # Bundled FFmpeg binary
│
├── tesseract/                       # Bundled Tesseract OCR engine
│
├── db/
│   └── database.py                  # Thread-safe SQLite layer
│
├── capture/
│   ├── region.py                    # Rubber-band region overlay
│   ├── fullscreen.py                # One-shot fullscreen grab
│   ├── window_snip.py               # Window highlight + capture
│   └── region_select.py             # Region selector for annotated recording
│
├── recording/
│   ├── annotated_recorder.py        # Screen + mic + system audio + annotation overlay
│   ├── screen_recorder.py           # MP4 screen recorder (QThread)
│   └── audio_recorder.py            # WAV microphone recorder (QThread)
│
├── storage/
│   └── file_store.py                # Media file management & SQLite interface
│
├── cloud/                           # (Optional) S3 sync module
│
└── ui/
    ├── style.py                     # QSS stylesheet (dark theme)
    ├── tray.py                      # System tray icon + context menu
    ├── hotkeys.py                   # Global hotkey manager (pynput)
    ├── main_window.py               # Main application window
    ├── live_annotation_overlay.py   # Full-screen annotation overlay for recording
    ├── extract.py                   # OCR text extraction dialog
    ├── smart_extract.py             # Smart region detection + OCR dialog
    ├── preview_widget.py            # Media preview widget
    └── annotation/
        └── editor.py                # Image annotation editor
```

---

## Configuration & Storage

| Item | Location |
|------|----------|
| SQLite database | `%APPDATA%\SnipTool\sniptool.db` |
| Captured images | `%APPDATA%\SnipTool\images\` |
| Recorded videos | `%APPDATA%\SnipTool\videos\` |
| Recorded audio | `%APPDATA%\SnipTool\audio\` |

All data is stored locally. No telemetry or network requests are made.

---

## Dependencies

All packages are listed in `requirements.txt`. Key dependencies:

| Package | Purpose |
|---------|---------|
| `PySide6` | Qt 6 bindings — UI framework |
| `opencv-python` | Video frame encoding |
| `numpy` | Array processing for frame data |
| `mss` | Fast cross-platform screen capture |
| `sounddevice` | Microphone and system audio recording |
| `pynput` | Global hotkey listener |
| `pytesseract` | OCR interface (requires Tesseract binaries) |
| `pywin32` *(optional)* | Accurate window enumeration on Windows |
| `moviepy` *(optional)* | Fallback video/audio muxing if FFmpeg is unavailable |

---

## Notes & Limitations

- Screen recordings are written to a temporary file during capture, then saved to the SQLite database on stop. The temporary file is deleted automatically.
- Recordings are hard-limited to **5 minutes** per session.
- FFmpeg and Tesseract binaries are bundled in the repository; no external installation is required.
- System audio capture behaviour depends on the Windows audio driver. A loopback-capable device (e.g. WASAPI loopback) must be available.
- The annotation overlay toolbar is excluded from screen capture via a window exclusion flag — it will not appear in recordings or screenshots.
- `pywin32` is optional but strongly recommended for the Window Snip feature to correctly enumerate and highlight windows.

---

## License

This project is **proprietary** and intended for internal and client use only. Redistribution, modification, or sublicensing without explicit written permission from the development team is prohibited.

Contact the development team for licensing inquiries.

---

## Acknowledgements

- [FFmpeg](https://ffmpeg.org/) — Video and audio processing
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) — Optical character recognition
- [PySide6 / Qt](https://doc.qt.io/qtforpython/) — Cross-platform GUI framework
- [mss](https://python-mss.readthedocs.io/) — Fast screen capture
- [pynput](https://pynput.readthedocs.io/) — Global input monitoring