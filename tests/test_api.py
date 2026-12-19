import io
import time

from eval.synth import Faults, files_for


def _post(client, spec, **extra):
    f = files_for(spec, Faults())
    files = {k: (v[0], io.BytesIO(v[1])) for k, v in f.items()}
    return client.post("/api/runs", files=files, data={"project_name": "t", **extra})


def test_health_and_checks(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok"
    c = client.get("/api/checks").json()
    assert {x["id"] for x in c["checks"]} >= {"ga_presence", "label", "ferrule", "alignment"}


def test_run_lifecycle_and_reports(client, spec):
    r = _post(client, spec)
    assert r.status_code == 200, r.text
    run = r.json()
    rid = run["run_id"]
    assert client.get(f"/api/runs/{rid}").json()["run_id"] == rid
    assert any(x["run_id"] == rid for x in client.get("/api/runs").json()["runs"])
    for path, ct in ((f"report.xlsx", "spreadsheet"), ("report.pdf", "pdf"), ("photo", "image"), ("annotated", "image")):
        resp = client.get(f"/api/runs/{rid}/{path}")
        assert resp.status_code == 200 and ct in resp.headers["content-type"], path
    assert client.get(f"/api/runs/{rid}/report.pdf").content[:4] == b"%PDF"


def test_rejects_bad_uploads(client):
    r = client.post("/api/runs", files={"photo": ("evil.jpg", io.BytesIO(b"MZ\x90\x00" + b"0" * 64))})
    assert r.status_code == 400
    r = client.post("/api/runs", data={})
    assert r.status_code == 422


def test_unknown_and_malformed_ids(client):
    assert client.get("/api/runs/CS-000000-0000").status_code == 404
    assert client.get("/api/runs/..%2f..%2fetc%2fpasswd").status_code in (400, 404)
    assert client.get("/api/runs/x/evidence/..%2f..%2fsecret.png").status_code in (400, 404)


def test_runs_are_immutable_history(client, spec):
    a = _post(client, spec).json()
    before = client.get(f"/api/runs/{a['run_id']}").json()
    time.sleep(0.01)
    f = files_for(spec, Faults())
    rc = client.post(f"/api/runs/{a['run_id']}/recheck", files={"photo": (f["photo"][0], io.BytesIO(f["photo"][1]))})
    assert rc.status_code == 200
    assert client.get(f"/api/runs/{a['run_id']}").json() == before


def test_security_headers_and_ui(client):
    r = client.get("/")
    assert r.status_code == 200 and "CabinetSight" in r.text
    assert "default-src 'self'" in r.headers.get("content-security-policy", "")
    assert "googleapis" not in r.text
