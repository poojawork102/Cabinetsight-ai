"""Pydantic v2 data contract shared by API, plug-ins and UI (PRD section 9)."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Verdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNREADABLE = "UNREADABLE"
    CLOSED = "CLOSED"
    NOT_AUTOMATED = "NOT_AUTOMATED"


class Reason(str, Enum):
    MISSING = "MISSING"
    ORDER_SWAP = "ORDER_SWAP"
    WRONG_LABEL = "WRONG_LABEL"
    NO_LABEL = "NO_LABEL"
    NO_FERRULE = "NO_FERRULE"
    WRONG_FERRULE = "WRONG_FERRULE"
    WRONG_COLOUR = "WRONG_COLOUR"
    EXTRA = "EXTRA"
    OCCLUDED = "OCCLUDED"
    LOW_OCR = "LOW_OCR"
    OUT_OF_FRAME = "OUT_OF_FRAME"
    BLUR = "BLUR"
    NO_ALIGNMENT = "NO_ALIGNMENT"
    NO_REFERENCE = "NO_REFERENCE"
    OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
    CHECK_ERROR = "CHECK_ERROR"
    UNPARSED = "UNPARSED"
    NOT_ENABLED = "NOT_ENABLED"
    DEPENDENCY = "DEPENDENCY"


class Evidence(BaseModel):
    bbox_norm: Optional[list[float]] = Field(default=None, description="[x,y,w,h] as 0..1 fractions of the photo")
    snippet_path: Optional[str] = None
    confidence: float = 0.0
    before_snippet: Optional[str] = None


class CheckResult(BaseModel):
    result_id: str = ""
    row_no: int = 0
    check_id: str
    item: str
    check: str = Field(description="Human check name shown in the UI")
    name: str
    expected: str
    found: str
    verdict: Verdict
    reason_code: Optional[Reason] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    detail: Optional[str] = None
    action: Optional[str] = Field(default=None, description="Recapture / fix instruction")
    evidence: Evidence = Field(default_factory=Evidence)
    before_verdict: Optional[Verdict] = None
    # --- convenience fields consumed by the existing UI ---
    id: str = ""
    status: Verdict = Verdict.UNREADABLE
    box: Optional[list[float]] = Field(default=None, description="[x,y,w,h] percentages")
    suggestion: Optional[str] = None

    def finalize(self) -> "CheckResult":
        self.status = self.verdict
        self.id = self.result_id
        bb = self.evidence.bbox_norm
        self.box = [round(v * 100, 2) for v in bb] if bb else None
        self.suggestion = self.action
        return self


class InputRecord(BaseModel):
    role: str
    filename: str
    sha256: str
    bytes: int
    uploaded_at: str = ""


class InspectionRun(BaseModel):
    run_id: str
    parent_run_id: Optional[str] = None
    project: str
    created_at: str
    created_by: str = "local"
    inputs: list[InputRecord] = []
    config_profile: str = "conservative"
    thresholds: dict = {}
    plugin_versions: dict = {}
    model_hash: str = ""
    timings: dict = {}
    checks_run: list[str] = []
    results: list[CheckResult] = []
    notes: list[str] = []
    perception: dict = {}
    energy: dict = {}
    mode: str = "CV Analysis"
    alignment_score: Optional[float] = None
    # --- convenience mirrors for the UI ---
    timestamp: str = ""
    photo_file: str = ""
    drawing: Optional[str] = None
    wire_list: Optional[str] = None
    label_list: Optional[str] = None
    confidence_threshold: float = 0.8
    parent_run: Optional[str] = None
    photo_url: Optional[str] = None


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    ocr_engine: Optional[str] = None
    model_hash: str = ""


class RunSummary(BaseModel):
    run_id: str
    parent_run_id: Optional[str] = None
    project: str
    created_at: str
    counts: dict[str, int] = {}
    total: int = 0


class RunList(BaseModel):
    runs: list[RunSummary]
    total: int = Field(default=0, description="All stored runs, not just this page")
    next_cursor: Optional[str] = Field(default=None, description="Pass as `before` to get the next page; null on the last page")


class CheckInfo(BaseModel):
    id: str
    ui_key: str
    name: str
    version: str
    requires: list[str] = []
    enabled: bool


class ChecksResponse(BaseModel):
    checks: list[CheckInfo]
    profiles: list[str]


class SamplesResponse(BaseModel):
    samples: list[str]


class MappingField(BaseModel):
    name: str
    required: bool
    header: Optional[str] = None


class MappingPreview(BaseModel):
    kind: str
    headers: list[str]
    source: str
    confidence: float
    needs_confirmation: bool
    fields: list[MappingField]
    sample: list[list[str]]
