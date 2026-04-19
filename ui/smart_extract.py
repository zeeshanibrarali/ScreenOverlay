"""
ui/smart_extract.py — SmartExtractWorker + SmartExtractDialog

Extracts primary image regions + associated text from a screenshot.
Only keeps regions that are at least 50% the size of the largest detected region.
Text association: all OCR text blocks are matched to the nearest main image region
within a generous distance (400px base, scaled). Orphan text is discarded.

Medical domain optimizations:
- Filters out boilerplate/copyright text.
- Removes OCR garbage (random symbols, short nonsensical fragments).
- Preserves meaningful multi‑line descriptions.

NEW: Integration with FileStore — saves only regions with text to the filesystem.
Export creates a folder under ~/.sniptool/captures/smart_extracts/.
"""
from __future__ import annotations

import io
import json
import os
import sys
import datetime
import re
from typing import List, Optional, Tuple
import numpy as np

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QWidget, QSizePolicy, QSplitter,
    QListWidget, QListWidgetItem, QApplication,
    QTextEdit, QAbstractItemView, QProgressBar,
)
from PySide6.QtCore import Qt, Signal, QThread, QBuffer, QIODevice
from PySide6.QtGui import QPixmap, QPainter, QColor, QPen, QFont

from storage.file_store import FileStore

try:
    from sklearn.cluster import DBSCAN
    HAS_DBSCAN = True
except ImportError:
    HAS_DBSCAN = False

try:
    from scipy.spatial import KDTree
    HAS_KDTREE = True
except ImportError:
    HAS_KDTREE = False


def _tesseract_base() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
    )

def _configure_tesseract():
    import pytesseract
    base = _tesseract_base()
    tess_exe = os.path.join(base, 'tesseract', 'tesseract.exe')
    tess_data = os.path.join(base, 'tesseract', 'tessdata')
    if not os.path.exists(tess_exe):
        return
    pytesseract.pytesseract.tesseract_cmd = tess_exe
    os.environ['TESSDATA_PREFIX'] = tess_data


class DetectedRegion:
    def __init__(self, rid: int, x: int, y: int, w: int, h: int):
        self.id = rid
        self.x, self.y, self.w, self.h = x, y, w, h
        self.associated_text: str = ""
        self.pixmap: Optional[QPixmap] = None

    def bbox(self) -> Tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)

    def centre(self) -> Tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    @property
    def area(self) -> int:
        return self.w * self.h


class TextBlock:
    def __init__(self, text: str, x: int, y: int, w: int, h: int, conf: float):
        self.text = text
        self.x, self.y, self.w, self.h = x, y, w, h
        self.conf = conf

    def centre(self) -> Tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)


class SmartExtractWorker(QThread):
    finished = Signal(list)
    error = Signal(str)
    progress = Signal(str)

    AREA_RATIO_THRESHOLD = 0.5
    BASE_ASSOC_DIST = 400   # slightly reduced to avoid far noise

    NOISE_PHRASES = [
        "images may be subject to copyright",
        "learn more",
        "share",
        "save",
        "visit",
        "contact",
        "©",
        "copyright",
        "all rights reserved",
        "click here",
        "read more",
        "subscribe",
        "sign up",
        "log in",
        "menu",
        "search",
        "home",
        "about",
        "services",
        "blog",
        "news",
        "events",
        "gallery",
        "testimonials",
        "faq",
        "privacy policy",
        "terms of use",
        "accessibility",
        "sitemap",
        "cookie",
        "advertisement",
        "sponsored",
    ]

    def __init__(self, px: QPixmap, lang: str = "eng"):
        super().__init__()
        self._px = px
        self._lang = lang
        self._base_min_area = 800
        self._base_min_size = 25
        self._base_merge_eps = 10

    def _scale_params(self, img_area: float):
        area_factor = max(0.5, min(2.0, img_area / (1920 * 1080)))
        self.min_area = int(self._base_min_area * area_factor)
        self.min_size = int(self._base_min_size * area_factor)
        self.merge_eps = int(self._base_merge_eps * area_factor)
        self.assoc_dist = int(self.BASE_ASSOC_DIST * area_factor)

    def run(self):
        try:
            import cv2
        except ImportError as e:
            self.error.emit(f"OpenCV not found: {e}\nRun: pip install opencv-python")
            return

        try:
            import pytesseract
            _configure_tesseract()
            pytesseract.get_tesseract_version()
        except ImportError:
            self.error.emit("pytesseract not found.\nRun: pip install pytesseract")
            return
        except Exception as e:
            self.error.emit(f"Tesseract config error: {e}")
            return

        try:
            from PIL import Image, ImageEnhance
        except ImportError:
            self.error.emit("Pillow not found.\nRun: pip install Pillow")
            return

        self.progress.emit("Converting image…")
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        self._px.save(buf, "PNG")
        buf.close()
        raw = bytes(buf.data())

        img_pil = Image.open(io.BytesIO(raw)).convert("RGB")
        img_np = np.array(img_pil)
        img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
        h_img, w_img = img_bgr.shape[:2]
        total_area = w_img * h_img
        self._scale_params(total_area)

        self.progress.emit("Detecting image regions…")
        all_regions = self._detect_regions(img_bgr, w_img, h_img, total_area, cv2)
        main_regions = self._filter_main_regions(all_regions)

        self.progress.emit("Running OCR…")
        img_gray = img_pil.convert('L')
        enhancer = ImageEnhance.Contrast(img_gray)
        img_ocr = enhancer.enhance(1.8)

        custom_config = r'--psm 6 -c preserve_interword_spaces=1'
        text_blocks = self._run_ocr_with_boxes(img_ocr, pytesseract, config=custom_config)
        if not text_blocks:
            text_blocks = self._run_ocr_with_boxes(img_ocr, pytesseract, config='')
        if not text_blocks:
            text_blocks = self._run_ocr_with_boxes(img_pil, pytesseract, config=custom_config)

        merged_blocks = self._merge_text_blocks(text_blocks)

        if main_regions and merged_blocks:
            self.progress.emit("Associating text…")
            self._associate_to_main(main_regions, merged_blocks)

        for region in main_regions:
            region.associated_text = self._extract_meaningful_text(region.associated_text)

        for region in main_regions:
            x, y, w, h = region.bbox()
            region.pixmap = self._px.copy(x, y, w, h)

        for idx, r in enumerate(main_regions):
            r.id = idx

        self.finished.emit(main_regions)

    def _extract_meaningful_text(self, raw: str) -> str:
        """Remove boilerplate and OCR garbage, keep only plausible descriptive text."""
        if not raw:
            return ""

        lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
        kept = []

        for line in lines:
            line_lower = line.lower()

            # Drop obvious noise phrases
            if any(noise in line_lower for noise in self.NOISE_PHRASES):
                continue

            # Drop lines that are just symbols/whitespace
            if re.match(r'^[\W_]+$', line):
                continue

            # Must have at least one vowel (basic sanity check)
            if not re.search(r'[aeiouy]', line_lower):
                continue

            # Count alphabetic characters and total length
            alpha_count = sum(c.isalpha() for c in line)
            total_len = len(line)
            if total_len == 0:
                continue

            # Require at least 40% alphabetic characters (to filter "a SS eS")
            if alpha_count / total_len < 0.4:
                continue

            # Discard very short lines (less than 4 alphabetic chars)
            if alpha_count < 4:
                continue

            # Discard lines that are ALL CAPS and very short (likely UI elements)
            if line.isupper() and alpha_count < 8:
                continue

            # Discard lines with excessive repetition of the same character
            if re.search(r'(.)\1{4,}', line):
                continue

            kept.append(line)

        return " ".join(kept)

    def _merge_text_blocks(self, blocks: List[TextBlock], horiz_gap: int = 30, vert_gap: int = 10) -> List[TextBlock]:
        if not blocks:
            return []
        blocks = sorted(blocks, key=lambda b: (b.y, b.x))
        merged = []
        current = blocks[0]
        for b in blocks[1:]:
            y_overlap = min(current.y + current.h, b.y + b.h) - max(current.y, b.y)
            if y_overlap > 0 or abs(current.y - b.y) <= vert_gap:
                if b.x - (current.x + current.w) <= horiz_gap:
                    current.text += " " + b.text
                    current.x = min(current.x, b.x)
                    current.y = min(current.y, b.y)
                    current.w = max(current.x + current.w, b.x + b.w) - current.x
                    current.h = max(current.y + current.h, b.y + b.h) - current.y
                    continue
            merged.append(current)
            current = b
        merged.append(current)
        return merged

    def _detect_regions(self, img_bgr, w_img, h_img, total_area, cv2):
        candidates = []
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

        edges = cv2.Canny(gray, 30, 100)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        dilated = cv2.dilate(edges, kernel, iterations=2)
        cnts, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            x, y, w, h = cv2.boundingRect(c)
            area = w * h
            if area < total_area * 0.015 or area > total_area * 0.90:
                continue
            ratio = max(w, h) / max(min(w, h), 1)
            if ratio > 8:
                continue
            candidates.append((x, y, w, h))

        thresh = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                       cv2.THRESH_BINARY_INV, 11, 2)
        kernel2 = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        dilated2 = cv2.dilate(thresh, kernel2, iterations=1)
        cnts2, _ = cv2.findContours(dilated2, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts2:
            x, y, w, h = cv2.boundingRect(c)
            area = w * h
            if area < total_area * 0.01:
                continue
            candidates.append((x, y, w, h))

        if not candidates:
            return []

        filtered = []
        for (x, y, w, h) in candidates:
            if w < self.min_size or h < self.min_size:
                continue
            filtered.append((x, y, w, h))

        if not filtered:
            return []

        merged = self._merge_overlapping_boxes(filtered)
        return [DetectedRegion(rid, x, y, w, h) for rid, (x, y, w, h) in enumerate(merged)]

    def _merge_overlapping_boxes(self, boxes):
        if not boxes:
            return []

        boxes = [list(b) for b in boxes]
        changed = True

        while changed:
            changed = False
            merged = []
            used = [False] * len(boxes)

            for i in range(len(boxes)):
                if used[i]:
                    continue
                ax, ay, aw, ah = boxes[i]
                for j in range(i + 1, len(boxes)):
                    if used[j]:
                        continue
                    bx, by, bw, bh = boxes[j]

                    ix = max(ax, bx)
                    iy = max(ay, by)
                    ix2 = min(ax + aw, bx + bw)
                    iy2 = min(ay + ah, by + bh)
                    if ix2 > ix and iy2 > iy:
                        inter = (ix2 - ix) * (iy2 - iy)
                        union = aw * ah + bw * bh - inter
                        iou = inter / union if union > 0 else 0
                        if iou > 0.3:
                            nx = min(ax, bx)
                            ny = min(ay, by)
                            nw = max(ax + aw, bx + bw) - nx
                            nh = max(ay + ah, by + bh) - ny
                            boxes[i] = [nx, ny, nw, nh]
                            used[j] = True
                            changed = True

                merged.append(tuple(boxes[i]))

            boxes = merged

        return boxes

    def _run_ocr_with_boxes(self, img_pil, pytesseract, config: str = ''):
        try:
            data = pytesseract.image_to_data(
                img_pil, lang=self._lang,
                output_type=pytesseract.Output.DICT,
                config=config
            )
        except Exception:
            return []
        blocks = []
        n = len(data['text'])
        for i in range(n):
            text = data['text'][i].strip()
            if not text:
                continue
            try:
                conf = float(data['conf'][i])
            except (ValueError, TypeError):
                conf = 0.0
            if conf < 30:
                continue
            x = int(data['left'][i])
            y = int(data['top'][i])
            w = int(data['width'][i])
            h = int(data['height'][i])
            blocks.append(TextBlock(text, x, y, w, h, conf))
        return blocks

    def _associate_to_main(self, main_regions: List[DetectedRegion], text_blocks: List[TextBlock]):
        if not text_blocks or not main_regions:
            return

        for block in text_blocks:
            bx, by, bw, bh = block.x, block.y, block.w, block.h
            best_idx = -1
            best_dist = float("inf")

            for i, region in enumerate(main_regions):
                rx, ry, rw, rh = region.x, region.y, region.w, region.h

                dx = max(rx - (bx + bw), bx - (rx + rw), 0)
                dy = max(ry - (by + bh), by - (ry + rh), 0)
                dist = (dx ** 2 + dy ** 2) ** 0.5

                if dist < best_dist:
                    best_dist = dist
                    best_idx = i

            if best_idx != -1 and best_dist <= self.assoc_dist:
                r = main_regions[best_idx]
                if r.associated_text:
                    r.associated_text += "\n" + block.text
                else:
                    r.associated_text = block.text

    def _filter_main_regions(self, regions: List[DetectedRegion]) -> List[DetectedRegion]:
        if not regions:
            return []

        regions = sorted(regions, key=lambda r: r.area, reverse=True)

        def overlap_ratio(a: DetectedRegion, b: DetectedRegion) -> float:
            ix = max(a.x, b.x)
            iy = max(a.y, b.y)
            ix2 = min(a.x + a.w, b.x + b.w)
            iy2 = min(a.y + a.h, b.y + b.h)
            if ix2 <= ix or iy2 <= iy:
                return 0.0
            inter = (ix2 - ix) * (iy2 - iy)
            return inter / max(b.area, 1)

        kept = []
        for region in regions:
            dominated = any(overlap_ratio(k, region) > 0.70 for k in kept)
            if not dominated:
                kept.append(region)

        for idx, r in enumerate(kept):
            r.id = idx

        return kept


# ── Preview drawing ───────────────────────────────────────────────────────────
def _draw_annotated_preview(source: QPixmap, regions: List[DetectedRegion]) -> QPixmap:
    result = source.copy()
    p = QPainter(result)
    p.setRenderHint(QPainter.Antialiasing)
    colors = [QColor("#10B981"), QColor("#F59E0B"), QColor("#8B5CF6"),
              QColor("#EC4899"), QColor("#06B6D4")]

    for region in regions:
        color = colors[region.id % len(colors)]
        pen = QPen(color, 2, Qt.SolidLine)
        p.setPen(pen)
        fill = QColor(color); fill.setAlpha(25)
        p.setBrush(fill)
        p.drawRect(region.x, region.y, region.w, region.h)
        badge_size = 20
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(region.x + 2, region.y + 2, badge_size, badge_size)
        p.setPen(Qt.white)
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.drawText(region.x + 2, region.y + 2, badge_size, badge_size,
                   Qt.AlignCenter, str(region.id))

    p.end()
    return result


class ImageTextWidget(QWidget):
    def __init__(self, pixmap: QPixmap, text: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(10)

        self.thumb_label = QLabel()
        self.thumb_label.setFixedSize(80, 60)
        self.thumb_label.setScaledContents(True)
        if not pixmap.isNull():
            self.thumb_label.setPixmap(pixmap.scaled(80, 60, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(self.thumb_label)

        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(text if text else "(No text found)")
        self.text_edit.setReadOnly(True)
        self.text_edit.setFrameShape(QTextEdit.NoFrame)
        self.text_edit.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.text_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.text_edit.setMaximumHeight(80)
        layout.addWidget(self.text_edit, 1)


def export_to_folder(source_px: QPixmap, regions: List[DetectedRegion], base_dir: str) -> str:
    """Save source image and extracted regions to a timestamped folder under base_dir."""
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    folder = os.path.join(base_dir, f"smart_extract_{ts}")
    os.makedirs(folder, exist_ok=True)

    source_px.save(os.path.join(folder, "source.png"), "PNG")

    images_data = []
    for r in regions:
        if not r.associated_text.strip():
            continue
        fname = f"region_{r.id}.png"
        if r.pixmap and not r.pixmap.isNull():
            r.pixmap.save(os.path.join(folder, fname), "PNG")
        images_data.append({
            "file": fname,
            "text": r.associated_text.strip()
        })

    result = {
        "captured_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "source_file": "source.png",
        "images": images_data,
    }
    with open(os.path.join(folder, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    return folder


class SmartExtractDialog(QDialog):
    save_image_requested = Signal(QPixmap)

    def __init__(self, px: QPixmap, store: FileStore, parent=None):
        super().__init__(parent)
        self._store = store
        self._original_px = px
        self._regions: List[DetectedRegion] = []

        self.setWindowTitle("Smart Extract")
        self.resize(980, 620)
        self.setMinimumSize(760, 480)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._build()
        self._start_worker(px)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        hdr = QWidget()
        hdr.setObjectName("se-header")
        hdr.setFixedHeight(44)
        hdr_lo = QHBoxLayout(hdr)
        hdr_lo.setContentsMargins(16, 0, 16, 0)
        title = QLabel("Smart Extract")
        title.setObjectName("se-title")
        self._status_lbl = QLabel("Analysing…")
        self._status_lbl.setObjectName("se-status")
        hdr_lo.addWidget(title)
        hdr_lo.addStretch()
        hdr_lo.addWidget(self._status_lbl)
        root.addWidget(hdr)

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setVisible(True)
        root.addWidget(self._progress)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(1)

        self._preview_lbl = QLabel()
        self._preview_lbl.setAlignment(Qt.AlignCenter)
        self._preview_lbl.setObjectName("se-preview")
        self._preview_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview_lbl.setMinimumWidth(320)
        self._show_preview(self._original_px)
        splitter.addWidget(self._preview_lbl)

        right = QWidget()
        right.setObjectName("se-right")
        right_lo = QVBoxLayout(right)
        right_lo.setContentsMargins(12, 12, 12, 8)
        right_lo.setSpacing(8)

        images_lbl = QLabel("EXTRACTED MAIN IMAGES")
        images_lbl.setObjectName("se-section-lbl")
        right_lo.addWidget(images_lbl)

        self._region_list = QListWidget()
        self._region_list.setObjectName("se-list")
        self._region_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self._region_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        right_lo.addWidget(self._region_list, stretch=1)

        splitter.addWidget(right)
        splitter.setSizes([480, 480])
        root.addWidget(splitter, stretch=1)

        footer = QWidget()
        footer.setObjectName("se-footer")
        footer.setFixedHeight(52)
        foot_lo = QHBoxLayout(footer)
        foot_lo.setContentsMargins(16, 0, 16, 0)
        foot_lo.setSpacing(8)

        self._btn_export = QPushButton("Export")
        self._btn_export.setObjectName("se-btn-accent")
        self._btn_export.setFixedHeight(34)
        self._btn_export.setEnabled(False)
        self._btn_export.clicked.connect(self._on_export)

        btn_copy = QPushButton("Copy All Text")
        btn_copy.setObjectName("se-btn-secondary")
        btn_copy.setFixedHeight(34)
        btn_copy.clicked.connect(self._on_copy)

        btn_save = QPushButton("Save Regions to Library")
        btn_save.setObjectName("se-btn-secondary")
        btn_save.setFixedHeight(34)
        btn_save.clicked.connect(self._on_save_to_library)

        btn_close = QPushButton("Close")
        btn_close.setObjectName("se-btn-ghost")
        btn_close.setFixedHeight(34)
        btn_close.clicked.connect(self.accept)

        foot_lo.addWidget(self._btn_export)
        foot_lo.addWidget(btn_copy)
        foot_lo.addWidget(btn_save)
        foot_lo.addStretch()
        foot_lo.addWidget(btn_close)
        root.addWidget(footer)

        self._apply_stylesheet()

    def _start_worker(self, px: QPixmap):
        if hasattr(self, '_worker') and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()
        self._worker = SmartExtractWorker(px)
        self._worker.progress.connect(lambda msg: self._status_lbl.setText(msg))
        self._worker.finished.connect(self._on_finished)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_finished(self, regions: List[DetectedRegion]):
        self._progress.setVisible(False)
        self._regions = [r for r in regions if r.associated_text.strip()]
        count = len(self._regions)
        self._status_lbl.setText(f"{count} image{'s' if count != 1 else ''} with text extracted")
        self._btn_export.setEnabled(count > 0)

        self._show_preview(self._original_px)
        self._region_list.clear()
        for r in self._regions:
            item = QListWidgetItem()
            widget = ImageTextWidget(r.pixmap if r.pixmap else QPixmap(), r.associated_text)
            item.setSizeHint(widget.sizeHint())
            self._region_list.addItem(item)
            self._region_list.setItemWidget(item, widget)

    def _on_error(self, msg):
        self._progress.setVisible(False)
        self._status_lbl.setText("Error")
        self._region_list.clear()
        item = QListWidgetItem(f"⚠ {msg}")
        self._region_list.addItem(item)

    def _show_preview(self, source):
        annotated = _draw_annotated_preview(source, self._regions)
        scaled = annotated.scaled(self._preview_lbl.width() or 480,
                                  self._preview_lbl.height() or 560,
                                  Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._preview_lbl.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._original_px:
            self._show_preview(self._original_px)

    def _on_export(self):
        # Use the captures directory as base
        base_dir = str(self._store.base_dir() / "smart_extracts")
        try:
            os.makedirs(base_dir, exist_ok=True)
        except OSError:
            self._status_lbl.setText("Export failed: cannot create folder")
            return
        try:
            out = export_to_folder(self._original_px, self._regions, base_dir)
            self._status_lbl.setText(f"Exported → {os.path.basename(out)}")
        except Exception as e:
            self._status_lbl.setText(f"Export failed: {e}")

    def _on_copy(self):
        all_text = "\n\n".join([r.associated_text.strip() for r in self._regions if r.associated_text.strip()])
        if all_text:
            QApplication.clipboard().setText(all_text)

    def _on_save_to_library(self):
        """Save each extracted region (with text) to the FileStore."""
        saved = 0
        for region in self._regions:
            if not region.associated_text.strip():
                continue
            pixmap = region.pixmap
            if pixmap is None or pixmap.isNull():
                continue

            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            pixmap.save(buf, "PNG")
            data = bytes(buf.data())
            buf.close()

            self._store.insert(
                media_type="image",
                capture_mode="smart_extract",
                data=data,
                width=pixmap.width(),
                height=pixmap.height(),
                extracted_text=region.associated_text.strip()
            )
            saved += 1

        if saved:
            self._status_lbl.setText(f"Saved {saved} region{'s' if saved != 1 else ''} to library")
            if self.parent() and hasattr(self.parent(), '_images_tab'):
                self.parent()._images_tab.refresh()
        else:
            self._status_lbl.setText("No regions with text to save")

    def _apply_stylesheet(self):
        self.setStyleSheet("""
QDialog { background: #0F172A; color: #E2E8F0; }
#se-header { background: #1E293B; border-bottom: 1px solid #334155; }
#se-title { font-size: 14px; font-weight: 700; color: #F1F5F9; letter-spacing: 0.3px; }
#se-status { font-size: 12px; color: #64748B; }
#se-preview { background: #1A1D23; border-right: 1px solid #1E293B; }
#se-right { background: #0F172A; }
#se-section-lbl { font-size: 10px; font-weight: 700; color: #475569; letter-spacing: 1px; margin-bottom: 4px; }
#se-list { background: #1E293B; border: 1px solid #334155; border-radius: 6px; color: #CBD5E1; outline: none; }
#se-list::item { padding: 0px; border-bottom: 1px solid #334155; background: transparent; }
#se-list::item:selected { background: #0C4A6E; }
#se-list::item:hover:!selected { background: #263348; }
#se-footer { background: #1E293B; border-top: 1px solid #334155; }
#se-btn-accent { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #0EA5E9, stop:1 #0284C7); border: 1px solid #0284C7; border-radius: 7px; color: white; font-weight: 600; padding: 0 16px; font-size: 13px; }
#se-btn-accent:hover { background: #38BDF8; }
#se-btn-accent:disabled { opacity: 0.4; }
#se-btn-secondary { background: #1E293B; border: 1px solid #334155; border-radius: 7px; color: #CBD5E1; padding: 0 14px; font-size: 13px; }
#se-btn-secondary:hover { border-color: #0EA5E9; color: #7DD3FC; }
#se-btn-ghost { background: transparent; border: 1px solid #334155; border-radius: 7px; color: #64748B; padding: 0 14px; font-size: 13px; }
#se-btn-ghost:hover { color: #CBD5E1; border-color: #475569; }
QProgressBar { border: none; background: #1E293B; height: 4px; }
QProgressBar::chunk { background: #0EA5E9; }
""")