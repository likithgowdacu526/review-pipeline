# Automated Test Report — PROGRAM 04: THE REVIEW PIPELINE

**Test Runner:** `pytest 9.2.0` (Python 3.14.5 on macOS arm64)  
**Command:** `.venv/bin/pytest -v`  
**Outcome:** **25 passed, 0 failed, 0 skipped, 0 warnings** (0.15s)

## Test Coverage Summary

| Test File | Test Case | Status | Scope Verified |
| :--- | :--- | :--- | :--- |
| `tests/test_ingestion.py` | `test_valid_python_file_upload` | PASSED | `.py` upload, filename sanitization, line numbering |
| `tests/test_ingestion.py` | `test_valid_javascript_paste` | PASSED | `.js` paste ingestion and metadata |
| `tests/test_ingestion.py` | `test_missing_file_rejected` | PASSED | Missing file raises `IngestionError` |
| `tests/test_ingestion.py` | `test_empty_source_rejected` | PASSED | Empty / whitespace-only file & paste rejection |
| `tests/test_ingestion.py` | `test_invalid_file_type_rejected` | PASSED | Non-`.py`/`.js` extension rejection |
| `tests/test_ingestion.py` | `test_oversized_upload_rejected` | PASSED | Byte limit enforcement |
| `tests/test_ingestion.py` | `test_uploaded_code_is_never_executed` | PASSED | Confirms side-effect payload is never executed |
| `tests/test_detection.py` | `test_python_syntax_error_detection` | PASSED | Python `SyntaxError` line & Critical classification |
| `tests/test_detection.py` | `test_javascript_syntax_error_detection` | PASSED | JavaScript syntax error via Esprima AST |
| `tests/test_detection.py` | `test_security_issue_detection_python_and_js` | PASSED | SQL injection, `eval()`, `innerHTML` XSS |
| `tests/test_detection.py` | `test_logic_issue_detection` | PASSED | Mutable default args, division by literal zero |
| `tests/test_detection.py` | `test_severity_classification_and_deduplication` | PASSED | AI + static merge without duplicates |
| `tests/test_detection.py` | `test_json_parsing_and_validation` | PASSED | Markdown-fenced JSON parsing, empty findings, schema errors |
| `tests/test_detection.py` | `test_refactoring_output_validation_and_reanalysis` | PASSED | Refactoring validation, diffing, re-analysis, limitations |
| `tests/test_detection.py` | `test_mocked_ai_pipeline_stages` | PASSED | Mocked OpenAI Stage 1, Stage 2, Stage 4 prompt rendering & JSON |
| `tests/test_metrics.py` | `test_python_complexity_loc_and_maintainability` | PASSED | Radon CC, SLOC, Maintainability Index |
| `tests/test_metrics.py` | `test_javascript_complexity_and_unavailable_maintainability` | PASSED | Esprima CC, SLOC, explicit MI unavailability |
| `tests/test_metrics.py` | `test_duplicate_code_percentage_and_deltas` | PASSED | Sliding-window duplicate code % and before/after delta |
| `tests/test_scoring.py` | `test_clean_code_scores_high` | PASSED | Clean module scores >= 90 with non-certification disclaimer |
| `tests/test_scoring.py` | `test_vulnerable_code_penalized_transparently` | PASSED | Itemized Critical/High deductions |
| `tests/test_reports.py` | `test_generate_json_markdown_and_html_reports` | PASSED | All 15 sections generated in JSON, MD, and HTML |
| `tests/test_database.py` | `test_database_crud_and_dashboard_stats` | PASSED | SQLite CRUD, filtering, real dashboard aggregates |
| `tests/test_database.py` | `test_settings_never_store_api_key` | PASSED | Rejects API key persistence in DB settings |
| `tests/test_database.py` | `test_flask_end_to_end_upload_confirm_refactor_and_reports` | PASSED | Full Python upload -> confirm -> refactor -> reports -> 7 pages |
| `tests/test_database.py` | `test_flask_javascript_paste_cancel_and_manual_reanalysis` | PASSED | JS paste -> cancel -> confirm -> manual re-analysis |
