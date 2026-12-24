import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CABINETSIGHT_DATA", tempfile.mkdtemp(prefix="cabinetsight-test-"))

import pytest  # noqa: E402

from eval.synth import Faults, files_for, make_spec  # noqa: E402


@pytest.fixture(scope="session")
def spec():
    return make_spec(1)


@pytest.fixture(scope="session")
def golden_run(spec):
    from backend.engine import runs as R
    return R.create_run(files_for(spec, Faults()), [], "golden", None, "conservative", None)


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from backend.main import app
    with TestClient(app) as c:
        yield c
