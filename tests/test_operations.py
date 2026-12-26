"""Logs, latency report, database timeouts, backup/restore, and the limits that protect stored runs."""
import io
import json
import logging
import os
import subprocess
import time
import uuid

import cv2
import numpy as np
import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy.exc import DBAPIError, OperationalError

from backend import db, latency, logs
from backend.api import routes
from backend.config import ROOT
from backend.engine import runs as R
from tests.test_pagination import _run, empty_db  # noqa: F401 - fixture


@pytest.fixture
def lines():
    """Every JSON log line written while the test runs."""
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(logs.JsonFormatter())
    root = logging.getLogger()
    root.addHandler(h)
    logging.getLogger("cabinetsight").setLevel("INFO")
    yield lambda: [json.loads(x) for x in buf.getvalue().splitlines()]
    root.removeHandler(h)


# ----------------------------------------------------------------- structured logs
def test_requests_are_logged_with_template_status_time_and_id(client, lines):
    r = client.get("/api/runs/CS-261226-FFFF?note=private-text", headers={"X-Request-ID": "trace-12345678"})
    line = next(x for x in lines() if x["message"] == "request")
    assert r.headers["x-request-id"] == line["request_id"] == "trace-12345678"
    assert (line["method"], line["route"], line["status"], line["level"]) == ("GET", "/api/runs/{run_id}", 404, "info")
    assert line["ms"] >= 0 and line["time"] and line["service"] == "cabinetsight"
    assert "private-text" not in json.dumps(lines()) and "FFFF" not in json.dumps(lines())


@pytest.mark.parametrize("bad", ["x", "a b c d e f g h", "<script>alert(1)</script>", "9" * 200])
def test_unsafe_request_ids_are_replaced(client, bad):
    assert client.get("/api/health", headers={"X-Request-ID": bad}).headers["x-request-id"] != bad


def test_a_crash_is_logged_and_answered_without_details(client, lines, monkeypatch):
    monkeypatch.setattr(routes.R, "create_run", lambda *a, **k: 1 / 0)
    r = client.post("/api/samples/set1/run")
    rid = r.headers["x-request-id"]
    assert r.status_code == 500 and rid in r.json()["detail"] and "division" not in r.text
    got = [x for x in lines() if x["request_id"] == rid]
    assert any("ZeroDivisionError" in x.get("exception", "") for x in got)           # same ID on the error and the request line
    line = next(x for x in got if x["message"] == "request")
    assert line["status"] == 500 and line["level"] == "warning" and f"POST {line['route']}" in logs.BUDGETS     # the 60 s budget applies


def test_a_broken_log_stream_does_not_break_requests(client, monkeypatch):
    class Broken(io.StringIO):
        def write(self, _):
            raise OSError("disk full")
    h = logging.StreamHandler(Broken())
    monkeypatch.setattr(logging, "raiseExceptions", False)
    logging.getLogger().addHandler(h)
    try:
        assert client.get("/api/checks").status_code == 200
    finally:
        logging.getLogger().removeHandler(h)


def test_a_saved_inspection_is_logged_with_its_duration(spec, lines):
    from eval.synth import Faults, files_for
    run = R.create_run(files_for(spec, Faults()), [], "private project name", None, "conservative", None)
    assert run["timings"]["total"] > 0 and db.get_run(run["run_id"])["timings"]["total"] == run["timings"]["total"]
    line = next(x for x in lines() if x["message"] == "inspection saved")
    assert line["run_id"] == run["run_id"] and line["seconds"] == run["timings"]["total"] and sum(line["verdicts"].values()) == len(run["results"])
    assert "private" not in json.dumps(lines())


# ----------------------------------------------------------------- p50 / p95 / p99
def _line(ms, route="/api/runs", method="GET", status=200):
    return json.dumps({"message": "request", "method": method, "route": route, "status": status, "ms": ms})


def test_percentiles_grouping_and_budget():
    text = [_line(i) for i in range(1, 101)] + [_line(9999, status=404), "INFO: not json", '{"message": "inspection saved"}']
    text += [_line(61_000, "/api/samples/{sample_id}/run", "POST")]
    rows = {(r["route"], r["status"]): r for r in latency.summarise(text)}
    a = rows[("GET /api/runs", "2xx")]
    assert (a["n"], a["p50"], a["p95"], a["p99"], a["over"]) == (100, 50, 95, 99, False)
    assert rows[("GET /api/runs", "4xx")]["n"] == 1                                    # failures are not mixed into the good times
    assert rows[("POST /api/samples/{sample_id}/run", "2xx")]["over"]                  # over 60 s (NFR-05)


def test_a_slow_request_is_flagged_and_reported(client, lines, monkeypatch, capsys):
    monkeypatch.setattr(logs, "DEFAULT_BUDGET", 0.05)
    monkeypatch.setattr(latency, "DEFAULT_BUDGET", 0.05)
    monkeypatch.setattr(routes.db, "list_runs", lambda *a: time.sleep(0.2) or {"runs": [], "total": 0, "next_cursor": None})
    client.get("/api/runs")
    slow = [x for x in lines() if x["message"] == "request"]
    assert slow[0]["slow"] and slow[0]["level"] == "warning" and slow[0]["ms"] >= 200
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(json.dumps(x) for x in slow)))
    assert latency.main() == 1 and "OVER" in capsys.readouterr().out


# ----------------------------------------------------------------- database failures and timeouts
def test_database_failure_is_a_503_that_leaks_nothing(client, lines, monkeypatch):
    def down(*_):
        raise OperationalError("SELECT secret_sql", {}, Exception("host=db user=cabinetsight"))
    monkeypatch.setattr(routes.db, "list_runs", down)
    r = client.get("/api/runs")
    assert r.status_code == 503 and r.headers["retry-after"] and "secret_sql" not in r.text and "host=" not in r.text
    assert "host=" not in json.dumps(lines())
    assert client.get("/api/checks").status_code == 200                                # the rest keeps working


PG = os.environ.get("TEST_POSTGRES_URL")          # e.g. postgresql+psycopg2://user:pw@127.0.0.1:5432/postgres ; a scratch database is created


@pytest.fixture
def pg(monkeypatch):
    if not PG:
        pytest.skip("TEST_POSTGRES_URL not set")
    from sqlalchemy import create_engine, make_url, text
    name = "cs_test_" + uuid.uuid4().hex[:8]
    admin = create_engine(PG, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    url = make_url(PG).set(database=name)
    monkeypatch.setattr(db, "DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setattr(db, "DB_TIMEOUT_S", 1)
    monkeypatch.setattr(db, "_engine", None)
    yield url
    db._engine.dispose()
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


def test_postgres_cancels_a_stuck_statement(pg):
    from sqlalchemy import text
    t = time.time()
    with pytest.raises(DBAPIError, match="statement timeout"), db.engine().connect() as c:
        c.execute(text("select pg_sleep(20)"))
    assert time.time() - t < 5
    db.insert_run(_run(1, 1))                                                          # the pool is still usable
    assert db.get_run("CS-261226-0001")


def test_unreachable_postgres_fails_quickly(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql+psycopg2://u:p@127.0.0.1:1/x")
    monkeypatch.setattr(db, "_engine", None)
    t = time.time()
    with pytest.raises(OperationalError):
        db.engine()
    assert time.time() - t < 6


def test_backup_restores_rows_and_files_and_rotates(pg, tmp_path):
    data, out = tmp_path / "data", tmp_path / "backups"
    (data / "runs/CS-261226-0001").mkdir(parents=True)
    out.mkdir()
    photo = data / "runs/CS-261226-0001/photo.jpg"
    photo.write_bytes(os.urandom(5000))
    want = photo.read_bytes()
    for i in range(3):
        db.insert_run(_run(i, i))
    env = {**os.environ, "PGHOST": pg.host, "PGPORT": str(pg.port), "PGUSER": pg.username, "PGPASSWORD": pg.password, "PGDATABASE": pg.database,
           "BACKUP_DIR": str(out), "FILES_DIR": str(data), "KEEP": "2"}

    def sh(*args):
        return subprocess.run(["sh", str(ROOT / "deploy/backup.sh"), *args], env=env, capture_output=True, text=True, timeout=60)
    before = db.list_runs(10)
    r = sh()
    assert r.returncode == 0, r.stderr
    saved = next(out.glob("cabinetsight-*.tar.gz"))
    assert saved.stat().st_mode & 0o077 == 0                                           # cabinet photos: readable by the owner only

    photo.unlink()                                                                     # disaster: a file, a table and a newer run
    with db.engine().begin() as c:
        c.execute(db.runs.delete())
    db.insert_run(_run(9, 9))
    r = sh("restore", saved.name)
    assert r.returncode == 0 and "3 runs" in r.stdout, r.stderr
    assert db.list_runs(10) == before and photo.read_bytes() == want
    assert len(list(out.glob("before-restore-*"))) == 1                                # the state before the restore was kept

    (out / "cabinetsight-20990101-000000.tar.gz").write_bytes(b"damaged")
    assert sh("restore", "cabinetsight-20990101-000000.tar.gz").returncode != 0 and db.list_runs(10) == before
    assert sh("restore", "../../etc/passwd").returncode != 0
    (out / "cabinetsight-20990101-000000.tar.gz").unlink()
    for day in (1, 2, 3):
        (out / f"cabinetsight-2020010{day}-000000.tar.gz").write_bytes(b"old")
    (out / "my notes.txt").write_text("keep")
    assert sh().returncode == 0
    left = sorted(p.name for p in out.iterdir())
    assert len([x for x in left if x.startswith("cabinetsight-")]) == 2 and "my notes.txt" in left and not [x for x in left if x.startswith(".tmp")]


# ----------------------------------------------------------------- stored runs and uploads
def test_a_repeated_id_never_reuses_a_stored_run(empty_db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(R, "DATA_DIR", tmp_path)
    day = R._new_run_dir()[0][:10]
    draws = iter(["aaaa", "aaaa", "bbbb", "cccc"])
    monkeypatch.setattr(R.uuid, "uuid4", lambda: type("U", (), {"hex": next(draws)})())
    assert R._new_run_dir()[0] == day + "AAAA"
    empty_db.insert_run({**_run(1, 1), "run_id": day + "BBBB"})                        # in the database, folder gone
    assert R._new_run_dir()[0] == day + "CCCC"


def test_huge_images_are_refused_before_decoding(client):
    big = cv2.imencode(".png", np.zeros((11_000, 11_000), np.uint8))[1].tobytes()      # 121 MP in a few hundred KB
    assert len(big) < 1_000_000
    for files in ({"photo": ("big.png", big)}, {"photo": ("p.jpg", (ROOT / "assets/test-inputs/set1/set1_photo.jpg").read_bytes()), "ga": ("big.png", big)}):
        r = client.post("/api/runs", files=files)
        assert r.status_code == 400 and "megapixels" in r.json()["detail"] and "big.png" in r.json()["detail"]


def test_user_text_is_never_a_formula_in_the_report(golden_run, tmp_path):
    from backend.report.exporter import build_xlsx
    evil = '=HYPERLINK("http://evil","click")'
    run = json.loads(json.dumps(golden_run))
    run["project"], run["notes"] = evil, [evil]
    run["results"][0]["found"] = evil
    wb = Workbook()
    wb.active.append(["Item", "Total"])
    wb.active.append([run["results"][0]["name"], "=1+1"])                              # the organiser's own formula must survive
    buf = io.BytesIO()
    wb.save(buf)
    for template in (None, buf.getvalue()):
        out = load_workbook(build_xlsx(run, tmp_path, template))
        formulas = [c.value for s in out for row in s.iter_rows() for c in row if c.data_type == "f"]
        assert formulas == (["=1+1"] if template else [])
        assert any(c.value == evil for s in out for row in s.iter_rows() for c in row)    # still shown, as text


def test_every_documented_docker_setting_reaches_a_container():
    """A variable in .env only does something in Docker if docker-compose.yml passes it on."""
    import re
    compose = (ROOT / "docker-compose.yml").read_text()
    documented = set(re.findall(r"^#? ?(CABINETSIGHT_\w+|POSTGRES_PASSWORD)=", (ROOT / ".env.example").read_text(), re.M))
    local_only = {"CABINETSIGHT_DATA", "CABINETSIGHT_CORS"}                          # for running without Docker
    assert len(documented) >= 8 and all("${" + name in compose for name in documented - local_only)
