"""Regression tests for in-place upgrade, Dropbox discovery, and PDF OCR."""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from local_docs_mcp.dropbox import discover_dropbox
from local_docs_mcp.extract import tesseract_languages, tesseract_executable
from local_docs_mcp.indexer import scan
from local_docs_mcp.store import connect, initialize, search, stats


def test_detect_current_user_dropbox(monkeypatch, tmp_path):
    root = tmp_path / "Dropbox"
    root.mkdir()
    (root / "readme.txt").write_text("the current user owns this folder", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("DROPBOX_DOC_ROOT", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert discover_dropbox() == root.resolve()
    db = tmp_path / "state.sqlite"
    result = scan(None, db)
    assert result["updated"] == 1
    with connect(db, readonly=True) as con:
        assert stats(con)["root"] == str(root.resolve())
        assert search(con, "current")


def test_detect_dropbox_info_json(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "emptyhome"))
    monkeypatch.delenv("DROPBOX_DOC_ROOT", raising=False)
    appdata = tmp_path / "AppData"
    location = tmp_path / "Dropbox (Personal)"
    location.mkdir()
    info = appdata / "Dropbox" / "info.json"
    info.parent.mkdir(parents=True)
    info.write_text(json.dumps({"personal": {"path": str(location)}}), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert discover_dropbox() == location.resolve()


def test_multiple_dropbox_roots_require_explicit_choice(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "absent"))
    monkeypatch.delenv("DROPBOX_DOC_ROOT", raising=False)
    config_dir = tmp_path / "AppData" / "Dropbox"
    config_dir.mkdir(parents=True)
    one, two = tmp_path / "Dropbox (Personal)", tmp_path / "Dropbox (Business)"
    one.mkdir()
    two.mkdir()
    (config_dir / "info.json").write_text(json.dumps({
        "personal": {"path": str(one)}, "business": {"path": str(two)}
    }), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(config_dir.parent))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(ValueError, match="Several Dropbox folders"):
        discover_dropbox()


def test_schema_migration_preserves_document_id(tmp_path):
    db = tmp_path / "legacy.sqlite"
    with connect(db) as con:
        con.executescript("""
        CREATE TABLE documents (
          id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE,
          relpath TEXT NOT NULL, filename TEXT NOT NULL, ext TEXT NOT NULL,
          bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, body TEXT NOT NULL,
          indexed_ns INTEGER NOT NULL, scan_generation INTEGER NOT NULL
        );
        INSERT INTO documents VALUES (17, 'x.pdf', 'x.pdf', 'x.pdf', 'pdf', 100, 10, 'old content', 1, 0);
        """)
        initialize(con)
        row = con.execute("SELECT id,extract_profile FROM documents WHERE path='x.pdf'").fetchone()
        assert (row["id"], row["extract_profile"]) == (17, "")


def _make_image_pdf(pdf: Path) -> None:
    """PDF with an image of words, not a selectable text layer."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (1500, 320), "white")
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 50)
    except OSError:
        font = ImageFont.load_default()
    draw.text((45, 90), "Factuur 9482 is betaald", font=font, fill="black")
    c = canvas.Canvas(str(pdf), pagesize=(750, 180))
    c.drawImage(ImageReader(im), 0, 0, width=750, height=180)
    c.save()


@pytest.mark.skipif(
    not {"nld", "eng"}.issubset(tesseract_languages(tesseract_executable())),
    reason="Tesseract with nld+eng needed for full OCR integration test",
)
def test_scanned_pdf_ocr_and_upgrade(tmp_path):
    root = tmp_path / "Dropbox"
    root.mkdir()
    _make_image_pdf(root / "scanned.pdf")
    db = tmp_path / "index.sqlite"
    assert scan(str(root), db, ocr_enabled=False)["updated"] == 1
    with connect(db, readonly=True) as con:
        assert not search(con, "9482")
    # Same unchanged PDF must be reprocessed after enabling OCR, without --root.
    result = scan(None, db)
    assert result["updated"] == 1
    with connect(db, readonly=True) as con:
        found = search(con, "9482")
        assert len(found) == 1
        id_before = found[0]["id"]
    assert scan(None, db)["unchanged"] == 1
    with connect(db, readonly=True) as con:
        assert search(con, "9482")[0]["id"] == id_before


# --- Tesseract subprocess window suppression (Windows console flash fix) ---

def test_no_window_flags_pins_platform() -> None:
    import subprocess

    import local_docs_mcp.extract as extract_mod

    assert extract_mod._NO_WINDOW_FLAGS == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_run_tesseract_forwards_no_window_flag(monkeypatch) -> None:
    import local_docs_mcp.extract as extract_mod

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(extract_mod.subprocess, "run", fake_run)
    extract_mod._run_tesseract(["tesseract", "--list-langs"], capture_output=True, timeout=15)
    assert calls == [(["tesseract", "--list-langs"], {"capture_output": True, "timeout": 15, "creationflags": extract_mod._NO_WINDOW_FLAGS})]


def test_tesseract_languages_routes_through_no_window_helper(monkeypatch) -> None:
    import local_docs_mcp.extract as extract_mod

    captured = []

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="eng\nnld\n", stderr="")

    monkeypatch.setattr(extract_mod.subprocess, "run", fake_run)
    langs = extract_mod.tesseract_languages("my-tesseract.exe")
    assert langs == {"eng", "nld"}
    assert captured[0][0] == ["my-tesseract.exe", "--list-langs"]
    assert captured[0][1]["creationflags"] == extract_mod._NO_WINDOW_FLAGS


def test_ocr_page_forwards_no_window_flag(monkeypatch) -> None:
    import sys
    import types

    import local_docs_mcp.extract as extract_mod

    fake_updf = types.SimpleNamespace(csGRAY="gray")
    monkeypatch.setitem(sys.modules, "pymupdf", fake_updf)

    class FakePixmap:
        def tobytes(self, _fmt):
            return b"png-bytes"

    class FakePage:
        def get_pixmap(self, **kwargs):
            return FakePixmap()

    captured = []

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout=b"hello world", stderr=b"")

    monkeypatch.setattr(extract_mod.subprocess, "run", fake_run)
    text = extract_mod._ocr_page(FakePage(), executable="tesseract.exe", languages="nld+eng")
    assert text == "hello world"
    assert captured[0][0] == ["tesseract.exe", "stdin", "stdout", "-l", "nld+eng"]
    assert captured[0][1]["creationflags"] == extract_mod._NO_WINDOW_FLAGS
    assert captured[0][1]["input"] == b"png-bytes"
