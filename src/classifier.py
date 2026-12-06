"""Stage 3: Finding validation, normalization, classification, and deduplication."""

from __future__ import annotations

import re
from typing import Any

from config import Config

_CATEGORY_ALIASES = {
    "syntax": "syntax",
    "parse": "syntax",
    "grammar": "syntax",
    "logic": "logic",
    "bug": "logic",
    "correctness": "logic",
    "security": "security",
    "vuln": "security",
    "vulnerability": "security",
    "performance": "performance",
    "perf": "performance",
    "efficiency": "performance",
    "style": "style",
    "readability": "style",
    "maintainability": "style",
    "formatting": "style",
}

_SEVERITY_ORDER = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}
_SEVERITY_ALIASES = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "moderate": "Medium",
    "low": "Low",
    "info": "Low",
}


def normalize_category(raw: Any) -> str:
    key = str(raw or "logic").strip().lower()
    return _CATEGORY_ALIASES.get(key, "logic")


def normalize_severity(raw: Any) -> str:
    key = str(raw or "Medium").strip().lower()
    return _SEVERITY_ALIASES.get(key, "Medium")


def validate_findings_payload(payload: Any) -> list[dict[str, Any]]:
    """Validate and normalize structured JSON findings returned by AI or static tools."""
    if isinstance(payload, dict):
        items = payload.get("findings", [])
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError("Findings payload must be a JSON object with a 'findings' array.")

    if not isinstance(items, list):
        raise ValueError("'findings' must be a list.")

    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Each finding entry must be a JSON object.")

        try:
            line = int(item.get("line", 1))
        except (TypeError, ValueError):
            line = 1
        line = max(1, line)

        description = str(item.get("description") or "").strip()
        suggestion = str(item.get("suggestion") or "").strip()
        why_problem = str(item.get("why_problem") or "").strip()

        if not description:
            raise ValueError("Finding is missing required non-empty 'description'.")
        if not suggestion:
            suggestion = "Review and refactor this line according to best practices."
        if not why_problem:
            why_problem = "This pattern may introduce defects, maintainability issues, or risk."

        normalized.append(
            {
                "line": line,
                "type": normalize_category(item.get("type")),
                "severity": normalize_severity(item.get("severity")),
                "description": description,
                "why_problem": why_problem,
                "suggestion": suggestion,
                "source": str(item.get("source") or "ai"),
                "rule_id": str(item.get("rule_id") or ""),
            }
        )

    return normalized


def _token_set(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]+", text.lower()) if len(w) > 2}


def _are_duplicate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["type"] != b["type"]:
        return False
    if abs(a["line"] - b["line"]) > 2:
        return False
    tokens_a = _token_set(a["description"] + " " + a["suggestion"])
    tokens_b = _token_set(b["description"] + " " + b["suggestion"])
    if not tokens_a or not tokens_b:
        return a["line"] == b["line"]
    overlap = len(tokens_a & tokens_b) / min(len(tokens_a), len(tokens_b))
    return overlap >= 0.45 or a["line"] == b["line"]


def merge_and_classify_findings(
    static_findings: list[dict[str, Any]],
    ai_findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge deterministic static findings and AI findings without unnecessary duplicates."""
    merged: list[dict[str, Any]] = []

    norm_static = validate_findings_payload([dict(f, source=f.get("source", "static")) for f in static_findings])
    norm_ai = validate_findings_payload([dict(f, source=f.get("source", "ai")) for f in ai_findings])

    for item in norm_static:
        merged.append(item)

    for ai_item in norm_ai:
        matched_idx = None
        for idx, existing in enumerate(merged):
            if _are_duplicate(existing, ai_item):
                matched_idx = idx
                break

        if matched_idx is not None:
            existing = merged[matched_idx]
            # Keep higher severity and richer description/explanation
            if _SEVERITY_ORDER[ai_item["severity"]] > _SEVERITY_ORDER[existing["severity"]]:
                existing["severity"] = ai_item["severity"]
            if len(ai_item["description"]) > len(existing["description"]):
                existing["description"] = ai_item["description"]
            if len(ai_item["why_problem"]) > len(existing["why_problem"]):
                existing["why_problem"] = ai_item["why_problem"]
            if len(ai_item["suggestion"]) > len(existing["suggestion"]):
                existing["suggestion"] = ai_item["suggestion"]
            if existing["source"] != ai_item["source"]:
                existing["source"] = "merged"
        else:
            merged.append(ai_item)

    merged.sort(key=lambda f: (-_SEVERITY_ORDER.get(f["severity"], 1), f["line"], f["type"]))
    return merged


def summarize_findings(findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute counts by severity and category."""
    severity_counts = {sev: 0 for sev in Config.VALID_SEVERITIES}
    category_counts = {cat: 0 for cat in Config.VALID_CATEGORIES}

    for f in findings:
        sev = normalize_severity(f.get("severity"))
        cat = normalize_category(f.get("type"))
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
        category_counts[cat] = category_counts.get(cat, 0) + 1

    return {
        "total": len(findings),
        "severity_counts": severity_counts,
        "category_counts": category_counts,
    }
