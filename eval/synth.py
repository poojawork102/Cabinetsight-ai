"""Synthetic cabinets with exact ground truth: photo + GA PDF + label list + wire list (+ planted faults, FR-90).

Cabinets are drawn from a spec so that the drawing, lists and photo agree on layout (rails = rows).
A fault only changes the *photo*; the reference documents always describe the correct build."""
from __future__ import annotations

import io
import random
from dataclasses import dataclass, field

import cv2
import numpy as np
from openpyxl import Workbook

TAG_POOL = ["PS11", "CB41", "CB42", "CB43", "CB44", "X3", "PE", "K15", "KM1", "PLC1", "HMI1", "F12", "T1", "D12", "QF1", "SW24", "IO-M1", "AHU-C", "VSD1", "CT1"]
COLOURS = {"red": (0, 0, 220), "blue": (200, 100, 0), "green": (0, 180, 0), "yellow": (0, 220, 220), "black": (30, 30, 30), "white": (240, 240, 240),
           "brown": (30, 70, 140), "orange": (0, 140, 240), "grey": (160, 160, 160)}
W, H = 1400, 1000
BW, BH, GAP, X0 = 150, 84, 40, 80
RAIL_Y = [150, 330]


@dataclass
class Spec:
    name: str
    rails: list[list[str]]
    wires: list[tuple[str, str, str, str]]          # wire_id, label, colour, ferrule
    seed: int = 0


@dataclass
class Faults:
    remove: list[str] = field(default_factory=list)
    swap: list[tuple[str, str]] = field(default_factory=list)
    wrong_label: dict[str, str] = field(default_factory=dict)
    no_label: list[str] = field(default_factory=list)
    degrade: list[str] = field(default_factory=list)
    no_ferrule: list[str] = field(default_factory=list)
    wrong_colour: dict[str, str] = field(default_factory=dict)   # wire_id -> drawn colour
    tilt: float = 0.0
    blur: float = 0.0
    dark: float = 1.0
    glare: bool = False
    persp: float = 0.0     # perspective keystone, fraction of width
    noise: float = 0.0     # gaussian sensor noise sigma
    jpeg: int = 0          # re-encode quality (0 = off)
    shadow: bool = False   # soft diagonal shadow + vignette
    cast: float = 0.0      # warm colour cast strength

    def any_fault(self) -> bool:
        return bool(self.remove or self.swap or self.wrong_label or self.no_label or self.no_ferrule or self.wrong_colour)


def make_spec(seed: int, per_rail=4, n_rails=2) -> Spec:
    rnd = random.Random(seed)
    tags = rnd.sample(TAG_POOL, per_rail * n_rails)
    rails = [tags[i * per_rail:(i + 1) * per_rail] for i in range(n_rails)]
    cols = rnd.sample(list(COLOURS), 4)
    blocks = [rnd.choice(["X3", "X4", "T1", "X7"]) for _ in range(2)]
    wires = [(f"W{i + 1:03d}", f"{rnd.choice(['24V', '0V', 'SIG', 'PE', 'AI'])}{i + 1}", cols[i], f"{blocks[i % 2]}-{i // 2 + 1}") for i in range(4)]
    return Spec(f"synthetic-{seed}", rails, wires, seed)


def _pos(spec: Spec, rail: int, idx: int):
    return X0 + idx * (BW + GAP), RAIL_Y[rail]


def render_photo(spec: Spec, f: Faults | None = None) -> np.ndarray:
    f = f or Faults()
    rnd = np.random.RandomState(spec.seed)
    img = np.full((H, W, 3), 230, np.uint8)
    cv2.rectangle(img, (40, 40), (W - 40, H - 40), (60, 60, 60), 3)
    cv2.rectangle(img, (50, 50), (W - 50, H - 50), (200, 200, 200), -1)
    cv2.putText(img, spec.name.upper(), (70, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (40, 40, 40), 2)
    swapped = {}
    for a, b in f.swap:
        swapped[a], swapped[b] = b, a
    order_pos: dict[str, tuple[int, int]] = {t: (r, i) for r, rail in enumerate(spec.rails) for i, t in enumerate(rail)}
    for r, rail in enumerate(spec.rails):
        for i, tag in enumerate(rail):
            if tag in f.remove:
                continue
            src = swapped.get(tag, tag)               # the device standing in this slot
            x, y = _pos(spec, r, i)
            fill = (int(185 + rnd.randint(-12, 12)), int(185 + rnd.randint(-12, 12)), 190)
            cv2.rectangle(img, (x, y), (x + BW, y + BH), fill, -1)
            cv2.rectangle(img, (x, y), (x + BW, y + BH), (80, 80, 80), 2)
            shown = f.wrong_label.get(src, src)
            if src in f.no_label:
                shown = ""
            if src in f.degrade:
                cv2.rectangle(img, (x, y), (x + BW, y + BH), (175, 175, 180), -1)
                cv2.rectangle(img, (x, y), (x + BW, y + BH), (150, 150, 150), 1)
                if shown:
                    cv2.putText(img, shown, (x + 20, y + 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (155, 155, 158), 1)
                roi = cv2.GaussianBlur(img[y:y + BH, x:x + BW], (7, 7), 2.0)
                img[y:y + BH, x:x + BW] = cv2.add(roi, rnd.randint(0, 25, roi.shape, dtype=np.uint8))
            elif shown:
                sz = cv2.getTextSize(shown, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)[0]
                cv2.putText(img, shown, (x + (BW - sz[0]) // 2, y + (BH + sz[1]) // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (10, 10, 10), 2)
            cv2.circle(img, (x + BW - 12, y + 12), 5, (0, 180, 0), -1)
    cv2.putText(img, "TERMINAL BLOCK", (70, 560), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (100, 100, 100), 1)
    tx = 80
    for wid, lab, col, fer in spec.wires:
        if fer in f.no_ferrule:
            tx += 80
            continue
        cv2.rectangle(img, (tx, 580), (tx + 64, 618), (160, 160, 160), -1)
        cv2.rectangle(img, (tx, 580), (tx + 64, 618), (80, 80, 80), 1)
        sz = cv2.getTextSize(fer, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)[0]
        cv2.putText(img, fer, (tx + (64 - sz[0]) // 2, 604), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (30, 30, 30), 1)
        tx += 80
    cv2.putText(img, "WIRING", (70, 690), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (100, 100, 100), 1)
    wx = 80
    for wid, lab, col, fer in spec.wires:
        c = COLOURS[f.wrong_colour.get(wid, col)]
        cv2.rectangle(img, (wx, 705), (wx + 34, 810), c, -1)
        cv2.rectangle(img, (wx, 705), (wx + 34, 810), (60, 60, 60), 1)
        cv2.putText(img, lab, (wx - 4, 830), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (80, 80, 80), 1)
        wx += 90
    cv2.rectangle(img, (60, H - 120), (W - 60, H - 112), (140, 160, 140), -1)
    cv2.rectangle(img, (60, H - 95), (W - 60, H - 87), (140, 160, 140), -1)
    return perturb(img, f)


def perturb(img: np.ndarray, f: Faults) -> np.ndarray:
    if f.tilt:
        M = cv2.getRotationMatrix2D((W / 2, H / 2), f.tilt, 1.0)
        img = cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_REPLICATE)
    if f.blur:
        k = int(f.blur) * 2 + 1
        img = cv2.GaussianBlur(img, (k, k), f.blur)
    if f.dark != 1.0:
        img = np.clip(img.astype(np.float32) * f.dark, 0, 255).astype(np.uint8)
    if f.glare:
        ov = np.zeros_like(img)
        cv2.ellipse(ov, (W // 2, 200), (350, 70), 20, 0, 360, (255, 255, 255), -1)
        img = cv2.addWeighted(img, 1.0, cv2.GaussianBlur(ov, (101, 101), 40), 0.9, 0)
    if f.persp:
        d = f.persp * W
        src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
        dst = np.float32([[d, d * 0.6], [W - d * 0.3, 0], [W, H], [0, H - d]])
        img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (W, H), borderMode=cv2.BORDER_REPLICATE)
    if f.shadow:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        g = 1.0 - 0.45 * np.clip((xx / W + yy / H - 0.7) / 1.3, 0, 1)
        v = 1.0 - 0.25 * (((xx - W / 2) / W) ** 2 + ((yy - H / 2) / H) ** 2) * 4
        img = np.clip(img.astype(np.float32) * (g * v)[..., None], 0, 255).astype(np.uint8)
    if f.cast:
        m = img.astype(np.float32)
        m[..., 2] *= 1 + f.cast
        m[..., 0] *= 1 - f.cast
        img = np.clip(m, 0, 255).astype(np.uint8)
    if f.noise:
        rng = np.random.default_rng(7)
        img = np.clip(img.astype(np.float32) + rng.normal(0, f.noise, img.shape), 0, 255).astype(np.uint8)
    if f.jpeg:
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(f.jpeg)])
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return img


def render_ga_pdf(spec: Spec) -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pw, ph = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(pw, ph))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, ph - 40, f"GA - {spec.name.upper()}")
    sx, sy = pw / W, ph / H
    palette = ["#4A90D9", "#5CB85C", "#D9534F", "#F0AD4E", "#337AB7", "#9B59B6", "#1ABC9C", "#E67E22"]
    for r, rail in enumerate(spec.rails):
        for i, tag in enumerate(rail):
            x, y = _pos(spec, r, i)
            c.setFillColor(HexColor(palette[(r * 4 + i) % len(palette)]))
            c.rect(x * sx, ph - (y + BH) * sy, BW * sx, BH * sy, fill=1, stroke=1)
            c.setFillColor(HexColor("#FFFFFF"))
            c.setFont("Helvetica-Bold", 11)
            c.drawCentredString((x + BW / 2) * sx, ph - (y + BH / 2) * sy - 4, tag)
    c.save()
    return buf.getvalue()


def label_xlsx(spec: Spec) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Device", "Expected Label", "Position"])
    for r, rail in enumerate(spec.rails):
        for tag in rail:
            ws.append([f"Component {tag}", tag, f"Rail {r + 1}"])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def wire_xlsx(spec: Spec) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Wire ID", "From", "To", "Color", "Ferrule ID"])
    for wid, lab, col, fer in spec.wires:
        ws.append([wid, f"SRC-{lab}", f"DST-{lab}", col.capitalize(), fer])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def encode(img: np.ndarray) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()


def files_for(spec: Spec, f: Faults | None = None) -> dict:
    return {"photo": (f"{spec.name}.jpg", encode(render_photo(spec, f))), "ga": (f"{spec.name}_ga.pdf", render_ga_pdf(spec)),
            "label_list": ("labels.xlsx", label_xlsx(spec)), "wire_list": ("wires.xlsx", wire_xlsx(spec))}


def truth_for(spec: Spec, f: Faults) -> dict[tuple[str, str], str]:
    """(check_id, item) -> 'PASS' | 'FAIL'. Items absent from the map may be PASS or UNREADABLE but never FAIL."""
    t: dict[tuple[str, str], str] = {}
    swapped = {x for p in f.swap for x in p}
    for rail in spec.rails:
        for tag in rail:
            t[("ga_presence", tag)] = "FAIL" if tag in f.remove else "PASS"
            if tag in f.remove:
                t[("label", f"label:{tag}")] = "NA"
    for r, rail in enumerate(spec.rails):
        if any(x in rail for x in swapped):
            t[("ga_presence", f"order:rail-{r + 1}")] = "FAIL"
    for tag in f.wrong_label:
        t[("label", f"label:{tag}")] = "FAIL"
    for tag in f.no_label:
        t[("label", f"label:{tag}")] = "FAIL"
    for wid, lab, col, fer in spec.wires:
        t[("ferrule", f"ferrule:{wid}")] = "ABSTAIN" if fer in f.no_ferrule else "PASS"
    return t
