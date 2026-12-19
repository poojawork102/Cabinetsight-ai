"""Text normalisation and similarity for OCR tags (shared by parsers and plug-ins)."""
from __future__ import annotations

import re

from rapidfuzz import fuzz

_CONFUSABLE = str.maketrans({"O": "0", "I": "1", "L": "1", "|": "1", "S": "5"})
TAG_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_./+]{0,15}$")


def clean(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").upper().replace("—", "-").replace("–", "-"))


def norm(text: str) -> str:
    return clean(text).translate(_CONFUSABLE)


def sim(a: str, b: str) -> float:
    """Similarity 0..1 on confusable-normalised strings."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return fuzz.ratio(a, b) / 100.0


def is_tag(text: str) -> bool:
    t = clean(text)
    return bool(TAG_RE.match(t)) and any(c.isalnum() for c in t) and len(t) >= 2


_KINDS = [
    (r"^PS|^PSU|^SMPS", "power supply"), (r"^CB|^MCB|^MCCB|^RCD|^F\d", "breaker"),
    (r"^X\d|^TB|^XT", "terminal block"), (r"^PE$|^N$|^EARTH", "earth bar"),
    (r"^K\d|^KA|^KM", "relay/contactor"), (r"^PLC|^CPU", "controller"),
    (r"^HMI", "hmi"), (r"^D\d|^LED", "indicator"),
]


def kind_of(tag: str) -> str:
    t = clean(tag)
    for pat, kind in _KINDS:
        if re.search(pat, t):
            return kind
    return "device"
