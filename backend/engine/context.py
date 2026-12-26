"""Shared context handed to every plug-in (PRD 9: QCCheck.run(ctx))."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..config import Profile
from ..cv.ocr_engine import OCREngine
from ..cv.perception import Perception, perceive
from ..models.schemas import CheckResult, Evidence, Reason, Verdict
from ..parsers.ga import GAParse
from .assign import Assignment, Expected, assign


@dataclass
class InspectionContext:
    photo: np.ndarray
    profile: Profile
    ocr: OCREngine
    ga: GAParse | None = None
    labels: list[dict] = field(default_factory=list)
    wires: list[dict] = field(default_factory=list)
    closeups: dict[str, np.ndarray] = field(default_factory=dict)   # terminal block id -> close-up photo
    has_label_list: bool = False
    has_wire_list: bool = False
    options: dict = field(default_factory=dict)
    cache: dict = field(default_factory=dict)

    # -- lazy, shared analysis ---------------------------------------------------------
    @property
    def perception(self) -> Perception:
        if "perception" not in self.cache:
            self.cache["perception"] = perceive(self.photo, self.profile.min_sharpness, self.ocr)
        return self.cache["perception"]

    def expected(self) -> list[Expected]:
        exp: list[Expected] = []
        seen = set()
        if self.ga and self.ga.devices:
            flat = {k: i for i, k in enumerate(k for r in self.ga.rails for k in r)}
            aspect = self.ga.raster.shape[1] / self.ga.raster.shape[0] if self.ga.raster is not None else 1.0
            for d in self.ga.devices:
                x, y, w, h = d.bbox_norm
                exp.append(Expected(d.key, d.tag, flat[d.key], d.rail, ((x + w / 2) * aspect, y + h / 2, w * aspect, h)))
                seen.add(d.tag)
        n = len(exp)
        for lab in self.labels:
            t = lab["label"].upper().replace(" ", "")
            if t not in seen:
                seen.add(t)
                exp.append(Expected(f"L:{t}", t, (n if self.ga and self.ga.devices else -1), -2))
                n += 1
        return exp

    def _known_texts(self) -> set[str]:
        """Texts that legitimately appear in the cabinet but are not devices (ferrules, wire labels)."""
        out: set[str] = set()
        for w in getattr(self, "wires", []) or []:
            for k in ("ferrule", "label", "wire_label", "from", "to"):
                if w.get(k):
                    out.add(str(w[k]).upper().replace(" ", ""))
        return out

    def assignment(self) -> Assignment:
        if "assignment" not in self.cache:
            exp = self.expected()
            ordered = bool(self.ga and self.ga.devices)
            self.cache["assignment"] = assign(self.perception, exp, self.profile, ordered=ordered, ignore_texts=self._known_texts())
        return self.cache["assignment"]

    # -- result factory -------------------------------------------------------------------
    def result(self, check_id: str, check_name: str, item: str, name: str, expected: str, found: str,
               verdict: Verdict, reason: Reason | None = None, conf: float = 0.0, detail: str | None = None,
               action: str | None = None, bbox_px=None) -> CheckResult:
        ev = Evidence(confidence=round(float(conf), 3))
        if bbox_px is not None:
            ev.bbox_norm = self.perception.norm_box(bbox_px)
        return CheckResult(check_id=check_id, item=item, check=check_name, name=name, expected=expected,
                           found=found, verdict=verdict, reason_code=reason, confidence=max(0.0, min(1.0, float(conf))),
                           detail=detail, action=action, evidence=ev)
