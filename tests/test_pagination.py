"""History paging (GET /api/runs): complete, ordered, stable, bounded. Uses its own throw-away database."""
import time

import pytest

from backend import db


def _run(i: int, second: int) -> dict:
    return {"run_id": f"CS-261226-{i:04X}", "parent_run_id": None, "project": f"p{i}",
            "created_at": f"2026-12-26T{second // 3600:02d}:{second // 60 % 60:02d}:{second % 60:02d}+00:00",
            "results": [{"verdict": "PASS"}, {"verdict": "FAIL"}]}


@pytest.fixture
def empty_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", f"sqlite:///{tmp_path / 'runs.db'}")
    monkeypatch.setattr(db, "_engine", None)
    db.engine()
    yield db
    db._engine.dispose()


def _walk(client, limit):
    pages, cursor = [], None
    while True:
        p = client.get("/api/runs", params={"limit": limit, **({"before": cursor} if cursor else {})}).json()
        pages.append(p)
        cursor = p["next_cursor"]
        if not cursor:
            return pages


def test_first_middle_last_page_with_tied_timestamps(client, empty_db):
    for i in range(23):
        empty_db.insert_run(_run(i, i // 5))                     # five runs share every timestamp: run_id breaks the tie
    pages = _walk(client, 10)
    assert [len(p["runs"]) for p in pages] == [10, 10, 3]
    ids = [r["run_id"] for p in pages for r in p["runs"]]
    assert ids == [f"CS-261226-{i:04X}" for i in reversed(range(23))]        # newest first, nothing repeated or lost
    assert {p["total"] for p in pages} == {23} and pages[-1]["next_cursor"] is None
    assert pages[0]["runs"][0]["counts"] == {"PASS": 1, "FAIL": 1}


def test_empty_and_exact_page_have_no_next_cursor(client, empty_db):
    assert client.get("/api/runs").json() == {"runs": [], "total": 0, "next_cursor": None}
    for i in range(5):
        empty_db.insert_run(_run(i, i))
    p = client.get("/api/runs", params={"limit": 5}).json()
    assert len(p["runs"]) == 5 and p["next_cursor"] is None


def test_run_saved_between_pages_does_not_shift_the_next_page(client, empty_db):
    for i in range(6):
        empty_db.insert_run(_run(i, i))
    first = client.get("/api/runs", params={"limit": 3}).json()
    empty_db.insert_run(_run(99, 999))
    second = client.get("/api/runs", params={"limit": 3, "before": first["next_cursor"]}).json()
    assert [r["project"] for r in first["runs"] + second["runs"]] == ["p5", "p4", "p3", "p2", "p1", "p0"]


@pytest.mark.parametrize("params,code", [
    ({"limit": 0}, 422), ({"limit": -1}, 422), ({"limit": 501}, 422), ({"limit": "x"}, 422),
    ({"before": "' OR 1=1 --"}, 400), ({"before": "CS-261226-FFFF"}, 400)])
def test_invalid_parameters_are_rejected(client, empty_db, params, code):
    assert client.get("/api/runs", params=params).status_code == code


def test_large_history_page_is_fast_at_any_depth(empty_db):
    with empty_db.engine().begin() as c:
        c.execute(empty_db.runs.insert(), [{"run_id": r["run_id"], "project": r["project"], "created_at": r["created_at"],
                                            "payload": __import__("json").dumps(r)} for r in (_run(i, i) for i in range(5000))])
    for before in (None, "CS-261226-0032"):                       # newest page and one near the very end
        t = time.perf_counter()
        assert len(empty_db.list_runs(25, before)["runs"]) == 25
        assert time.perf_counter() - t < 1.0                     # generous: guards against loading the whole table


def test_history_query_count_does_not_grow_with_rows(empty_db):
    """No N+1: the same number of SQL statements for 0, 1 and 50 runs."""
    from sqlalchemy import event
    seen = []
    event.listen(empty_db.engine(), "before_cursor_execute", lambda *a: seen.append(a[2]))
    counts = []
    for target in (0, 1, 50):
        for i in range(target):
            if empty_db.get_run(_run(i, i)["run_id"]) is None:
                empty_db.insert_run(_run(i, i))
        seen.clear()
        assert len(empty_db.list_runs(100)["runs"]) == target
        counts.append(len(seen))
    assert counts == [2, 2, 2]
