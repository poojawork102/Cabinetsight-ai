"""Injection, queue limit and cross-site protection. No OCR: the analysis is stubbed where it is not the subject."""
import json
import threading
import time

import pytest

from backend.api import routes
from tests.test_pagination import _run, empty_db  # noqa: F401 - fixture

PAYLOADS = ["' OR '1'='1", "x'; DROP TABLE runs; --", "1 UNION SELECT payload FROM runs", '" OR ""="', "%27%20OR%201=1--", "CS-261226-0000' --"]


# ----------------------------------------------------------------- SQL injection
@pytest.mark.parametrize("payload", PAYLOADS)
def test_injection_payloads_are_data(client, empty_db, payload):  # noqa: F811
    empty_db.insert_run(_run(0, 0))
    assert client.get("/api/runs", params={"before": payload}).status_code == 400
    assert client.get("/api/runs", params={"limit": payload}).status_code == 422
    assert client.get(f"/api/runs/{payload}").status_code == 404
    assert client.post(f"/api/samples/{payload}/run").status_code == 404
    assert empty_db.get_run(payload) is None                                      # below the API's own format check too
    with pytest.raises(KeyError):
        empty_db.list_runs(10, payload)
    empty_db.insert_run({**_run(1, 1), "project": payload})                       # stored and returned literally
    page = client.get("/api/runs").json()
    assert page["total"] == 2 and page["runs"][0]["project"] == payload


# ----------------------------------------------------------------- queue limit
@pytest.fixture
def slow_runs(monkeypatch):
    """Two slots; every analysis blocks until `gate` opens."""
    gate, started = threading.Event(), []
    monkeypatch.setattr(routes, "_slots", threading.BoundedSemaphore(2))

    def fake(*a, **k):
        started.append(1)
        gate.wait(10)
        return json.loads(json.dumps(FAKE))
    monkeypatch.setattr(routes.R, "create_run", fake)
    yield gate, started
    gate.set()


FAKE = {"run_id": "CS-261226-0001", "project": "p", "created_at": "2026-12-26T00:00:00+00:00"}


def test_requests_over_the_limit_get_429_and_the_limit_resets(client, slow_runs):
    gate, started = slow_runs
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(client.post("/api/samples/set1/run").status_code)) for _ in range(2)]
    [t.start() for t in threads]
    end = time.time() + 5
    while len(started) < 2 and time.time() < end:
        time.sleep(0.01)
    for spoof in ({}, {"X-Forwarded-For": "10.9.8.7"}):                            # a forged address does not buy an extra slot
        r = client.post("/api/samples/set1/run", headers=spoof)
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0 and "try again" in r.json()["detail"]
    assert client.get("/api/health").status_code == 200                            # reading is never limited
    gate.set()
    [t.join(5) for t in threads]
    assert codes == [200, 200] and len(started) == 2
    assert client.post("/api/samples/set1/run").status_code == 200                 # slots are free again


def test_failed_requests_give_their_slot_back(client, monkeypatch):
    monkeypatch.setattr(routes, "_slots", threading.BoundedSemaphore(1))
    for _ in range(3):
        assert client.post("/api/samples/unknown/run").status_code == 404
        assert client.post("/api/runs", files={"photo": ("a.jpg", b"not an image")}).status_code == 400


# ----------------------------------------------------------------- cross-site requests
@pytest.mark.parametrize("origin,code", [
    (None, 404), ("http://testserver", 404), ("http://testserver:8080", 404), ("http://localhost:5173", 404),
    ("https://evil.example", 403), ("null", 403), ("http://testserver.evil.example", 403)])
def test_only_the_apps_own_pages_can_start_work(client, origin, code):
    r = client.post("/api/samples/unknown/run", headers={"Origin": origin} if origin else {})
    assert r.status_code == code and r.headers["x-frame-options"] == "DENY"


def test_no_cookies_are_ever_set(client):
    for path in ("/", "/api/health", "/api/runs", "/api/checks"):
        assert "set-cookie" not in client.get(path).headers


def test_docker_is_private_by_default():
    import yaml
    compose = yaml.safe_load((routes.ROOT / "docker-compose.yml").read_text())["services"]
    assert compose["nginx"]["ports"] == ["${CABINETSIGHT_BIND:-127.0.0.1}:8080:80"]
    assert "ports" not in compose["db"] and "ports" not in compose["api"]
