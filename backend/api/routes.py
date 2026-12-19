"""REST API (PRD 9.1): /runs, /runs/{id}, /runs/{id}/recheck, reports, evidence, /checks, /health."""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .. import db
from ..config import DATA_DIR, MAX_UPLOAD_MB, ROOT, VERSION
from ..cv.ocr_engine import get_engine
from ..engine import runs as R
from ..engine.uploads import UploadError
from ..models.schemas import HealthResponse

router = APIRouter()
RUN_RE = re.compile(r"^CS-\d{6}-[A-F0-9]{4}$")
EV_RE = re.compile(r"^r\d{1,4}(_before)?$")
SAMPLES = ROOT / "assets" / "test-inputs"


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


@router.get("/checks")
def checks():
    return {"checks": R.registry().describe(), "profiles": ["conservative", "balanced"]}


@router.post("/runs")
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
):
    files = {}
    for role, f in (("photo", photo), ("ga", ga or reference), ("wire_list", wire_list), ("label_list", label_list), ("checklist", checklist)):
        r = _read(f)
        if r:
            files[role] = r
    cu = [c for c in (_read(f) for f in closeups) if c]
    try:
        return R.create_run(files, cu, project_name.strip() or "Control cabinet QC", [c for c in checks.split(",") if c.strip()] or None,
                            profile, confidence_threshold)
    except Exception as e:  # noqa: BLE001
        _fail(e)


@router.get("/runs")
def list_runs(limit: int = 100):
    return {"runs": db.list_runs(max(1, min(limit, 500)))}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    return _run_or_404(run_id)


@router.post("/runs/{run_id}/recheck")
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


@router.get("/samples")
def samples():
    return {"samples": _samples()}


@router.post("/samples/{sample_id}/run")
def run_sample(sample_id: str, checks: str = Form(""), profile: str = Form("conservative")):
    if sample_id not in _samples():
        raise HTTPException(404, "Unknown sample")
    d = SAMPLES / sample_id
    files = {"photo": (f"{sample_id}_photo.jpg", (d / f"{sample_id}_photo.jpg").read_bytes()),
             "ga": (f"{sample_id}_ga_drawing.pdf", (d / f"{sample_id}_ga_drawing.pdf").read_bytes()),
             "wire_list": (f"{sample_id}_wire_list.xlsx", (d / f"{sample_id}_wire_list.xlsx").read_bytes()),
             "label_list": (f"{sample_id}_label_list.xlsx", (d / f"{sample_id}_label_list.xlsx").read_bytes())}
    try:
        return R.create_run(files, [], f"Sample cabinet {sample_id}", [c for c in checks.split(",") if c.strip()] or None, profile, None)
    except Exception as e:  # noqa: BLE001
        _fail(e)
