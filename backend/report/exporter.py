"""Excel checklist + PDF report generated end-to-end, no manual editing (FR-70..74)."""
from __future__ import annotations

import io
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from rapidfuzz import fuzz

from ..config import VERSION

FILL = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "UNREADABLE": "FFEB9C", "CLOSED": "BDD7EE", "NOT_AUTOMATED": "E7E6E6"}
def _v(pkg: str) -> str:
    try:
        from importlib.metadata import version
        return version(pkg)
    except Exception:  # noqa: BLE001
        return "not installed"


def _tools() -> list[tuple[str, str, str]]:
    """Declaration of every tool/model that can influence a result, with the versions actually installed (FR-74)."""
    return [
        ("CabinetSight engine", VERSION, "own pipeline code (rule-based; no generative model decides a verdict)"),
        ("EasyOCR", _v("easyocr"), "text recognition, local weights"),
        ("Tesseract (pytesseract)", _v("pytesseract"), "OCR fallback, local"),
        ("OpenCV", _v("opencv-python-headless"), "rectification, registration, device boxes, colour"),
        ("PyMuPDF", _v("pymupdf"), "GA drawing text + vector boxes (AGPL: review before productisation)"),
        ("RapidFuzz", _v("rapidfuzz"), "fuzzy text distance, column auto-mapping"),
        ("SciPy", _v("scipy"), "Hungarian assignment"),
        ("FastAPI / Pydantic / SQLAlchemy", f"{_v('fastapi')} / {_v('pydantic')} / {_v('sqlalchemy')}", "API, data contract, run history"),
        ("openpyxl / ReportLab", f"{_v('openpyxl')} / {_v('reportlab')}", "this report"),
        ("CodeCarbon", _v("codecarbon"), "energy and time per inspection (offline mode)"),
    ]


TOOLS = _tools()


def _rows(run):
    for r in run["results"]:
        yield r


def _as_text(ws, first_col: int = 1) -> None:
    """We never write formulas, so a value starting with '=' came from a user or a file: show it, never execute it."""
    for row in ws.iter_rows(min_col=first_col):
        for c in row:
            if c.data_type == "f":
                c.data_type = "s"


def build_xlsx(run: dict, folder: Path, template: bytes | None = None) -> Path:
    if template:
        wb = load_workbook(io.BytesIO(template))
        ws = wb.active
        hdr = [str(c.value or "") for c in ws[1]]
        col0 = len(hdr) + 1
        for j, h in enumerate(("CabinetSight result", "Found", "Reason", "Action"), start=col0):
            ws.cell(1, j, h).font = Font(bold=True)
        by_name = [(r["name"] + " " + r["item"], r) for r in _rows(run)]
        for i in range(2, ws.max_row + 1):
            item = " ".join(str(c.value or "") for c in ws[i])
            if not item.strip():
                continue
            best = max(by_name, key=lambda t: fuzz.token_set_ratio(item, t[0]), default=None)
            if best and fuzz.token_set_ratio(item, best[0]) >= 75:
                r = best[1]
                vals = (r["verdict"], r["found"], r.get("reason_code") or "", r.get("action") or "")
                ws.cell(i, col0).fill = PatternFill("solid", fgColor=FILL.get(r["verdict"], "FFFFFF"))
            else:
                vals = ("NOT_AUTOMATED", "No automated check maps to this row", "", "")
            for j, v in enumerate(vals, start=col0):
                ws.cell(i, j, v)
        _as_text(ws, col0)                                      # the organiser's own columns (and formulas) stay as they are
        ws = wb.create_sheet("CabinetSight")
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "QC Checklist"
    ws.append(["#", "Check", "Item", "Expected", "Found", "Result", "Reason", "Confidence", "Detail", "Action / recapture", "Evidence"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0B1F33")
    for r in _rows(run):
        ws.append([r["row_no"], r["check"], r["name"], r["expected"], r["found"], r["verdict"], r.get("reason_code") or "",
                   round(r["confidence"], 2), r.get("detail") or "", r.get("action") or "", r["evidence"].get("snippet_path") or ""])
        ws.cell(ws.max_row, 6).fill = PatternFill("solid", fgColor=FILL.get(r["verdict"], "FFFFFF"))
        for c in ws[ws.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for col, wdt in zip("ABCDEFGHIJK", (5, 18, 30, 24, 28, 14, 14, 11, 60, 60, 22)):
        ws.column_dimensions[col].width = wdt
    meta = wb.create_sheet("Run")
    for k, v in (("Run ID", run["run_id"]), ("Parent run", run.get("parent_run_id") or "-"), ("Project", run["project"]),
                 ("Created", run["created_at"]), ("Profile", run["config_profile"]), ("Model hash", run["model_hash"]),
                 ("Checks run", ", ".join(run["checks_run"])), ("Timings (s)", str(run["timings"]))):
        meta.append([k, v])
    meta.append([])
    meta.append(["Inputs", "SHA-256", "Bytes"])
    for i in run["inputs"]:
        meta.append([f"{i['role']}: {i['filename']}", i["sha256"], i["bytes"]])
    for n in run.get("notes", []):
        meta.append(["Note", n])
    en = run.get("energy") or {}
    if en:
        meta.append(["Energy / time (CodeCarbon)", f"{en.get('energy_kwh') if en.get('energy_kwh') is not None else 'n/a'} kWh, "
                     f"{en.get('co2e_kg') if en.get('co2e_kg') is not None else 'n/a'} kg CO2e, {en.get('seconds')} s"])
    tools = wb.create_sheet("Tools")
    tools.append(["Tool / model", "Version", "Use"])
    tools.append(["OCR engine", run["perception"].get("ocr_version") or "none", "text recognition (local, offline)"])
    for t in TOOLS:
        tools.append(list(t))
    meta.column_dimensions["A"].width, meta.column_dimensions["B"].width = 36, 90
    tools.column_dimensions["A"].width, tools.column_dimensions["B"].width, tools.column_dimensions["C"].width = 34, 36, 70
    for sheet in (ws, meta, tools):
        _as_text(sheet)
    out = folder / "report.xlsx"
    wb.save(out)
    return out


def build_pdf(run: dict, folder: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    small = ss["BodyText"].clone("small", fontSize=8, leading=10)
    out = folder / "report.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"CabinetSight report {run['run_id']}")
    P = lambda t, st=None: Paragraph(t.replace("&", "&amp;").replace("<", "&lt;"), st or small)  # noqa: E731
    cnt: dict[str, int] = {}
    for r in run["results"]:
        cnt[r["verdict"]] = cnt.get(r["verdict"], 0) + 1
    el = [Paragraph("CabinetSight - Quality Control Inspection Report", ss["Title"]),
          P(f"Project: {run['project']}   |   Run: {run['run_id']}   |   {run['created_at']}", ss["BodyText"]),
          P(f"Parent run: {run.get('parent_run_id') or '-'}   |   Profile: {run['config_profile']}   |   Model hash: {run['model_hash']}", small),
          P("Inputs: " + "; ".join(f"{i['role']}={i['filename']} (sha256 {i['sha256'][:10]}...)" for i in run["inputs"]), small), Spacer(1, 4 * mm)]
    summ = [["PASS", "FAIL", "UNREADABLE", "CLOSED", "NOT AUTOMATED", "TOTAL"],
            [cnt.get("PASS", 0), cnt.get("FAIL", 0), cnt.get("UNREADABLE", 0), cnt.get("CLOSED", 0), cnt.get("NOT_AUTOMATED", 0), len(run["results"])]]
    t = Table(summ, hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1F33")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    el += [t, Spacer(1, 3 * mm), P("Human-in-the-loop: CabinetSight assists; the inspector signs off. UNREADABLE means the evidence was not strong enough to call - never a fault.")]
    ann = folder / "annotated.jpg"
    if ann.exists():
        el += [Spacer(1, 3 * mm), Paragraph("Annotated photo (box numbers = checklist row numbers)", ss["Heading3"]), Image(str(ann), width=180 * mm, height=130 * mm, kind="proportional")]
    el += [PageBreak(), Paragraph("QC checklist", ss["Heading2"])]
    rows = [["#", "Item", "Expected", "Found", "Result", "Reason"]]
    for r in run["results"]:
        rows.append([r["row_no"], P(r["name"]), P(r["expected"]), P(r["found"]), r["verdict"], r.get("reason_code") or ""])
    t = Table(rows, colWidths=[8 * mm, 52 * mm, 38 * mm, 40 * mm, 22 * mm, 22 * mm], repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1F33")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
          ("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, r in enumerate(run["results"], start=1):
        st.append(("BACKGROUND", (4, i), (4, i), colors.HexColor("#" + FILL.get(r["verdict"], "FFFFFF"))))
    t.setStyle(TableStyle(st))
    el.append(t)
    open_items = [r for r in run["results"] if r["verdict"] in ("FAIL", "UNREADABLE")]
    if open_items:
        el += [PageBreak(), Paragraph("Findings with proof", ss["Heading2"])]
    for r in open_items:
        sn = folder / (r["evidence"].get("snippet_path") or "none")
        blk = [Paragraph(f"#{r['row_no']}  {r['name']}  -  {r['verdict']}" + (f" ({r['reason_code']})" if r.get("reason_code") else ""), ss["Heading4"]),
               P(f"Expected: {r['expected']}   |   Found: {r['found']}   |   Confidence: {r['confidence']:.0%}"),
               P(r.get("detail") or ""), P("Action: " + (r.get("action") or "-"))]
        if sn.is_file():
            blk.append(Image(str(sn), width=70 * mm, height=45 * mm, kind="proportional", hAlign="LEFT"))
        el += blk + [Spacer(1, 3 * mm)]
    if run.get("parent_run_id"):
        el += [PageBreak(), Paragraph("Re-check: before vs after", ss["Heading2"])]
        rr = [["#", "Item", "Before", "After"]]
        for r in run["results"]:
            if r.get("before_verdict"):
                rr.append([r["row_no"], P(r["name"]), r["before_verdict"], r["verdict"]])
        t = Table(rr, repeatRows=1, colWidths=[10 * mm, 90 * mm, 40 * mm, 40 * mm])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        el.append(t)
        for r in run["results"]:
            b, a = folder / (r["evidence"].get("before_snippet") or "none"), folder / (r["evidence"].get("snippet_path") or "none")
            if b.is_file() and a.is_file():
                el += [Spacer(1, 2 * mm), P(f"#{r['row_no']} {r['name']}: before / after"),
                       Table([[Image(str(b), width=60 * mm, height=40 * mm, kind="proportional"), Image(str(a), width=60 * mm, height=40 * mm, kind="proportional")]])]
    el += [PageBreak(), Paragraph("Appendix - tools, models and versions used (declaration)", ss["Heading2"]),
           P(f"OCR engine this run: {run['perception'].get('ocr_version') or 'none'}.  Thresholds: {run['thresholds']}.")]
    en = run.get("energy") or {}
    if en:
        el.append(P(f"Energy / time this run ({en.get('tool') or 'time only'}): "
                    f"{('%.3g kWh' % en['energy_kwh']) if en.get('energy_kwh') is not None else 'n/a'}, "
                    f"{('%.3g kg CO2e' % en['co2e_kg']) if en.get('co2e_kg') is not None else 'n/a'}, {en.get('seconds')} s."))
    for n in run.get("notes", []):
        el.append(P("Note: " + n))
    for tname, ver, use in TOOLS:
        el.append(P(f"- {tname} {ver} - {use}"))
    doc.build(el)
    return out


def build_reports(run: dict, folder: Path) -> None:
    tmpl = None
    for i in run["inputs"]:
        if i["role"] == "checklist" and i["filename"].lower().endswith(".xlsx"):
            tmpl = (folder / "inputs" / f"checklist_{Path(i['filename']).name}").read_bytes()
    build_xlsx(run, folder, tmpl)
    build_pdf(run, folder)
