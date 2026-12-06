"""Stage 1, 2, and 6 AI integration via OpenAI API with strict JSON validation and honest fallback."""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path
from typing import Any

from config import Config
from src.classifier import validate_findings_payload
from src.ingestion import format_numbered_text

try:
    from openai import OpenAI  # type: ignore
except ImportError:  # pragma: no cover
    OpenAI = None


def load_prompt_template(filename: str) -> str:
    """Read a prompt template from the prompts/ directory."""
    path = Config.PROMPTS_DIR / filename
    return path.read_text(encoding="utf-8")


def render_prompt_template(template_name: str, **values: Any) -> str:
    """Safely substitute named {placeholders} without choking on JSON braces or code braces."""
    template = load_prompt_template(template_name)
    str_values = {k: str(v) for k, v in values.items()}
    return re.sub(
        r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}",
        lambda m: str_values.get(m.group(1), m.group(0)),
        template,
    )


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON safely from an LLM response, stripping optional markdown fences."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Attempt to extract first {...} block
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("AI response did not contain a valid JSON object.")
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict):
        raise ValueError("Expected top-level JSON object from AI response.")
    return parsed


def _get_openai_client() -> tuple[Any | None, str]:
    """Return an OpenAI client if configured, or (None, reason)."""
    api_key = os.environ.get("OPENAI_API_KEY", Config.OPENAI_API_KEY).strip()
    if not api_key or api_key == "your_openai_api_key_here":
        return None, "OpenAI API key is not configured."
    if OpenAI is None:
        return None, "openai Python package is not installed."
    return OpenAI(api_key=api_key, timeout=Config.OPENAI_TIMEOUT_SECONDS), ""


def call_openai_json(
    prompt: str,
    model: str | None = None,
    system_role: str = "You are a senior software engineer returning strictly valid JSON.",
) -> tuple[dict[str, Any] | None, str | None]:
    """Invoke OpenAI Chat Completions and return (parsed_json, error_message)."""
    client, err = _get_openai_client()
    if client is None:
        return None, err

    chosen_model = (model or os.environ.get("OPENAI_MODEL", Config.OPENAI_MODEL)).strip() or "gpt-4o-mini"
    try:
        response = client.chat.completions.create(
            model=chosen_model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_role},
                {"role": "user", "content": prompt},
            ],
        )
        content = response.choices[0].message.content or ""
        return extract_json_object(content), None
    except Exception as exc:
        return None, f"OpenAI API request failed: {exc}"


def _fallback_understanding(source_code: str, filename: str, language: str) -> dict[str, Any]:
    """Deterministic structural understanding when OpenAI is unavailable."""
    entry_points: list[str] = []
    deps: list[str] = []

    if language == "python":
        try:
            tree = ast.parse(source_code)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    entry_points.append(node.name)
                elif isinstance(node, ast.Import):
                    deps.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    deps.append(node.module)
        except SyntaxError:
            pass
    else:
        for match in re.finditer(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", source_code):
            entry_points.append(match.group(1))
        for match in re.finditer(r"""(?:require\(['"]([^'"]+)['"]\)|from\s+['"]([^'"]+)['"])""", source_code):
            deps.append(match.group(1) or match.group(2))

    return {
        "language": language,
        "purpose": f"Static structural inventory of {filename} ({len(source_code.splitlines())} lines).",
        "entry_points": entry_points[:15],
        "external_dependencies": sorted(set(deps))[:15],
        "risk_areas": ["AI semantic understanding unavailable; static structural scan applied."],
    }


def stage1_understand_source(
    source_code: str,
    filename: str,
    language: str,
    model: str | None = None,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Stage 1: Source ingestion and understanding."""
    if not use_ai or not Config.is_openai_configured():
        return {
            "mode": "static_fallback",
            "ai_used": False,
            "note": "Static structural fallback (OpenAI API key not configured).",
            "understanding": _fallback_understanding(source_code, filename, language),
        }

    prompt = render_prompt_template(
        "source_understanding.txt",
        filename=filename,
        language=language,
        line_count=len(source_code.splitlines()),
        numbered_code=format_numbered_text(source_code),
    )
    parsed, error = call_openai_json(prompt, model=model)
    if parsed is None:
        return {
            "mode": "static_fallback",
            "ai_used": False,
            "note": f"AI Stage 1 unavailable ({error}); using static structural fallback.",
            "understanding": _fallback_understanding(source_code, filename, language),
        }

    return {
        "mode": "ai",
        "ai_used": True,
        "note": "Stage 1 AI source understanding completed.",
        "understanding": {
            "language": parsed.get("language", language),
            "purpose": str(parsed.get("purpose", "")).strip() or "No summary provided.",
            "entry_points": list(parsed.get("entry_points", []))[:20],
            "external_dependencies": list(parsed.get("external_dependencies", []))[:20],
            "risk_areas": list(parsed.get("risk_areas", []))[:15],
        },
    }


def stage2_detect_bugs_ai(
    source_code: str,
    filename: str,
    language: str,
    understanding: dict[str, Any],
    model: str | None = None,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Stage 2: AI bug detection across syntax, logic, security, performance, and style."""
    chosen_model = (model or os.environ.get("OPENAI_MODEL", Config.OPENAI_MODEL)).strip() or "gpt-4o-mini"

    if not use_ai or not Config.is_openai_configured():
        return {
            "ai_used": False,
            "mode": "static_only_fallback",
            "model": None,
            "status_label": "Static Analysis Only (OpenAI API key not configured)",
            "findings": [],
            "error": None,
        }

    prompt = render_prompt_template(
        "bug_detection.txt",
        filename=filename,
        language=language,
        understanding_json=json.dumps(understanding, indent=2),
        numbered_code=format_numbered_text(source_code),
    )

    parsed, error = call_openai_json(prompt, model=chosen_model)
    if parsed is None:
        return {
            "ai_used": False,
            "mode": "static_only_fallback",
            "model": chosen_model,
            "status_label": f"Static Analysis Only (AI review failed: {error})",
            "findings": [],
            "error": error,
        }

    try:
        validated = validate_findings_payload(parsed)
        for item in validated:
            item["source"] = "ai"
        return {
            "ai_used": True,
            "mode": "ai_plus_static",
            "model": chosen_model,
            "status_label": f"AI ({chosen_model}) + Static Analysis",
            "findings": validated,
            "error": None,
        }
    except ValueError as exc:
        return {
            "ai_used": False,
            "mode": "static_only_fallback",
            "model": chosen_model,
            "status_label": f"Static Analysis Only (AI JSON validation failed: {exc})",
            "findings": [],
            "error": str(exc),
        }


def stage6_generate_summary(
    summary_context: dict[str, Any],
    model: str | None = None,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Stage 6: Generate executive review summary and further recommendations."""
    findings_total = summary_context.get("total_findings", 0)
    score_before = summary_context.get("score_before", 0)
    score_after = summary_context.get("score_after")
    sev_counts = summary_context.get("severity_counts", {})

    fallback_recs = []
    if sev_counts.get("Critical", 0) > 0 or sev_counts.get("High", 0) > 0:
        fallback_recs.append(
            "Prioritize resolving all Critical and High severity findings, especially security and logic defects."
        )
    if summary_context.get("avg_complexity_before", 0) > 5:
        fallback_recs.append(
            "Decompose functions with elevated cyclomatic complexity into smaller, focused units."
        )
    if summary_context.get("duplicate_pct_before", 0) > 10:
        fallback_recs.append(
            "Extract repeated code sequences into shared helper functions to reduce duplication."
        )
    fallback_recs.append(
        "Write automated unit and security regression tests before deploying any refactored code."
    )

    fallback_summary = (
        f"Review identified {findings_total} total issue(s) "
        f"({sev_counts.get('Critical', 0)} Critical, {sev_counts.get('High', 0)} High, "
        f"{sev_counts.get('Medium', 0)} Medium, {sev_counts.get('Low', 0)} Low). "
        f"Initial heuristic quality score is {score_before}/100"
        + (f", improving to {score_after}/100 after refactoring." if score_after is not None else ".")
    )

    if not use_ai or not Config.is_openai_configured():
        return {
            "ai_used": False,
            "executive_summary": fallback_summary,
            "recommendations": fallback_recs,
        }

    prompt = render_prompt_template(
        "report_summary.txt",
        summary_context_json=json.dumps(summary_context, indent=2),
    )
    parsed, _ = call_openai_json(prompt, model=model)
    if not parsed:
        return {
            "ai_used": False,
            "executive_summary": fallback_summary,
            "recommendations": fallback_recs,
        }

    recs = parsed.get("recommendations")
    if not isinstance(recs, list) or not recs:
        recs = fallback_recs

    return {
        "ai_used": True,
        "executive_summary": str(parsed.get("executive_summary") or fallback_summary).strip(),
        "recommendations": [str(r).strip() for r in recs if str(r).strip()],
    }
