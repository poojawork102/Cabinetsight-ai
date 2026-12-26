"""GA check: every device on the drawing exists, in the right order on its rail (FR-31, FR-32)."""
from __future__ import annotations

from ..engine import assign as A
from ..models.schemas import Reason, Verdict

SHORTAGE = "shortage"            # item key of the row that says "at least N of these are missing"
ACTION_CLOSEUP = "Take a close-up of {where}, filling at least 70% of the frame, with no glare on the label."


class GACheck:
    id, name, version, requires = "ga_presence", "Device presence", "1.0.0", ["ga", "detections"]

    def run(self, ctx):
        ga = ctx.ga
        cn = self.name
        if ga is None:
            return [ctx.result(self.id, cn, "ga", "Device presence vs GA drawing", "Devices as drawn on the GA",
                               "No GA drawing provided", Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE,
                               detail="Upload the GA drawing (PDF) to enable the device-presence and order checks.")]
        out = []
        if not ga.devices:
            return [ctx.result(self.id, cn, "ga", "Device presence vs GA drawing", "Devices as drawn on the GA",
                               "No device tags could be read from the drawing", Verdict.UNREADABLE, Reason.UNPARSED,
                               detail="Unparsed drawing text: " + (", ".join(ga.unparsed[:12]) or "none"),
                               action="Upload a GA drawing with a text layer, or one with clearer device tags.")]
        asg = ctx.assignment()
        prof = ctx.profile
        for d in ga.devices:
            m = asg.matches[d.key]
            nm = f"{d.tag} ({d.kind})" if d.kind != "device" else d.tag
            box = m.region if m.state == A.MISSING and m.region else (m.box.bbox if m.box else (m.det.bbox if m.det else m.region))
            where = f"the {d.kind} {d.tag}" if d.kind != "device" else f"device {d.tag}"
            exp = "Installed"
            if m.state == A.FOUND:
                out.append(ctx.result(self.id, cn, d.key, nm, exp, f"Found: {m.read}", Verdict.PASS, None,
                                      min(m.conf, m.sim), f"Tag {d.tag} read on the cabinet with {m.conf:.0%} confidence.", None, box))
            elif m.state == A.LOWCONF:
                out.append(ctx.result(self.id, cn, d.key, nm, exp, f"Possibly: {m.read}", Verdict.UNREADABLE, Reason.LOW_OCR,
                                      m.conf, f"Text close to {d.tag} was read but only at {m.conf:.0%} (needs {prof.t_ocr:.0%}).",
                                      ACTION_CLOSEUP.format(where=where), box))
            elif m.state in (A.SLOT_WRONG, A.SLOT_FLAT):
                out.append(ctx.result(self.id, cn, d.key, nm, exp, "Present (label differs - see label check)", Verdict.PASS, None,
                                      0.85, f"A device occupies the slot of {d.tag} on its rail; its label is checked separately.", None, box))
            elif m.state == A.MISSING:
                conf = round(min(0.99, 0.6 + 0.4 * asg.coverage), 3)
                out.append(ctx.result(self.id, cn, d.key, nm, exp, "Missing", Verdict.FAIL, Reason.MISSING, conf,
                                      f"{d.tag} is on the GA drawing but not in the photo: {asg.coverage:.0%} of the drawing's other "
                                      f"devices were read clearly, the photo is sharp and nothing unexplained sits in its place.",
                                      f"Install {d.tag} at the position shown on the GA drawing, secure it on the DIN rail and wire it per "
                                      f"the wire list; then re-photograph for the re-check.", box))
            else:
                reason = Reason(m.why) if m.why in Reason.__members__ else Reason.LOW_OCR
                act = {
                    "OCR_UNAVAILABLE": "Text recognition is not available on this machine; install the OCR engine and re-run.",
                    "BLUR": "Retake the photo sharper: hold the phone still, parallel to the back plate, with even light.",
                    "OUT_OF_FRAME": "Retake the photo with the whole cabinet in frame, door fully open, phone parallel to the back plate.",
                }.get(m.why) or ACTION_CLOSEUP.format(where="the area where " + d.tag + " should be")
                det = m.note or {"BLUR": "The photo is too blurred to decide.",
                                 "OUT_OF_FRAME": f"Only {asg.coverage:.0%} of the drawing's devices could be read - not enough to prove this one is absent.",
                                 "OCR_UNAVAILABLE": "No OCR engine is available."}.get(m.why, f"Evidence for {d.tag} is not strong enough to call it.")
                out.append(ctx.result(self.id, cn, d.key, nm, exp, "Cannot confirm", Verdict.UNREADABLE, reason, 0.3, det, act, box))
        if asg.shortage:
            names, n = [m.exp.tag for m in asg.shortage_among], asg.shortage
            rs = [m.region for m in asg.shortage_among if m.region is not None]
            box = (min(r[0] for r in rs), min(r[1] for r in rs), max(r[0] + r[2] for r in rs) - min(r[0] for r in rs),
                   max(r[1] + r[3] for r in rs) - min(r[1] for r in rs)) if rs else None
            total, unread = len(ga.devices), len(names) - n
            what = f"{names[0]} is missing" if len(names) == n == 1 else (f"{', '.join(names)} are missing" if len(names) == n else f"At least {n} missing")
            out.append(ctx.result(self.id, cn, SHORTAGE, "Missing devices", f"{total} devices", what, Verdict.FAIL, Reason.MISSING, 0.9,
                                  f"{', '.join(names)} are not accounted for, and the photo shows only {unread} device{'' if unread == 1 else 's'} whose label cannot be read. "
                                  f"So at least {n} of these {len(names)} {'is' if n == 1 else 'are'} not installed." if unread else
                                  f"{', '.join(names)}: on the drawing, but no device in the photo is left that could be {'it' if n == 1 else 'them'}.",
                                  "Compare the cabinet with the drawing and install what is missing, or take a close-up of the unread device so it can be named.", box))
        for o in asg.orders:
            item = f"order:rail-{o.rail + 1}"
            nm = f"Device order on rail {o.rail + 1}"
            ex = " → ".join(o.expected)
            unread = [k for k in o.expected if k not in o.found and asg.matches[k].state not in (A.MISSING, A.SLOT_WRONG, A.SLOT_FLAT)]
            if o.ok and unread:                              # PASS needs positive evidence for the whole rail
                out.append(ctx.result(self.id, cn, item, nm, ex, " → ".join(o.found), Verdict.UNREADABLE, Reason.LOW_OCR, 0.5,
                                      f"The devices that could be read are in the drawn order, but {', '.join(unread)} could not be placed.",
                                      f"Take a close-up of rail {o.rail + 1} with every label readable.", o.bbox))
            elif o.ok:
                out.append(ctx.result(self.id, cn, item, nm, ex, " → ".join(o.found), Verdict.PASS, None, 0.9,
                                      "All devices read on this rail are in the drawn order.", None, o.bbox))
            else:
                f = f"{o.swapped[0]} ↔ {o.swapped[1]} swapped" if o.swapped else f"Out of order: {', '.join(o.moved)}"
                out.append(ctx.result(self.id, cn, item, nm, ex, f, Verdict.FAIL, Reason.ORDER_SWAP, 0.9,
                                      f"On rail {o.rail + 1} the devices read as {' → '.join(o.found)}; the drawing has {ex}.",
                                      (f"De-energise the panel and swap {o.swapped[0]} and {o.swapped[1]} to match the GA order; re-land the wires per the wire list."
                                       if o.swapped else f"De-energise the panel and reposition {', '.join(o.moved)} to match the GA order; re-land the wires per the wire list."),
                                      o.bbox))
        for e in asg.extras:
            out.append(ctx.result(self.id, cn, f"extra:{e.text}", f"Unexpected device {e.text}", "Not on drawing", f"Found: {e.text}",
                                  Verdict.FAIL, Reason.EXTRA, e.conf, f"'{e.text}' is read clearly where the drawing shows no device.",
                                  f"Check the GA revision. If {e.text} is not intended, remove it; otherwise update the drawing.", e.box.bbox))
        if ga.unparsed:
            out.append(ctx.result(self.id, cn, "unparsed", "Drawing text not understood", "Device tags", "Unparsed: " + ", ".join(ga.unparsed[:8]),
                                  Verdict.UNREADABLE, Reason.UNPARSED, 0.0, "Text inside drawing boxes did not match the tag pattern and was not guessed.",
                                  "Review these drawing items manually or fix the tag pattern."))
        return out
