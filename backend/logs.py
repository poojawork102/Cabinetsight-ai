"""One JSON object per log line on stderr, with a request ID, so `docker compose logs api` can be searched and summarised.

Never logged: request bodies, file names, project names, query strings. `python -m backend.latency` turns the lines into p50/p95/p99."""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

from .config import VERSION

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

# Seconds a request may take before it is logged as a warning (PRD NFR-05: 60 s inspection, 20 s re-check).
BUDGETS = {"POST /api/runs": 60.0, "POST /api/samples/{sample_id}/run": 60.0, "POST /api/runs/{run_id}/recheck": 20.0}
DEFAULT_BUDGET = 2.0


def new_request_id(offered: str | None) -> str:
    return offered if offered and _ID.match(offered) else uuid.uuid4().hex[:16]


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"), "level": record.levelname.lower(),
               "service": "cabinetsight", "version": VERSION, "logger": record.name, "message": record.getMessage(),
               "request_id": request_id.get(), **getattr(record, "fields", {})}
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup() -> None:
    """Called at start-up, after uvicorn configured its own loggers. CABINETSIGHT_LOG_LEVEL: debug | info | warning | error."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not isinstance(h.formatter, JsonFormatter)] + [handler]
    level = os.environ.get("CABINETSIGHT_LOG_LEVEL", "info").upper()
    logging.getLogger("cabinetsight").setLevel(level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO")
    logging.getLogger("uvicorn").handlers = []
    logging.getLogger("uvicorn").propagate = True
    logging.getLogger("uvicorn.access").disabled = True          # replaced by the request line in main.py
