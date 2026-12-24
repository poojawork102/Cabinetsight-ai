"""Wire / label list parsing with column auto-mapping (FR-14..16)."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from rapidfuzz import fuzz

LABEL_COLUMNS = {
    "device": ["device", "component", "item", "name", "description", "part"],
    "label": ["expected label", "label", "tag", "marking", "designation", "id"],
    "position": ["position", "location", "rail", "zone", "slot"],
}
WIRE_COLUMNS = {
    "wire_id": ["wire id", "wire", "wire no", "wire number", "id", "no", "cable"],
    "from": ["from", "source", "start", "src"],
    "to": ["to", "destination", "dest", "end", "dst"],
    "colour": ["color", "colour", "wire colour", "wire color", "insulation"],
    "ferrule": ["ferrule id", "ferrule", "ferrule marking", "marking", "sleeve", "end marking"],
}
CHECKLIST_COLUMNS = {"item": ["item", "check item", "description", "check", "name"], "type": ["type", "category", "check type"]}
KNOWN_COLOURS = {"red", "blue", "green", "yellow", "black", "white", "brown", "orange", "grey", "gray", "violet", "pink"}


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)
    mapping: dict = field(default_factory=dict)      # canonical -> source header
    mapping_confidence: float = 1.0
    skipped: list[str] = field(default_factory=list)  # rows we could not use (listed, never dropped silently)
    mapping_source: str = "auto"                       # auto | saved | user


SPECS = {"label_list": LABEL_COLUMNS, "wire_list": WIRE_COLUMNS, "checklist": CHECKLIST_COLUMNS}
REQUIRED = {"label_list": "label", "wire_list": "wire_id", "checklist": "item"}


def resolve_mapping(kind: str, headers: list[str], override: dict | None = None) -> tuple[dict, float, str]:
    """user-confirmed mapping > saved mapping for these headers > fuzzy auto-map (FR-14/15)."""
    from . import mapping as store
    if override:
        bad = [h for h in override.values() if h not in headers]
        if bad:
            raise ValueError(f"mapping refers to columns that are not in the file: {', '.join(bad)}")
        return dict(override), 1.0, "user"
    saved = store.load(kind, headers)
    if saved:
        return saved, 1.0, "saved"
    m, c = automap(headers, SPECS[kind])
    return m, c, "auto"


def read_table(data: bytes, filename: str) -> Table:
    name = filename.lower()
    if name.endswith(".csv") or (not name.endswith((".xlsx", ".xlsm", ".xls")) and not data[:2] == b"PK"):
        text = data.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        grid = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    elif name.endswith(".xls"):
        raise ValueError(f"{filename}: legacy .xls is not supported - save it as .xlsx or .csv")
    else:
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        grid = [["" if c is None else str(c).strip() for c in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
    grid = [r for r in grid if any(c for c in r)]
    if not grid:
        raise ValueError(f"{filename}: no rows found")
    return Table(grid[0], grid[1:])


def automap(headers: list[str], spec: dict[str, list[str]]) -> tuple[dict, float]:
    mapping, scores, used = {}, [], set()
    for canon, syns in spec.items():
        best, best_i = 0.0, -1
        for i, h in enumerate(headers):
            if i in used:
                continue
            s = max(fuzz.ratio(h.lower().strip(), syn) for syn in syns)
            if s > best:
                best, best_i = s, i
        if best_i >= 0 and best >= 60:
            mapping[canon] = headers[best_i]
            used.add(best_i)
            scores.append(best / 100)
    conf = sum(scores) / len(scores) if scores else 0.0     # mean similarity of the columns we did map
    return mapping, round(conf, 3)


def _cell(row, headers, mapping, key):
    h = mapping.get(key)
    if h is None:
        return ""
    i = headers.index(h)
    return row[i].strip() if i < len(row) else ""


def parse_label_list(data: bytes, filename: str, mapping_override: dict | None = None) -> Parsed:
    t = read_table(data, filename)
    mapping, conf, src = resolve_mapping("label_list", t.headers, mapping_override)
    out = Parsed(mapping=mapping, mapping_confidence=conf, mapping_source=src)
    if "label" not in mapping:
        raise ValueError(f"{filename}: cannot find a label column (headers: {', '.join(t.headers)})")
    for i, r in enumerate(t.rows, start=2):
        label = _cell(r, t.headers, mapping, "label")
        if not label:
            out.skipped.append(f"row {i}: empty label")
            continue
        dev = _cell(r, t.headers, mapping, "device") or label
        out.rows.append({"device": dev, "label": label, "position": _cell(r, t.headers, mapping, "position"), "row": i})
    return out


def parse_wire_list(data: bytes, filename: str, mapping_override: dict | None = None) -> Parsed:
    t = read_table(data, filename)
    mapping, conf, src = resolve_mapping("wire_list", t.headers, mapping_override)
    out = Parsed(mapping=mapping, mapping_confidence=conf, mapping_source=src)
    if "wire_id" not in mapping:
        raise ValueError(f"{filename}: cannot find a wire id column (headers: {', '.join(t.headers)})")
    for i, r in enumerate(t.rows, start=2):
        wid = _cell(r, t.headers, mapping, "wire_id")
        if not wid:
            out.skipped.append(f"row {i}: empty wire id")
            continue
        colour = _cell(r, t.headers, mapping, "colour").lower().replace("gray", "grey")
        out.rows.append({
            "wire_id": wid, "from": _cell(r, t.headers, mapping, "from"), "to": _cell(r, t.headers, mapping, "to"),
            "colour": colour if colour in KNOWN_COLOURS else "", "colour_raw": colour,
            "ferrule": _cell(r, t.headers, mapping, "ferrule"), "row": i,
        })
        if colour and colour not in KNOWN_COLOURS:
            out.skipped.append(f"row {i}: colour '{colour}' is not in the supported palette (not checked)")
    return out


def parse_checklist(data: bytes, filename: str, mapping_override: dict | None = None) -> Parsed:
    """Organiser checklist template (FR-04/16): every row is kept and mapped to a check or NOT_AUTOMATED."""
    t = read_table(data, filename)
    mapping, conf, src = resolve_mapping("checklist", t.headers, mapping_override)
    out = Parsed(mapping=mapping, mapping_confidence=conf, mapping_source=src)
    for i, r in enumerate(t.rows, start=2):
        item = _cell(r, t.headers, mapping, "item") or (r[0] if r else "")
        out.rows.append({"item": item, "type": _cell(r, t.headers, mapping, "type"), "row": i})
    return out


def map_row_to_check(item: str, typ: str = "") -> str | None:
    s = f"{typ} {item}".lower()
    for key, check in (("ferrule", "ferrule"), ("label", "label"), ("colour", "wire_colour"), ("color", "wire_colour"),
                       ("align", "alignment"), ("present", "ga_presence"), ("install", "ga_presence"),
                       ("order", "ga_presence"), ("device", "ga_presence")):
        if key in s:
            return check
    return None
