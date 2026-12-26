"""Run orchestration: validate -> parse -> perceive -> plug-ins -> verdict guard -> evidence -> persist -> report (FR-01..03, 35, 36, 60..64)."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from .. import config, db
from ..config import DATA_DIR, PROFILES, VERSION, get_profile
from ..cv.ocr_engine import get_engine
from ..models.schemas import CheckResult, InputRecord, InspectionRun, Reason, Verdict
from ..parsers.ga import parse_ga
from ..parsers.lists import map_row_to_check, parse_checklist, parse_label_list, parse_wire_list, read_table
from ..plugins.registry import Registry
from ..report import evidence as ev
from . import energy
from .context import InspectionContext
from .register import register
from .uploads import UploadError, check_pixels, sha256, validate

log = logging.getLogger("cabinetsight.runs")
_registry: Registry | None = None
_run_lock = threading.Lock()


def registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = Registry()
    return _registry


def run_dir(run_id: str) -> Path:
    return DATA_DIR / "runs" / run_id


def _new_run_dir() -> tuple[str, Path]:
    """IDs have 65,536 values per day: claim the folder exclusively so a repeat can never overwrite a stored run (FR-63)."""
    day = datetime.now(UTC).strftime("%y%m%d")
    for _ in range(1000):
        run_id = f"CS-{day}-{uuid.uuid4().hex[:4].upper()}"
        try:
            (run_dir(run_id) / "inputs").mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        if db.get_run(run_id) is None:
            return run_id, run_dir(run_id)
    raise RuntimeError("no free run ID left for today")


def model_hash(profile_name: str) -> str:
    eng = get_engine()
    eng.available  # noqa: B018 - triggers lazy init
    blob = json.dumps({"v": VERSION, "ocr": eng.version, "cv2": cv2.__version__, "plugins": registry().versions(),
                       "profile": profile_name, "thr": vars(PROFILES.get(profile_name, PROFILES["conservative"]))}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _decode(data: bytes, name: str) -> np.ndarray:
    check_pixels(data, name)
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise UploadError(f"{name}: image could not be decoded")
    return img


def _closeup_block(filename: str, wires: list[dict], labels: list[dict]) -> str:
    stem = Path(filename).stem.upper().replace(" ", "")
    cands = {w["ferrule"].upper().split("-")[0] for w in wires if w.get("ferrule")} | {lab["label"].upper() for lab in labels}
    for c in sorted(cands, key=len, reverse=True):
        if c and stem.startswith(c):
            return c
    return stem.split("_")[0].split("-")[0]


def _guard(results: list[CheckResult]) -> None:
    """FR-35/36 final guard: a FAIL without proof (bbox) is demoted to UNREADABLE; exactly one verdict per row."""
    for r in results:
        if r.verdict == Verdict.FAIL and not r.evidence.bbox_norm:
            r.verdict, r.reason_code = Verdict.UNREADABLE, r.reason_code or Reason.OCCLUDED
            r.detail = (r.detail or "") + " (No location evidence could be attached, so this is reported as UNREADABLE rather than FAIL.)"
            r.action = r.action or "Retake the photo so the item is clearly visible."


def create_run(files: dict[str, tuple[str, bytes]], closeups: list[tuple[str, bytes]] | None = None, project: str = "Control cabinet QC",
               checks: list[str] | None = None, profile: str = "conservative", t_ocr: float | None = None,
               parent: dict | None = None, mode: str = "CV Analysis", persist: bool = True,
               mappings: dict[str, dict] | None = None) -> dict:
    en_tracker = energy.Tracker()
    try:
        return _create_run(files, closeups, project, checks, profile, t_ocr, parent, mode, persist, mappings, en_tracker)
    except BaseException:
        en_tracker.stop()                   # never leave the sampler thread running after a failed run
        raise


def _create_run(files, closeups, project, checks, profile, t_ocr, parent, mode, persist, mappings, en_tracker) -> dict:
    t_total = time.perf_counter()
    closeups = closeups or []
    kinds = {}
    for role, (fn, data) in list(files.items()):
        kinds[role] = validate(role, fn or role, data)
    for fn, data in closeups:
        validate("closeup", fn, data)
    if "photo" not in files:
        raise UploadError("A cabinet photo is required")
    prof = get_profile(profile, t_ocr)
    reg = registry()
    run_id, rdir = _new_run_dir()
    inputs = []
    for role, (fn, data) in list(files.items()) + [("closeup", c) for c in closeups]:
        safe = f"{role}_{Path(fn or role).name}"
        (rdir / "inputs" / safe).write_bytes(data)
        inputs.append(InputRecord(role=role, filename=fn or role, sha256=sha256(data), bytes=len(data),
                                  uploaded_at=datetime.now(UTC).isoformat()))
    timings: dict = {}
    notes: list[str] = []

    t0 = time.perf_counter()
    photo = _decode(files["photo"][1], files["photo"][0])
    ga = checklist = None
    try:
        ga = parse_ga(files["ga"][1], files["ga"][0]) if "ga" in files else None
        mappings = mappings or {}
        pl = parse_label_list(files["label_list"][1], files["label_list"][0], mappings.get("label_list")) if "label_list" in files else None
        pw = parse_wire_list(files["wire_list"][1], files["wire_list"][0], mappings.get("wire_list")) if "wire_list" in files else None
        checklist = parse_checklist(files["checklist"][1], files["checklist"][0], mappings.get("checklist")) if "checklist" in files else None
    except UploadError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UploadError(f"Could not parse an input file: {exc}") from exc
    for kind, name, p in (("label_list", "label list", pl), ("wire_list", "wire list", pw), ("checklist", "checklist", checklist)):
        if p is not None:
            if p.mapping_source == "user":                     # remember a confirmed mapping for the next file with these headers
                from ..parsers import mapping as _map
                _map.save(kind, read_table(files[kind][1], files[kind][0]).headers, p.mapping)
                notes.append(f"The {name} column mapping was confirmed by the user and saved for reuse.")
            elif p.mapping_confidence < config.MAPPING_CONFIRM_THRESHOLD and p.mapping_source == "auto":
                notes.append(f"The {name} column mapping was not confirmed and is uncertain ({p.mapping_confidence:.0%}); mapped: {p.mapping}")
            notes += [f"{name}: {s}" for s in p.skipped]
    if ga is not None and ga.parse_confidence != "HIGH":
        notes.append(f"GA drawing parse confidence is {ga.parse_confidence} ({ga.source}); results depending on it are less certain")
    if ga is not None and (ga.unparsed or ga.other_text):
        items = ga.unparsed + ga.other_text
        notes.append(f"UNPARSED drawing text ({len(items)} item(s), not used for any check - review): " + "; ".join(items[:8]) + (" …" if len(items) > 8 else ""))
    timings["parse"] = round(time.perf_counter() - t0, 2)

    eng = get_engine()
    ctx = InspectionContext(photo=photo, profile=prof, ocr=eng, ga=ga, labels=pl.rows if pl else [], wires=pw.rows if pw else [],
                            has_label_list=pl is not None, has_wire_list=pw is not None)
    if not eng.available:
        notes.append("No OCR engine is available on this machine; text-dependent checks are reported UNREADABLE (not FAIL)")
    for fn, data in closeups:
        ctx.closeups[_closeup_block(fn, ctx.wires, ctx.labels)] = _decode(data, fn)

    t0 = time.perf_counter()
    with _run_lock:
        _ = ctx.perception
        timings["perceive"] = round(time.perf_counter() - t0, 2)
        t0 = time.perf_counter()
        entries = reg.select(checks)
        results = reg.run(entries, ctx)
        timings["checks"] = dict(ctx.cache.get("check_seconds", {}))
    timings["match"] = round(time.perf_counter() - t0, 2)

    # organiser checklist template: every row maps to a plug-in or is NOT_AUTOMATED (FR-16)
    if checklist:
        ran = {e.id for e in entries}
        for row in checklist.rows:
            target = map_row_to_check(row["item"], row["type"])
            if target is None or target not in ran:
                results.append(ctx.result(target or "checklist", "Checklist template", f"tmpl:{row['row']}", row["item"] or f"Row {row['row']}",
                                          "Per template", "No automated check for this row" if target is None else "Check not enabled in this run",
                                          Verdict.NOT_AUTOMATED, Reason.NOT_ENABLED, detail="Review manually."))
    _guard(results)

    t0 = time.perf_counter()
    for i, r in enumerate(results, start=1):
        r.row_no, r.result_id = i, f"r{i}"
        r.finalize()
    img = ctx.perception.image
    cv2.imwrite(str(rdir / "photo.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    ev.write_snippets(img, results, rdir / "evidence")
    for r in results:
        r.finalize()
    cv2.imwrite(str(rdir / "annotated.jpg"), ev.annotate(img, results), [cv2.IMWRITE_JPEG_QUALITY, 90])
    timings["evidence"] = timings["report"] = round(time.perf_counter() - t0, 2)

    q = ctx.perception.quality
    reg_res = ctx.cache.get("registration")
    now = datetime.now(UTC).isoformat()
    run = InspectionRun(
        run_id=run_id, parent_run_id=parent["run_id"] if parent else None, project=project, created_at=now, inputs=inputs,
        config_profile=prof.name, thresholds={k: v for k, v in vars(prof).items() if k not in ("extra", "name")},
        plugin_versions=reg.versions(), model_hash=model_hash(prof.name), timings=timings,
        checks_run=[e.id for e in entries], results=results, notes=notes, mode=mode,
        perception={"ocr_engine": eng.name, "ocr_version": eng.version, "texts": q.n_texts, "boxes": len(ctx.perception.boxes),
                    "sharpness": round(q.sharpness, 1), "brightness": round(q.brightness, 1), "glare": round(q.glare, 4),
                    "blurred": q.blurred, "quality_notes": q.notes, "coverage": ctx.assignment().coverage if ctx.ga or ctx.labels else None,
                    "rails": ga.rails if ga else None, "ga_parse": ga.parse_confidence if ga else None,
                    "ga_unparsed": ga.unparsed if ga else None,
                    "ga_other_text": ga.other_text if ga else None,
                    "photo_size": [img.shape[1], img.shape[0]]},
        alignment_score=round(reg_res.score, 3) if reg_res else None,
        timestamp=now, photo_file=files["photo"][0], drawing=files.get("ga", ("", b""))[0] or None,
        wire_list=files.get("wire_list", ("", b""))[0] or None, label_list=files.get("label_list", ("", b""))[0] or None,
        confidence_threshold=prof.t_ocr, parent_run=parent["run_id"] if parent else None,
        photo_url=f"/api/runs/{run_id}/photo")
    payload = json.loads(run.model_dump_json())
    payload["timings"]["total"] = round(time.perf_counter() - t_total, 2)      # on the payload: the model above holds a copy
    payload["energy"] = en_tracker.stop()
    if persist:
        persist_run(payload)
    return payload


def persist_run(payload: dict) -> None:
    """Insert once; runs are immutable afterwards (FR-63). Reports are generated at completion (FR-70)."""
    rdir = run_dir(payload["run_id"])
    db.insert_run(payload)
    (rdir / "run.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    try:
        from ..report.exporter import build_reports
        build_reports(payload, rdir)
    except Exception as exc:  # noqa: BLE001 - never lose a finished run because a report failed
        (rdir / "report_error.txt").write_text(repr(exc), encoding="utf-8")
        log.error("report failed", exc_info=exc, extra={"fields": {"run_id": payload["run_id"]}})
    counts: dict[str, int] = {}
    for r in payload["results"]:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    log.info("inspection saved", extra={"fields": {"run_id": payload["run_id"], "parent_run_id": payload.get("parent_run_id"),
                                                   "seconds": payload["timings"].get("total"), "verdicts": counts}})


# --------------------------------------------------------------------------- re-check
def recheck(parent: dict, photo: tuple[str, bytes], closeups: list[tuple[str, bytes]] | None = None) -> dict:
    """New photo -> child run linked to parent. Open items (FAIL/UNREADABLE) are re-evaluated; the rest carry forward (FR-60..62, 64)."""
    pdir = run_dir(parent["run_id"])
    files: dict[str, tuple[str, bytes]] = {"photo": photo}
    for inp in parent["inputs"]:
        if inp["role"] in ("ga", "wire_list", "label_list", "checklist"):
            files[inp["role"]] = (inp["filename"], (pdir / "inputs" / f"{inp['role']}_{Path(inp['filename']).name}").read_bytes())
    # register the new photo onto the parent's working photo so boxes and snippets are comparable
    notes = []
    parent_img = cv2.imread(str(pdir / "photo.jpg"))
    new_img = _decode(photo[1], photo[0])
    reg = register(new_img, parent_img) if parent_img is not None else None
    if reg is not None and reg.H is not None and reg.score >= 0.5 and reg.warped is not None:
        ok, buf = cv2.imencode(".jpg", reg.warped, [cv2.IMWRITE_JPEG_QUALITY, 95])
        files["photo"] = (photo[0], buf.tobytes())
        notes.append(f"New photo registered to the parent photo (score {reg.score:.0%}, {reg.method}).")
    else:
        notes.append("The new photo could not be registered to the parent photo; a full inspection was run (FR-64).")
    checks = parent.get("checks_run")
    child = create_run(files, closeups or [], parent["project"], checks, parent.get("config_profile", "conservative"), None, parent=parent,
                       mode="Re-check", persist=False)
    cdir = run_dir(child["run_id"])
    new_by_key = {(r["check_id"], r["item"]): r for r in child["results"]}
    merged: list[dict] = []
    shots: list[tuple[bytes | None, bytes | None]] = []                       # (now, before) picture of every row, whatever its number was

    def shot(folder: Path, r: dict) -> bytes | None:
        p = folder / "evidence" / f"{r['result_id']}.png"
        return p.read_bytes() if p.is_file() else None

    devices = [r for r in child["results"] if r["check_id"] == "ga_presence" and ":" not in r["item"] and r["item"] != "shortage"]
    open_n = closed_n = 0
    for pr in parent["results"]:
        nr = new_by_key.pop((pr["check_id"], pr["item"]), None)
        if pr["verdict"] == "NOT_AUTOMATED" and nr is not None and nr["verdict"] != "NOT_AUTOMATED":
            merged.append({**nr, "before_verdict": pr["verdict"]})              # e.g. the label of a device that was missing before
            shots.append((shot(cdir, nr), None))
            continue
        if pr["verdict"] not in ("FAIL", "UNREADABLE"):
            merged.append(dict(pr))
            shots.append((shot(pdir, pr), None))
            continue
        open_n += 1
        before = shot(pdir, pr)
        if nr is None and pr["item"] == "shortage":                            # no shortage can be shown any more
            nr = {**pr, "found": "All devices located", "verdict": "PASS"} if devices and all(d["verdict"] == "PASS" for d in devices) else {
                **pr, "verdict": "UNREADABLE", "reason_code": "OCCLUDED", "found": "Cannot confirm",
                "detail": "The new photo no longer proves that devices are missing, but not all of them could be located by name.",
                "action": "Take a close-up of the devices that are still unreadable."}
            now = before
        else:
            now = shot(cdir, nr) if nr else before
        row = dict(nr) if nr and nr["verdict"] != "NOT_AUTOMATED" else dict(pr)
        row["before_verdict"] = pr["verdict"]
        if row["verdict"] == "PASS" and pr["verdict"] == "FAIL":              # CLOSED means a real finding was fixed (FR-62)
            row["verdict"] = "CLOSED"
            row["detail"] = f"Closed on re-check: was {pr['verdict']} ({pr['found']}), now {row['found']}."
            row["suggestion"] = row["action"] = row["reason_code"] = None
            closed_n += 1
        elif row["verdict"] == "PASS":                                         # was only unreadable: now confirmed, nothing was wrong
            row["detail"] = f"Confirmed on re-check (was unreadable; now {row['found']})."
            row["suggestion"] = row["action"] = None
        merged.append(row)
        shots.append((now, before))
    for nr in new_by_key.values():                                             # faults that only the new photo shows
        if nr["verdict"] == "FAIL":
            merged.append(dict(nr))
            shots.append((shot(cdir, nr), None))
    for f in (cdir / "evidence").glob("*.png"):
        f.unlink()
    for i, (r, (now, before)) in enumerate(zip(merged, shots), start=1):
        r["result_id"] = f"r{i}"
        r["evidence"] = {**r["evidence"], "snippet_path": None, "before_snippet": None}
        for name, data, field in ((f"r{i}.png", now, "snippet_path"), (f"r{i}_before.png", before, "before_snippet")):
            if data:
                (cdir / "evidence" / name).write_bytes(data)
                r["evidence"][field] = f"evidence/{name}"
    for i, r in enumerate(merged, start=1):
        r["row_no"] = i
        r["id"] = r["result_id"]
        r["status"] = r["verdict"]
    child["results"] = merged
    child["notes"] = notes + child["notes"] + [f"Re-check: {open_n} open item(s) re-evaluated, {closed_n} closed."]
    child["mode"] = "Re-check"
    child["recheck_summary"] = {"reevaluated": open_n, "closed": closed_n, "still_open": open_n - closed_n,
                                "registered": bool(reg and reg.H is not None and reg.score >= 0.5)}
    # carried items must point at evidence copied into the child folder
    img = cv2.imread(str(cdir / "photo.jpg"))
    objs = [CheckResult.model_validate(r) for r in merged]
    for o, r in zip(objs, merged):
        o.finalize()
    cv2.imwrite(str(cdir / "annotated.jpg"), ev.annotate(img, objs), [cv2.IMWRITE_JPEG_QUALITY, 90])
    persist_run(child)
    return child
