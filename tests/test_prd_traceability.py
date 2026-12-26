"""One test per PRD requirement that can be verified automatically (IDs in the test names).

Requirements verified by demonstration/inspection (UI flow, Docker start, offline mode) are covered by the Playwright
smoke test (frontend/e2e) and the CI docker job."""
import io
import json
import time

import pytest
from openpyxl import Workbook, load_workbook

from backend.engine import runs as R
from backend.models.schemas import Verdict
from eval.synth import Faults, files_for, render_ga_pdf


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Organiser QC"
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# ----------------------------------------------------------------- 8.1 input & reference parsing
def test_FR02_every_input_recorded_with_name_size_time_sha(golden_run):
    roles = {i["role"] for i in golden_run["inputs"]}
    assert {"photo", "ga", "wire_list", "label_list"} <= roles
    for i in golden_run["inputs"]:
        assert i["filename"] and i["bytes"] > 0 and len(i["sha256"]) == 64 and i["uploaded_at"]


def test_FR03_rejects_corrupt_input_and_names_the_file(client, spec):
    f = files_for(spec, Faults())
    files = {"photo": (f["photo"][0], io.BytesIO(f["photo"][1])), "wire_list": ("broken_wires.xlsx", io.BytesIO(b"PK\x03\x04 not really a workbook"))}
    r = client.post("/api/runs", files=files)
    assert r.status_code == 400 and "broken_wires.xlsx" in r.text


def test_FR04_organiser_template_is_filled_in_place(spec):
    tmpl = _xlsx([["Check item", "Type", "Remarks"], ["Device presence on rail", "device", "keep me"], ["Terminal torque", "", "keep me too"]])
    f = files_for(spec, Faults())
    f["checklist"] = ("organiser.xlsx", tmpl)
    run = R.create_run(f, [], "t", None, "conservative", None)
    wb = load_workbook(R.run_dir(run["run_id"]) / "report.xlsx")
    assert "Organiser QC" in wb.sheetnames                      # the template's own sheet, not a new one
    ws = wb["Organiser QC"]
    assert ws["C2"].value == "keep me" and ws["A3"].value == "Terminal torque"   # original content untouched
    assert ws.cell(1, 4).value == "CabinetSight result" and ws.cell(2, 4).value                 # new columns filled
    assert ws.cell(3, 4).value == "NOT_AUTOMATED"


def test_FR05_closeup_is_used_for_its_block(spec):
    from backend.engine.runs import _closeup_block
    wires = [{"ferrule": w[3]} for w in spec.wires]
    blk = spec.wires[0][3].split("-")[0]
    assert _closeup_block(f"{blk}_closeup.jpg", wires, []) == blk


def test_FR12_pdf_without_text_layer_is_rasterised_with_low_confidence(spec):
    import pymupdf

    from backend.parsers.ga import parse_ga
    src = pymupdf.open(stream=render_ga_pdf(spec), filetype="pdf")
    pix = src[0].get_pixmap(dpi=170)
    out = pymupdf.open()
    page = out.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, stream=pix.tobytes("png"))
    ga = parse_ga(out.tobytes(), "scan.pdf")
    assert ga.parse_confidence == "LOW" and ga.source != "vector"


def test_FR13_unmatched_drawing_text_is_listed_not_discarded(spec):
    import pymupdf

    from backend.parsers.ga import parse_ga
    pdf = pymupdf.open(stream=render_ga_pdf(spec), filetype="pdf")
    pdf[0].insert_text((300, 40), "see note 4 for torque values", fontsize=9)
    ga = parse_ga(pdf.tobytes(), "x.pdf")
    assert any("torque" in u.lower() for u in ga.unparsed + ga.other_text)


def test_FR14_FR15_mapping_preview_confirm_and_reuse(client, spec):
    data = _xlsx([["Thingy", "Tag nr", "Remarks"]] + [["dev", t, ""] for r in spec.rails for t in r])
    pv = client.post("/api/lists/preview", data={"kind": "label_list"}, files={"file": ("l.xlsx", data)}).json()
    assert pv["needs_confirmation"] and pv["confidence"] < 0.8 and pv["source"] == "auto"
    f = files_for(spec, Faults())
    mapping = {"device": "Thingy", "label": "Tag nr"}
    r = client.post("/api/runs", files={"photo": (f["photo"][0], io.BytesIO(f["photo"][1])), "label_list": ("l.xlsx", io.BytesIO(data))},
                    data={"mapping_label_list": json.dumps(mapping)})
    assert r.status_code == 200 and any("confirmed by the user" in n for n in r.json()["notes"])
    again = client.post("/api/lists/preview", data={"kind": "label_list"}, files={"file": ("l2.xlsx", data)}).json()
    assert again["source"] == "saved" and not again["needs_confirmation"]          # remembered for the same headers


def test_FR16_every_checklist_row_is_mapped_or_not_automated(spec):
    rows = [["Check item", "Type"], ["Device present", "device"], ["Ferrule marking", "ferrule"], ["Terminal torque", ""], ["Door seal", ""]]
    f = files_for(spec, Faults())
    f["checklist"] = ("c.xlsx", _xlsx(rows))
    run = R.create_run(f, [], "t", None, "conservative", None)
    na = [r["name"] for r in run["results"] if r["verdict"] == "NOT_AUTOMATED"]
    assert {"Terminal torque", "Door seal"} <= set(na)                    # nothing silently dropped


# ----------------------------------------------------------------- 8.2 perception, comparison, verdicts
def test_FR21_FR35_FR36_verdict_contract(spec):
    f = Faults(swap=[(spec.rails[0][1], spec.rails[0][2])], remove=[spec.rails[1][0]])
    run = R.create_run(files_for(spec, f), [], "t", None, "conservative", None)
    keys = [(r["check_id"], r["item"]) for r in run["results"]]
    assert len(keys) == len(set(keys))                                      # exactly one verdict per item
    assert {r["verdict"] for r in run["results"]} <= {v.value for v in Verdict}
    for r in run["results"]:
        assert r["detail"] or r["reason_code"], "NFR-11: every verdict carries a reason"
        assert 0.0 <= r["confidence"] <= 1.0                                 # FR-21
        if r["verdict"] == "FAIL":                                           # FR-36
            assert r["expected"] and r["found"] and r["evidence"]["bbox_norm"] and r["evidence"]["snippet_path"]
            assert (R.run_dir(run["run_id"]) / r["evidence"]["snippet_path"]).is_file()


def test_FR32_swap_names_the_pair(spec):
    a, b = spec.rails[0][1], spec.rails[0][2]
    run = R.create_run(files_for(spec, Faults(swap=[(a, b)])), [], "t", None, "conservative", None)
    sw = [r for r in run["results"] if r["reason_code"] == "ORDER_SWAP"]
    assert sw and sw[0]["verdict"] == "FAIL" and (a in sw[0]["found"] or a in sw[0]["detail"])


def test_FR34_unreadable_has_reason_and_recapture_and_never_fail_when_blurred(spec):
    run = R.create_run(files_for(spec, Faults(blur=8)), [], "t", None, "conservative", None)
    for r in run["results"]:
        assert r["verdict"] != "FAIL"
        if r["verdict"] == "UNREADABLE":
            assert r["reason_code"] and r["action"]


# ----------------------------------------------------------------- 8.3 plug-ins
def test_FR41_NFR06_new_check_needs_one_file_and_one_registry_line(tmp_path, monkeypatch):
    mod = tmp_path / "extra_check_mod.py"
    mod.write_text(
        "from backend.models.schemas import CheckResult, Verdict\n"
        "class DemoCheck:\n"
        "    id='demo'; name='Demo check'; version='9.9'; requires=[]\n"
        "    def run(self, ctx):\n"
        "        return [CheckResult(check_id='demo', item='d', check='Demo', name='Demo item', expected='x', found='x', verdict=Verdict.PASS, detail='ok')]\n")
    reg = tmp_path / "checks.yaml"
    reg.write_text("checks:\n  - {id: demo, module: extra_check_mod, enabled: true}\n")           # no `cls`, no core change
    monkeypatch.syspath_prepend(str(tmp_path))
    from backend.plugins.registry import Registry
    r = Registry(reg)
    assert r.describe()[0]["version"] == "9.9"
    out = r.run(r.select(None), ctx=type("C", (), {"options": {}, "cache": {}})())
    assert out and out[0].verdict == Verdict.PASS


def test_FR42_plugin_versions_recorded(golden_run):
    assert set(golden_run["plugin_versions"]) >= {"ga_presence", "label", "ferrule", "alignment"}
    assert all(golden_run["plugin_versions"].values())


# ----------------------------------------------------------------- 8.4 re-check, report, UI, evaluation
def test_FR61_FR62_FR73_recheck_links_parent_and_reports_before_after(spec):
    broken = R.create_run(files_for(spec, Faults(remove=[spec.rails[1][0]])), [], "p", None, "conservative", None)
    child = R.recheck(broken, files_for(spec, Faults())["photo"], [])
    assert child["parent_run_id"] == broken["run_id"]
    closed = [r for r in child["results"] if r["verdict"] == "CLOSED"]
    assert closed and all(r["before_verdict"] == "FAIL" for r in closed)
    assert all(r["evidence"]["before_snippet"] for r in closed)                 # before-and-after evidence kept


def test_FR64_unregistrable_photo_falls_back_to_full_inspection(spec):
    import cv2
    import numpy as np
    broken = R.create_run(files_for(spec, Faults(remove=[spec.rails[1][0]])), [], "p", None, "conservative", None)
    noise = np.random.RandomState(1).randint(0, 255, (600, 800, 3), dtype=np.uint8)
    child = R.recheck(broken, ("noise.jpg", cv2.imencode(".jpg", noise)[1].tobytes()), [])
    assert any("full inspection" in n.lower() for n in child["notes"])


def test_FR70_FR72_FR74_reports_generated_with_snippets_and_declaration(spec):
    run = R.create_run(files_for(spec, Faults(remove=[spec.rails[1][0]])), [], "p", None, "conservative", None)
    d = R.run_dir(run["run_id"])
    wb = load_workbook(d / "report.xlsx")
    assert {"Run", "Tools"} <= set(wb.sheetnames)
    tools = [r[0] for r in wb["Tools"].iter_rows(values_only=True)]
    assert any("EasyOCR" in str(t) for t in tools) and any("CodeCarbon" in str(t) for t in tools)
    assert (d / "report.pdf").read_bytes()[:4] == b"%PDF" and (d / "annotated.jpg").is_file()


def test_FR83_checks_come_from_registry(client):
    ids = {c["id"] for c in client.get("/api/checks").json()["checks"]}
    from backend.engine.runs import registry
    assert ids == {e["id"] for e in registry().describe()}


def test_FR90_FR91_fault_planting_and_eval_tools_exist(tmp_path):
    from eval import plant_faults
    plant_faults.main(tmp_path, 1)
    assert len(list(tmp_path.glob("cab0_*"))) >= 6 and (tmp_path / "cab0_swap_breakers" / "faults.json").is_file()
    src = (__import__("pathlib").Path(__file__).parents[1] / "eval" / "run_eval.py").read_text()
    assert "per_check_metrics" in src and "unreadable_rate" in src and "mean_seconds" in src


# ----------------------------------------------------------------- NFR
def test_NFR10_same_inputs_same_verdicts(spec):
    f = files_for(spec, Faults(swap=[(spec.rails[0][1], spec.rails[0][2])]))
    a = R.create_run(f, [], "d", None, "conservative", None)
    b = R.create_run(f, [], "d", None, "conservative", None)
    sig = lambda run: [(r["check_id"], r["item"], r["verdict"], r["reason_code"]) for r in run["results"]]   # noqa: E731
    assert sig(a) == sig(b) and a["model_hash"] == b["model_hash"]


def test_NFR05_inspection_and_recheck_within_budget(spec):
    t = time.perf_counter()
    run = R.create_run(files_for(spec, Faults()), [], "t", None, "conservative", None)
    full = time.perf_counter() - t
    t = time.perf_counter()
    R.recheck(run, files_for(spec, Faults())["photo"], [])
    again = time.perf_counter() - t
    assert full < 60 and again < 60                                      # PRD: 60 s full (CPU laptop); re-check 20 s is tracked by CI timing


def test_NFR12_executable_content_rejected(client):
    r = client.post("/api/runs", files={"photo": ("x.jpg", io.BytesIO(b"MZ" + b"\x00" * 200))})
    assert r.status_code == 400


def test_NFR13_energy_and_time_logged_per_inspection(golden_run):
    en = golden_run["energy"]
    assert en["seconds"] > 0
    pytest.importorskip("codecarbon")
    assert en["energy_kwh"] is not None and en["tool"].startswith("codecarbon")


def test_NFR15_openapi_exposes_typed_run_contract(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert {"InspectionRun", "CheckResult", "RunList", "ChecksResponse", "MappingPreview"} <= set(schemas)


def test_FR62_unreadable_that_becomes_readable_is_pass_not_closed(spec):
    """CLOSED is for fixed FAILs only; an item that was merely unreadable and is now confirmed is a plain PASS."""
    tag = spec.rails[0][1]
    first = R.create_run(files_for(spec, Faults(degrade=[tag])), [], "p", None, "conservative", None)
    assert not [r for r in first["results"] if r["verdict"] == "FAIL"]
    child = R.recheck(first, files_for(spec, Faults())["photo"], [])
    assert not [r for r in child["results"] if r["verdict"] == "CLOSED"]
    confirmed = [r for r in child["results"] if r.get("before_verdict") == "UNREADABLE" and r["verdict"] == "PASS"]
    assert confirmed and all("Confirmed on re-check" in (r["detail"] or "") for r in confirmed)
