"""Dump the FastAPI OpenAPI schema; the front end generates its TypeScript types from it (NFR-15).

    python scripts/export_openapi.py frontend/openapi.json
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CABINETSIGHT_DATA", tempfile.mkdtemp(prefix="cs-openapi-"))

from backend.main import app  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "frontend" / "openapi.json")
out.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"wrote {out}")
