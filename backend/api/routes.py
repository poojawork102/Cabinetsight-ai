"""REST API (PRD 9.1): /runs, /runs/{id}, /runs/{id}/recheck, reports, evidence, /checks, /health."""
from __future__ import annotations

import json
import re
import threading

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from .. import db
from ..config import MAX_PENDING_RUNS, MAX_UPLOAD_MB, ROOT, VERSION
from ..cv.ocr_engine import get_engine
from ..engine import runs as R
from ..engine.uploads import UploadError
from ..models.schemas import ChecksResponse, HealthResponse, InspectionRun, MappingPreview, RunList, SamplesResponse
from ..parsers import mapping

router = APIRouter()
RUN_RE = re.compile(r"^CS-\d{6}-[A-F0-9]{4}$")
EV_RE = re.compile(r"^r\d{1,4}(_before)?$")
SAMPLES = ROOT / "assets" / "test-inputs"


_slots = threading.BoundedSemaphore(MAX_PENDING_RUNS)


def analysis_slot():
    """Bounds the queue in front of the single CPU-bound analysis. Per process: the app runs as one uvicorn worker."""
    slots = _slots
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Other inspections are still running. Please try again in about 20 seconds.", headers={"Retry-After": "20"})
    try:
        yield
    finally:
        slots.release()


def _read(f: UploadFile | None) -> tuple[str, bytes] | None:
    if f is None or not f.filename:
        return None
    data = f.file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"{f.filename}: larger than the {MAX_UPLOAD_MB} MB limit")
    return f.filename, data


def _run_or_404(run_id: str) -> dict:
    if not RUN_RE.match(run_id):
        raise HTTPException(404, "Unknown run")
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Unknown run")
    return run


def _fail(e: Exception):
    if isinstance(e, UploadError):
        raise HTTPException(400, str(e))
    raise e


@router.get("/health", response_model=HealthResponse)
def health():
    eng = get_engine()
    return HealthResponse(version=VERSION, ocr_engine=eng.version if eng.available else None, model_hash=R.model_hash("conservative"))


@router.get("/checks", response_model=ChecksResponse)
def checks():
    return {"checks": R.registry().describe(), "profiles": ["conservative", "balanced"]}


@router.post("/runs", response_model=InspectionRun, dependencies=[Depends(analysis_slot)])
def create_run(
    photo: UploadFile = File(..., description="Cabinet photo (JPG/PNG)"),
    ga: UploadFile | None = File(None, description="GA drawing (PDF)"),
    reference: UploadFile | None = File(None, description="Alias of ga"),
    wire_list: UploadFile | None = File(None),
    label_list: UploadFile | None = File(None),
    checklist: UploadFile | None = File(None, description="Organiser QC checklist template (xlsx)"),
    closeups: list[UploadFile] = File(default=[], description="Close-ups, file name starts with the terminal block id, e.g. X3_closeup.jpg"),
    project_name: str = Form("Control cabinet QC"),
    checks: str = Form(""),
    profile: str = Form("conservative"),
    confidence_threshold: float | None = Form(None),
    mapping_label_list: str = Form(""),
    mapping_wire_list: str = Form(""),
    mapping_checklist: str = Form(""),
):
    files = {}
    for role, f in (("photo", photo), ("ga", ga or reference), ("wire_list", wire_list), ("label_list", label_list), ("checklist", checklist)):
        r = _read(f)
        if r:
            files[role] = r
    cu = [c for c in (_read(f) for f in closeups) if c]
    try:
        maps = {k: json.loads(v) for k, v in (("label_list", mapping_label_list), ("wire_list", mapping_wire_list), ("checklist", mapping_checklist)) if v.strip()}
    except ValueError:
        raise HTTPException(400, "Column mapping must be a JSON object of field -> column header") from None
    try:
        return R.create_run(files, cu, project_name.strip() or "Control cabinet QC", [c for c in checks.split(",") if c.strip()] or None,
                            profile, confidence_threshold, mappings=maps or None)
    except Exception as e:  # noqa: BLE001
        _fail(e)


@router.post("/lists/preview", response_model=MappingPreview)
def preview_list(kind: str = Form(...), file: UploadFile = File(...)):
    """Auto-mapped columns for a wire/label/checklist file so the UI can ask the user to confirm a weak mapping (FR-15)."""
    r = _read(file)
    if not r:
        raise HTTPException(400, "A file is required")
    try:
        from ..engine.uploads import validate
        validate(kind, r[0], r[1])
        return mapping.preview(kind, r[1], r[0])
    except Exception as e:  # noqa: BLE001
        _fail(e)


@router.get("/runs", response_model=RunList)
def list_runs(limit: int = Query(100, ge=1, le=500), before: str | None = Query(None, description="next_cursor of the previous page")):
    if before is not None and not RUN_RE.match(before):
        raise HTTPException(400, "Invalid cursor")
    try:
        return db.list_runs(limit, before)
    except KeyError:
        raise HTTPException(400, "Invalid cursor") from None


@router.get("/runs/{run_id}", response_model=InspectionRun)
def get_run(run_id: str):
    return _run_or_404(run_id)


@router.post("/runs/{run_id}/recheck", response_model=InspectionRun, dependencies=[Depends(analysis_slot)])
def recheck(run_id: str, photo: UploadFile = File(...), closeups: list[UploadFile] = File(default=[])):
    parent = _run_or_404(run_id)
    p = _read(photo)
    if not p:
        raise HTTPException(400, "A new photo is required")
    cu = [c for c in (_read(f) for f in closeups) if c]
    try:
        return R.recheck(parent, p, cu)
    except Exception as e:  # noqa: BLE001
        _fail(e)


def _file(run_id: str, rel: str, media: str, name: str | None = None):
    _run_or_404(run_id)
    p = (R.run_dir(run_id) / rel).resolve()
    if not str(p).startswith(str(R.run_dir(run_id).resolve())) or not p.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type=media, filename=name, headers={"Cache-Control": "private, max-age=3600"} if not name else None)


@router.get("/runs/{run_id}/report.xlsx")
def report_xlsx(run_id: str):
    return _file(run_id, "report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{run_id}-checklist.xlsx")


@router.get("/runs/{run_id}/report.pdf")
def report_pdf(run_id: str):
    return _file(run_id, "report.pdf", "application/pdf", f"{run_id}-report.pdf")


@router.get("/runs/{run_id}/photo")
def photo(run_id: str):
    return _file(run_id, "photo.jpg", "image/jpeg")


@router.get("/runs/{run_id}/annotated")
def annotated(run_id: str):
    return _file(run_id, "annotated.jpg", "image/jpeg")


@router.get("/runs/{run_id}/evidence/{name}.png")
def evidence(run_id: str, name: str):
    if not EV_RE.match(name):
        raise HTTPException(404, "Not found")
    return _file(run_id, f"evidence/{name}.png", "image/png")


# ---- bundled sample cabinets so a reviewer can try the engine without any files -----------------
def _samples():
    out = []
    for d in sorted(SAMPLES.glob("set*")):
        if (d / f"{d.name}_photo.jpg").exists():
            out.append(d.name)
    return out


@router.get("/samples", response_model=SamplesResponse)
def samples():
    return {"samples": _samples()}


@router.post("/samples/{sample_id}/run", response_model=InspectionRun, dependencies=[Depends(analysis_slot)])
def run_sample(sample_id: str, checks: str = Form(""), profile: str = Form("conservative")):
    if sample_id not in _samples():
        raise HTTPException(404, "Unknown sample")
    d = SAMPLES / sample_id
    files = {"photo": (f"{sample_id}_photo.jpg", (d / f"{sample_id}_photo.jpg").read_bytes()),
             "ga": (f"{sample_id}_ga_drawing.pdf", (d / f"{sample_id}_ga_drawing.pdf").read_bytes()),
             "wire_list": (f"{sample_id}_wire_list.xlsx", (d / f"{sample_id}_wire_list.xlsx").read_bytes()),
             "label_list": (f"{sample_id}_label_list.xlsx", (d / f"{sample_id}_label_list.xlsx").read_bytes())}
    try:
        return R.create_run(files, [], "Sample cabinet with planted faults" if sample_id == "set0" else f"Sample cabinet {sample_id}", [c for c in checks.split(",") if c.strip()] or None, profile, None)
    except Exception as e:  # noqa: BLE001
        _fail(e)
