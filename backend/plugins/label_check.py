"""Label check: the printed device label matches the label list (FR-33)."""
from __future__ import annotations

from ..engine import assign as A
from ..models.schemas import Reason, Verdict


class LabelCheck:
    id, name, version, requires = "label", "Device labels", "1.0.0", ["labels", "detections"]

    def run(self, ctx):
        cn = self.name
        if not ctx.has_label_list or not ctx.labels:
            return [ctx.result(self.id, cn, "labels", "Device labels vs label list", "Labels as in the label list",
                               "No label list provided", Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE,
                               detail="Upload the label list (Excel/CSV) to enable the label check.")]
        asg = ctx.assignment()
        prof = ctx.profile
        out = []
        ga_keys = {d.tag: d.key for d in ctx.ga.devices} if ctx.ga else {}
        for lab in ctx.labels:
            tag = lab["label"].upper().replace(" ", "")
            key = ga_keys.get(tag, f"L:{tag}")
            m = asg.matches.get(key)
            nm = f"{lab['device']} label"
            item = f"label:{tag}"
            if m is None:
                continue
            box = (m.box.bbox if m.box else (m.det.bbox if m.det else m.region))
            if m.state == A.FOUND:
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], m.read, Verdict.PASS, None, min(m.conf, m.sim),
                                      f"Label '{m.read}' read with {m.conf:.0%} confidence.", None, box))
            elif m.state == A.LOWCONF:
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], f"Possibly: {m.read}", Verdict.UNREADABLE, Reason.LOW_OCR, m.conf,
                                      f"Read '{m.read}' at {m.conf:.0%}; needs {prof.t_ocr:.0%} to confirm.",
                                      f"Retake a close-up of the {lab['device']} label without glare, filling 70% of the frame.", box))
            elif m.state == A.SLOT_WRONG:
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], f"Read '{m.read}'", Verdict.FAIL, Reason.WRONG_LABEL, m.conf,
                                      f"The device in the position of {lab['label']} carries the label '{m.read}' (read at {m.conf:.0%}).",
                                      f"Remove the incorrect label and apply '{lab['label']}' with the approved label printer; keep it flat and facing the camera.", box))
            elif m.state == A.SLOT_FLAT:
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], "No label", Verdict.FAIL, Reason.NO_LABEL, 0.85,
                                      f"The device in the position of {lab['label']} is clearly visible and sharp but carries no label.",
                                      f"Print and apply label '{lab['label']}' (high-contrast tape) to the device, then re-photograph.", box))
            elif m.state == A.MISSING and not ctx.ga:
                conf = round(min(0.99, 0.6 + 0.4 * asg.coverage), 3)
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], "No label found", Verdict.FAIL, Reason.NO_LABEL, conf,
                                      f"Label '{lab['label']}' was not found: {asg.coverage:.0%} of the other expected labels were read clearly and the photo is sharp.",
                                      f"Print and apply label '{lab['label']}' to its device, then re-photograph.", box))
            elif m.state == A.MISSING:
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], "Device missing", Verdict.NOT_AUTOMATED, Reason.DEPENDENCY, 0.0,
                                      "The device itself is missing (see the device-presence check); its label cannot be evaluated."))
            else:
                reason = Reason(m.why) if m.why in Reason.__members__ else Reason.LOW_OCR
                out.append(ctx.result(self.id, cn, item, nm, lab["label"], "Label unclear", Verdict.UNREADABLE, reason, 0.3,
                                      m.note or "The label could not be read well enough to confirm or reject it.",
                                      {"BLUR": "Retake the photo sharper with even light.",
                                       "OUT_OF_FRAME": "Retake the photo with the whole cabinet in frame.",
                                       "OCR_UNAVAILABLE": "Text recognition is not available on this machine."}.get(
                                          m.why, f"Take a close-up of the {lab['device']} label, filling 70% of the frame, no glare."), box))
        return out
