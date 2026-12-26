"""GA drawing parser (FR-10..13): vector text + rectangles -> expected devices, rails and order.

Text layer present  -> PyMuPDF words inside vector boxes (confidence HIGH).
No text layer       -> rasterise + OCR (confidence LOW, FR-12).
Text that does not look like a tag is listed as UNPARSED, never guessed (FR-13)."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from ..engine.textutil import TAG_RE, clean, kind_of


@dataclass
class GADevice:
    tag: str
    key: str                      # unique item key (tag, or tag#n for duplicates)
    bbox_norm: list[float]        # [x, y, w, h] on the drawing page
    rail: int = 0
    order: int = 0
    kind: str = "device"
    parse_conf: float = 1.0


@dataclass
class GAParse:
    devices: list[GADevice] = field(default_factory=list)
    rails: list[list[str]] = field(default_factory=list)      # keys, left-to-right
    unparsed: list[str] = field(default_factory=list)
    other_text: list[str] = field(default_factory=list)   # free drawing text outside any device box (FR-13: listed, never silently dropped)
    parse_confidence: str = "HIGH"
    raster: np.ndarray | None = None
    source: str = "vector"

    def by_key(self):
        return {d.key: d for d in self.devices}


def _raster(page, dpi=150) -> np.ndarray:
    side = max(page.rect.width, page.rect.height) / 72 * dpi          # A0 at 150 dpi is about 7000 px
    pix = page.get_pixmap(dpi=dpi if side <= 8000 else max(10, int(dpi * 8000 / side)), alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR if pix.n == 3 else cv2.COLOR_GRAY2BGR)


def _cluster_rails(devs: list[GADevice]):
    if not devs:
        return []
    med_h = float(np.median([d.bbox_norm[3] for d in devs])) or 0.05
    order = sorted(devs, key=lambda d: d.bbox_norm[1] + d.bbox_norm[3] / 2)
    rails: list[list[GADevice]] = []
    for d in order:
        cy = d.bbox_norm[1] + d.bbox_norm[3] / 2
        if rails and abs(cy - np.mean([r.bbox_norm[1] + r.bbox_norm[3] / 2 for r in rails[-1]])) <= 0.6 * med_h:
            rails[-1].append(d)
        else:
            rails.append([d])
    for i, r in enumerate(rails):
        r.sort(key=lambda d: d.bbox_norm[0])
        for j, d in enumerate(r):
            d.rail, d.order = i, j
    return rails


def _finish(parse: GAParse, devs: list[GADevice]) -> GAParse:
    seen: dict[str, int] = {}
    for d in devs:
        n = seen.get(d.tag, 0) + 1
        seen[d.tag] = n
        d.key = d.tag if n == 1 else f"{d.tag}#{n}"
        d.kind = kind_of(d.tag)
    rails = _cluster_rails(devs)
    parse.devices = [d for r in rails for d in r]
    parse.rails = [[d.key for d in r] for r in rails]
    return parse


def parse_ga_pdf(data: bytes) -> GAParse:
    import pymupdf
    doc = pymupdf.open(stream=data, filetype="pdf")
    if len(doc) == 0:
        raise ValueError("GA PDF has no pages")
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    parse = GAParse(raster=_raster(page))
    words = page.get_text("words")
    if not words:
        return _parse_raster(parse)
    rects = []
    for d in page.get_drawings():
        r = d["rect"]
        area = r.width * r.height / (pw * ph)
        if 0.002 <= area <= 0.12 and 0.2 <= r.width / max(r.height, 1) <= 8:
            rects.append(r)
    devs: list[GADevice] = []
    used: set[int] = set()
    for r in sorted(rects, key=lambda r: (r.y0, r.x0)):
        inside = [(i, w) for i, w in enumerate(words)
                  if r.x0 <= (w[0] + w[2]) / 2 <= r.x1 and r.y0 <= (w[1] + w[3]) / 2 <= r.y1 and i not in used]
        if not inside:
            continue
        used.update(i for i, _ in inside)
        text = clean(" ".join(w[4] for _, w in sorted(inside, key=lambda t: (round(t[1][1]), t[1][0]))))
        if TAG_RE.match(text) and len(text) >= 2:
            devs.append(GADevice(text, text, [r.x0 / pw, r.y0 / ph, r.width / pw, r.height / ph]))
        else:
            parse.unparsed.append(" ".join(w[4] for _, w in inside))
    leftover: dict[int, list] = {}
    for i, w in enumerate(words):
        if i not in used:
            leftover.setdefault(round(w[1] / 4), []).append(w)
    parse.other_text = [" ".join(w[4] for w in sorted(ws, key=lambda t: t[0])) for _, ws in sorted(leftover.items())]
    if not devs:                                  # drawing without boxes: strict tag-looking words only
        import re
        strict = re.compile(r"^[A-Z]{1,6}-?\d+[A-Z0-9\-]*$")
        for w in words:
            t = clean(w[4])
            if strict.match(t) and w[1] / ph > 0.12:
                devs.append(GADevice(t, t, [w[0] / pw, w[1] / ph, (w[2] - w[0]) / pw, (w[3] - w[1]) / ph], parse_conf=0.7))
        parse.parse_confidence = "MEDIUM" if devs else "LOW"
    return _finish(parse, devs)


def _parse_raster(parse: GAParse) -> GAParse:
    """Scanned drawing: OCR the raster. Marked LOW so the report says so (FR-12)."""
    from ..cv.ocr_engine import get_engine
    parse.parse_confidence, parse.source = "LOW", "raster-ocr"
    eng = get_engine()
    if not eng.available or parse.raster is None:
        return parse
    h, w = parse.raster.shape[:2]
    devs = []
    for t in eng.read_tiled(parse.raster):
        c = clean(t.text)
        if TAG_RE.match(c) and len(c) >= 2 and any(ch.isdigit() for ch in c) and t.conf >= 0.6 and t.bbox[1] / h > 0.12:
            x, y, bw, bh = t.bbox
            devs.append(GADevice(c, c, [x / w, y / h, bw / w, bh / h], parse_conf=t.conf))
        elif t.conf >= 0.4:
            parse.unparsed.append(t.text)
    return _finish(parse, devs)


def parse_ga_image(img: np.ndarray) -> GAParse:
    return _parse_raster(GAParse(raster=img))


def parse_ga(data: bytes, filename: str = "") -> GAParse:
    if data[:4] == b"%PDF":
        return parse_ga_pdf(data)
    from ..engine.uploads import check_pixels
    check_pixels(data, filename or "GA drawing")
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ValueError("GA drawing is neither a readable PDF nor an image")
    return parse_ga_image(arr)
