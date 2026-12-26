"""CabinetSight FastAPI app: inspection API + static front end. Runs fully offline."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .api.routes import router
from .config import ALLOWED_ORIGINS, DATA_DIR, VERSION


@asynccontextmanager
async def lifespan(app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db.engine()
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


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = _cross_site(request) or await call_next(request)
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
