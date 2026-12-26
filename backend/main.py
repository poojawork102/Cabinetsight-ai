"""CabinetSight FastAPI app: inspection API + static front end. Runs fully offline."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from . import db, logs
from .api.routes import router
from .config import ALLOWED_ORIGINS, DATA_DIR, VERSION
from .cv.ocr_engine import get_engine

log = logging.getLogger("cabinetsight.http")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logs.setup()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db.engine()
    eng = get_engine()                             # load the OCR model before accepting requests, so "healthy" means ready
    log.info("ready", extra={"fields": {"ocr_available": eng.available, "ocr_engine": eng.version}})
    yield


app = FastAPI(title="CabinetSight API", version=VERSION, lifespan=lifespan,
              description="Control-cabinet QC: photo + GA drawing + wire/label lists in, proof-carrying checklist out. Precision-first verdicts.")

app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=False,
                   allow_methods=["GET", "POST"], allow_headers=["*"])


def _cross_site(request: Request) -> JSONResponse | None:
    """There is no login, so any web page open in the user's browser could otherwise start inspections on localhost.
    Browsers always send Origin on such requests; curl and scripts send none and are unaffected."""
    origin = request.headers.get("origin")
    if request.method in ("GET", "HEAD", "OPTIONS") or not origin or origin in ALLOWED_ORIGINS:
        return None
    if urlsplit(origin).hostname == request.url.hostname:          # hostname only: nginx forwards Host without the port
        return None
    return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)


def _route(request: Request) -> str:
    """Route template (never the raw URL), so log fields stay few and hold no IDs."""
    path = getattr(request.scope.get("route"), "path", None)
    if not request.url.path.startswith("/api/"):
        return path or "ui"
    if not path:
        return "unmatched"
    return path if path.startswith("/api/") else "/api" + path       # newer FastAPI versions report it without the router prefix


def _failure(exc: Exception, rid: str) -> JSONResponse:
    if isinstance(exc, (OperationalError, PoolTimeout)):
        log.error("database unavailable", extra={"fields": {"error": type(exc).__name__}})
        return JSONResponse({"detail": "The database is not answering. Please try again in a moment."}, status_code=503, headers={"Retry-After": "10"})
    log.error("unhandled error", exc_info=exc)
    return JSONResponse({"detail": f"Something went wrong on the server (reference {rid})."}, status_code=500)


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = logs.new_request_id(request.headers.get("x-request-id"))
    token = logs.request_id.set(rid)
    t0 = time.perf_counter()
    try:
        try:
            resp = _cross_site(request) or await call_next(request)
        except Exception as exc:  # noqa: BLE001 - every failure becomes a logged, readable answer
            resp = _failure(exc, rid)
        sec, route = time.perf_counter() - t0, _route(request)
        health = route == "/api/health"                                # polled every 15 s; the first one also loads the OCR model
        slow = not health and sec > logs.BUDGETS.get(f"{request.method} {route}", logs.DEFAULT_BUDGET)
        log.log(logging.WARNING if slow or resp.status_code >= 500 else logging.DEBUG if health else logging.INFO, "request",
                extra={"fields": {"method": request.method, "route": route, "status": resp.status_code, "ms": round(sec * 1000, 1), "slow": slow}})
    finally:
        logs.request_id.reset(token)
    resp.headers["X-Request-ID"] = rid
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    return resp


app.include_router(router, prefix="/api")

ROOT_DIR = Path(__file__).resolve().parent.parent
DIST = ROOT_DIR / "frontend" / "dist"

if (DIST / "index.html").exists():
    # React + TypeScript build (npm --prefix frontend run build). Mounted last so /api keeps priority.
    app.mount("/", StaticFiles(directory=str(DIST), html=True), name="ui")
else:
    from fastapi.responses import HTMLResponse

    @app.get("/", include_in_schema=False)
    def ui_not_built():
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><title>CabinetSight</title>"
            "<body style='font:16px system-ui;max-width:640px;margin:12vh auto;padding:0 20px'>"
            "<h1>CabinetSight API is running</h1><p>The web UI has not been built yet. Run "
            "<code>npm --prefix frontend ci &amp;&amp; npm --prefix frontend run build</code> and reload, "
            "or use the Docker image (it builds the UI for you). API docs: <a href='/docs'>/docs</a>.</p>")
