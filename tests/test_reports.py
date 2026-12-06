"""Tests for Phase 4 Review Report Generation (JSON, Markdown, HTML)."""

from __future__ import annotations

import json
from pathlib import Path

from src.database import get_review, save_review
from src.metrics import compute_metrics
from src.report_generator import generate_and_save_report
from src.scoring import calculate_quality_score


def _sample_review_record() -> dict:
    code = "def greet(name):\n    \"\"\"Greet user.\"\"\"\n    return f'Hi {name}'\n"
    metrics = compute_metrics(code, "python")
    score = calculate_quality_score([], metrics)
    return {
        "filename": "greet.py",
        "language": "python",
        "input_method": "paste",
        "sha256": "abc123def456",
        "analysis_mode": "Static Analysis Only",
        "ai_model": None,
        "original_code": code,
        "refactored_code": None,
        "understanding": {"purpose": "Greeting helper", "entry_points": ["greet"], "external_dependencies": []},
        "findings": [],
        "summary": {
            "total": 0,
            "severity_counts": {"Low": 0, "Medium": 0, "High": 0, "Critical": 0},
            "category_counts": {"syntax": 0, "logic": 0, "security": 0, "performance": 0, "style": 0},
        },
        "metrics_before": metrics,
        "metrics_after": None,
        "score_before": score,
        "score_after": None,
        "refactoring": None,
        "reanalysis": None,
        "report_summary": {"executive_summary": "Clean module.", "recommendations": ["Keep adding tests."]},
    }


def test_generate_json_markdown_and_html_reports(tmp_db_path: Path, tmp_reports_dir: Path):
    rev_id = save_review(_sample_review_record(), tmp_db_path)
    review = get_review(rev_id, tmp_db_path)
    assert review is not None

    json_path, _, json_txt = generate_and_save_report(review, "json", tmp_reports_dir)
    md_path, _, md_txt = generate_and_save_report(review, "markdown", tmp_reports_dir)
    html_path, _, html_txt = generate_and_save_report(review, "html", tmp_reports_dir)

    assert json_path.exists()
    assert md_path.exists()
    assert html_path.exists()

    parsed = json.loads(json_txt)
    assert "1_project_and_source_info" in parsed
    assert "15_recommendations_for_further_improvement" in parsed
    assert "## 14. Final Quality Score" in md_txt
    assert "PROGRAM 04" in html_txt
