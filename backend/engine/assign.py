"""Expected-device <-> detection assignment and the false-alarm guard (PRD 9.2, FR-30..34).

* Hungarian assignment on text distance (scipy linear_sum_assignment).
* Rail/slot attribution: unlabeled or unreadable boxes are attributed to an expected device
  only when the GA rail order makes it *unique*; otherwise the candidates stay UNREADABLE.
* FAIL "Missing" needs all of: OCR healthy, photo sharp, coverage proven, nothing unexplained in the gap.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from ..config import Profile
from ..cv.ocr_engine import TextDet
from ..cv.perception import Box, Perception
from .textutil import clean, is_tag, norm, sim

CONFUSABLE_PAIRS = {frozenset(p) for p in ("0O", "1I", "1L", "IL", "2Z", "5S", "8B", "6G", "UV", "0D", "0Q", "CG")}

# states
FOUND, LOWCONF, SLOT_WRONG, SLOT_FLAT, SLOT_ILLEGIBLE, AMBIGUOUS, MISSING, UNDECIDED = (
    "FOUND", "LOWCONF", "SLOT_WRONG", "SLOT_FLAT", "SLOT_ILLEGIBLE", "AMBIGUOUS", "MISSING", "UNDECIDED")


@dataclass
class Expected:
    key: str
    tag: str
    idx: int = -1          # flat GA index (-1 when no drawing)
    rail: int = -1


@dataclass
class Match:
    exp: Expected
    state: str = UNDECIDED
    det: TextDet | None = None
    box: Box | None = None
    conf: float = 0.0
    sim: float = 0.0
    read: str = ""
    why: str = ""                      # reason code hint (BLUR / OUT_OF_FRAME / LOW_OCR / OCCLUDED / OCR_UNAVAILABLE)
    region: tuple[int, int, int, int] | None = None   # where it should be (photo px)
    note: str = ""


@dataclass
class OrderFinding:
    rail: int
    expected: list[str]
    found: list[str]
    moved: list[str]
    swapped: tuple[str, str] | None
    bbox: tuple[int, int, int, int]
    ok: bool = False


@dataclass
class Extra:
    text: str
    conf: float
    box: Box


@dataclass
class Assignment:
    matches: dict[str, Match] = field(default_factory=dict)
    orders: list[OrderFinding] = field(default_factory=list)
    extras: list[Extra] = field(default_factory=list)
    coverage: float = 0.0
    gates: dict = field(default_factory=dict)


def _edit_is_confusable(a: str, b: str) -> bool:
    """True when a and b differ by one OCR-confusable character (likely a misread, not a wrong label)."""
    a, b = clean(a), clean(b)
    if len(a) != len(b):
        return False
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return len(diff) <= 1 and (not diff or frozenset(diff[0]) in CONFUSABLE_PAIRS)


def _lis_keep(seq: list[int]) -> set[int]:
    """Indices (positions in seq) forming a longest strictly increasing subsequence."""
    if not seq:
        return set()
    n = len(seq)
    best, prev = [1] * n, [-1] * n
    for i in range(n):
        for j in range(i):
            if seq[j] < seq[i] and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = int(np.argmax(best))
    keep = set()
    while i != -1:
        keep.add(i)
        i = prev[i]
    return keep


def _in_box(det: TextDet, boxes: list[Box]) -> int:
    x, y, w, h = det.bbox
    cx, cy = x + w / 2, y + h / 2
    for i, b in enumerate(boxes):
        if b.x <= cx <= b.x + b.w and b.y <= cy <= b.y + b.h:
            return i
    return -1


def assign(perc: Perception, expected: list[Expected], profile: Profile, ordered: bool = True,
           ignore_texts: set[str] | None = None) -> Assignment:
    out = Assignment()
    q = perc.quality
    boxes = perc.boxes
    dets = [t for t in perc.texts if is_tag(t.text) and t.conf >= 0.25]
    det_box = [_in_box(t, boxes) for t in dets]

    # ---- 1. Hungarian assignment on text distance -----------------------------------
    E, D = len(expected), len(dets)
    pair: dict[int, int] = {}
    if E and D:
        cost = np.ones((E, D))
        for i, e in enumerate(expected):
            for j, d in enumerate(dets):
                s = sim(e.tag, d.text)
                if s >= 0.5:
                    cost[i, j] = 1.0 - s - 0.01 * d.conf
        for i, j in zip(*linear_sum_assignment(cost)):
            if cost[i, j] < 1.0:
                pair[i] = j

    for i, e in enumerate(expected):
        m = Match(exp=e)
        out.matches[e.key] = m
        if i in pair:
            d = dets[pair[i]]
            m.det, m.sim, m.conf, m.read = d, sim(e.tag, d.text), d.conf, clean(d.text)
            bi = det_box[pair[i]]
            m.box = boxes[bi] if bi >= 0 else None
            if m.sim >= profile.t_match:
                m.state = FOUND if d.conf >= profile.t_ocr else LOWCONF
            else:
                m.state = UNDECIDED          # partial read: handled by slot attribution
    found = [m for m in out.matches.values() if m.state in (FOUND, LOWCONF)]
    out.coverage = sum(1 for m in out.matches.values() if m.state == FOUND) / max(1, E)

    # ---- 2. slot attribution -------------------------------------------------------
    anchor_keys = {m.exp.key for m in found}
    used_boxes = {id(m.box) for m in found if m.box is not None}
    partial_dets = {id(m.det): m for m in out.matches.values() if m.state == UNDECIDED and m.det is not None}

    items = []   # photo items in reading order
    for m in found:
        x, y, w, h = (m.box.bbox if m.box else m.det.bbox)
        items.append({"kind": "anchor", "key": m.exp.key, "cx": x + w / 2, "cy": y + h / 2, "h": h, "m": m})
    for b in boxes:
        if id(b) in used_boxes:
            continue
        items.append({"kind": "unk", "box": b, "cx": b.cx, "cy": b.cy, "h": b.h, "key": None})
    med_h = float(np.median([it["h"] for it in items])) if items else 1.0
    items.sort(key=lambda it: it["cy"])
    rows: list[list[dict]] = []
    for it in items:
        if rows and abs(it["cy"] - np.mean([r["cy"] for r in rows[-1]])) <= 0.6 * med_h:
            rows[-1].append(it)
        else:
            rows.append([it])
    for ri, r in enumerate(rows):
        r.sort(key=lambda it: it["cx"])
        for it in r:
            it["row"] = ri
    seq = [it for r in rows for it in r]

    unmatched = [m for m in out.matches.values() if m.state == UNDECIDED]
    unk_items = [it for it in seq if it["kind"] == "unk"]
    swapped_keys: set[str] = set()
    gaps: dict[tuple[int, int], dict] = {}
    if ordered and all(e.idx >= 0 for e in expected):
        anchors = [(p, it) for p, it in enumerate(seq) if it["kind"] == "anchor"]
        gi = [out.matches[it["key"]].exp.idx for _, it in anchors]
        keep = _lis_keep(gi)
        swapped_keys = {anchors[i][1]["key"] for i in range(len(anchors)) if i not in keep}
        good = [(p, out.matches[it["key"]].exp.idx) for i, (p, it) in enumerate(anchors) if i in keep]
        for p, it in enumerate(seq):
            if it["kind"] != "unk":
                continue
            lo = max([g for pp, g in good if pp < p], default=-1)
            hi = min([g for pp, g in good if pp > p], default=10 ** 6)
            gaps.setdefault((lo, hi), {"items": [], "cands": []})["items"].append(it)
        cand_all = [m for m in unmatched]
        for m in cand_all:
            lo = max([g for _, g in good if g < m.exp.idx], default=-1)
            hi = min([g for _, g in good if g > m.exp.idx], default=10 ** 6)
            gaps.setdefault((lo, hi), {"items": [], "cands": []})["cands"].append(m)
        for (lo, hi), g in gaps.items():
            g["cands"].sort(key=lambda m: m.exp.idx)
            k, c = len(g["items"]), len(g["cands"])
            if c == 0:
                for it in g["items"]:
                    b = it["box"]
                    if not _plausible_device(b, out):
                        continue
                    if (b.text and b.text_conf >= 0.9 and is_tag(b.text) and all(sim(b.text, e.tag) < 0.5 for e in expected)
                            and not any(sim(b.text, t) >= 0.8 for t in (ignore_texts or ()))):
                        out.extras.append(Extra(b.text, b.text_conf, b))
                continue
            if k == c:
                for it, m in zip(g["items"], g["cands"]):
                    _attribute(m, it["box"], perc, profile, partial_dets)
            elif k == 0:
                for m in g["cands"]:
                    m.state = MISSING
            else:
                for m in g["cands"]:
                    m.state, m.why = AMBIGUOUS, "OCCLUDED"
                    m.note = (f"{k} unlabelled/unreadable device(s) sit between its neighbours but {c} expected "
                              f"devices could be there - cannot tell which is which")
    else:
        for m in unmatched:
            m.state = MISSING if not unk_items else AMBIGUOUS
            if m.state == AMBIGUOUS:
                m.why = "OCCLUDED"
                m.note = "unlabelled/unreadable devices are visible and no drawing order is available to attribute them"

    # ---- 3. gates for FAIL "Missing" ---------------------------------------------
    ocr_ok = q.ocr_available
    gates = {"ocr_ok": ocr_ok, "sharp_ok": not q.blurred, "coverage": round(out.coverage, 3),
             "coverage_ok": out.coverage >= profile.min_coverage, "unreadable_boxes": len(unk_items)}
    out.gates = gates
    for m in out.matches.values():
        if m.state == MISSING:
            if not ocr_ok:
                m.state, m.why = UNDECIDED, "OCR_UNAVAILABLE"
            elif q.blurred:
                m.state, m.why = UNDECIDED, "BLUR"
            elif q.glare > 0.003:
                # blown-out highlights can hide a device completely: absence is not proven (precision-first)
                m.state, m.why = UNDECIDED, "LOW_OCR"
                m.note = "Glare on the photo may be hiding this device, so it cannot be called missing."
            elif not gates["coverage_ok"]:
                m.state, m.why = UNDECIDED, "OUT_OF_FRAME"
            else:
                # a mid-quality partial read of this very tag is not "missing"
                if m.det is not None and m.sim >= 0.5:
                    m.state, m.why = UNDECIDED, "LOW_OCR"
                elif not _looks_empty(perc, _expected_region(m, out.matches, perc)):
                    m.state, m.why = UNDECIDED, "OCCLUDED"
                    m.note = "Something is visible where this device should be but it could not be read, so it cannot be called missing."
        elif m.state in (SLOT_WRONG, SLOT_FLAT):
            # "wrong/no label" claims presume the photo really shows this drawing's cabinet: require global evidence
            if not ocr_ok:
                m.state, m.why = UNDECIDED, "OCR_UNAVAILABLE"
            elif q.blurred:
                m.state, m.why = UNDECIDED, "BLUR"
            elif not gates["coverage_ok"]:
                m.state, m.why = UNDECIDED, "OUT_OF_FRAME"
                m.note = (f"Only {out.coverage:.0%} of the drawing's devices were read in the photo, so it cannot be confirmed "
                          f"that the photo shows this cabinet or that this device is mislabelled.")
        if m.state == UNDECIDED and not m.why:
            m.why = "OCR_UNAVAILABLE" if not ocr_ok else ("BLUR" if q.blurred else "LOW_OCR")
        m.region = _expected_region(m, out.matches, perc)

    # ---- 4. order on each GA rail --------------------------------------------------
    if ordered and ocr_ok and gates["coverage_ok"]:
        by_rail: dict[int, list[Match]] = {}
        for m in out.matches.values():
            if (m.state == FOUND or (m.state == LOWCONF and m.sim >= 0.99 and m.conf >= 0.6)) and m.exp.rail >= 0:
                by_rail.setdefault(m.exp.rail, []).append(m)
        rail_keys = {}
        for e in expected:
            rail_keys.setdefault(e.rail, []).append(e)
        for rail, ms in sorted(by_rail.items()):
            if len(ms) < 2:
                continue
            ys = [(x.box.cy if x.box else x.det.bbox[1] + x.det.bbox[3] / 2) for x in ms]
            hs = [(x.box.h if x.box else x.det.bbox[3]) for x in ms]
            if max(ys) - min(ys) > 0.6 * float(np.median(hs)):
                continue                         # not on one photo row: cannot judge order
            ms_photo = sorted(ms, key=lambda x: (x.box.cx if x.box else x.det.bbox[0]))
            exp_idx = [x.exp.idx for x in ms_photo]
            keep = _lis_keep(exp_idx)
            moved = [ms_photo[i].exp.key for i in range(len(ms_photo)) if i not in keep]
            xs = [x.box or x for x in ms_photo]
            x0 = min((x.box.x if x.box else x.det.bbox[0]) for x in ms_photo)
            y0 = min((x.box.y if x.box else x.det.bbox[1]) for x in ms_photo)
            x1 = max((x.box.x + x.box.w if x.box else x.det.bbox[0] + x.det.bbox[2]) for x in ms_photo)
            y1 = max((x.box.y + x.box.h if x.box else x.det.bbox[1] + x.det.bbox[3]) for x in ms_photo)
            exp_order = [e.key for e in sorted(rail_keys[rail], key=lambda e: e.idx)]
            sw = None
            if len(moved) == 2:
                a, b = moved
                ia, ib = [i for i, x in enumerate(ms_photo) if x.exp.key in moved]
                trial = [x.exp.idx for x in ms_photo]
                trial[ia], trial[ib] = trial[ib], trial[ia]
                if trial == sorted(trial):
                    sw = (a, b)
            out.orders.append(OrderFinding(rail, exp_order, [x.exp.key for x in ms_photo], moved, sw,
                                           (x0, y0, x1 - x0, y1 - y0), ok=not moved))
    return out


def _attribute(m: Match, box: Box, perc: Perception, profile: Profile, partial_dets: dict):
    m.box = box
    m.region = box.bbox
    legible = box.text and box.text_conf >= profile.t_wrong and is_tag(box.text)
    read = box.text or (m.read if m.det else "")
    m.read = clean(read)
    if m.det is not None and m.det.conf > m.conf:
        m.conf = m.det.conf
    if legible:
        m.conf = box.text_conf
        if _edit_is_confusable(box.text, m.exp.tag) or sim(box.text, m.exp.tag) >= profile.t_match:
            m.state, m.why = SLOT_ILLEGIBLE, "LOW_OCR"
            m.note = f"read '{box.text}', which is close to '{m.exp.tag}' but not certain"
        else:
            m.state = SLOT_WRONG
    elif box.flat:
        m.state = SLOT_FLAT
    else:
        m.state, m.why = SLOT_ILLEGIBLE, "BLUR" if (perc.quality.blurred or not box.sharp) else "LOW_OCR"


def _plausible_device(b: Box, out: "Assignment") -> bool:
    """An 'extra device' must sit on a device row and be about as big as the devices we did match (not a title, plate or duct)."""
    ref = [m.box for m in out.matches.values() if m.state == FOUND and m.box is not None]
    if not ref:
        return False
    rows = {r.row for r in ref}
    mh, mw = float(np.median([r.h for r in ref])), float(np.median([r.w for r in ref]))
    return b.row in rows and 0.5 * mh <= b.h <= 1.6 * mh and 0.5 * mw <= b.w <= 1.6 * mw


def _looks_empty(perc: Perception, region) -> bool:
    """True only if the expected slot is plain back-plate (no strong structure). Unknown region -> not provably empty."""
    if region is None:
        return False
    x, y, w, h = [int(v) for v in region]
    img = perc.image
    ih, iw = img.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(iw, x + w), min(ih, y + h)
    if x1 - x0 < 12 or y1 - y0 < 12:
        return False
    g = cv2.GaussianBlur(cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (7, 7), 0)
    # large blobs that differ from the plate colour = a device body; thin wires / duct slots are removed by the opening
    mask = (np.abs(g.astype(np.int16) - int(np.median(g))) > 14).astype(np.uint8)
    k = max(7, min(21, min(g.shape) // 4)) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    return float(mask.mean()) < 0.04


def _expected_region(m: Match, matches: dict[str, Match], perc: Perception):
    """Where the device should be in the photo: the gap between its GA neighbours."""
    if m.region is not None:
        return m.region
    if m.box is not None:
        return m.box.bbox
    if m.exp.idx < 0:
        return None
    anchors = [x for x in matches.values() if x.state in (FOUND, LOWCONF) and x.exp.idx >= 0 and (x.box or x.det)]
    if not anchors:
        return None
    prev = max([x for x in anchors if x.exp.idx < m.exp.idx], key=lambda x: x.exp.idx, default=None)
    nxt = min([x for x in anchors if x.exp.idx > m.exp.idx], key=lambda x: x.exp.idx, default=None)

    def bb(x):
        return x.box.bbox if x.box else x.det.bbox
    if prev and nxt:
        px, py, pw, ph = bb(prev)
        nx, ny, nw, nh = bb(nxt)
        if abs((py + ph / 2) - (ny + nh / 2)) < ph:
            x0, x1 = px + pw, nx
            if x1 - x0 > 8:
                return (x0, min(py, ny), x1 - x0, max(ph, nh))
        return (px, py, pw, ph)
    ref = bb(prev or nxt)
    rx, ry, rw, rh = ref
    return (rx + rw + 10, ry, rw, rh) if prev else (max(0, rx - rw - 10), ry, rw, rh)
