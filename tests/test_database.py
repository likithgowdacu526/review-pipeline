"""Tests for SQLite Database Persistence and Flask End-to-End Workflow."""

from __future__ import annotations

import io
from pathlib import Path

from src.database import (
    delete_review,
    get_dashboard_stats,
    get_review,
    get_runtime_settings,
    list_reviews,
    save_review,
    save_runtime_settings,
)
from src.metrics import compute_metrics
from src.scoring import calculate_quality_score


def test_database_crud_and_dashboard_stats(tmp_db_path: Path):
    code = "def f():\n    return eval('2+2')\n"
    metrics = compute_metrics(code, "python")
    findings = [
        {
            "line": 2,
            "type": "security",
            "severity": "Critical",
            "description": "eval() used",
            "why_problem": "Code injection",
            "suggestion": "Avoid eval",
            "source": "static",
        }
    ]
    score = calculate_quality_score(findings, metrics)

    rev_id = save_review(
        {
            "filename": "app_test.py",
            "language": "python",
            "input_method": "upload",
            "sha256": "deadbeef",
            "analysis_mode": "Static Analysis Only",
            "original_code": code,
            "understanding": {"purpose": "Test", "entry_points": ["f"], "external_dependencies": []},
            "findings": findings,
            "summary": {
                "total": 1,
                "severity_counts": {"Low": 0, "Medium": 0, "High": 0, "Critical": 1},
                "category_counts": {"syntax": 0, "logic": 0, "security": 1, "performance": 0, "style": 0},
            },
            "metrics_before": metrics,
            "score_before": score,
            "report_summary": {"executive_summary": "1 critical issue.", "recommendations": ["Remove eval."]},
        },
        tmp_db_path,
    )

    loaded = get_review(rev_id, tmp_db_path)
    assert loaded is not None
    assert loaded["filename"] == "app_test.py"

    listed = list_reviews(language="python", search="app_test", db_path=tmp_db_path)
    assert len(listed) == 1

    stats = get_dashboard_stats(tmp_db_path)
    assert stats["total_reviews"] == 1
    assert stats["critical_issues"] == 1
    assert stats["total_bugs"] == 1

    assert delete_review(rev_id, tmp_db_path) is True
    assert get_review(rev_id, tmp_db_path) is None


def test_settings_never_store_api_key(client, tmp_db_path: Path):
    res = client.post("/api/settings", json={"openai_api_key": "sk-secret-test"})
    assert res.status_code == 400

    res_ok = client.post("/api/settings", json={"openai_model": "gpt-4o", "max_upload_kb": 128})
    assert res_ok.status_code == 200
    saved = get_runtime_settings(tmp_db_path)
    assert saved["openai_model"] == "gpt-4o"
    assert saved["max_upload_kb"] == 128


def test_flask_end_to_end_upload_confirm_refactor_and_reports(client):
    # 1. Upload vulnerable Python snippet -> staged preview
    sample = Path(__file__).resolve().parent.parent / "examples" / "vulnerable.py"
    data = {"file": (io.BytesIO(sample.read_bytes()), "vulnerable.py")}
    ingest_res = client.post("/api/ingest", data=data, content_type="multipart/form-data")
    assert ingest_res.status_code == 200
    ingest_json = ingest_res.get_json()
    assert ingest_json["ok"] is True
    staged_id = ingest_json["staged_id"]

    # 2. Confirm and run full pipeline
    run_res = client.post("/api/reviews/run", json={"staged_id": staged_id, "run_refactoring": False})
    assert run_res.status_code == 200
    run_json = run_res.get_json()
    review_id = run_json["review_id"]
    assert run_json["review"]["summary"]["total"] >= 4

    # 3. Apply deterministic static cleanup on Refactoring endpoint + verify re-analysis
    ref_res = client.post(f"/api/reviews/{review_id}/refactor", json={"mode": "static"})
    assert ref_res.status_code == 200
    ref_json = ref_res.get_json()
    assert ref_json["review"]["refactored_code"] is not None
    assert ref_json["review"]["reanalysis"] is not None
    # Original source must remain untouched
    assert ref_json["review"]["original_code"] == sample.read_text(encoding="utf-8")

    # 4. Download reports in JSON, Markdown, and HTML
    for fmt in ("json", "markdown", "html"):
        dl = client.get(f"/api/reports/{review_id}/download/{fmt}")
        assert dl.status_code == 200
        assert len(dl.data) > 100

    # 5. Verify all 7 sidebar pages render 200 OK
    for path in ("/", "/review", "/history", "/refactoring", "/metrics", "/reports", "/settings"):
        page = client.get(path)
        assert page.status_code == 200


def test_flask_javascript_paste_cancel_and_manual_reanalysis(client):
    sample_js = (Path(__file__).resolve().parent.parent / "examples" / "vulnerable.js").read_text(
        encoding="utf-8"
    )
    # Stage and cancel
    stage1 = client.post(
        "/api/ingest",
        json={"source_code": sample_js, "language": "javascript", "filename": "vulnerable.js"},
    )
    assert stage1.status_code == 200
    sid1 = stage1.get_json()["staged_id"]
    cancel_res = client.post("/api/ingest/cancel", json={"staged_id": sid1})
    assert cancel_res.status_code == 200
    assert cancel_res.get_json()["cancelled"] is True
    # Confirming cancelled id returns 404
    assert client.post("/api/reviews/run", json={"staged_id": sid1}).status_code == 404

    # Re-stage and run JS review
    stage2 = client.post(
        "/api/ingest",
        json={"source_code": sample_js, "language": "javascript", "filename": "vulnerable.js"},
    )
    sid2 = stage2.get_json()["staged_id"]
    run_res = client.post("/api/reviews/run", json={"staged_id": sid2, "run_refactoring": False})
    assert run_res.status_code == 200
    rev = run_res.get_json()["review"]
    assert rev["language"] == "javascript"
    assert rev["metrics_before"]["maintainability"]["available"] is False
    assert rev["summary"]["total"] >= 4

    # Manual re-analysis with cleaned JS code
    clean_js = "function renderUserProfile(user) {\n  return user.name;\n}\n"
    re_res = client.post(
        f"/api/reviews/{rev['id']}/reanalyze", json={"refactored_code": clean_js}
    )
    assert re_res.status_code == 200
    updated = re_res.get_json()["review"]
    assert updated["reanalysis"]["appears_successful"] is True
    assert updated["score_after"]["score"] > updated["score_before"]["score"]
    assert updated["original_code"] == sample_js

