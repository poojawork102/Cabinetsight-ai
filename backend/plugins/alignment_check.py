"""Alignment check: register the cabinet photo to the GA drawing. A poor registration is UNREADABLE, never FAIL."""
from __future__ import annotations

from ..engine.register import register
from ..models.schemas import Reason, Verdict


class AlignmentCheck:
    id, name, version, requires = "alignment", "Photo alignment", "1.0.0", ["ga"]

    def run(self, ctx):
        cn, nm = self.name, "Photo to GA registration"
        if ctx.ga is None or ctx.ga.raster is None:
            return [ctx.result(self.id, cn, "alignment", nm, "Cabinet layout aligned to GA", "No GA drawing provided",
                               Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE, detail="Upload the GA drawing to enable alignment.")]
        reg = register(ctx.perception.image, ctx.ga.raster)
        ctx.cache["registration"] = reg
        score = reg.score
        if score >= ctx.profile.t_align:
            return [ctx.result(self.id, cn, "alignment", nm, "Aligned", f"Alignment established · {score:.0%}", Verdict.PASS, None, score,
                               f"{reg.inliers} inlier matches ({reg.method}); alignment score {score:.0%}.")]
        return [ctx.result(self.id, cn, "alignment", nm, "Aligned", f"Partial/no alignment · {score:.0%}", Verdict.UNREADABLE,
                           Reason.NO_ALIGNMENT, score,
                           f"The photo could not be registered to the drawing (score {score:.0%}, needs {ctx.profile.t_align:.0%}). "
                           "This is not a fault in the cabinet - the photo angle or layout differs from the drawing.",
                           "Retake the photo: camera centred and perpendicular to the back plate, whole cabinet in frame, even light, no glare.")]
