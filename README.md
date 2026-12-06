# PROGRAM 04 — THE REVIEW PIPELINE
**AI-Assisted Code Review, Refactoring & Quality Scoring**

## 1. Project Introduction
**PROGRAM 04 — THE REVIEW PIPELINE** is a full-stack developer-oriented code quality platform built with Python and Flask. It ingests Python (`.py`) and JavaScript (`.js`) source code safely without executing it, runs a 6-stage prompt-chained AI + deterministic static-analysis pipeline, computes objective complexity and maintainability metrics, applies a transparent 0–100 heuristic quality score, supports AI-assisted refactoring with before-and-after re-analysis, persists review history in SQLite, and exports 15-section structured reports in **JSON**, **Markdown**, and **HTML**.

## 2. Problem Statement
Manual code reviews are time-consuming and inconsistent, while naive single-prompt LLM wrappers often hallucinate findings, omit objective complexity metrics, overwrite source code, or fail silently when API responses are malformed. Software teams and students need a structured, verifiable pipeline that combines deterministic AST analysis with stage-separated AI reasoning, objective metrics, and honest verification boundaries.

## 3. Objectives
- Safely ingest Python and JavaScript source code via file upload or editor paste with line-numbered confirmation before analysis.
- Detect and classify issues across five categories (`syntax`, `logic`, `security`, `performance`, `style`) and four severities (`Low`, `Medium`, `High`, `Critical`).
- Combine deterministic static analysis (`ast`, `esprima`, optional `eslint`) with OpenAI-assisted analysis and deduplicate findings cleanly.
- Measure objective metrics: Cyclomatic Complexity, Lines of Code (LOC/SLOC), Maintainability Index (Python via Radon, explicitly marked unavailable for JavaScript), and repeatable Duplicate Code Percentage.
- Compute a transparent 0–100 heuristic quality score with itemized deduction reasons and an explicit non-certification disclaimer.
- Generate refactored code (preserving the original unmodified), display side-by-side diffs, re-analyze before-and-after metrics, and export comprehensive reports in JSON, Markdown, and HTML.

## 4. Technology Stack
- **Backend:** Python 3.10+ (tested on Python 3.14.5), Flask 3.x, SQLite (`sqlite3` with parameterized queries)
- **AI Integration:** OpenAI Python SDK (`openai`) using environment-variable credentials (`OPENAI_API_KEY`)
- **Static Analysis & Metrics:** Python `ast`, `radon` (Cyclomatic Complexity, Raw LOC, Maintainability Index), `esprima` (JavaScript AST & complexity), optional `eslint` CLI integration
- **Frontend:** HTML5, CSS3 (dark charcoal developer theme with cyan/emerald accents), vanilla JavaScript + SVG charts
- **Testing:** `pytest`

## 5. System Architecture & Pipeline Workflow
Detailed stage specifications are documented in [docs/architecture.md](docs/architecture.md).

```
[Upload / Paste (.py / .js)]
        │
        ▼  (Line-Numbered Preview -> Confirm or Cancel)
[Stage 1: Source Ingestion & Understanding]   (prompts/source_understanding.txt)
        │
        ▼
[Stage 2: Static Analysis + AI Bug Detection] (src/static_analyzer.py + prompts/bug_detection.txt)
        │
        ▼
[Stage 3: Classification & Deduplication]     (src/classifier.py + prompts/classification.txt)
        │
        ├──► [Objective Metrics & Quality Score (Before)] (src/metrics.py, src/scoring.py)
        ▼
[Stage 4: AI Refactoring / Safe Cleanup]      (src/refactor.py + prompts/refactoring.txt)
        │
        ▼
[Stage 5: Re-Analysis & Verification]         (src/reanalysis.py + prompts/reanalysis.txt)
        │
        ▼
[Stage 6: SQLite Persistence & Reports]       (src/database.py, src/report_generator.py)
```

## 6. Installation & Setup on macOS (Apple Silicon M1 / VS Code)

Open **macOS Terminal** inside the project directory (`/Users/apple/pipeline`):

### Step 1: Create and activate a virtual environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Step 2: Install Python dependencies
```bash
pip install -r requirements.txt
```

### Step 3: Configure environment variables
Copy `.env.example` to `.env` and add your OpenAI API key (optional—if omitted, the app runs honestly in **Static Analysis Only** mode):
```bash
cp .env.example .env
```
Edit `.env`:
```env
OPENAI_API_KEY=sk-your-actual-key-here
OPENAI_MODEL=gpt-4o-mini
FLASK_SECRET_KEY=replace-with-a-random-secret
PORT=5050
```

> **Security Note:** Never commit `.env` or hardcode API keys in source files. Keys are never stored in SQLite or sent to frontend code.

### Step 4: (Optional) Enable ESLint for JavaScript
If you have Node.js installed on macOS, `npm install -g eslint` enables ESLint checks automatically alongside the built-in Esprima JavaScript AST analyzer. Without Node.js, JavaScript analysis and complexity still work natively via `esprima`.

## 7. Running the Application
```bash
source .venv/bin/activate
python3 app.py
```
Then open your browser to:
```
http://127.0.0.1:5050
```

## 8. How to Use Every Feature
1. **Dashboard (`/`)**: View real-time KPIs (total reviews, total bugs, critical issues, average score) and 4 SVG charts generated directly from saved SQLite data.
2. **New Code Review (`/review`)**:
   - Upload a `.py` or `.js` file, paste code into the editor, or click **Load vulnerable.py** / **Load vulnerable.js**.
   - Click **Preview Source Code** to inspect the raw source with line numbers.
   - Click **Confirm & Run Analysis** (or **Cancel** to abort).
3. **Review Results (`/results/<id>`)**: Inspect Stage 1 understanding, transparent score breakdown, filterable findings table, preserved original code, and report downloads.
4. **Review History (`/history`)**: Filter saved reviews by filename or language, open any review, or delete records.
5. **Refactoring (`/refactoring`)**: Inspect side-by-side highlighted diffs, review refactoring rationale, trigger AI Refactoring (when configured) or deterministic safe cleanups, or edit refactored code and run **Stage 5 Re-Analysis**.
6. **Quality Metrics (`/metrics`)**: Compare before-and-after Cyclomatic Complexity, LOC/SLOC, Maintainability Index (with explicit JavaScript unavailability note), and Duplicate Code %, plus the full scoring formula.
7. **Reports (`/reports`)**: Preview Markdown reports inline or download 15-section reports in **JSON**, **Markdown**, and **HTML**.
8. **Settings (`/settings`)**: Configure non-secret runtime preferences (model, upload limit, AI toggles) and inspect system diagnostics.

## 9. Executing Automated Tests
Run the full `pytest` suite from the project root:
```bash
.venv/bin/pytest -v
```
See [docs/test_report.md](docs/test_report.md) for the complete test matrix and results (25/25 passing).

## 10. Sample Input and Output
Sample vulnerable files are included in:
- `examples/vulnerable.py` (contains hardcoded secret, SQL injection, `shell=True`, mutable default argument, N+1 DB query in loop, `hashlib.md5`, bare `except:`)
- `examples/vulnerable.js` (contains hardcoded token, `innerHTML` XSS, loose equality `==`, SQL injection template literal, query in loop, `eval()`, empty `catch`)

When `examples/vulnerable.py` is analyzed and cleaned via the pipeline, findings are classified with exact line numbers, severities, why each issue matters, and remediation advice, while Radon metrics and the 0–100 heuristic score reflect before-and-after improvements.

## 11. Limitations & Future Improvements
- **No Runtime Execution:** For security, uploaded source code is never executed. Static analysis and AI re-analysis therefore cannot prove runtime behavioural equivalence on their own; developers must run unit tests against refactored code.
- **JavaScript Maintainability Index:** Radon's Maintainability Index is specific to Python AST/Halstead metrics and is explicitly marked unavailable for JavaScript.
- **Future Enhancements:** Sandboxed Docker-based unit-test execution for verification, multi-file repository ZIP reviews, SARIF export for CI/CD integration, and user authentication for multi-user deployments.
