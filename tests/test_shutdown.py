"""Stopping the server while an inspection is running: the inspection completes, is saved, and a new process serves it."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import pytest

from backend.config import ROOT


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals; the container is Linux")
def test_inspection_in_progress_survives_a_stop(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}/api"
    env = {**os.environ, "CABINETSIGHT_DATA": str(tmp_path), "DATABASE_URL": f"sqlite:///{tmp_path / 'r.db'}"}

    def start():
        p = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(port)], cwd=ROOT, env=env, stderr=subprocess.DEVNULL)
        for _ in range(240):
            try:
                urllib.request.urlopen(base + "/health", timeout=2)
                return p
            except OSError:
                time.sleep(0.25)
        p.kill()
        raise AssertionError("server did not start")

    got = {}

    def inspect():
        got.update(json.load(urllib.request.urlopen(urllib.request.Request(base + "/samples/set1/run", method="POST"), timeout=120)))
    p = start()
    try:
        t = threading.Thread(target=inspect)
        t.start()
        time.sleep(0.7)
        assert not got, "the inspection must still be running when the stop arrives"
        p.send_signal(signal.SIGTERM)
        t.join(120)
        p.wait(120)
        p = start()                                                 # the replacement process
        assert json.load(urllib.request.urlopen(f"{base}/runs/{got['run_id']}"))["run_id"] == got["run_id"]
        assert urllib.request.urlopen(f"{base}/runs/{got['run_id']}/report.pdf").read(4) == b"%PDF"
    finally:
        p.kill()
        p.wait()
