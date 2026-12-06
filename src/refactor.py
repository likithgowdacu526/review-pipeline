"""Phase 3 (Stage 4): AI Refactoring, deterministic safe-cleanup preview, and side-by-side diff."""

from __future__ import annotations

import difflib
import json
import re
from typing import Any

from config import Config
from src.ai_reviewer import call_openai_json, render_prompt_template
from src.ingestion import format_numbered_text


def compute_side_by_side_diff(original_code: str, refactored_code: str) -> dict[str, Any]:
    """Build line-by-line side-by-side diff rows for highlighted UI rendering."""
    orig_lines = original_code.splitlines()
    new_lines = refactored_code.splitlines()
    matcher = difflib.SequenceMatcher(None, orig_lines, new_lines)

    rows: list[dict[str, Any]] = []
    stats = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    {
                        "kind": "equal",
                        "left_num": i1 + offset + 1,
                        "left_text": orig_lines[i1 + offset],
                        "right_num": j1 + offset + 1,
                        "right_text": new_lines[j1 + offset],
                    }
                )
                stats["unchanged"] += 1
        elif tag == "replace":
            left_slice = orig_lines[i1:i2]
            right_slice = new_lines[j1:j2]
            span = max(len(left_slice), len(right_slice))
            for k in range(span):
                has_left = k < len(left_slice)
                has_right = k < len(right_slice)
                kind = "changed" if (has_left and has_right) else ("removed" if has_left else "added")
                rows.append(
                    {
                        "kind": kind,
                        "left_num": (i1 + k + 1) if has_left else None,
                        "left_text": left_slice[k] if has_left else "",
                        "right_num": (j1 + k + 1) if has_right else None,
                        "right_text": right_slice[k] if has_right else "",
                    }
                )
                stats[kind] += 1
        elif tag == "delete":
            for k, line in enumerate(orig_lines[i1:i2]):
                rows.append(
                    {
                        "kind": "removed",
                        "left_num": i1 + k + 1,
                        "left_text": line,
                        "right_num": None,
                        "right_text": "",
                    }
                )
                stats["removed"] += 1
        elif tag == "insert":
            for k, line in enumerate(new_lines[j1:j2]):
                rows.append(
                    {
                        "kind": "added",
                        "left_num": None,
                        "left_text": "",
                        "right_num": j1 + k + 1,
                        "right_text": line,
                    }
                )
                stats["added"] += 1

    unified = "\n".join(
        difflib.unified_diff(orig_lines, new_lines, fromfile="original", tofile="refactored", lineterm="")
    )
    return {"rows": rows, "stats": stats, "unified_diff": unified}


def apply_deterministic_safe_fixes(source_code: str, language: str) -> dict[str, Any]:
    """
    Deterministic non-AI cleanup fallback for when OpenAI API key is unavailable.
    Applies only conservative, behaviour-preserving syntax/style/safety cleanups and
    explicitly documents every transform as a static rule (NOT AI refactoring).
    """
    updated = source_code
    decisions: list[dict[str, Any]] = []

    if language == "python":
        if " == None" in updated:
            updated = updated.replace(" == None", " is None")
            decisions.append(
                {
                    "title": "Use identity comparison with None",
                    "category": "style",
                    "lines_affected": "matching lines",
                    "rationale": "Replaced '== None' with 'is None' per PEP 8.",
                }
            )
        if " != None" in updated:
            updated = updated.replace(" != None", " is not None")
            decisions.append(
                {
                    "title": "Use identity negation with None",
                    "category": "style",
                    "lines_affected": "matching lines",
                    "rationale": "Replaced '!= None' with 'is not None' per PEP 8.",
                }
            )
        if re.search(r"^\s*except\s*:\s*$", updated, flags=re.MULTILINE):
            updated = re.sub(
                r"^(\s*)except\s*:\s*$",
                r"\1except Exception as exc:",
                updated,
                flags=re.MULTILINE,
            )
            decisions.append(
                {
                    "title": "Narrow bare except clause",
                    "category": "logic",
                    "lines_affected": "except blocks",
                    "rationale": "Replaced bare 'except:' with 'except Exception as exc:' so SystemExit/KeyboardInterrupt are not swallowed.",
                }
            )
    elif language == "javascript":
        if re.search(r"\bvar\s+", updated):
            updated = re.sub(r"\bvar\s+", "let ", updated)
            decisions.append(
                {
                    "title": "Replace 'var' with block-scoped 'let'",
                    "category": "style",
                    "lines_affected": "variable declarations",
                    "rationale": "Avoids function-scope hoisting bugs while preserving reassignment.",
                }
            )
        if " == " in updated or " != " in updated:
            updated = re.sub(r"(?<![=!])==(?!=)", "===", updated)
            updated = re.sub(r"!=(?!=)", "!==", updated)
            decisions.append(
                {
                    "title": "Enforce strict equality operators",
                    "category": "logic",
                    "lines_affected": "comparison expressions",
                    "rationale": "Replaced loose '==' / '!=' with strict '===' / '!==' to avoid implicit type coercion.",
                }
            )

    # Trim trailing whitespace consistently
    trimmed_lines = [ln.rstrip() for ln in updated.splitlines()]
    trimmed = "\n".join(trimmed_lines) + ("\n" if source_code.endswith("\n") else "")
    if trimmed != updated:
        updated = trimmed
        decisions.append(
            {
                "title": "Strip trailing whitespace",
                "category": "style",
                "lines_affected": "all lines",
                "rationale": "Removed trailing spaces for cleaner diffs and formatting.",
            }
        )

    diff = compute_side_by_side_diff(source_code, updated)
    return {
        "available": True,
        "ai_used": False,
        "mode": "deterministic_static_fallback",
        "status_label": "Deterministic Safe Cleanup (AI Refactoring unavailable — no OpenAI API key)",
        "refactored_code": updated,
        "summary": (
            f"Applied {len(decisions)} conservative static cleanup(s). "
            "Complex security, logic, and architectural refactorings require configuring an OpenAI API key or editing manually."
        ),
        "decisions": decisions,
        "behavioural_notes": "Only conservative syntactic cleanups were applied. Security and logic findings still require manual or AI-assisted fixes.",
        "diff": diff,
    }


def validate_refactoring_payload(payload: dict[str, Any], original_code: str) -> dict[str, Any]:
    """Validate structured AI refactoring JSON before accepting it."""
    refactored_code = payload.get("refactored_code")
    if not isinstance(refactored_code, str) or not refactored_code.strip():
        raise ValueError("AI refactoring response missing non-empty 'refactored_code'.")

    summary = str(payload.get("summary") or "AI-assisted refactoring completed.").strip()
    behavioural_notes = str(
        payload.get("behavioural_notes")
        or "Verify refactored behaviour against unit tests before deployment."
    ).strip()

    raw_decisions = payload.get("decisions", [])
    decisions: list[dict[str, str]] = []
    if isinstance(raw_decisions, list):
        for dec in raw_decisions:
            if isinstance(dec, dict):
                decisions.append(
                    {
                        "title": str(dec.get("title") or "Refactoring change").strip(),
                        "category": str(dec.get("category") or "style").strip().lower(),
                        "lines_affected": str(dec.get("lines_affected") or "N/A").strip(),
                        "rationale": str(dec.get("rationale") or "").strip(),
                    }
                )

    return {
        "refactored_code": refactored_code,
        "summary": summary,
        "decisions": decisions,
        "behavioural_notes": behavioural_notes,
        "diff": compute_side_by_side_diff(original_code, refactored_code),
    }


def generate_refactoring(
    source_code: str,
    filename: str,
    language: str,
    findings: list[dict[str, Any]],
    model: str | None = None,
    use_ai: bool = True,
    allow_static_fallback: bool = False,
) -> dict[str, Any]:
    """Stage 4: Generate refactored code via OpenAI without overwriting original source."""
    if not use_ai or not Config.is_openai_configured():
        if allow_static_fallback:
            return apply_deterministic_safe_fixes(source_code, language)
        return {
            "available": False,
            "ai_used": False,
            "mode": "unavailable",
            "status_label": "AI Refactoring Unavailable (OpenAI API key not configured)",
            "refactored_code": None,
            "summary": "AI refactoring was skipped because OPENAI_API_KEY is not configured. You can apply deterministic cleanups or edit refactored code manually on the Refactoring page.",
            "decisions": [],
            "behavioural_notes": "Original source code preserved untouched.",
            "diff": None,
        }

    prompt = render_prompt_template(
        "refactoring.txt",
        language=language,
        filename=filename,
        findings_json=json.dumps({"findings": findings}, indent=2),
        numbered_code=format_numbered_text(source_code),
    )
    parsed, error = call_openai_json(prompt, model=model)
    if parsed is None:
        if allow_static_fallback:
            res = apply_deterministic_safe_fixes(source_code, language)
            res["status_label"] = f"Deterministic Fallback (AI refactoring failed: {error})"
            return res
        return {
            "available": False,
            "ai_used": False,
            "mode": "error",
            "status_label": f"AI Refactoring Failed: {error}",
            "refactored_code": None,
            "summary": f"OpenAI refactoring failed ({error}). Original source preserved.",
            "decisions": [],
            "behavioural_notes": "",
            "diff": None,
        }

    try:
        validated = validate_refactoring_payload(parsed, source_code)
    except ValueError as exc:
        return {
            "available": False,
            "ai_used": False,
            "mode": "validation_error",
            "status_label": f"AI Refactoring Output Invalid: {exc}",
            "refactored_code": None,
            "summary": f"AI refactoring output failed validation ({exc}).",
            "decisions": [],
            "behavioural_notes": "",
            "diff": None,
        }

    return {
        "available": True,
        "ai_used": True,
        "mode": "ai",
        "status_label": "AI Refactoring Completed",
        **validated,
    }
