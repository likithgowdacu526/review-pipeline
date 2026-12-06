"""Phase 3: Static Code Quality Metrics (Cyclomatic Complexity, LOC, MI, Duplicate Code %)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from radon.complexity import cc_rank, cc_visit  # type: ignore
from radon.metrics import mi_rank, mi_visit  # type: ignore
from radon.raw import analyze as radon_raw_analyze  # type: ignore

try:
    import esprima  # type: ignore
except ImportError:  # pragma: no cover
    esprima = None


def compute_duplicate_code_percentage(source_code: str, language: str, window_size: int = 3) -> dict[str, Any]:
    """
    Documented, repeatable duplicate code estimator:
    1. Filter out blank lines and single-line comments (# for Python, // for JavaScript).
    2. Normalize each meaningful line by collapsing internal whitespace and trimming.
    3. Slide a window of `window_size = 3` consecutive meaningful lines across the file.
       Any line belonging to a 3-line sequence that appears >= 2 times is counted as duplicated.
    4. For very short files (< 6 meaningful lines) or single repeated statements, also count
       exact non-trivial lines (>= 20 chars, excluding closing braces) occurring >= 2 times.
    5. Duplicate Percentage = round((duplicated_meaningful_lines / total_meaningful_lines) * 100, 2).
    """
    comment_prefix = "#" if language == "python" else "//"
    meaningful: list[tuple[int, str]] = []

    for idx, raw_line in enumerate(source_code.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(comment_prefix):
            continue
        if language == "javascript" and (stripped.startswith("/*") or stripped.startswith("*")):
            continue
        normalized = re.sub(r"\s+", " ", stripped)
        meaningful.append((idx, normalized))

    total = len(meaningful)
    if total == 0:
        return {
            "duplicate_percentage": 0.0,
            "duplicated_lines": 0,
            "meaningful_lines": 0,
            "duplicate_blocks": 0,
            "method": f"Sliding {window_size}-line normalized window + exact repeated non-trivial lines",
        }

    duplicated_indices: set[int] = set()
    block_counts: Counter[tuple[str, ...]] = Counter()

    if total >= window_size:
        for i in range(total - window_size + 1):
            window = tuple(meaningful[j][1] for j in range(i, i + window_size))
            block_counts[window] += 1

        for i in range(total - window_size + 1):
            window = tuple(meaningful[j][1] for j in range(i, i + window_size))
            if block_counts[window] > 1:
                for j in range(i, i + window_size):
                    duplicated_indices.add(j)

    # Also detect identical repeated non-trivial lines (>= 20 chars)
    line_counts = Counter(text for _, text in meaningful if len(text) >= 20)
    for i, (_, text) in enumerate(meaningful):
        if line_counts.get(text, 0) > 1:
            duplicated_indices.add(i)

    dup_blocks = sum(1 for _, count in block_counts.items() if count > 1)
    pct = round(min(100.0, (len(duplicated_indices) / total) * 100.0), 2)

    return {
        "duplicate_percentage": pct,
        "duplicated_lines": len(duplicated_indices),
        "meaningful_lines": total,
        "duplicate_blocks": dup_blocks,
        "method": f"Sliding {window_size}-line normalized window + exact repeated non-trivial lines",
    }


def _compute_python_metrics(source_code: str) -> dict[str, Any]:
    """Compute Python CC, LOC, and Maintainability Index using Radon."""
    lines = source_code.splitlines()
    total_loc = len(lines)
    dup = compute_duplicate_code_percentage(source_code, "python")

    try:
        raw = radon_raw_analyze(source_code)
        loc_info = {
            "total_lines": raw.loc,
            "sloc": raw.sloc,
            "lloc": raw.lloc,
            "comments": raw.comments,
            "blank": raw.blank,
        }
    except Exception:
        non_empty = sum(1 for ln in lines if ln.strip() and not ln.strip().startswith("#"))
        loc_info = {
            "total_lines": total_loc,
            "sloc": non_empty,
            "lloc": non_empty,
            "comments": 0,
            "blank": total_loc - non_empty,
        }

    functions: list[dict[str, Any]] = []
    syntax_valid = True
    try:
        blocks = cc_visit(source_code)
        for blk in blocks:
            functions.append(
                {
                    "name": blk.name,
                    "lineno": blk.lineno,
                    "complexity": int(blk.complexity),
                    "rank": cc_rank(blk.complexity),
                    "type": getattr(blk, "classname", None) and "method" or "function",
                }
            )
    except SyntaxError:
        syntax_valid = False
    except Exception:
        syntax_valid = False

    if functions:
        avg_cc = round(sum(f["complexity"] for f in functions) / len(functions), 2)
        max_cc = max(f["complexity"] for f in functions)
    else:
        avg_cc = 1.0 if syntax_valid else 0.0
        max_cc = 1 if syntax_valid else 0

    try:
        mi_score = round(float(mi_visit(source_code, multi=True)), 2)
        mi_grade = mi_rank(mi_score)
        mi_available = True
        mi_note = "Computed via Radon Maintainability Index (0-100)."
    except Exception:
        mi_score = None
        mi_grade = None
        mi_available = False
        mi_note = "Maintainability Index unavailable due to Python syntax error."

    return {
        "language": "python",
        "metrics_tool": "radon",
        "syntax_valid": syntax_valid,
        "cyclomatic_complexity": {
            "average": avg_cc,
            "max": max_cc,
            "functions": functions,
            "tool": "radon.complexity.cc_visit",
        },
        "lines_of_code": loc_info,
        "maintainability": {
            "available": mi_available,
            "index": mi_score,
            "rank": mi_grade,
            "note": mi_note,
        },
        "duplication": dup,
    }


def _js_branch_count(node: Any) -> int:
    """Count cyclomatic complexity decision points inside an Esprima AST subtree."""
    if node is None:
        return 0
    if isinstance(node, list):
        return sum(_js_branch_count(item) for item in node)
    if not hasattr(node, "type"):
        return 0

    count = 0
    ntype = node.type
    if ntype in (
        "IfStatement",
        "ForStatement",
        "ForInStatement",
        "ForOfStatement",
        "WhileStatement",
        "DoWhileStatement",
        "CatchClause",
        "ConditionalExpression",
    ):
        count += 1
    elif ntype == "SwitchCase" and getattr(node, "test", None) is not None:
        count += 1
    elif ntype == "LogicalExpression" and getattr(node, "operator", "") in ("&&", "||", "??"):
        count += 1

    for key in dir(node):
        if key.startswith("_") or key in ("type", "loc", "range"):
            continue
        val = getattr(node, key, None)
        if isinstance(val, list) or hasattr(val, "type"):
            # Do not count nested function definitions into outer function's complexity
            if getattr(val, "type", None) in ("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"):
                continue
            count += _js_branch_count(val)
    return count


def _eslint_complexity_if_available(source_code: str) -> list[dict[str, Any]] | None:
    """Optionally gather function complexity warnings if eslint is installed."""
    eslint_bin = shutil.which("eslint")
    if not eslint_bin:
        return None
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(source_code)
            tmp_path = Path(tmp.name)
        proc = subprocess.run(
            [eslint_bin, "--format", "json", "--no-eslintrc", "--rule", "complexity: [warn, 1]", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        results = []
        for entry in data:
            for msg in entry.get("messages", []):
                if msg.get("ruleId") == "complexity":
                    m = re.search(r"complexity of (\d+)", msg.get("message", ""))
                    if m:
                        cc_val = int(m.group(1))
                        results.append(
                            {
                                "name": f"line_{msg.get('line', 1)}",
                                "lineno": msg.get("line", 1),
                                "complexity": cc_val,
                                "rank": cc_rank(cc_val),
                                "type": "function",
                            }
                        )
        return results or None
    except Exception:
        return None
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _compute_javascript_metrics(source_code: str) -> dict[str, Any]:
    """Compute JavaScript CC (ESLint or Esprima AST), LOC, and Duplication."""
    lines = source_code.splitlines()
    total_lines = len(lines)
    blank = sum(1 for ln in lines if not ln.strip())
    comments = sum(
        1
        for ln in lines
        if ln.strip().startswith("//") or ln.strip().startswith("/*") or ln.strip().startswith("*")
    )
    sloc = max(0, total_lines - blank - comments)
    dup = compute_duplicate_code_percentage(source_code, "javascript")

    functions: list[dict[str, Any]] = []
    syntax_valid = True
    cc_tool = "esprima-ast-complexity"

    eslint_cc = _eslint_complexity_if_available(source_code)
    if eslint_cc:
        functions = eslint_cc
        cc_tool = "eslint-complexity-rule"
    elif esprima is not None:
        try:
            tree = esprima.parseScript(source_code, {"loc": True, "tolerant": False})

            def collect_funcs(node: Any, parent_name: str = "") -> None:
                if node is None:
                    return
                if isinstance(node, list):
                    for item in node:
                        collect_funcs(item, parent_name)
                    return
                if not hasattr(node, "type"):
                    return

                ntype = node.type
                if ntype in ("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"):
                    fname = (
                        node.id.name
                        if getattr(node, "id", None) and getattr(node.id, "name", None)
                        else parent_name or f"anonymous_L{node.loc.start.line}"
                    )
                    cc_val = 1 + _js_branch_count(getattr(node, "body", None))
                    functions.append(
                        {
                            "name": fname,
                            "lineno": node.loc.start.line if getattr(node, "loc", None) else 1,
                            "complexity": cc_val,
                            "rank": cc_rank(cc_val),
                            "type": "function",
                        }
                    )

                next_parent = parent_name
                if ntype == "VariableDeclarator" and getattr(node, "id", None):
                    next_parent = getattr(node.id, "name", parent_name)
                elif ntype == "Property" and getattr(node, "key", None):
                    next_parent = getattr(node.key, "name", parent_name)

                for key in dir(node):
                    if key.startswith("_") or key in ("type", "loc", "range"):
                        continue
                    val = getattr(node, key, None)
                    if isinstance(val, list) or hasattr(val, "type"):
                        collect_funcs(val, next_parent)

            collect_funcs(tree)
            if not functions:
                # Top-level script complexity
                top_cc = 1 + _js_branch_count(tree)
                functions.append(
                    {
                        "name": "<module>",
                        "lineno": 1,
                        "complexity": top_cc,
                        "rank": cc_rank(top_cc),
                        "type": "script",
                    }
                )
        except Exception:
            syntax_valid = False

    if functions:
        avg_cc = round(sum(f["complexity"] for f in functions) / len(functions), 2)
        max_cc = max(f["complexity"] for f in functions)
    else:
        avg_cc = 1.0 if syntax_valid else 0.0
        max_cc = 1 if syntax_valid else 0

    return {
        "language": "javascript",
        "metrics_tool": cc_tool,
        "syntax_valid": syntax_valid,
        "cyclomatic_complexity": {
            "average": avg_cc,
            "max": max_cc,
            "functions": functions,
            "tool": cc_tool,
        },
        "lines_of_code": {
            "total_lines": total_lines,
            "sloc": sloc,
            "lloc": sloc,
            "comments": comments,
            "blank": blank,
        },
        "maintainability": {
            "available": False,
            "index": None,
            "rank": None,
            "note": "Unavailable for JavaScript: Radon Maintainability Index is defined for Python AST/Halstead metrics only.",
        },
        "duplication": dup,
    }


def compute_metrics(source_code: str, language: str) -> dict[str, Any]:
    """Compute objective static code quality metrics for Python or JavaScript."""
    lang = (language or "").strip().lower()
    if lang == "python":
        return _compute_python_metrics(source_code)
    if lang == "javascript":
        return _compute_javascript_metrics(source_code)
    raise ValueError(f"Unsupported language for metrics: {language}")


def compare_metrics(before: dict[str, Any], after: dict[str, Any] | None) -> dict[str, Any]:
    """Calculate before-and-after metric deltas."""
    if not after:
        return {"available": False}

    cc_before = before["cyclomatic_complexity"]["average"]
    cc_after = after["cyclomatic_complexity"]["average"]
    max_cc_before = before["cyclomatic_complexity"]["max"]
    max_cc_after = after["cyclomatic_complexity"]["max"]

    sloc_before = before["lines_of_code"]["sloc"]
    sloc_after = after["lines_of_code"]["sloc"]

    dup_before = before["duplication"]["duplicate_percentage"]
    dup_after = after["duplication"]["duplicate_percentage"]

    mi_before = before["maintainability"].get("index")
    mi_after = after["maintainability"].get("index")
    mi_delta = (
        round(mi_after - mi_before, 2)
        if (mi_before is not None and mi_after is not None)
        else None
    )

    return {
        "available": True,
        "avg_complexity_delta": round(cc_after - cc_before, 2),
        "max_complexity_delta": max_cc_after - max_cc_before,
        "sloc_delta": sloc_after - sloc_before,
        "maintainability_delta": mi_delta,
        "duplicate_percentage_delta": round(dup_after - dup_before, 2),
    }
