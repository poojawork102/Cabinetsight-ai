import pytest

from backend.engine.uploads import UploadError, validate


def test_rejects_executables_and_empty():
    with pytest.raises(UploadError):
        validate("photo", "x.jpg", b"MZ\x90\x00" + b"0" * 100)
    with pytest.raises(UploadError):
        validate("photo", "x.jpg", b"")
    with pytest.raises(UploadError):
        validate("photo", "x.jpg", b"#!/bin/sh\nrm -rf /")


def test_rejects_wrong_type_for_role():
    with pytest.raises(UploadError):
        validate("wire_list", "x.xlsx", b"%PDF-1.4 " + b"0" * 50)


def test_rejects_oversize(monkeypatch):
    from backend.engine import uploads
    monkeypatch.setattr(uploads, "MAX_UPLOAD_MB", 0)
    with pytest.raises(UploadError):
        validate("photo", "x.jpg", b"\xff\xd8\xff" + b"0" * 10)


def test_webp_photo_accepted():
    import cv2
    import numpy as np
    ok, buf = cv2.imencode(".webp", np.full((64, 64, 3), 128, np.uint8))
    assert ok and validate("photo", "p.webp", buf.tobytes()) == "webp"
