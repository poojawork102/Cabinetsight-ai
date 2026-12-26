"""OCR engines behind one interface: PaddleOCR -> EasyOCR -> Tesseract (first available).

All inference is local. The reader is created once per process (never per request)."""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np

log = logging.getLogger("cabinetsight.ocr")


@dataclass
class TextDet:
    text: str
    conf: float
    bbox: tuple[int, int, int, int]  # x, y, w, h in the image the engine saw
    engine: str = ""


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0


class OCREngine:
    def __init__(self, prefer: str | None = None):
        self.prefer = (prefer or os.environ.get("CABINETSIGHT_OCR", "auto")).lower()
        self.name: str | None = None
        self.version: str = ""
        self._reader = None
        self._lock = threading.Lock()
        self._init_lock = threading.Lock()
        self._init_done = False

    # -- lazy init -----------------------------------------------------
    def _init(self):
        if self._init_done:
            return
        with self._init_lock:                      # loading takes seconds: other callers wait instead of seeing "no OCR"
            if not self._init_done:
                self._load()
                self._init_done = True

    def _load(self):
        order = ["paddle", "easyocr", "tesseract"] if self.prefer == "auto" else [self.prefer]
        for name in order:
            try:
                if name == "paddle":
                    from paddleocr import PaddleOCR  # type: ignore
                    self._reader = PaddleOCR(use_angle_cls=False, lang="en", show_log=False)
                    self.version = "paddleocr"
                elif name == "easyocr":
                    import easyocr  # type: ignore
                    self._reader = easyocr.Reader(["en"], gpu=False, verbose=False)
                    self.version = f"easyocr {easyocr.__version__}"
                elif name == "tesseract":
                    import pytesseract  # type: ignore
                    self.version = f"tesseract {pytesseract.get_tesseract_version()}"
                    self._reader = pytesseract
                else:
                    continue
                self.name = name
                return
            except ImportError:                    # optional engine that is not installed
                self._reader, self.name = None, None
            except Exception as exc:  # noqa: BLE001 - try the next engine, but never hide why this one failed
                self._reader, self.name = None, None
                log.warning("OCR engine failed to load", exc_info=exc, extra={"fields": {"engine": name}})
        log.error("no OCR engine available: every text check will be UNREADABLE")

    @property
    def available(self) -> bool:
        self._init()
        return self.name is not None

    # -- single pass -----------------------------------------------------
    def read(self, image: np.ndarray, min_conf: float = 0.2) -> list[TextDet]:
        self._init()
        if self.name is None:
            return []
        with self._lock:
            if self.name == "easyocr":
                return self._easy(image, min_conf)
            if self.name == "paddle":
                return self._paddle(image, min_conf)
            return self._tess(image, min_conf)

    def _easy(self, image, min_conf):
        out = []
        for pts, text, conf in self._reader.readtext(image):
            text = text.strip()
            if not text or conf < min_conf:
                continue
            p = np.array(pts, dtype=int)
            x, y = int(p[:, 0].min()), int(p[:, 1].min())
            out.append(TextDet(text, float(conf), (x, y, int(p[:, 0].max()) - x, int(p[:, 1].max()) - y), "easyocr"))
        return out

    def _paddle(self, image, min_conf):
        out = []
        res = self._reader.ocr(image, cls=False) or []
        for line in (res[0] if res and res[0] else []):
            pts, (text, conf) = line
            if not text.strip() or conf < min_conf:
                continue
            p = np.array(pts, dtype=int)
            x, y = int(p[:, 0].min()), int(p[:, 1].min())
            out.append(TextDet(text.strip(), float(conf), (x, y, int(p[:, 0].max()) - x, int(p[:, 1].max()) - y), "paddle"))
        return out

    def _tess(self, image, min_conf):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        up = 2 if max(gray.shape) < 1600 else 1
        if up > 1:
            gray = cv2.resize(gray, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
        d = self._reader.image_to_data(gray, output_type=self._reader.Output.DICT, config="--psm 11")
        out = []
        for i, t in enumerate(d["text"]):
            t = t.strip()
            try:
                conf = float(d["conf"][i]) / 100.0
            except ValueError:
                continue
            if not t or conf < min_conf:
                continue
            out.append(TextDet(t, conf, (d["left"][i] // up, d["top"][i] // up, d["width"][i] // up, d["height"][i] // up), "tesseract"))
        return out

    # -- tiled pass for big photos (PRD: tile 1280px) ----------------------
    def read_tiled(self, image: np.ndarray, tile: int = 1280, overlap: int = 160, min_conf: float = 0.2) -> list[TextDet]:
        h, w = image.shape[:2]
        if max(h, w) <= int(tile * 1.25):
            return self.read(image, min_conf)
        dets: list[TextDet] = []
        step = tile - overlap
        for y0 in range(0, max(1, h - overlap), step):
            for x0 in range(0, max(1, w - overlap), step):
                crop = image[y0:y0 + tile, x0:x0 + tile]
                for d in self.read(crop, min_conf):
                    x, y, bw, bh = d.bbox
                    dets.append(TextDet(d.text, d.conf, (x + x0, y + y0, bw, bh), d.engine))
        return self._dedupe(dets)

    @staticmethod
    def _dedupe(dets: list[TextDet]) -> list[TextDet]:
        dets = sorted(dets, key=lambda d: -d.conf)
        kept: list[TextDet] = []
        for d in dets:
            if any(_iou(d.bbox, k.bbox) > 0.4 for k in kept):
                continue
            kept.append(d)
        return kept

    # -- targeted re-read of a small region with enhancement variants ------
    def read_region(self, image: np.ndarray, bbox: tuple[int, int, int, int], pad: int = 6,
                    min_height: int = 96) -> list[TextDet]:
        ih, iw = image.shape[:2]
        x, y, w, h = bbox
        x1, y1, x2, y2 = max(0, x - pad), max(0, y - pad), min(iw, x + w + pad), min(ih, y + h + pad)
        roi = image[y1:y2, x1:x2]
        if roi.size == 0:
            return []
        scale = max(1.0, min(4.0, min_height / max(1, roi.shape[0])))
        best: list[TextDet] = []
        variants = [roi]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
        variants.append(cv2.createCLAHE(2.0, (4, 4)).apply(gray))
        for v in variants:
            vv = cv2.resize(v, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else v
            if vv.ndim == 2:
                vv = cv2.cvtColor(vv, cv2.COLOR_GRAY2BGR)
            res = []
            for d in self.read(vv, 0.1):
                bx, by, bw, bh = d.bbox
                res.append(TextDet(d.text, d.conf, (int(bx / scale) + x1, int(by / scale) + y1, int(bw / scale), int(bh / scale)), d.engine))
            if res and (not best or max(r.conf for r in res) > max(r.conf for r in best)):
                best = res
        return best


_ENGINE: OCREngine | None = None
_engine_lock = threading.Lock()


def get_engine() -> OCREngine:
    global _ENGINE
    with _engine_lock:
        if _ENGINE is None:
            _ENGINE = OCREngine()
        return _ENGINE
