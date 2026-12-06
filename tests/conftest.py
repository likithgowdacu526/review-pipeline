"""Shared pytest fixtures for PROGRAM 04 — THE REVIEW PIPELINE."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app


@pytest.fixture
def tmp_db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_reviews.db"


@pytest.fixture
def tmp_reports_dir(tmp_path: Path) -> Path:
    rdir = tmp_path / "reports"
    rdir.mkdir(parents=True, exist_ok=True)
    return rdir


@pytest.fixture
def client(tmp_db_path: Path, tmp_reports_dir: Path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(tmp_db_path),
            "REPORTS_DIR": str(tmp_reports_dir),
        }
    )
    with app.test_client() as test_client:
        yield test_client
