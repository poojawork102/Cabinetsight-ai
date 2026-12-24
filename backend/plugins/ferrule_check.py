"""Ferrule check: ferrule marking at each wire end matches the wire list (FR-50..52).

Ferrule text is tiny in a full-cabinet photo, so a close-up per terminal block is used when supplied;
otherwise the main photo is read at higher zoom around small terminal boxes. Unreadable -> UNREADABLE + close-up request."""
from __future__ import annotations

import cv2

from ..cv.perception import find_device_boxes, sharpness_of
from ..engine.assign import _edit_is_confusable
from ..engine.textutil import clean, is_tag, sim
from ..models.schemas import Reason, Verdict


def _block(fid: str) -> str:
    return clean(fid).split("-")[0]


class FerruleCheck:
    id, name, version, requires = "ferrule", "Wire ferrules", "1.0.0", ["wires", "detections"]

    def _reads(self, ctx):
        """-> list of (text, conf, bbox_in_main_photo_or_None, source_block_or_None)."""
        if "ferrule_reads" in ctx.cache:
            return ctx.cache["ferrule_reads"]
        p = ctx.perception
        reads = [(clean(t.text), t.conf, t.bbox, None) for t in p.texts if is_tag(t.text)]
        eng = ctx.ocr
        if eng.available:
            wanted = [clean(w["ferrule"]) for w in ctx.wires if w.get("ferrule")]
            prof = ctx.profile

            def unresolved() -> list[str]:
                return [f for f in wanted if not any(sim(f, t) >= prof.t_match and c >= prof.t_ferrule for t, c, _b, _s in reads)]

            todo = unresolved()
            if todo:                                    # only sweep small boxes when the full-photo read left ferrules open
                from ..cv.perception import _iou
                cands = sorted(find_device_boxes(p.image, 0.0002, 0.003), key=lambda b: -b.w * b.h)
                chosen: list = []
                for b in cands:
                    if len(chosen) >= 14:
                        break
                    if not any(_iou(b, k) > 0.3 for k in chosen):
                        chosen.append(b)
                for b in chosen:
                    for t in eng.read_region(p.image, b.bbox, pad=4, min_height=96):
                        if is_tag(t.text):
                            reads.append((clean(t.text), t.conf, b.bbox, None))
                    if not unresolved():
                        break
            for blk, img in ctx.closeups.items():
                for t in eng.read_tiled(img):
                    if is_tag(t.text):
                        reads.append((clean(t.text), t.conf, None, blk))
        ctx.cache["ferrule_reads"] = reads
        return reads

    def run(self, ctx):
        cn = self.name
        if not ctx.has_wire_list:
            return [ctx.result(self.id, cn, "ferrules", "Wire ferrules vs wire list", "Ferrule IDs as in the wire list",
                               "No wire list provided", Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE,
                               detail="Upload the wire list (Excel/CSV) to enable the ferrule check.")]
        wires = [w for w in ctx.wires if w.get("ferrule")]
        if not wires:
            return [ctx.result(self.id, cn, "ferrules", "Wire ferrules vs wire list", "Ferrule IDs as in the wire list",
                               "Wire list has no ferrule column/values", Verdict.NOT_AUTOMATED, Reason.NO_REFERENCE,
                               detail="No ferrule IDs were found in the wire list.")]
        prof = ctx.profile
        reads = self._reads(ctx)
        ocr_ok = ctx.ocr.available
        out = []
        for w in wires:
            fid = clean(w["ferrule"])
            nm = f"Ferrule on {w['wire_id']} ({fid})"
            item = f"ferrule:{w['wire_id']}"
            blk = _block(fid)
            best = max(((sim(fid, t), c, bb, src, t) for t, c, bb, src in reads), key=lambda r: (r[0], r[1]), default=None)
            action_cu = f"Take a close-up of terminal block {blk} so the ferrule markings fill the frame, no glare."
            if not ocr_ok:
                out.append(ctx.result(self.id, cn, item, nm, fid, "Cannot read", Verdict.UNREADABLE, Reason.OCR_UNAVAILABLE, 0.0,
                                      "No OCR engine is available.", "Install an OCR engine and re-run."))
                continue
            if best and best[0] >= prof.t_match and best[1] >= prof.t_ferrule:
                s, c, bb, src, t = best
                out.append(ctx.result(self.id, cn, item, nm, fid, f"Ferrule: {t}", Verdict.PASS, None, min(c, s),
                                      f"Ferrule marking '{t}' read with {c:.0%} confidence" + (f" in the {src} close-up." if src else "."), None,
                                      bb if bb else None))
            elif best and best[0] >= prof.t_match:
                s, c, bb, src, t = best
                out.append(ctx.result(self.id, cn, item, nm, fid, f"Possibly: {t}", Verdict.UNREADABLE, Reason.LOW_OCR, c,
                                      f"Text close to {fid} was read at {c:.0%} (needs {prof.t_ferrule:.0%}).", action_cu, bb if bb else None))
            elif best and best[3] and best[0] >= 0.5 and best[1] >= max(prof.t_ferrule, 0.9) and not _edit_is_confusable(best[4], fid):
                s, c, bb, src, t = best
                out.append(ctx.result(self.id, cn, item, nm, fid, f"Read '{t}'", Verdict.FAIL, Reason.WRONG_FERRULE, c,
                                      f"The ferrule reads '{t}' ({c:.0%}) but the wire list says '{fid}'.",
                                      f"Replace the ferrule with one printed '{fid}', crimp it and keep the marking facing outward.", bb if bb else None))
            else:
                cu = ctx.closeups.get(blk)
                no_text_in_closeup = (cu is not None and sharpness_of(cv2.cvtColor(cu, cv2.COLOR_BGR2GRAY)) >= prof.min_sharpness
                                      and not any(src == blk and sim(fid, t) >= 0.5 for t, c, bb, src in reads))
                if no_text_in_closeup:
                    out.append(ctx.result(self.id, cn, item, nm, fid, "No ferrule", Verdict.FAIL, Reason.NO_FERRULE, 0.85,
                                          f"The sharp close-up of terminal block {blk} shows no marking resembling {fid}.",
                                          f"Strip 8 mm of insulation and crimp a printed ferrule '{fid}' on this wire end; marking facing outward.", None))
                else:
                    out.append(ctx.result(self.id, cn, item, nm, fid, "Cannot read", Verdict.UNREADABLE, Reason.LOW_OCR, 0.3,
                                          "Ferrule text is too small to read in the full-cabinet photo." if cu is None
                                          else "The close-up did not show a readable ferrule.", action_cu))
        return out
