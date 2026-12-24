"""Perception: rectify -> OCR (tiled) -> device boxes -> rows -> photo-quality gates.

Every output carries a bounding box and a confidence (FR-21)."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from ..engine.textutil import clean, is_tag
from .ocr_engine import OCREngine, TextDet, get_engine

MAX_SIDE = 2560


@dataclass
class Box:
    x: int
    y: int
    w: int
    h: int
    text: str = ""
    text_conf: float = 0.0
    flat: bool = False      # sharp, uniform face with no ink: a device with no label
    sharp: bool = True
    row: int = -1

    @property
    def bbox(self):
        return (self.x, self.y, self.w, self.h)

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2


@dataclass
class Quality:
    sharpness: float = 0.0
    brightness: float = 0.0
    glare: float = 0.0
    ocr_available: bool = False
    n_texts: int = 0
    blurred: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass
class Perception:
    image: np.ndarray
    scale: float
    texts: list[TextDet]
    boxes: list[Box]
    rows: list[list[int]]
    quality: Quality
    engine: OCREngine

    def norm_box(self, bbox) -> list[float]:
        h, w = self.image.shape[:2]
        x, y, bw, bh = bbox
        x0, y0 = max(0.0, x / w), max(0.0, y / h)
        return [round(x0, 4), round(y0, 4), round(min(1 - x0, bw / w), 4), round(min(1 - y0, bh / h), 4)]


def deskew(image: np.ndarray, max_angle: float = 15.0) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = gray if max(gray.shape) <= 1600 else cv2.resize(gray, None, fx=1600 / max(gray.shape), fy=1600 / max(gray.shape))
    edges = cv2.Canny(small, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 100, minLineLength=max(100, small.shape[1] // 8), maxLineGap=10)
    if lines is None or len(lines) < 4:
        return image
    angles = []
    for ln in lines:
        x1, y1, x2, y2 = ln.flatten()
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        a = (a + 90) % 180 - 90          # fold into [-90, 90): direction-independent
        if abs(a) <= max_angle:
            angles.append(a)
    if len(angles) < 4:
        return image
    med = float(np.median(angles))
    if abs(med) < 0.5:
        return image
    h, w = image.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), med, 1.0)
    return cv2.warpAffine(image, M, (w, h), borderMode=cv2.BORDER_REPLICATE)


def sharpness_of(gray: np.ndarray) -> float:
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def find_device_boxes(image: np.ndarray, min_frac=0.003, max_frac=0.08) -> list[Box]:
    """Rectangular, low-saturation regions of device size (wires are saturated and thin)."""
    h, w = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    boxes: list[Box] = []
    seen: list[tuple[int, int, int, int]] = []
    for lo, hi in ((20, 60), (50, 150)):
        edges = cv2.Canny(blur, lo, hi)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            frac = bw * bh / (w * h)
            if not (min_frac <= frac <= max_frac) or not (0.35 <= bw / max(bh, 1) <= 6):
                continue
            if cv2.contourArea(c) < 0.55 * bw * bh:      # rectangular fill
                continue
            if hsv[y:y + bh, x:x + bw, 1].mean() > 70:   # coloured wires, not devices
                continue
            if any(abs(x - sx) < 12 and abs(y - sy) < 12 and abs(bw - sw) < 20 and abs(bh - sh) < 20 for sx, sy, sw, sh in seen):
                continue
            seen.append((x, y, bw, bh))
            boxes.append(Box(x, y, bw, bh))
    return boxes


def _assign_text(boxes: list[Box], texts: list[TextDet]):
    for b in boxes:
        best = None
        for t in texts:
            tx, ty, tw, th = t.bbox
            if b.x <= tx + tw / 2 <= b.x + b.w and b.y <= ty + th / 2 <= b.y + b.h and is_tag(t.text):
                if best is None or t.conf > best.conf:
                    best = t
        if best is not None:
            b.text, b.text_conf = clean(best.text), best.conf


def _reread_weak(image: np.ndarray, boxes: list[Box], engine) -> None:
    """Second, enhanced OCR pass (upscale + CLAHE) over device boxes whose label is missing or weakly read."""
    for b in boxes:
        if b.text and b.text_conf >= 0.85:
            continue
        try:
            dets = engine.read_region(image, b.bbox)
        except Exception:  # noqa: BLE001 - a failed re-read must never break the run
            continue
        for t in dets:
            if is_tag(t.text) and t.conf > b.text_conf:
                b.text, b.text_conf = clean(t.text), t.conf


def _iou(a: Box, b: Box) -> float:
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    return inter / float(a.w * a.h + b.w * b.h - inter) if inter else 0.0


def _plausible_boxes(boxes: list[Box]) -> list[Box]:
    """Drop contours that cannot be devices: duplicates of a labelled box, and unlabelled blobs far larger/smaller than the
    devices whose text we did read (wire bundles, ducts and plate edges produce such blobs in real panels)."""
    ref = [b for b in boxes if b.text and b.text_conf >= 0.6]
    keep: list[Box] = []
    for b in sorted(boxes, key=lambda b: (-(1 if b.text else 0), -b.text_conf)):
        if any(_iou(b, k) > 0.45 for k in keep):
            continue                                  # nested/duplicate contour of a device we already have
        if not b.text and len(ref) >= 2:
            mh, mw = float(np.median([r.h for r in ref])), float(np.median([r.w for r in ref]))
            if not (0.55 * mh <= b.h <= 1.5 * mh and 0.55 * mw <= b.w <= 1.5 * mw):
                continue
        keep.append(b)
    return sorted(keep, key=lambda b: (b.y, b.x))


def _classify_unread(image: np.ndarray, boxes: list[Box], min_sharp: float):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    for b in boxes:
        if b.text:
            continue
        roi = gray[b.y:b.y + b.h, b.x:b.x + b.w]
        if roi.size == 0:
            continue
        inner = roi[max(2, b.h // 6): -max(2, b.h // 6), max(2, b.w // 8): -max(2, b.w // 8)]
        if inner.size == 0:
            continue
        b.sharp = sharpness_of(roi) >= min_sharp * 0.25
        b.flat = bool(inner.std() < 3.0 and b.sharp)


def cluster_rows(boxes: list[Box]) -> list[list[int]]:
    if not boxes:
        return []
    med_h = float(np.median([b.h for b in boxes]))
    order = sorted(range(len(boxes)), key=lambda i: boxes[i].cy)
    rows: list[list[int]] = []
    for i in order:
        if rows and abs(boxes[i].cy - np.mean([boxes[j].cy for j in rows[-1]])) <= 0.6 * med_h:
            rows[-1].append(i)
        else:
            rows.append([i])
    for r_i, r in enumerate(rows):
        r.sort(key=lambda i: boxes[i].x)
        for i in r:
            boxes[i].row = r_i
    return rows


def perceive(photo: np.ndarray, min_sharpness: float = 60.0, engine: OCREngine | None = None) -> Perception:
    engine = engine or get_engine()
    img = deskew(photo)
    h, w = img.shape[:2]
    scale = 1.0
    if max(h, w) > MAX_SIDE:
        scale = MAX_SIDE / max(h, w)
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    q = Quality(sharpness=sharpness_of(gray), brightness=float(gray.mean()),
                glare=float((gray >= 250).mean()), ocr_available=engine.available)
    q.blurred = q.sharpness < min_sharpness
    if q.blurred:
        q.notes.append("Photo looks blurred overall")
    if q.brightness < 60:
        q.notes.append("Photo is very dark")
    if q.glare > 0.05:
        q.notes.append("Strong glare on the photo")
    texts = engine.read_tiled(img) if engine.available else []
    q.n_texts = len(texts)
    boxes = find_device_boxes(img)
    _assign_text(boxes, texts)
    if engine.available:
        _reread_weak(img, boxes, engine)
    boxes = _plausible_boxes(boxes)
    _classify_unread(img, boxes, min_sharpness)
    rows = cluster_rows(boxes)
    return Perception(img, scale, texts, boxes, rows, q, engine)
