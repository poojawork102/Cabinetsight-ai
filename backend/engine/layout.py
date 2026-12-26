"""Where should each device be in this photo? Fits the drawing onto the photo using the devices that were read by name."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Fit:
    score: float                    # share of the devices that agree
    inliers: int
    total: int
    matrix: np.ndarray | None = None
    ok: np.ndarray | None = None    # which points agree


def fit_layout(photo: np.ndarray, drawing: np.ndarray, tolerance: float) -> Fit:
    """One shift + rotation + scale (+ shear from 6 points on) from drawing to photo that most devices agree on."""
    n = len(photo)
    if n < 3:
        return Fit(0.0, 0, n)
    estimate = cv2.estimateAffine2D if n >= 6 else cv2.estimateAffinePartial2D
    m, _ = estimate(drawing.astype(np.float32), photo.astype(np.float32), method=cv2.RANSAC, ransacReprojThreshold=tolerance, maxIters=4000, confidence=0.995)
    if m is None:
        return Fit(0.0, 0, n)
    ok = np.linalg.norm(drawing @ m[:, :2].T + m[:, 2] - photo, axis=1) <= tolerance
    return Fit(float(ok.mean()), int(ok.sum()), n, m, ok)


def activity(gray: np.ndarray, cx: float, cy: float, w: float, h: float) -> float | None:
    """Brightness range (after smoothing) in the middle of a slot: high for a labelled device, near zero for bare plate."""
    x0, x1, y0, y1 = int(cx - 0.32 * w), int(cx + 0.32 * w), int(cy - 0.34 * h), int(cy + 0.34 * h)
    if x0 < 0 or y0 < 0 or x1 > gray.shape[1] or y1 > gray.shape[0] or x1 - x0 < 8 or y1 - y0 < 6:
        return None
    lo, hi = np.percentile(gray[y0:y1, x0:x1], (3, 97))
    return float(hi - lo)


def smooth(image: np.ndarray, device_h: float) -> np.ndarray:
    return cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (0, 0), max(1.0, 0.035 * device_h))
