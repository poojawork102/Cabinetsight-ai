"""Photo registration (ORB + AKAZE/SIFT, RANSAC homography) used by alignment and re-check."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Registration:
    H: np.ndarray | None
    score: float
    inliers: int
    matches: int
    method: str
    warped: np.ndarray | None = None


def _ssim(a: np.ndarray, b: np.ndarray) -> float:
    C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    a, b = a.astype(np.float64), b.astype(np.float64)
    mu1, mu2 = cv2.GaussianBlur(a, (11, 11), 1.5), cv2.GaussianBlur(b, (11, 11), 1.5)
    s1 = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu1 ** 2
    s2 = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu2 ** 2
    s12 = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu1 * mu2
    m = ((2 * mu1 * mu2 + C1) * (2 * s12 + C2)) / ((mu1 ** 2 + mu2 ** 2 + C1) * (s1 + s2 + C2))
    return float(m.mean())


def _gray(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return cv2.createCLAHE(2.0, (8, 8)).apply(g)


def _try(photo, ref, method: str) -> Registration:
    ga, gb = _gray(photo), _gray(ref)
    if method == "orb":
        det, norm = (cv2.ORB.create(nfeatures=3000) if hasattr(cv2, 'ORB') else cv2.ORB_create(nfeatures=3000)), cv2.NORM_HAMMING
    elif method == "akaze":
        det, norm = (cv2.AKAZE.create() if hasattr(cv2, 'AKAZE') else cv2.AKAZE_create()), cv2.NORM_HAMMING
    else:
        det, norm = (cv2.SIFT.create(nfeatures=3000) if hasattr(cv2, 'SIFT') else cv2.SIFT_create(nfeatures=3000)), cv2.NORM_L2
    k1, d1 = det.detectAndCompute(ga, None)
    k2, d2 = det.detectAndCompute(gb, None)
    if d1 is None or d2 is None or len(k1) < 8 or len(k2) < 8:
        return Registration(None, 0.0, 0, 0, method)
    bf = cv2.BFMatcher(norm)
    good = [m for m, n in (p for p in bf.knnMatch(d1, d2, k=2) if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 10:
        return Registration(None, 0.0, 0, len(good), method)
    src = np.float32([k1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([k2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    if H is None or mask is None:
        return Registration(None, 0.0, 0, len(good), method)
    inl = int(mask.sum())
    h, w = ref.shape[:2]
    warped = cv2.warpPerspective(photo, H, (w, h))
    # a homography that collapses the image is not an alignment
    det3 = abs(np.linalg.det(H[:2, :2]))
    if not (0.05 < det3 < 20) or inl < 10:
        return Registration(None, 0.0, inl, len(good), method)
    ratio = inl / len(good)
    ssim = max(0.0, _ssim(cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY), cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)))
    score = float(min(1.0, 0.45 * ratio + 0.35 * ssim + 0.2 * min(inl / 60.0, 1.0)))
    return Registration(H, score, inl, len(good), method, warped)


def register(photo: np.ndarray, ref: np.ndarray, methods=("orb", "akaze", "sift")) -> Registration:
    best = Registration(None, 0.0, 0, 0, "none")
    for m in methods:
        try:
            r = _try(photo, ref, m)
        except (cv2.error, AttributeError):
            continue
        if r.score > best.score:
            best = r
    return best
