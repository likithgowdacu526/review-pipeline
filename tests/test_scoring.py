"""Tests for Phase 3 Transparent Heuristic Quality Scoring."""

from __future__ import annotations

from src.metrics import compute_metrics
from src.scoring import calculate_quality_score


def test_clean_code_scores_high():
    clean_py = (
        "def add_numbers(first: int, second: int) -> int:\n"
        "    \"\"\"Return the sum of two integers.\"\"\"\n"
        "    return first + second\n"
    )
    metrics = compute_metrics(clean_py, "python")
    score_info = calculate_quality_score([], metrics)
    assert score_info["score"] >= 90.0
    assert score_info["category"] == "Excellent"
    assert "not an industry-standard certification" in score_info["disclaimer"].lower()


def test_vulnerable_code_penalized_transparently():
    bad_py = "def f(x=[]):\n    return eval('1')\n"
    metrics = compute_metrics(bad_py, "python")
    findings = [
        {"line": 1, "type": "logic", "severity": "High", "description": "Mutable default", "why_problem": "State leak", "suggestion": "Use None"},
        {"line": 2, "type": "security", "severity": "Critical", "description": "eval() used", "why_problem": "RCE", "suggestion": "Remove eval"},
    ]
    score_info = calculate_quality_score(findings, metrics)
    assert score_info["score"] <= 70.0
    assert score_info["penalties"]["bugs"] == 30.0
    assert any("Critical" in r for r in score_info["reduction_reasons"])
    assert any("High" in r for r in score_info["reduction_reasons"])
