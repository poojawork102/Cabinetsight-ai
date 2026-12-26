"""The OCR model takes seconds to load. Nothing may mistake "still loading" for "no OCR": that turns every label Unreadable."""
import sys
import threading
import time
import types

from backend.cv import ocr_engine


def _slow_easyocr(monkeypatch, seconds):
    made = []

    class Reader:
        def __init__(self, *a, **k):
            made.append(1)
            time.sleep(seconds)
    monkeypatch.setitem(sys.modules, "easyocr", types.SimpleNamespace(Reader=Reader, __version__="test"))
    return made


def test_callers_during_loading_wait_for_the_engine(monkeypatch):
    made = _slow_easyocr(monkeypatch, 0.4)
    engine, seen = ocr_engine.OCREngine("easyocr"), []
    threads = [threading.Thread(target=lambda: seen.append((engine.available, engine.version))) for _ in range(5)]
    for t in threads:
        t.start()
        time.sleep(0.05)
    [t.join() for t in threads]
    assert seen == [(True, "easyocr test")] * 5 and len(made) == 1


def test_a_failed_engine_is_logged_and_the_next_one_is_used(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("weights are damaged")
    monkeypatch.setitem(sys.modules, "easyocr", types.SimpleNamespace(Reader=boom, __version__="test"))
    monkeypatch.setitem(sys.modules, "pytesseract", types.SimpleNamespace(get_tesseract_version=lambda: "5"))
    monkeypatch.setitem(sys.modules, "paddleocr", None)
    engine = ocr_engine.OCREngine("auto")
    assert engine.available and engine.name == "tesseract"
    assert "weights are damaged" in caplog.text


def test_the_server_is_ready_only_after_the_engine_loaded(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    _slow_easyocr(monkeypatch, 0.3)
    engine = ocr_engine.OCREngine("easyocr")
    monkeypatch.setattr(main, "get_engine", lambda: engine)
    with TestClient(main.app):
        assert engine._init_done and engine.name == "easyocr"
