"""Phase 3: Transparent Heuristic Quality Scoring Algorithm (0 to 100)."""

from __future__ import annotations

from typing import Any

from config import Config
from src.classifier import summarize_findings

SCORING_FORMULA_DESCRIPTION = (
    "Starts at 100.0 points and subtracts weighted penalties: "
    "(1) Bug penalties: Critical -20, High -10, Medium -5, Low -2 (capped at -65); "
    "(2) Cyclomatic complexity penalty: 2.5 * max(0, avg_cc - 4) + 1.0 * max(0, max_cc - 10) (capped at -15); "
    "(3) Maintainability penalty (Python only): 0.3 * max(0, 65 - MI) (capped at -15; 0 for JavaScript where MI is unavailable); "
    "(4) Duplicate code penalty: 0.25 * max(0, dup_pct - 10) (capped at -5). "
    "Final score is clamped to [0, 100]."
)

SCORING_DISCLAIMER = (
    "Heuristic Quality Indicator Only: This 0-100 score is a transparent mathematical summary "
    "of detected issues and static complexity metrics. It is NOT an industry-standard certification "
    "or guarantee of correctness or security."
)


def classify_quality_category(score: float) -> str:
    if score >= 90.0:
        return "Excellent"
    if score >= 75.0:
        return "Good"
    if score >= 55.0:
        return "Needs Improvement"
    if score >= 35.0:
        return "Poor"
    return "Critical Risk"


def calculate_quality_score(
    findings: list[dict[str, Any]],
    metrics: dict[str, Any],
) -> dict[str, Any]:
    """Compute a transparent 0-100 heuristic quality score with itemized deductions."""
    summary = summarize_findings(findings)
    sev = summary["severity_counts"]

    # 1. Bug severity penalties
    bug_components = {
        "Critical": round(sev["Critical"] * Config.SEVERITY_WEIGHTS["Critical"], 2),
        "High": round(sev["High"] * Config.SEVERITY_WEIGHTS["High"], 2),
        "Medium": round(sev["Medium"] * Config.SEVERITY_WEIGHTS["Medium"], 2),
        "Low": round(sev["Low"] * Config.SEVERITY_WEIGHTS["Low"], 2),
    }
    raw_bug_penalty = sum(bug_components.values())
    bug_penalty = round(min(65.0, raw_bug_penalty), 2)

    # 2. Cyclomatic complexity penalty
    avg_cc = float(metrics.get("cyclomatic_complexity", {}).get("average", 1.0))
    max_cc = float(metrics.get("cyclomatic_complexity", {}).get("max", 1))
    cc_penalty = round(min(15.0, max(0.0, avg_cc - 4.0) * 2.5 + max(0.0, max_cc - 10.0) * 1.0), 2)

    # 3. Maintainability Index penalty (Python only)
    mi_info = metrics.get("maintainability", {})
    mi_available = bool(mi_info.get("available"))
    mi_val = mi_info.get("index")
    if mi_available and mi_val is not None:
        mi_penalty = round(min(15.0, max(0.0, 65.0 - float(mi_val)) * 0.3), 2)
    else:
        mi_penalty = 0.0

    # 4. Duplicate code penalty
    dup_pct = float(metrics.get("duplication", {}).get("duplicate_percentage", 0.0))
    dup_penalty = round(min(5.0, max(0.0, dup_pct - 10.0) * 0.25), 2)

    total_penalty = round(bug_penalty + cc_penalty + mi_penalty + dup_penalty, 2)
    score = round(max(0.0, min(100.0, 100.0 - total_penalty)), 1)
    category = classify_quality_category(score)

    # Build human-readable reasons for score reduction
    reduction_reasons: list[str] = []
    if sev["Critical"] > 0:
        reduction_reasons.append(f"{sev['Critical']} Critical issue(s) (-{bug_components['Critical']} pts)")
    if sev["High"] > 0:
        reduction_reasons.append(f"{sev['High']} High-severity issue(s) (-{bug_components['High']} pts)")
    if sev["Medium"] > 0:
        reduction_reasons.append(f"{sev['Medium']} Medium-severity issue(s) (-{bug_components['Medium']} pts)")
    if sev["Low"] > 0:
        reduction_reasons.append(f"{sev['Low']} Low-severity issue(s) (-{bug_components['Low']} pts)")
    if cc_penalty > 0:
        reduction_reasons.append(
            f"Elevated cyclomatic complexity (avg {avg_cc}, max {int(max_cc)}) (-{cc_penalty} pts)"
        )
    if mi_penalty > 0:
        reduction_reasons.append(
            f"Low Maintainability Index ({mi_val}/100) (-{mi_penalty} pts)"
        )
    if dup_penalty > 0:
        reduction_reasons.append(f"Duplicate code ratio ({dup_pct}%) (-{dup_penalty} pts)")
    if not reduction_reasons:
        reduction_reasons.append("No deductions applied; code meets all baseline heuristic checks.")

    # Individual metric sub-scores (0-100 scale for visualization)
    reliability_subscore = round(max(0.0, 100.0 - min(100.0, raw_bug_penalty * 1.4)), 1)
    complexity_subscore = round(max(0.0, 100.0 - (cc_penalty / 15.0) * 100.0), 1)
    duplication_subscore = round(max(0.0, 100.0 - dup_pct), 1)
    maintainability_subscore = round(float(mi_val), 1) if (mi_available and mi_val is not None) else None

    return {
        "score": score,
        "category": category,
        "base_score": 100.0,
        "total_penalty": total_penalty,
        "penalties": {
            "bugs": bug_penalty,
            "bugs_unclamped": round(raw_bug_penalty, 2),
            "bug_components": bug_components,
            "complexity": cc_penalty,
            "maintainability": mi_penalty,
            "duplication": dup_penalty,
        },
        "subscores": {
            "defect_hygiene": reliability_subscore,
            "complexity_health": complexity_subscore,
            "maintainability": maintainability_subscore,
            "code_uniqueness": duplication_subscore,
        },
        "reduction_reasons": reduction_reasons,
        "formula": SCORING_FORMULA_DESCRIPTION,
        "disclaimer": SCORING_DISCLAIMER,
    }
