"""Wire-colour plug-in (stretch, FR-55): CIELAB classification after white balance.

FAIL only when a wire region is paired with a wire-list row by its *printed label* and the colour is clearly different;
order-only pairing can at most produce UNREADABLE."""
from __future__ import annotations

import cv2
import numpy as np

from ..engine.textutil import clean, sim
from ..models.schemas import Reason, Verdict

# reference colours in sRGB; converted to Lab once
_REF_RGB = {"red": (220, 0, 0), "blue": (0, 100, 200), "green": (0, 180, 0), "yellow": (225, 215, 0),
            "black": (30, 30, 30), "white": (240, 240, 240), "brown": (140, 70, 30), "orange": (240, 140, 0),
            "grey": (160, 160, 160), "violet": (130, 50, 160), "pink": (240, 130, 170)}
_REF_LAB = {k: cv2.cvtColor(np.uint8([[v]]), cv2.COLOR_RGB2LAB)[0, 0].astype(float) for k, v in _REF_RGB.items()}


def _de(a, b) -> float:
    return float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float)))


def classify(lab) -> tuple[str, float]:
    best = min(_REF_LAB, key=lambda k: _de(lab, _REF_LAB[k]))
    return best, _de(lab, _REF_LAB[best])


def white_balance(img: np.ndarray) -> np.ndarray:
    b, g, r = [float(img[..., i].mean()) for i in range(3)]
    m = (b + g + r) / 3
    return np.clip(img * np.array([m / max(b, 1), m / max(g, 1), m / max(r, 1)]), 0, 255).astype(np.uint8)


def find_wires(img: np.ndarray):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    out = []
    for lo, hi in ((20, 60), (50, 150)):
        e = cv2.morphologyEx(cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), lo, hi), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        cnts, _ = cv2.findContours(e, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            if bh / max(bw, 1) < 1.8 or not (0.0008 <= bw * bh / (w * h) <= 0.03) or cv2.contourArea(c) < 0.55 * bw * bh:
                continue
            roi = img[y + bh // 5: y + 4 * bh // 5, x + bw // 4: x + 3 * bw // 4]
            if roi.size == 0 or roi.reshape(-1, 3).std(axis=0).mean() > 18:      # solid fill only
                continue
            if any(abs(x - a) < 10 and abs(y - b) < 10 for a, b, _, _ in out):
                continue
            out.append((x, y, bw, bh))
    return sorted(out)


class WireColour:
    id, name, version, requires = "wire_colour", "Wire colour", "1.0.0", ["wires", "detections"]

    def run(self, ctx):
        cn = self.name
        wires = [w for w in ctx.wires if w.get("colour")]
        if not ctx.has_wire_list or not wires:
            return [ctx.result(self.id, cn, "colour", "Wire colour vs wire list", "Colours as in the wire list", "No wire list / colours provided",
                               Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE, detail="Upload a wire list with a colour column.")]
        p = ctx.perception
        img = white_balance(p.image)
        regions = find_wires(img)
        labs = []
        for x, y, bw, bh in regions:
            roi = img[y + bh // 5: y + 4 * bh // 5, x + bw // 4: x + 3 * bw // 4]
            lab = np.median(cv2.cvtColor(roi, cv2.COLOR_BGR2LAB).reshape(-1, 3), axis=0)
            name, de = classify(lab)
            # printed label directly under the wire
            lbl = ""
            for t in p.texts:
                tx, ty, tw, th = t.bbox
                if x - 12 <= tx + tw / 2 <= x + bw + 12 and y + bh - 4 <= ty <= y + bh + 60:
                    lbl = clean(t.text)
                    break
            labs.append({"box": (x, y, bw, bh), "colour": name, "de": de, "label": lbl})
        used, out = set(), []
        order_ok = len(regions) == len(wires)
        for i, w in enumerate(wires):
            nm = f"Wire {w['wire_id']}"
            tag = clean(w["from"]).replace("SRC-", "").replace("DST-", "")
            exp = w["colour"]
            j = next((k for k, r in enumerate(labs) if k not in used and r["label"] and tag and sim(r["label"], tag) >= 0.8), None)
            paired_by = "label" if j is not None else None
            if j is None and order_ok and i < len(labs) and i not in used:
                j, paired_by = i, "order"
            item = f"colour:{w['wire_id']}"
            if j is None:
                out.append(ctx.result(self.id, cn, item, nm, exp.capitalize(), "Wire not located", Verdict.UNREADABLE, Reason.OCCLUDED, 0.2,
                                      "No wire region could be paired with this wire-list row.", "Take a close-up of the wiring area."))
                continue
            used.add(j)
            r = labs[j]
            same = r["colour"] == exp and r["de"] <= 2 * ctx.profile.delta_e_max
            if same:
                out.append(ctx.result(self.id, cn, item, nm, exp.capitalize(), r["colour"].capitalize(), Verdict.PASS, None,
                                      max(0.5, 1 - r["de"] / 60), f"Colour matches (ΔE {r['de']:.1f}); paired by {paired_by}.", None, r["box"]))
            elif paired_by == "label" and r["de"] <= ctx.profile.delta_e_max and r["colour"] != exp:
                out.append(ctx.result(self.id, cn, item, nm, exp.capitalize(), r["colour"].capitalize(), Verdict.FAIL, Reason.WRONG_COLOUR,
                                      max(0.6, 1 - r["de"] / 60),
                                      f"The wire labelled '{r['label']}' is {r['colour']} but the wire list says {exp}.",
                                      f"Verify against the colour code and wire list; replace with a {exp} wire and re-terminate if incorrect.", r["box"]))
            else:
                out.append(ctx.result(self.id, cn, item, nm, exp.capitalize(), f"Looks {r['colour']}", Verdict.UNREADABLE, Reason.LOW_OCR, 0.3,
                                      f"Colour differs or is uncertain (ΔE {r['de']:.1f}) and the wire could only be paired by {paired_by}; not asserting a fault.",
                                      "Retake the wiring close-up in even light.", r["box"]))
        return out
