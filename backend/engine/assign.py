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
from .layout import activity, fit_layout, smooth
from .textutil import clean, is_tag, sim

CONFUSABLE_PAIRS = {frozenset(p) for p in ("0O", "1I", "1L", "IL", "2Z", "5S", "8B", "6G", "UV", "0D", "0Q", "CG", "OQ", "DO", "OG", "EF", "PR", "KX", "VY", "MN", "HN", "1T", "7T", "4A")}

# states
FOUND, LOWCONF, SLOT_WRONG, SLOT_FLAT, SLOT_ILLEGIBLE, AMBIGUOUS, MISSING, UNDECIDED = (
    "FOUND", "LOWCONF", "SLOT_WRONG", "SLOT_FLAT", "SLOT_ILLEGIBLE", "AMBIGUOUS", "MISSING", "UNDECIDED")


@dataclass
class Expected:
    key: str
    tag: str
    idx: int = -1          # flat GA index (-1 when no drawing)
    rail: int = -1
    pos: tuple[float, float, float, float] | None = None      # centre x, centre y, width, height on the drawing (height = 1)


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
    shortage: int = 0                                    # devices that are certainly missing although we cannot say which
    shortage_among: list[Match] = field(default_factory=list)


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
    gaps: dict[tuple[int, int], dict] = {}
    if ordered and all(e.idx >= 0 for e in expected):
        anchors = [(p, it) for p, it in enumerate(seq) if it["kind"] == "anchor"]
        gi = [out.matches[it["key"]].exp.idx for _, it in anchors]
        keep = _lis_keep(gi)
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
    # devices clearly read in the photo that the drawing does not have: two or more mean it is probably another cabinet's drawing
    by_list = sum(m.state == FOUND and m.exp.pos is None for m in out.matches.values()) if ordered else 0
    strangers = by_list + sum(b.text_conf >= 0.8 and is_tag(b.text) and id(b) not in used_boxes
                              and all(sim(b.text, e.tag) < 0.99 and not _edit_is_confusable(b.text, e.tag) for e in expected)
                              and not any(sim(b.text, t) >= 0.8 for t in (ignore_texts or ())) for b in boxes if b.text)
    slots = _check_slots(perc, out, unk_items, unmatched) if ordered and strangers < 2 and ocr_ok and not q.blurred and q.glare <= 0.003 else None
    for m in out.matches.values():
        if slots is not None and m.exp.key in slots and m.state not in (SLOT_WRONG, SLOT_FLAT):             # the drawing says where to look, and we looked
            blank, place = slots[m.exp.key]
            if blank:
                m.state, m.why, m.region, m.box, m.det = MISSING, "", place, None, None      # the proof is the empty place itself
            elif m.state == MISSING:
                m.state, m.why = UNDECIDED, "OCCLUDED"
                m.note = "Something is visible where this device should be but it could not be read, so it cannot be called missing."
        elif m.state == MISSING:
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
                if strangers >= 2:
                    m.state, m.why = UNDECIDED, "OUT_OF_FRAME"
                    m.note = f"The photo shows {strangers} devices that are not on this drawing. Check that it is the right drawing and revision."
                # a mid-quality partial read of this very tag is not "missing"
                elif m.det is not None and m.sim >= 0.75:
                    m.state, m.why = UNDECIDED, "LOW_OCR"
                elif not _photo_is_clean(perc, out) or _unexplained_device(perc) or not _looks_empty(perc, _expected_region(m, out.matches, perc)):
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

    # ---- 3b. certain shortage: more devices unaccounted for than unread boxes anywhere in the photo ------------
    drawn = [m for m in out.matches.values() if m.exp.pos is not None]
    drawn_open = [m for m in unmatched if m.exp.pos is not None]
    open_ = [m for m in drawn_open if m.state in (AMBIGUOUS, UNDECIDED)]
    short = len(drawn_open) - sum(m.state == MISSING for m in drawn_open) - len(unk_items)
    located = sum(m.state == FOUND or (m.state == LOWCONF and m.sim >= 0.99) for m in drawn)
    if (slots is None and strangers < 2 and ordered and 0 < short <= len(open_) and ocr_ok and not q.blurred and q.glare <= 0.003
            and located >= max(3, 0.5 * len(drawn)) and not any(m.det is not None and m.sim >= 0.75 for m in open_)
            and _photo_is_clean(perc, out) and not _unexplained_device(perc)):
        out.shortage, out.shortage_among = short, sorted(open_, key=lambda m: m.exp.idx)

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
            x0 = min((x.box.x if x.box else x.det.bbox[0]) for x in ms_photo)
            y0 = min((x.box.y if x.box else x.det.bbox[1]) for x in ms_photo)
            x1 = max((x.box.x + x.box.w if x.box else x.det.bbox[0] + x.det.bbox[2]) for x in ms_photo)
            y1 = max((x.box.y + x.box.h if x.box else x.det.bbox[1] + x.det.bbox[3]) for x in ms_photo)
            exp_order = [e.key for e in sorted(rail_keys[rail], key=lambda e: e.idx)]
            sw = None
            off = [i for i, (got, want) in enumerate(zip(exp_idx, sorted(exp_idx))) if got != want]
            if len(off) == 2:                    # exchanging exactly these two restores the drawn order (FR-32)
                sw = (ms_photo[off[1]].exp.key, ms_photo[off[0]].exp.key)
                moved = list(sw)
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


def _check_slots(perc: Perception, out: Assignment, unk_items: list[dict], unmatched: list[Match]) -> dict[str, tuple[bool, tuple]] | None:
    """{device: (its place is bare plate, that place)} - or None when the photo does not follow the drawing closely enough to say.

    "Bare" is judged against the devices that were read in this very photo, so light, blur and noise cancel out."""
    seen = [m for m in out.matches.values() if (m.state == FOUND or (m.state == LOWCONF and m.sim >= 0.99)) and m.box is not None and m.exp.pos]
    if len(seen) < 5 or not unmatched or any(m.exp.pos is None for m in unmatched):
        return None
    w, h = float(np.median([m.box.w for m in seen])), float(np.median([m.box.h for m in seen]))
    fit = fit_layout(np.array([(m.box.cx, m.box.cy) for m in seen]), np.array([m.exp.pos[:2] for m in seen]), 0.3 * w)
    if fit.matrix is None or fit.inliers < 4:
        return None
    slot_of = [fit.matrix[:, :2] @ np.array(m.exp.pos[:2]) + fit.matrix[:, 2] for m in seen]
    # a device standing in the place of another one (swapped) still confirms where the places are
    fits = sum(bool(ok) or any(np.hypot(m.box.cx - c[0], m.box.cy - c[1]) < 0.3 * w for c in slot_of) for m, ok in zip(seen, fit.ok))
    if fits < 0.7 * len(seen):
        return None
    rails: dict[int, int] = {}
    for m, ok in zip(seen, fit.ok):
        rails[m.exp.rail] = rails.get(m.exp.rail, 0) + int(ok)
    if sum(v >= 2 for v in rails.values()) < 2:                  # one straight line of devices does not pin down the rest
        return None
    place = {m.exp.key: fit.matrix[:, :2] @ np.array(m.exp.pos[:2]) + fit.matrix[:, 2] for m in unmatched}
    device_like = [it["box"] for it in unk_items if 0.85 <= it["box"].w / w <= 1.15 and 0.85 <= it["box"].h / h <= 1.15]
    near = lambda b, c: abs(b.cx - c[0]) < 0.5 * w and abs(b.cy - c[1]) < 0.6 * h  # noqa: E731
    if any(not any(near(b, c) for c in place.values()) for b in device_like):
        return None                                               # an unread device stands where the drawing has none: do not trust the fit
    gray = smooth(perc.image, h)
    known = [a for a in (activity(gray, m.box.cx, m.box.cy, w, h) for m in seen) if a is not None]
    if len(known) < 4 or np.percentile(known, 10) < 12:
        return None
    limit = 0.4 * float(np.percentile(known, 10))
    result = {}
    for key, c in place.items():
        a = activity(gray, c[0], c[1], w, h)
        if a is not None:
            result[key] = (a < limit and not any(near(b, c) for b in device_like) and _plate_coloured(gray, perc.boxes, c, w, h),
                           (c[0] - w / 2, c[1] - h / 2, w, h))
    return result


def _plate_coloured(gray: np.ndarray, boxes: list[Box], c, w: float, h: float) -> bool:
    """A plain device face without a label is as uniform as bare plate, but hardly ever has exactly the plate's brightness."""
    x0, y0 = max(0, int(c[0] - 1.6 * w)), max(0, int(c[1] - 1.8 * h))
    area = gray[y0:int(c[1] + 1.8 * h), x0:int(c[0] + 1.6 * w)]
    keep = np.ones(area.shape, bool)
    for x, y, bw, bh in [b.bbox for b in boxes] + [(c[0] - w / 2, c[1] - h / 2, w, h)]:
        keep[max(0, int(y - y0 - 3)):max(0, int(y - y0 + bh + 3)), max(0, int(x - x0 - 3)):max(0, int(x - x0 + bw + 3))] = False
    if keep.sum() < 0.5 * w * h:
        return False
    slot = gray[int(c[1] - 0.25 * h):int(c[1] + 0.25 * h), int(c[0] - 0.25 * w):int(c[0] + 0.25 * w)]
    return abs(float(np.median(slot)) - float(np.median(area[keep]))) <= 9


def _photo_is_clean(perc: Perception, out: Assignment) -> bool:
    """Without a layout to rely on, absence is only claimed when device detection demonstrably works on this photo."""
    if any(m.det is not None and m.box is None for m in out.matches.values() if m.state in (FOUND, LOWCONF)):
        return False                                              # a device was read whose outline was not found: others may be overlooked
    g = cv2.cvtColor(perc.image, cv2.COLOR_BGR2GRAY)
    noise = 1.48 * float(np.median(np.abs(g.astype(np.int16) - cv2.medianBlur(g, 3).astype(np.int16))))
    return noise < 2.0


def _inside_frame(gray: np.ndarray) -> tuple[int, int, np.ndarray]:
    """(x offset, y offset, picture) of the area inside the cabinet's outline; the whole picture when no outline is visible."""
    h, w = gray.shape
    edges = cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8))
    best = None
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, bw, bh = cv2.boundingRect(c)
        if 0.35 * w * h <= bw * bh <= 0.985 * w * h and cv2.contourArea(c) >= 0.85 * bw * bh and (best is None or bw * bh < best[2] * best[3]):
            best = (x, y, bw, bh)
    if best is None:
        return 0, 0, gray
    x, y, bw, bh = best
    m = 5
    return x + m, y + m, gray[y + m:y + bh - m, x + m:x + bw - m]


def _unexplained_device(perc: Perception) -> bool:
    """True if something as big as a device stands on the plate that box detection did not report. Then nothing may be counted."""
    ref = [b for b in perc.boxes if b.text]
    if not ref:
        return True
    mh, mw = float(np.median([b.h for b in ref])), float(np.median([b.w for b in ref]))
    g = cv2.GaussianBlur(cv2.cvtColor(perc.image, cv2.COLOR_BGR2GRAY), (7, 7), 0)
    k = min(1.0, 60.0 / max(mh, 1.0))                          # work at about 60 px per device
    small = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    ox, oy, small = _inside_frame(small)
    size = int(3.2 * max(mh, mw) * k) | 1
    plate = cv2.medianBlur(small, min(size, 255))              # local plate brightness: follows shadows and vignetting
    diff = np.abs(small.astype(np.int16) - plate.astype(np.int16)) > 10
    mask = diff.astype(np.uint8)
    pad = 0.12
    for b in perc.boxes:
        x0, y0 = int((b.x - pad * b.w) * k) - ox, int((b.y - pad * b.h) * k) - oy
        x1, y1 = int((b.x + b.w * (1 + pad)) * k) - ox + 1, int((b.y + b.h * (1 + pad)) * k) - oy + 1
        mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 0
    e = max(3, int(0.45 * min(mh, mw) * k))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((e, e), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(mask)
    for _x, _y, bw, bh, _area in st[1:n]:
        if bh >= 0.6 * mh * k and bw >= 0.6 * mw * k:          # wire ducts and rails are flatter than any device
            return True
    return False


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
