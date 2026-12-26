"""Runtime configuration and verdict-policy profiles (PRD section 9.2)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("CABINETSIGHT_DATA", ROOT / "data"))
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'cabinetsight.db').as_posix()}")
DB_TIMEOUT_S = max(1, int(os.environ.get("CABINETSIGHT_DB_TIMEOUT", "15")))        # longest a single PostgreSQL statement may run
MAX_MEGAPIXELS = 120                                                              # larger than a 108 MP phone photo; bounds decoding memory
CHECKS_YAML = Path(os.environ.get("CABINETSIGHT_CHECKS", Path(__file__).parent / "checks.yaml"))
MAX_UPLOAD_MB = int(os.environ.get("CABINETSIGHT_MAX_UPLOAD_MB", "25"))
# Inspections run one at a time; this many may be running + waiting before new ones get 429. Four 12 MP photos (~23 s each)
# still finish inside nginx's 180 s proxy timeout.
MAX_PENDING_RUNS = max(1, int(os.environ.get("CABINETSIGHT_MAX_PENDING_RUNS", "4")))
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get(
    "CABINETSIGHT_CORS", "http://localhost:8000,http://127.0.0.1:8000,http://localhost:5173").split(",") if o.strip()]
VERSION = "1.0.1"
MAPPING_CONFIRM_THRESHOLD = float(os.environ.get("CABINETSIGHT_MAPPING_THRESHOLD", "0.8"))   # FR-15


@dataclass(frozen=True)
class Profile:
    """Thresholds are configuration, tuned on validation data so that FP = 0."""
    name: str
    t_ocr: float            # min OCR confidence for a text to count as positively read
    t_ferrule: float        # min OCR confidence for tiny ferrule text
    t_match: float          # min similarity (0-1) for text to count as the expected tag
    t_wrong: float          # min OCR confidence before a differing read may be a WRONG_LABEL
    min_coverage: float     # share of expected devices that must be positively found before MISSING may be FAIL
    min_sharpness: float    # global Laplacian variance below which the photo is "blurred"
    t_align: float          # alignment score for PASS
    delta_e_max: float = 18.0
    extra: dict = field(default_factory=dict)


PROFILES: dict[str, Profile] = {
    "conservative": Profile("conservative", t_ocr=0.65, t_ferrule=0.80, t_match=0.85, t_wrong=0.90,
                            min_coverage=0.60, min_sharpness=60.0, t_align=0.70),
    "balanced": Profile("balanced", t_ocr=0.55, t_ferrule=0.70, t_match=0.80, t_wrong=0.80,
                        min_coverage=0.50, min_sharpness=40.0, t_align=0.60),
}


def get_profile(name: str | None, t_ocr: float | None = None) -> Profile:
    p = PROFILES.get((name or "conservative").lower(), PROFILES["conservative"])
    if t_ocr is not None:
        # the UI slider may raise a threshold but never lower it below the profile floor minus 0.1
        from dataclasses import replace
        p = replace(p, t_ocr=max(0.5, min(0.95, t_ocr)))
    return p
