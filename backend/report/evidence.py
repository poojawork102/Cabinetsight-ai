"""Evidence snippets and the annotated photo (FR-36, FR-71)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

COLOURS = {"FAIL": (60, 60, 230), "UNREADABLE": (30, 160, 240), "PASS": (80, 180, 80), "CLOSED": (230, 140, 40), "NOT_AUTOMATED": (150, 150, 150)}


def crop_snippet(img: np.ndarray, bbox_norm, verdict: str, pad: float = 0.35, min_side: int = 160) -> np.ndarray:
    h, w = img.shape[:2]
    x, y, bw, bh = bbox_norm
    px, py, pw, ph = x * w, y * h, bw * w, bh * h
    mx, my = max(pw * pad, 20), max(ph * pad, 20)
    x0, y0 = int(max(0, px - mx)), int(max(0, py - my))
    x1, y1 = int(min(w, px + pw + mx)), int(min(h, py + ph + my))
    crop = img[y0:y1, x0:x1].copy()
    col = COLOURS.get(verdict, (200, 200, 200))
    cv2.rectangle(crop, (int(px - x0), int(py - y0)), (int(px + pw - x0), int(py + ph - y0)), col, 2)
    if min(crop.shape[:2]) < min_side:
        s = min_side / max(1, min(crop.shape[:2]))
        crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    return crop


def write_snippets(img: np.ndarray, results, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for r in results:
        bb = r.evidence.bbox_norm
        if not bb:
            continue
        crop = crop_snippet(img, bb, r.verdict.value)
        p = folder / f"{r.result_id}.png"
        cv2.imwrite(str(p), crop)
        r.evidence.snippet_path = f"evidence/{r.result_id}.png"


def annotate(img: np.ndarray, results) -> np.ndarray:
    out = img.copy()
    h, w = out.shape[:2]
    th = max(2, int(round(min(h, w) / 400)))
    for r in sorted(results, key=lambda r: r.verdict.value == "PASS", reverse=True):
        bb = r.evidence.bbox_norm
        if not bb:
            continue
        x, y, bw, bh = int(bb[0] * w), int(bb[1] * h), int(bb[2] * w), int(bb[3] * h)
        col = COLOURS.get(r.verdict.value, (200, 200, 200))
        cv2.rectangle(out, (x, y), (x + bw, y + bh), col, th if r.verdict.value != "PASS" else 1)
        if r.verdict.value != "PASS":
            label = str(r.row_no)
            fs = max(0.5, min(h, w) / 1400)
            (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs, 2)
            cv2.rectangle(out, (x, y - tht - 8), (x + tw + 8, y), col, -1)
            cv2.putText(out, label, (x + 4, y - 4), cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), 2, cv2.LINE_AA)
    return out
