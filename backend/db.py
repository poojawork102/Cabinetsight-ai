"""Run history. Insert-only: a run row is never updated (FR-63). SQLite by default, PostgreSQL via DATABASE_URL."""
from __future__ import annotations

import json
import threading

from sqlalchemy import Column, MetaData, String, Table, Text, and_, create_engine, func, or_, select

from .config import DATA_DIR, DATABASE_URL, DB_TIMEOUT_S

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
            kw = {"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {
                "pool_pre_ping": True, "pool_timeout": 10,
                "connect_args": {"connect_timeout": 5, "options": f"-c statement_timeout={DB_TIMEOUT_S * 1000}"}}
            _engine = create_engine(DATABASE_URL, hide_parameters=True, **kw)      # run contents never end up in error logs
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


def list_runs(limit: int = 100, before: str | None = None) -> dict:
    """One page of history, newest first; `before` = last run_id of the previous page.

    Keyset paging (created_at, run_id): runs saved between two page loads cannot shift or repeat rows, and only one page of
    payloads is ever read. Raises KeyError when `before` is not a stored run."""
    q = select(runs.c.run_id, runs.c.payload).order_by(runs.c.created_at.desc(), runs.c.run_id.desc()).limit(limit + 1)
    with engine().connect() as c:
        if before is not None:
            at = c.execute(select(runs.c.created_at).where(runs.c.run_id == before)).scalar()
            if at is None:
                raise KeyError(before)
            q = q.where(or_(runs.c.created_at < at, and_(runs.c.created_at == at, runs.c.run_id < before)))
        rows = c.execute(q).all()
        total = c.execute(select(func.count()).select_from(runs)).scalar() or 0
    more, rows = len(rows) > limit, rows[:limit]
    out = []
    for _id, p in rows:
        r = json.loads(p)
        counts: dict[str, int] = {}
        for x in r["results"]:
            counts[x["verdict"]] = counts.get(x["verdict"], 0) + 1
        out.append({"run_id": r["run_id"], "parent_run_id": r.get("parent_run_id"), "project": r["project"], "created_at": r["created_at"],
                    "photo_file": r.get("photo_file"), "mode": r.get("mode"), "counts": counts, "total": len(r["results"])})
    return {"runs": out, "total": total, "next_cursor": rows[-1][0] if more else None}
