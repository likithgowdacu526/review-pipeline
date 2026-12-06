"""Tests for Phase 3 Static Code Quality Metrics."""

from __future__ import annotations

from src.metrics import compare_metrics, compute_duplicate_code_percentage, compute_metrics


def test_python_complexity_loc_and_maintainability():
    code = (
        "def classify(n):\n"
        "    \"\"\"Classify integer sign and parity.\"\"\"\n"
        "    if n < 0:\n"
        "        return 'negative'\n"
        "    elif n == 0:\n"
        "        return 'zero'\n"
        "    elif n % 2 == 0:\n"
        "        return 'even'\n"
        "    return 'odd'\n"
    )
    m = compute_metrics(code, "python")
    assert m["language"] == "python"
    assert m["cyclomatic_complexity"]["average"] >= 4
    assert m["lines_of_code"]["sloc"] >= 7
    assert m["maintainability"]["available"] is True
    assert isinstance(m["maintainability"]["index"], float)


def test_javascript_complexity_and_unavailable_maintainability():
    js_code = (
        "function evaluateScore(score, bonus) {\n"
        "  if (score > 80 && bonus) {\n"
        "    return 'A';\n"
        "  } else if (score > 60) {\n"
        "    return 'B';\n"
        "  }\n"
        "  return 'C';\n"
        "}\n"
    )
    m = compute_metrics(js_code, "javascript")
    assert m["language"] == "javascript"
    assert m["cyclomatic_complexity"]["max"] >= 3
    assert m["lines_of_code"]["sloc"] >= 6
    assert m["maintainability"]["available"] is False
    assert m["maintainability"]["index"] is None
    assert "unavailable" in m["maintainability"]["note"].lower()


def test_duplicate_code_percentage_and_deltas():
    dup_code = (
        "a = fetch_record_from_store(1)\n"
        "b = validate_record_payload(a)\n"
        "save_record_to_archive(b)\n"
        "x = fetch_record_from_store(1)\n"
        "b = validate_record_payload(a)\n"
        "save_record_to_archive(b)\n"
    )
    dup = compute_duplicate_code_percentage(dup_code, "python")
    assert dup["duplicate_percentage"] > 30.0
    assert dup["duplicated_lines"] >= 2

    clean_code = "def clean():\n    \"\"\"Clean.\"\"\"\n    return 42\n"
    m_before = compute_metrics(dup_code, "python")
    m_after = compute_metrics(clean_code, "python")
    delta = compare_metrics(m_before, m_after)
    assert delta["available"] is True
    assert delta["duplicate_percentage_delta"] < 0
