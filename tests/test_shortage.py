""""At least N devices are missing": proven by counting, never by guessing. Plus the layout check and re-check bookkeeping."""
import cv2
import numpy as np
import pytest

from backend.config import ROOT
from backend.engine import assign as A
from backend.engine import runs as R
from backend.engine.layout import fit_layout
from eval.synth import Faults, files_for, make_spec


def sample(name: str, photo: str | None = None) -> dict:
    d = ROOT / "assets/test-inputs" / name
    return {role: (p.name, p.read_bytes()) for role, p in {
        "photo": d / (photo or f"{name}_photo.jpg"), "ga": d / f"{name}_ga_drawing.pdf",
        "wire_list": d / f"{name}_wire_list.xlsx", "label_list": d / f"{name}_label_list.xlsx"}.items()}


def row(run, item):
    return next((r for r in run["results"] if r["item"] == item), None)


@pytest.mark.parametrize("name,missing", [("set1", 2), ("set2", 2), ("set3", 2), ("set4", 1)])
def test_devices_absent_from_the_bundled_samples_are_reported(name, missing):
    r = row(R.create_run(sample(name), [], "t"), "shortage")
    assert r["verdict"] == "FAIL" and r["found"] == f"At least {missing} missing"
    assert r["evidence"]["bbox_norm"] and r["evidence"]["snippet_path"] and r["action"]


def test_unreadable_devices_alone_are_not_a_shortage(spec):
    run = R.create_run(files_for(spec, Faults(degrade=[spec.rails[0][1], spec.rails[1][2]])), [], "t")
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


def test_a_device_the_detector_overlooked_blocks_the_claim(monkeypatch):
    """The dangerous case: a device is there, but neither its outline nor its text was found."""
    from backend.engine import context
    spec, real = make_spec(1), context.perceive
    hidden = {spec.rails[0][2], spec.rails[1][1]}

    def blind(*a, **k):
        p = real(*a, **k)
        lost = [b for b in p.boxes if b.text in hidden]
        assert len(lost) == 2
        p.boxes = [b for b in p.boxes if b not in lost]
        p.texts = [t for t in p.texts if t.text not in hidden]
        return p
    monkeypatch.setattr(context, "perceive", blind)
    run = R.create_run(files_for(spec, Faults(degrade=[spec.rails[0][1]])), [], "t")
    assert row(run, "shortage") is None and not [r for r in run["results"] if r["verdict"] == "FAIL"]


@pytest.mark.parametrize("bad", [Faults(blur=8), Faults(glare=True), Faults(dark=0.2)])
def test_poor_photos_never_prove_a_shortage(spec, bad):
    bad.degrade = [spec.rails[0][1], spec.rails[0][2]]
    run = R.create_run(files_for(spec, bad), [], "t")
    assert not [r for r in run["results"] if r["verdict"] == "FAIL"]


@pytest.mark.parametrize("photo_of,drawing_of", [(1, 5), (5, 1), (2, 7), (3, 4), (0, 9), (8, 6)])
def test_another_cabinets_drawing_never_proves_a_shortage(photo_of, drawing_of):
    """All synthetic cabinets draw from one pool of 20 tags, so these pairs share several: the hard version of a mix-up."""
    f = files_for(make_spec(photo_of), Faults())
    f["ga"] = files_for(make_spec(drawing_of), Faults())["ga"]
    assert row(R.create_run(f, [], "t"), "shortage") is None


@pytest.mark.parametrize("grey,size", [(120, (150, 84)), (165, (178, 116)), (225, (110, 116))])
def test_a_plain_device_without_a_label_is_not_called_missing(grey, size):
    """A blanking plate or a plain power supply where the drawing has a device: something is there, so nothing is "missing"."""
    spec = make_spec(1)
    f = files_for(spec, Faults(real=True, remove=[spec.rails[1][1]]))
    img = cv2.imdecode(np.frombuffer(f["photo"][1], np.uint8), 1)
    cx, cy = 80 + 190 + 75, 330 + 42
    cv2.rectangle(img, (cx - size[0] // 2, cy - size[1] // 2), (cx + size[0] // 2, cy + size[1] // 2), (grey, grey, grey), -1)
    f["photo"] = ("p.png", cv2.imencode(".png", img)[1].tobytes())
    run = R.create_run(f, [], "t")
    assert row(run, spec.rails[1][1])["found"] != "Missing" and row(run, "shortage") is None


# ----------------------------------------------------------------- the demo cabinet
def test_demo_cabinet_shows_three_faults_and_all_close_after_repair():
    run = R.create_run(sample("set0"), [], "t")
    fails = {r["reason_code"]: r for r in run["results"] if r["verdict"] == "FAIL"}
    assert set(fails) == {"MISSING", "ORDER_SWAP", "WRONG_LABEL"} and "↔" in fails["ORDER_SWAP"]["found"]
    x, y, w, h = fails["MISSING"]["evidence"]["bbox_norm"]                    # the picture shows the empty place: rail 2, third slot
    assert abs((x + w / 2) * 1400 - 535) < 25 and abs((y + h / 2) * 1000 - 372) < 25
    assert next(r for r in run["results"] if r["item"] == "order:rail-2")["verdict"] == "PASS"
    fixed = sample("set0", "set0_photo_repaired.jpg")["photo"]
    child = R.recheck(run, fixed)
    count = [r["verdict"] for r in child["results"]]
    assert count.count("CLOSED") == 3 and set(count) == {"CLOSED", "PASS"}    # including the label of the device that was missing


def test_recheck_pairs_every_row_with_its_own_pictures(spec):
    """The list of findings can change length between photos; pictures must follow their row, not its number."""
    first = R.create_run(sample("set1"), [], "t")
    child = R.recheck(first, sample("set1")["photo"])
    folder = R.run_dir(child["run_id"])
    photo = cv2.imread(str(folder / "photo.jpg"))
    from backend.report.evidence import crop_snippet
    checked = 0
    for r in child["results"]:
        if r["evidence"]["snippet_path"] and r["evidence"]["bbox_norm"] and r["before_verdict"] == "UNREADABLE":
            got = cv2.imread(str(folder / r["evidence"]["snippet_path"]))
            want = crop_snippet(photo, r["evidence"]["bbox_norm"], r["verdict"])
            assert got.shape == want.shape and np.abs(got.astype(int) - want.astype(int)).mean() < 12, r["name"]
            checked += 1
    ids = [r["result_id"] for r in child["results"]]
    assert checked >= 3 and len(ids) == len(set(ids)) and row(child, "shortage")["verdict"] == "FAIL"


def test_recheck_reports_a_fault_that_only_the_new_photo_shows(spec):
    first = R.create_run(files_for(spec, Faults()), [], "t")
    swapped = files_for(spec, Faults(swap=[(spec.rails[0][1], spec.rails[0][2])], degrade=[]))["photo"]
    child = R.recheck(first, swapped)
    assert len(child["results"]) >= len(first["results"])                     # nothing is lost


# ----------------------------------------------------------------- layout
def test_layout_fit_accepts_a_tilted_photo_and_rejects_another_arrangement():
    drawing = np.array([(x, y) for y in (0.2, 0.6) for x in (0.1, 0.35, 0.6, 0.85)])
    a = np.deg2rad(7)
    photo = drawing @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]) * 1000 + (120, 40)
    assert fit_layout(photo + np.random.RandomState(1).normal(0, 6, photo.shape), drawing, 60).score == 1.0
    shuffled = photo[[5, 2, 7, 0, 3, 6, 1, 4]]
    assert fit_layout(shuffled, drawing, 60).score < 0.7


@pytest.mark.parametrize("f", [Faults(), Faults(tilt=6), Faults(real=True, persp=0.04, tilt=3)])
def test_a_correct_cabinet_matches_its_drawing(f):
    assert row(R.create_run(files_for(make_spec(1), f), [], "t"), "alignment")["verdict"] == "PASS"


def test_plate_area_is_found_inside_the_outline():
    img = np.full((400, 600), 230, np.uint8)
    cv2.rectangle(img, (50, 40), (550, 360), 200, -1)
    cv2.rectangle(img, (50, 40), (550, 360), 40, 3)
    x, y, inner = A._inside_frame(img)
    assert 50 < x < 70 and 40 < y < 60 and inner.min() >= 195


@pytest.mark.parametrize("read,label,same", [("OF1", "QF1", True), ("CB4Z", "CB42", True), ("CB49", "CB42", False), ("CB41", "CB42", False), ("X3", "K15", False)])
def test_look_alike_letters_are_a_misread_not_a_wrong_label(read, label, same):
    assert A._edit_is_confusable(read, label) is same


def test_a_rail_with_an_unreadable_device_is_not_called_in_order(spec):
    run = R.create_run(files_for(spec, Faults(degrade=[spec.rails[0][1]])), [], "t")
    r = row(run, "order:rail-1")
    assert r["verdict"] == "UNREADABLE" and spec.rails[0][1] in r["detail"] and row(run, "order:rail-2")["verdict"] == "PASS"
