"""Core promise of the PRD: never a false FAIL; every FAIL carries evidence; one verdict per row."""
import numpy as np
import pytest

from backend.engine import runs as R
from backend.models.schemas import Reason, Verdict
from eval.synth import Faults, files_for


def test_golden_has_no_fail(golden_run):
    assert not [r for r in golden_run["results"] if r["verdict"] == "FAIL"]


def test_every_fail_has_evidence_and_reason(spec):
    run = R.create_run(files_for(spec, Faults(swap=[(spec.rails[0][1], spec.rails[0][2])], remove=[spec.rails[1][0]])), [], "f", None, "conservative", None)
    fails = [r for r in run["results"] if r["verdict"] == "FAIL"]
    assert fails, "planted faults should be caught"
    for r in fails:
        assert r["evidence"]["bbox_norm"] or r["evidence"]["snippet_path"]
        assert r["reason_code"] and r["detail"] and r["action"]


def test_swap_detected_as_order_fail(spec):
    f = Faults(swap=[(spec.rails[0][1], spec.rails[0][2])])
    run = R.create_run(files_for(spec, f), [], "s", None, "conservative", None)
    assert any(r["reason_code"] == "ORDER_SWAP" and r["verdict"] == "FAIL" for r in run["results"])


def test_blur_never_produces_fail(spec):
    run = R.create_run(files_for(spec, Faults(blur=6)), [], "b", None, "conservative", None)
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


def test_ocr_unavailable_means_unreadable_not_fail(spec, monkeypatch):
    from backend.cv import ocr_engine
    eng = ocr_engine.get_engine()
    monkeypatch.setattr(type(eng), "available", property(lambda s: False))
    monkeypatch.setattr(type(eng), "read", lambda *a, **k: [])
    monkeypatch.setattr(type(eng), "read_tiled", lambda *a, **k: [])
    monkeypatch.setattr(type(eng), "read_region", lambda *a, **k: [])
    run = R.create_run(files_for(spec, Faults()), [], "n", None, "conservative", None)
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


def test_guard_demotes_fail_without_evidence():
    from backend.models.schemas import CheckResult
    r = CheckResult(check_id="x", item="i", check="c", name="n", expected="e", found="f", verdict=Verdict.FAIL, reason_code=Reason.MISSING)
    R._guard([r])
    assert r.verdict == Verdict.UNREADABLE


def test_plugin_crash_is_isolated(spec, monkeypatch):
    from backend.plugins.label_check import LabelCheck
    monkeypatch.setattr(LabelCheck, "run", lambda self, ctx: (_ for _ in ()).throw(RuntimeError("boom")))
    run = R.create_run(files_for(spec, Faults()), [], "c", None, "conservative", None)
    lab = [r for r in run["results"] if r["check_id"] == "label"]
    assert lab and all(r["verdict"] == "UNREADABLE" and r["reason_code"] == "CHECK_ERROR" for r in lab)
    assert any(r["check_id"] == "ga_presence" for r in run["results"])


def test_recheck_closes_fixed_faults(spec):
    broken = R.create_run(files_for(spec, Faults(remove=[spec.rails[1][0]])), [], "p", None, "conservative", None)
    n_fail = sum(r["verdict"] == "FAIL" for r in broken["results"])
    assert n_fail >= 1
    fixed_photo = files_for(spec, Faults())["photo"]
    child = R.recheck(broken, fixed_photo, [])
    assert child["parent_run_id"] == broken["run_id"] and child["run_id"] != broken["run_id"]
    assert sum(r["verdict"] == "CLOSED" for r in child["results"]) >= 1
    assert not [r for r in child["results"] if r["verdict"] == "FAIL"]


def test_profiles_differ():
    from backend.config import get_profile
    c, b = get_profile("conservative"), get_profile("balanced")
    assert c.t_ocr > b.t_ocr and c.t_match >= b.t_match


def test_glare_never_produces_missing_fail(spec):
    """Regression: a glare patch used to hide a device and yield a false 'Missing' FAIL."""
    run = R.create_run(files_for(spec, Faults(glare=True)), [], "g", None, "conservative", None)
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


def test_wrong_drawing_never_produces_fail(spec):
    """Regression (real HF photos + unrelated GA): a photo that doesn't show the drawing's cabinet must not yield FAILs."""
    import cv2
    import numpy as np
    img = np.full((900, 1200, 3), 200, np.uint8)
    cv2.putText(img, "SOMETHING ELSE", (200, 300), cv2.FONT_HERSHEY_SIMPLEX, 2, (30, 30, 30), 3)
    cv2.rectangle(img, (150, 400), (450, 600), (120, 120, 120), -1)
    ok, buf = cv2.imencode(".jpg", img)
    files = files_for(spec, Faults())
    files["photo"] = ("other.jpg", buf.tobytes())
    run = R.create_run(files, [], "x", None, "conservative", None)
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


def test_realistic_render_golden_has_no_fail(spec):
    """Realistic styling (stickers, mixed fonts, ducts, wire clutter, phone degradation) must never yield a FAIL on a correct build."""
    run = R.create_run(files_for(spec, Faults(real=True, persp=0.04, noise=6, jpeg=55, shadow=True, cast=0.08, tilt=3)), [], "r", None, "conservative", None)
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]
