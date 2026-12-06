"""Tests for Bug Detection, Classification, JSON Validation, and Refactoring Validation."""

from __future__ import annotations

import pytest

from src.ai_reviewer import extract_json_object
from src.classifier import merge_and_classify_findings, summarize_findings, validate_findings_payload
from src.reanalysis import run_reanalysis
from src.refactor import apply_deterministic_safe_fixes, validate_refactoring_payload
from src.scoring import calculate_quality_score
from src.metrics import compute_metrics
from src.static_analyzer import run_static_analysis


def test_python_syntax_error_detection():
    bad_py = "def broken(:\n    return 1\n"
    res = run_static_analysis(bad_py, "python")
    assert res["syntax_valid"] is False
    assert any(f["type"] == "syntax" and f["severity"] == "Critical" for f in res["findings"])


def test_javascript_syntax_error_detection():
    bad_js = "function broken( { return 1; }\n"
    res = run_static_analysis(bad_js, "javascript")
    assert res["syntax_valid"] is False
    assert any(f["type"] == "syntax" and f["severity"] == "Critical" for f in res["findings"])


def test_security_issue_detection_python_and_js():
    py_sec = (
        "def run_query(cur, uid):\n"
        "    cur.execute(f'SELECT * FROM users WHERE id = {uid}')\n"
        "    return eval('1+1')\n"
    )
    py_res = run_static_analysis(py_sec, "python")
    sec_types = [f for f in py_res["findings"] if f["type"] == "security"]
    assert len(sec_types) >= 2
    assert any(f["severity"] == "Critical" for f in sec_types)

    js_sec = (
        "function show(el, user) {\n"
        "  el.innerHTML = user.bio;\n"
        "  db.query(`SELECT * FROM accounts WHERE id = ${user.id}`);\n"
        "}\n"
    )
    js_res = run_static_analysis(js_sec, "javascript")
    js_sec_findings = [f for f in js_res["findings"] if f["type"] == "security"]
    assert len(js_sec_findings) >= 2


def test_logic_issue_detection():
    py_logic = (
        "def append_item(val, bucket=[]):\n"
        "    if val == 0:\n"
        "        return val / 0\n"
        "    bucket.append(val)\n"
        "    return bucket\n"
    )
    res = run_static_analysis(py_logic, "python")
    logic = [f for f in res["findings"] if f["type"] == "logic"]
    assert any("Mutable default" in f["description"] for f in logic)
    assert any("zero" in f["description"].lower() for f in logic)


def test_severity_classification_and_deduplication():
    static_f = [
        {
            "line": 2,
            "type": "security",
            "severity": "High",
            "description": "SQL query uses unsafe string concatenation.",
            "why_problem": "Allows SQL injection.",
            "suggestion": "Use parameterized SQL queries.",
            "source": "static",
        }
    ]
    ai_f = [
        {
            "line": 2,
            "type": "security",
            "severity": "Critical",
            "description": "SQL query uses unsafe string concatenation in user lookup.",
            "why_problem": "Attacker-controlled input can alter SQL syntax.",
            "suggestion": "Use parameterized SQL queries with placeholders.",
            "source": "ai",
        },
        {
            "line": 8,
            "type": "performance",
            "severity": "Medium",
            "description": "Repeated loop lookup.",
            "why_problem": "Increases runtime complexity.",
            "suggestion": "Pre-index into a dict.",
            "source": "ai",
        },
    ]
    merged = merge_and_classify_findings(static_f, ai_f)
    assert len(merged) == 2
    assert merged[0]["source"] == "merged"
    assert merged[0]["severity"] == "Critical"

    summary = summarize_findings(merged)
    assert summary["total"] == 2
    assert summary["severity_counts"]["Critical"] == 1
    assert summary["category_counts"]["performance"] == 1


def test_json_parsing_and_validation():
    raw = """```json
    {
      "findings": [
        {
          "line": 2,
          "type": "security",
          "severity": "High",
          "description": "SQL query uses unsafe string concatenation.",
          "suggestion": "Use parameterized SQL queries."
        }
      ]
    }
    ```"""
    parsed = extract_json_object(raw)
    validated = validate_findings_payload(parsed)
    assert len(validated) == 1
    assert validated[0]["type"] == "security"
    assert validated[0]["severity"] == "High"

    # Empty findings valid without fabrication
    empty = validate_findings_payload({"findings": []})
    assert empty == []

    # Invalid finding missing description rejected
    with pytest.raises(ValueError):
        validate_findings_payload({"findings": [{"line": 1, "type": "logic", "severity": "Low"}]})


def test_refactoring_output_validation_and_reanalysis():
    original = "def check(x):\n    if x == None:\n        return True\n    return False\n"
    valid_payload = {
        "refactored_code": "def check(x):\n    \"\"\"Check whether x is None.\"\"\"\n    return x is None\n",
        "summary": "Simplified None check using identity operator.",
        "decisions": [
            {
                "title": "Use 'is None'",
                "category": "style",
                "lines_affected": "lines 2-3",
                "rationale": "PEP 8 identity comparison.",
            }
        ],
    }
    validated = validate_refactoring_payload(valid_payload, original)
    assert validated["diff"]["stats"]["changed"] >= 1

    with pytest.raises(ValueError):
        validate_refactoring_payload({"refactored_code": "   "}, original)

    # Verify deterministic fallback + reanalysis loop
    static_before = run_static_analysis(original, "python")
    metrics_before = compute_metrics(original, "python")
    score_before = calculate_quality_score(static_before["findings"], metrics_before)
    fallback = apply_deterministic_safe_fixes(original, "python")
    reanalysis = run_reanalysis(
        refactored_code=fallback["refactored_code"],
        filename="check.py",
        language="python",
        original_findings=static_before["findings"],
        metrics_before=metrics_before,
        score_before=score_before,
        use_ai=False,
    )
    assert reanalysis["syntax_valid"] is True
    assert len(reanalysis["resolved"]) >= 1
    assert "cannot prove runtime behavioural equivalence" in reanalysis["limitations"].lower()


def test_mocked_ai_pipeline_stages(monkeypatch):
    from src import ai_reviewer, refactor, reanalysis

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-mock-key-123456")

    def fake_call_openai_json(prompt, model=None, system_role=None):
        if "STAGE 1 OF" in prompt.upper():
            return {
                "language": "python",
                "purpose": "Fetches a user row by id.",
                "entry_points": ["get_user"],
                "external_dependencies": [],
                "risk_areas": ["SQL query construction"],
            }, None
        if "STAGE 2 OF" in prompt.upper():
            return {
                "findings": [
                    {
                        "line": 2,
                        "type": "security",
                        "severity": "Critical",
                        "description": "SQL injection via f-string.",
                        "why_problem": "Allows arbitrary SQL execution.",
                        "suggestion": "Use parameterized queries.",
                    }
                ]
            }, None
        if "STAGE 4 OF" in prompt.upper():
            return {
                "refactored_code": "def get_user(cursor, user_id):\n    \"\"\"Fetch user safely.\"\"\"\n    cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))\n    return cursor.fetchone()\n",
                "summary": "Replaced f-string SQL with parameterized query.",
                "decisions": [
                    {
                        "title": "Parameterize SQL query",
                        "category": "security",
                        "lines_affected": "line 2",
                        "rationale": "Prevents SQL injection while preserving query output.",
                    }
                ],
                "behavioural_notes": "Requires DB-API '?' placeholder support.",
            }, None
        if "STAGE 5 OF" in prompt.upper():
            return {
                "new_findings": [],
                "verification_summary": "No SQL injection remains.",
                "appears_successful": True,
                "limitations": "Static verification only.",
            }, None
        return {"executive_summary": "AI review completed.", "recommendations": ["Add tests."]}, None

    monkeypatch.setattr(ai_reviewer, "call_openai_json", fake_call_openai_json)
    monkeypatch.setattr(refactor, "call_openai_json", fake_call_openai_json)
    monkeypatch.setattr(reanalysis, "call_openai_json", fake_call_openai_json)

    src = "def get_user(cursor, user_id):\n    cursor.execute(f'SELECT * FROM users WHERE id = {user_id}')\n    return cursor.fetchone()\n"
    s1 = ai_reviewer.stage1_understand_source(src, "db.py", "python", use_ai=True)
    assert s1["ai_used"] is True
    s2 = ai_reviewer.stage2_detect_bugs_ai(src, "db.py", "python", s1["understanding"], use_ai=True)
    assert s2["ai_used"] is True
    assert len(s2["findings"]) == 1
    s4 = refactor.generate_refactoring(src, "db.py", "python", s2["findings"], use_ai=True)
    assert s4["ai_used"] is True
    assert "cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))" in s4["refactored_code"]

