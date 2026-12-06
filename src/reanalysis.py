"""Phase 3 (Stage 5): Re-analysis, before/after comparison, and verification limitations."""

from __future__ import annotations

import json
import re
from typing import Any

from config import Config
from src.ai_reviewer import call_openai_json, render_prompt_template
from src.classifier import merge_and_classify_findings, summarize_findings, validate_findings_payload
from src.ingestion import format_numbered_text
from src.metrics import compare_metrics, compute_metrics
from src.scoring import calculate_quality_score
from src.static_analyzer import run_static_analysis

VERIFICATION_LIMITATIONS = (
    "Static analysis and AI re-inspection verify syntax, structural patterns, and known defect signatures, "
    "but CANNOT prove runtime behavioural equivalence. Uploaded code is never executed for security reasons; "
    "always run your project's unit and integration test suite against the refactored code before adopting it."
)


def _finding_signature(finding: dict[str, Any]) -> tuple[str, str]:
    """Create a line-independent signature for comparing findings before and after refactoring."""
    rule_id = str(finding.get("rule_id") or "").strip()
    if rule_id:
        return (finding["type"], rule_id)
    tokens = sorted(w for w in re.findall(r"[a-z0-9_]+", finding["description"].lower()) if len(w) > 3)
    return (finding["type"], " ".join(tokens[:6]))


def diff_findings(
    before_findings: list[dict[str, Any]],
    after_findings: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Identify resolved, remaining, and newly introduced issues across refactoring."""
    after_sigs: list[tuple[int, tuple[str, str]]] = [
        (idx, _finding_signature(f)) for idx, f in enumerate(after_findings)
    ]
    matched_after: set[int] = set()
    resolved: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []

    for bf in before_findings:
        b_sig = _finding_signature(bf)
        found_idx = None
        for idx, a_sig in after_sigs:
            if idx in matched_after:
                continue
            if a_sig == b_sig:
                found_idx = idx
                break
            # Fallback token overlap for AI findings without rule_id
            if b_sig[0] == a_sig[0]:
                set_b = set(b_sig[1].split())
                set_a = set(a_sig[1].split())
                if set_b and set_a and len(set_b & set_a) / max(1, min(len(set_b), len(set_a))) >= 0.5:
                    found_idx = idx
                    break

        if found_idx is not None:
            matched_after.add(found_idx)
            remaining.append(after_findings[found_idx])
        else:
            resolved.append(bf)

    newly_introduced = [f for idx, f in enumerate(after_findings) if idx not in matched_after]
    return {
        "resolved": resolved,
        "remaining": remaining,
        "newly_introduced": newly_introduced,
    }


def run_reanalysis(
    refactored_code: str,
    filename: str,
    language: str,
    original_findings: list[dict[str, Any]],
    metrics_before: dict[str, Any],
    score_before: dict[str, Any],
    model: str | None = None,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Stage 5: Re-run static + AI inspection on refactored code and compare before vs after."""
    static_after = run_static_analysis(refactored_code, language)
    ai_findings_after: list[dict[str, Any]] = []
    ai_reanalysis_used = False
    ai_note = "Static re-analysis only (OpenAI API key not configured)."

    if use_ai and Config.is_openai_configured():
        prompt = render_prompt_template(
            "reanalysis.txt",
            language=language,
            filename=filename,
            original_findings_json=json.dumps({"findings": original_findings}, indent=2),
            refactored_static_json=json.dumps(static_after["findings"], indent=2),
            numbered_refactored_code=format_numbered_text(refactored_code),
        )
        parsed, error = call_openai_json(prompt, model=model)
        if parsed:
            try:
                ai_findings_after = validate_findings_payload(
                    {"findings": parsed.get("new_findings", [])}
                )
                ai_reanalysis_used = True
                ai_note = str(parsed.get("verification_summary") or "AI + static re-analysis completed.").strip()
            except ValueError as exc:
                ai_note = f"Static re-analysis completed; AI response validation failed ({exc})."
        elif error:
            ai_note = f"Static re-analysis completed; AI re-analysis unavailable ({error})."

    merged_after = merge_and_classify_findings(static_after["findings"], ai_findings_after)
    metrics_after = compute_metrics(refactored_code, language)
    metrics_delta = compare_metrics(metrics_before, metrics_after)
    score_after = calculate_quality_score(merged_after, metrics_after)
    comparison = diff_findings(original_findings, merged_after)
    summary_after = summarize_findings(merged_after)

    score_delta = round(score_after["score"] - score_before["score"], 1)
    no_new_high_crit = not any(
        f["severity"] in ("Critical", "High") for f in comparison["newly_introduced"]
    )
    syntax_ok = bool(static_after.get("syntax_valid", True))
    appears_successful = (
        syntax_ok
        and no_new_high_crit
        and (
            len(comparison["resolved"]) > 0
            or score_delta >= 0
        )
        and len(merged_after) <= len(original_findings)
    )

    return {
        "syntax_valid": syntax_ok,
        "ai_used": ai_reanalysis_used,
        "verification_note": ai_note,
        "appears_successful": appears_successful,
        "findings_after": merged_after,
        "summary_after": summary_after,
        "total_before": len(original_findings),
        "total_after": len(merged_after),
        "resolved": comparison["resolved"],
        "remaining": comparison["remaining"],
        "newly_introduced": comparison["newly_introduced"],
        "metrics_after": metrics_after,
        "metrics_delta": metrics_delta,
        "score_after": score_after,
        "score_delta": score_delta,
        "limitations": VERIFICATION_LIMITATIONS,
    }
