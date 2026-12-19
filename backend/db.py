"""Run history. Insert-only: a run row is never updated (FR-63). SQLite by default, PostgreSQL via DATABASE_URL."""
from __future__ import annotations

import json
import threading

from sqlalchemy import Column, MetaData, String, Table, Text, create_engine, select

from .config import DATA_DIR, DATABASE_URL

_meta = MetaData()
runs = Table("runs", _meta,
             Column("run_id", String(40), primary_key=True),
             Column("parent_run_id", String(40), index=True),
             Column("project", String(200)),
             Column("created_at", String(40), index=True),
             Column("payload", Text, nullable=False))

_engine = None
_lock = threading.Lock()


def engine():
    global _engine
    with _lock:
        if _engine is None:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            kw = {"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {"pool_pre_ping": True}
            _engine = create_engine(DATABASE_URL, **kw)
            _meta.create_all(_engine)
        return _engine


def reset_engine():
    global _engine
    with _lock:
        _engine = None


def insert_run(run: dict) -> None:
    with engine().begin() as c:
        c.execute(runs.insert().values(run_id=run["run_id"], parent_run_id=run.get("parent_run_id"), project=run["project"],
                                       created_at=run["created_at"], payload=json.dumps(run)))


def get_run(run_id: str) -> dict | None:
    with engine().connect() as c:
        row = c.execute(select(runs.c.payload).where(runs.c.run_id == run_id)).first()
    return json.loads(row[0]) if row else None


def list_runs(limit: int = 100) -> list[dict]:
    with engine().connect() as c:
        rows = c.execute(select(runs.c.payload).order_by(runs.c.created_at.desc()).limit(limit)).all()
    out = []
    for (p,) in rows:
        r = json.loads(p)
        counts: dict[str, int] = {}
        for x in r["results"]:
            counts[x["verdict"]] = counts.get(x["verdict"], 0) + 1
        out.append({"run_id": r["run_id"], "parent_run_id": r.get("parent_run_id"), "project": r["project"], "created_at": r["created_at"],
                    "photo_file": r.get("photo_file"), "mode": r.get("mode"), "counts": counts, "total": len(r["results"])})
    return out
