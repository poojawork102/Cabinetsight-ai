"""Layout check: do the devices stand where the drawing puts them? A poor fit is UNREADABLE, never FAIL (FR-23).

Compares positions of devices that were read by name, not pixels: a photo and a line drawing hardly share any."""
from __future__ import annotations

import numpy as np

from ..engine import assign as A
from ..engine.layout import fit_layout
from ..models.schemas import Reason, Verdict

MIN_DEVICES = 4


class AlignmentCheck:
    id, name, version, requires = "alignment", "Device layout", "2.0.0", ["ga"]

    def run(self, ctx):
        cn, nm, exp = self.name, "Devices stand where the drawing shows them", "Same layout as the drawing"
        if ctx.ga is None or not ctx.ga.devices:
            return [ctx.result(self.id, cn, "alignment", nm, exp, "No GA drawing provided",
                               Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE, detail="Upload the GA drawing to compare the layout.")]
        aspect = ctx.ga.raster.shape[1] / ctx.ga.raster.shape[0] if ctx.ga.raster is not None else 1.0
        asg, pts, ref, widths = ctx.assignment(), [], [], []
        for d in ctx.ga.devices:
            m = asg.matches[d.key]
            if (m.state == A.FOUND or (m.state == A.LOWCONF and m.sim >= 0.99)) and m.box is not None:
                x, y, w, h = d.bbox_norm
                pts.append((m.box.cx, m.box.cy))
                ref.append(((x + w / 2) * aspect, y + h / 2))
                widths.append(m.box.w)
        if len(pts) < MIN_DEVICES:
            return [ctx.result(self.id, cn, "alignment", nm, exp, f"Only {len(pts)} devices could be located", Verdict.UNREADABLE, Reason.NO_ALIGNMENT, 0.3,
                               f"At least {MIN_DEVICES} devices must be read by name to compare the layout.",
                               "Retake the photo: camera centred and perpendicular to the back plate, whole cabinet in frame, even light, no glare.")]
        fit = fit_layout(np.array(pts, float), np.array(ref, float), 0.45 * float(np.median(widths)))
        ctx.cache["registration"] = fit
        if fit.inliers >= MIN_DEVICES and fit.score >= ctx.profile.t_align:
            return [ctx.result(self.id, cn, "alignment", nm, exp, f"{fit.inliers} of {fit.total} devices in place", Verdict.PASS, None, fit.score,
                               "The devices read in the photo sit in the same arrangement as on the drawing.")]
        return [ctx.result(self.id, cn, "alignment", nm, exp, f"Only {fit.inliers} of {fit.total} devices fit the drawing", Verdict.UNREADABLE,
                           Reason.NO_ALIGNMENT, fit.score,
                           "The arrangement in the photo differs from the drawing. This alone is not counted as a fault: drawings are often not to scale.",
                           "Check that this is the right drawing and revision. If it is, compare the positions by eye.")]
