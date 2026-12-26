"""Upload validation: size, type sniffing, executable rejection (FR-03, NFR-12)."""
from __future__ import annotations

import hashlib
import io
import warnings
import zipfile

from ..config import MAX_MEGAPIXELS, MAX_UPLOAD_MB


class UploadError(ValueError):
    pass


_EXEC = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa", b"PK\x03\x04\x14\x00\x08\x00")  # last: jar-ish marker is checked below


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sniff(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:4] == b"%PDF":
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return "bad"
        return "xlsx" if any(n.startswith("xl/") for n in names) else "zip"
    if data[:2] == b"MZ" or data[:4] == b"\x7fELF" or data[:2] == b"#!":
        return "exec"
    try:
        data[:4096].decode("utf-8")
        return "text"
    except UnicodeDecodeError:
        return "binary"


ALLOWED = {
    "photo": {"jpeg", "png", "webp"}, "closeup": {"jpeg", "png", "webp"}, "ga": {"pdf", "jpeg", "png", "webp"},
    "wire_list": {"xlsx", "text"}, "label_list": {"xlsx", "text"}, "checklist": {"xlsx", "text"},
}


def validate(role: str, filename: str, data: bytes) -> str:
    if not data:
        raise UploadError(f"{filename or role}: file is empty")
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadError(f"{filename}: larger than the {MAX_UPLOAD_MB} MB limit")
    kind = sniff(data)
    if kind in ("exec", "zip") or kind == "bad":
        raise UploadError(f"{filename}: rejected (executable or unsupported archive content)")
    if kind not in ALLOWED.get(role, set()):
        raise UploadError(f"{filename}: unsupported or corrupt file for {role.replace('_', ' ')} (detected {kind}); "
                          f"accepted: {', '.join(sorted(ALLOWED.get(role, [])))}")
    if kind == "text" and role in ("wire_list", "label_list", "checklist") and not filename.lower().endswith((".csv", ".txt")):
        raise UploadError(f"{filename}: text content must be a .csv file")
    return kind


def check_pixels(data: bytes, name: str) -> None:
    """Reads only the header: a few hundred KB can otherwise unpack into gigabytes."""
    from PIL import Image
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            w, h = Image.open(io.BytesIO(data)).size
    except Image.DecompressionBombError:
        w = h = 10 ** 6
    except Exception:  # noqa: BLE001 - not readable here: the real decoder reports it
        return
    if w * h > MAX_MEGAPIXELS * 1_000_000:
        raise UploadError(f"{name}: the image is larger than {MAX_MEGAPIXELS} megapixels - please send a smaller copy")
