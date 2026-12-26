"""Column-mapping preview, confirmation and reuse (FR-14/15).

A mapping the user confirmed is stored per header signature, so the next file with the same columns needs no questions."""
from __future__ import annotations

import hashlib
import json
import threading

from .. import config
from .lists import REQUIRED, SPECS, automap, read_table

_lock = threading.Lock()


def _file():
    return config.DATA_DIR / "mappings.json"


def signature(kind: str, headers: list[str]) -> str:
    return hashlib.sha1((kind + "|" + "|".join(h.strip().lower() for h in headers)).encode(), usedforsecurity=False).hexdigest()[:16]


def _read() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load(kind: str, headers: list[str]) -> dict | None:
    rec = _read().get(signature(kind, headers))
    if rec and all(h in headers for h in rec["mapping"].values()):
        return rec["mapping"]
    return None


def save(kind: str, headers: list[str], mapping: dict) -> None:
    with _lock:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = _read()
        data[signature(kind, headers)] = {"kind": kind, "headers": headers, "mapping": mapping}
        _file().write_text(json.dumps(data, indent=1), encoding="utf-8")


def preview(kind: str, data: bytes, filename: str) -> dict:
    if kind not in SPECS:
        raise ValueError(f"unknown list kind '{kind}'")
    t = read_table(data, filename)
    saved = load(kind, t.headers)
    auto, conf = automap(t.headers, SPECS[kind])
    mapping, source = (saved, "saved") if saved else (auto, "auto")
    if saved:
        conf = 1.0
    need = REQUIRED[kind]
    return {
        "kind": kind, "headers": t.headers, "source": source, "confidence": conf,
        "fields": [{"name": f, "required": f == need, "header": mapping.get(f)} for f in SPECS[kind]],
        "needs_confirmation": source != "saved" and (conf < config.MAPPING_CONFIRM_THRESHOLD or need not in mapping),
        "sample": t.rows[:3],
    }
