# System Architecture — PROGRAM 04: THE REVIEW PIPELINE

## 1. Prompt-Chained 6-Stage Pipeline

Instead of using a single monolithic prompt, the pipeline breaks analysis into six independent, typed stages:

| Stage | Module | Prompt Template | Input | Output |
| :--- | :--- | :--- | :--- | :--- |
| 1. Source Ingestion & Understanding | `src/ingestion.py`, `src/ai_reviewer.py` | `prompts/source_understanding.txt` | Validated `.py`/`.js` text & metadata | Language, purpose summary, entry points, dependencies, risk areas |
| 2. Bug Detection | `src/static_analyzer.py`, `src/ai_reviewer.py` | `prompts/bug_detection.txt` | Source code + Stage 1 understanding | Raw AI findings JSON + deterministic AST/static findings |
| 3. Finding Classification | `src/classifier.py` | `prompts/classification.txt` | Static findings + AI findings | Normalized, schema-validated, deduplicated findings (`syntax`, `logic`, `security`, `performance`, `style`) |
| 4. Refactoring | `src/refactor.py` | `prompts/refactoring.txt` | Original code + Stage 3 findings | Refactored code (separate from original), decisions, side-by-side diff |
| 5. Re-analysis & Verification | `src/reanalysis.py` | `prompts/reanalysis.txt` | Refactored code + original findings | Resolved, remaining, newly introduced issues + metric/score deltas + limitations |
| 6. Quality Scoring & Report Generation | `src/scoring.py`, `src/report_generator.py`, `src/ai_reviewer.py` | `prompts/report_summary.txt` | Findings + before/after metrics + scores | 0–100 heuristic score + JSON, Markdown, and HTML 15-section reports |

## 2. Security Boundaries

- **Zero Code Execution**: Uploaded or pasted source code is parsed exclusively with `ast.parse` (Python) and `esprima.parseScript` (JavaScript) or optional `eslint` syntax checks. `exec`, `eval`, `importlib`, and `node` execution are never invoked on user code.
- **Upload Hardening**: Extension allow-list (`.py`, `.js`), UTF-8 validation, null-byte rejection, `werkzeug.utils.secure_filename` sanitization, and configurable byte size limits (`256 KB` default).
- **Secret Isolation**: `OPENAI_API_KEY` is read strictly from environment variables / `.env`, never stored in SQLite, and never sent to frontend templates or JSON APIs.
- **SQL Injection Prevention**: Every SQLite operation in `src/database.py` uses parameterized `?` placeholders.
- **Honest AI Fallback**: If `OPENAI_API_KEY` is missing or an OpenAI request fails, the system explicitly reports `Static Analysis Only` rather than fabricating AI results.
