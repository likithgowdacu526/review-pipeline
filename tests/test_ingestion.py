"""Tests for Phase 2 Source Code Ingestion and security guards."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from werkzeug.datastructures import FileStorage

from src.ingestion import IngestionError, ingest_pasted_code, ingest_uploaded_file


def test_valid_python_file_upload():
    content = b"def add(a, b):\n    return a + b\n"
    storage = FileStorage(stream=io.BytesIO(content), filename="../unsafe_path/sample.py")
    ingested = ingest_uploaded_file(storage)

    assert ingested.language == "python"
    assert ingested.input_method == "upload"
    assert ingested.filename.endswith(".py")
    assert "/" not in ingested.filename
    assert ingested.line_count == 2
    assert ingested.numbered_lines[0] == {"number": 1, "text": "def add(a, b):"}


def test_valid_javascript_paste():
    code = "function greet(name) {\n  return `Hello ${name}`;\n}\n"
    ingested = ingest_pasted_code(code, language="javascript", filename="greet")

    assert ingested.language == "javascript"
    assert ingested.filename == "greet.js"
    assert ingested.input_method == "paste"
    assert ingested.line_count == 3


def test_missing_file_rejected():
    with pytest.raises(IngestionError, match="No file was provided"):
        ingest_uploaded_file(None)


def test_empty_source_rejected():
    storage = FileStorage(stream=io.BytesIO(b"   \n\t "), filename="empty.py")
    with pytest.raises(IngestionError, match="empty|whitespace"):
        ingest_uploaded_file(storage)

    with pytest.raises(IngestionError, match="empty|whitespace"):
        ingest_pasted_code("", language="python")


def test_invalid_file_type_rejected():
    storage = FileStorage(stream=io.BytesIO(b"echo hello"), filename="script.sh")
    with pytest.raises(IngestionError, match="Invalid file extension"):
        ingest_uploaded_file(storage)


def test_oversized_upload_rejected():
    big_code = b"x = 1\n" * 500
    storage = FileStorage(stream=io.BytesIO(big_code), filename="big.py")
    with pytest.raises(IngestionError, match="exceeds maximum"):
        ingest_uploaded_file(storage, max_bytes=100)


def test_uploaded_code_is_never_executed(tmp_path: Path):
    marker = tmp_path / "executed.txt"
    payload = f"from pathlib import Path\nPath({str(marker)!r}).write_text('pwned')\n".encode("utf-8")
    storage = FileStorage(stream=io.BytesIO(payload), filename="danger.py")

    ingested = ingest_uploaded_file(storage)
    assert ingested.language == "python"
    assert not marker.exists()
