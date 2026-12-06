"""Phase 4: Structured 15-section Review Report generation in JSON, Markdown, and HTML."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from werkzeug.utils import secure_filename

from config import Config


def build_report_payload(review: dict[str, Any]) -> dict[str, Any]:
    """Assemble the canonical 15-section structured report dictionary."""
    reanalysis = review.get("reanalysis") or {}
    refactoring = review.get("refactoring") or {}
    metrics_before = review["metrics_before"]
    metrics_after = review.get("metrics_after")
    score_before = review["score_before"]
    score_after = review.get("score_after")

    return {
        "1_project_and_source_info": {
            "project_title": Config.APP_TITLE,
            "project_subtitle": Config.APP_SUBTITLE,
            "review_id": review["id"],
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reviewed_at": review["created_at"],
            "filename": review["filename"],
            "language": review["language"],
            "input_method": review["input_method"],
            "sha256": review["sha256"],
            "analysis_mode": review["analysis_mode"],
            "ai_model": review.get("ai_model"),
            "understanding": review.get("understanding", {}),
        },
        "2_review_summary": review.get("report_summary", {}).get("executive_summary", ""),
        "3_total_issues_detected": review["summary"]["total"],
        "4_severity_distribution": review["summary"]["severity_counts"],
        "5_bug_classification": review["summary"]["category_counts"],
        "6_detailed_findings": review["findings"],
        "7_original_source_code": review["original_code"],
        "8_refactoring_suggestions": {
            "status": refactoring.get("status_label", "Not generated"),
            "summary": refactoring.get("summary", ""),
            "decisions": refactoring.get("decisions", []),
            "behavioural_notes": refactoring.get("behavioural_notes", ""),
        },
        "9_refactored_source_code": review.get("refactored_code") or "",
        "10_before_and_after_complexity_metrics": {
            "before": metrics_before.get("cyclomatic_complexity"),
            "after": metrics_after.get("cyclomatic_complexity") if metrics_after else None,
            "lines_of_code_before": metrics_before.get("lines_of_code"),
            "lines_of_code_after": metrics_after.get("lines_of_code") if metrics_after else None,
            "deltas": reanalysis.get("metrics_delta"),
        },
        "11_maintainability_analysis": {
            "before": metrics_before.get("maintainability"),
            "after": metrics_after.get("maintainability") if metrics_after else None,
        },
        "12_duplicate_code_analysis": {
            "before": metrics_before.get("duplication"),
            "after": metrics_after.get("duplication") if metrics_after else None,
        },
        "13_verification_results": {
            "performed": bool(reanalysis),
            "appears_successful": reanalysis.get("appears_successful"),
            "verification_note": reanalysis.get("verification_note", "Re-analysis not yet performed."),
            "resolved_issues": reanalysis.get("resolved", []),
            "remaining_issues": reanalysis.get("remaining", []),
            "newly_introduced_issues": reanalysis.get("newly_introduced", []),
            "limitations": reanalysis.get(
                "limitations",
                "Static analysis alone cannot guarantee runtime behavioural equivalence without running tests.",
            ),
        },
        "14_final_quality_score": {
            "score_before": score_before,
            "score_after": score_after,
            "improvement_delta": (
                round(score_after["score"] - score_before["score"], 1) if score_after else None
            ),
        },
        "15_recommendations_for_further_improvement": review.get("report_summary", {}).get(
            "recommendations", []
        ),
    }


def render_report_json(review: dict[str, Any]) -> str:
    return json.dumps(build_report_payload(review), indent=2)


def render_report_markdown(review: dict[str, Any]) -> str:
    data = build_report_payload(review)
    info = data["1_project_and_source_info"]
    sev = data["4_severity_distribution"]
    cat = data["5_bug_classification"]
    findings = data["6_detailed_findings"]
    ref = data["8_refactoring_suggestions"]
    cc = data["10_before_and_after_complexity_metrics"]
    mi = data["11_maintainability_analysis"]
    dup = data["12_duplicate_code_analysis"]
    ver = data["13_verification_results"]
    score_b = data["14_final_quality_score"]["score_before"]
    score_a = data["14_final_quality_score"]["score_after"]
    recs = data["15_recommendations_for_further_improvement"]
    lang_tag = "python" if info["language"] == "python" else "javascript"

    lines: list[str] = [
        f"# {info['project_title']}",
        f"## Code Review Report — `{info['filename']}` (Review #{info['review_id']})",
        "",
        "## 1. Project & Source Information",
        f"- **Filename:** `{info['filename']}`",
        f"- **Language:** `{info['language']}`",
        f"- **Input Method:** {info['input_method']}",
        f"- **SHA-256:** `{info['sha256']}`",
        f"- **Analysis Mode:** {info['analysis_mode']}",
        f"- **Reviewed At (UTC):** {info['reviewed_at']}",
        "",
        "## 2. Review Summary",
        data["2_review_summary"] or "No summary generated.",
        "",
        "## 3. Total Issues Detected",
        f"**{data['3_total_issues_detected']}** total issue(s) detected.",
        "",
        "## 4. Severity Distribution",
        "| Severity | Count |",
        "| --- | ---: |",
    ]
    for s_key in ("Critical", "High", "Medium", "Low"):
        lines.append(f"| {s_key} | {sev.get(s_key, 0)} |")

    lines.extend(["", "## 5. Bug Classification", "| Category | Count |", "| --- | ---: |"])
    for c_key in ("syntax", "logic", "security", "performance", "style"):
        lines.append(f"| {c_key.title()} | {cat.get(c_key, 0)} |")

    lines.extend(["", "## 6. Detailed Findings"])
    if not findings:
        lines.append("No issues were detected.")
    else:
        for idx, f in enumerate(findings, start=1):
            lines.extend(
                [
                    f"### {idx}. Line {f['line']} — [{f['severity']}] {f['type'].upper()}",
                    f"- **Description:** {f['description']}",
                    f"- **Why it is a problem:** {f['why_problem']}",
                    f"- **Suggested correction:** {f['suggestion']}",
                    f"- **Source:** {f.get('source', 'static')}",
                    "",
                ]
            )

    lines.extend(
        [
            "## 7. Original Source Code",
            f"```{lang_tag}",
            data["7_original_source_code"],
            "```",
            "",
            "## 8. Refactoring Suggestions",
            f"**Status:** {ref['status']}",
            "",
            ref["summary"] or "No refactoring summary.",
            "",
        ]
    )
    if ref["decisions"]:
        for dec in ref["decisions"]:
            lines.append(
                f"- **{dec['title']}** ({dec.get('category', 'general')}, {dec.get('lines_affected', 'N/A')}): {dec.get('rationale', '')}"
            )
        lines.append("")

    lines.extend(["## 9. Refactored Source Code"])
    if data["9_refactored_source_code"]:
        lines.extend([f"```{lang_tag}", data["9_refactored_source_code"], "```"])
    else:
        lines.append("_Refactored code has not been generated for this review._")

    lines.extend(
        [
            "",
            "## 10. Before-and-After Complexity Metrics",
            f"- **Before:** Avg CC = {cc['before']['average']}, Max CC = {cc['before']['max']}, SLOC = {cc['lines_of_code_before']['sloc']}",
        ]
    )
    if cc["after"]:
        lines.append(
            f"- **After:** Avg CC = {cc['after']['average']}, Max CC = {cc['after']['max']}, SLOC = {cc['lines_of_code_after']['sloc']}"
        )
    else:
        lines.append("- **After:** Not available yet.")

    lines.extend(["", "## 11. Maintainability Analysis"])
    mi_b = mi["before"]
    if mi_b.get("available"):
        lines.append(f"- **Before:** Maintainability Index = {mi_b['index']} (Rank {mi_b['rank']})")
    else:
        lines.append(f"- **Before:** {mi_b.get('note', 'Unavailable')}")
    if mi["after"]:
        mi_a = mi["after"]
        if mi_a.get("available"):
            lines.append(f"- **After:** Maintainability Index = {mi_a['index']} (Rank {mi_a['rank']})")
        else:
            lines.append(f"- **After:** {mi_a.get('note', 'Unavailable')}")

    lines.extend(
        [
            "",
            "## 12. Duplicate Code Analysis",
            f"- **Method:** {dup['before']['method']}",
            f"- **Before:** {dup['before']['duplicate_percentage']}% ({dup['before']['duplicated_lines']}/{dup['before']['meaningful_lines']} meaningful lines)",
        ]
    )
    if dup["after"]:
        lines.append(
            f"- **After:** {dup['after']['duplicate_percentage']}% ({dup['after']['duplicated_lines']}/{dup['after']['meaningful_lines']} meaningful lines)"
        )

    lines.extend(
        [
            "",
            "## 13. Verification Results",
            f"- **Re-analysis Performed:** {'Yes' if ver['performed'] else 'No'}",
            f"- **Appears Successful:** {ver['appears_successful'] if ver['performed'] else 'N/A'}",
            f"- **Resolved:** {len(ver['resolved_issues'])} | **Remaining:** {len(ver['remaining_issues'])} | **Newly Introduced:** {len(ver['newly_introduced_issues'])}",
            f"- **Notes:** {ver['verification_note']}",
            f"- **Limitations:** {ver['limitations']}",
            "",
            "## 14. Final Quality Score",
            f"- **Score Before Refactoring:** {score_b['score']}/100 ({score_b['category']})",
        ]
    )
    if score_a:
        lines.append(
            f"- **Score After Refactoring:** {score_a['score']}/100 ({score_a['category']}) [Delta: {data['14_final_quality_score']['improvement_delta']:+}]"
        )
    lines.extend(
        [
            f"- **Formula:** {score_b['formula']}",
            f"- **Disclaimer:** {score_b['disclaimer']}",
            "",
            "## 15. Recommendations for Further Improvement",
        ]
    )
    for rec in recs:
        lines.append(f"- {rec}")

    return "\n".join(lines) + "\n"


def render_report_html(review: dict[str, Any]) -> str:
    data = build_report_payload(review)
    info = data["1_project_and_source_info"]
    sev = data["4_severity_distribution"]
    cat = data["5_bug_classification"]
    findings = data["6_detailed_findings"]
    ref = data["8_refactoring_suggestions"]
    cc = data["10_before_and_after_complexity_metrics"]
    mi = data["11_maintainability_analysis"]
    dup = data["12_duplicate_code_analysis"]
    ver = data["13_verification_results"]
    score_b = data["14_final_quality_score"]["score_before"]
    score_a = data["14_final_quality_score"]["score_after"]
    recs = data["15_recommendations_for_further_improvement"]

    esc = html.escape

    findings_html = ""
    if not findings:
        findings_html = "<p class='muted'>No defects detected.</p>"
    else:
        rows = []
        for f in findings:
            sev_cls = f["severity"].lower()
            rows.append(
                f"<tr><td>{f['line']}</td><td><span class='badge badge-{sev_cls}'>{esc(f['severity'])}</span></td>"
                f"<td>{esc(f['type'])}</td><td><strong>{esc(f['description'])}</strong><br><small>{esc(f['why_problem'])}</small></td>"
                f"<td>{esc(f['suggestion'])}</td><td>{esc(f.get('source', 'static'))}</td></tr>"
            )
        findings_html = (
            "<table><thead><tr><th>Line</th><th>Severity</th><th>Category</th>"
            "<th>Issue &amp; Impact</th><th>Suggestion</th><th>Source</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )

    decisions_html = "".join(
        f"<li><strong>{esc(d['title'])}</strong> ({esc(d.get('lines_affected', ''))}): {esc(d.get('rationale', ''))}</li>"
        for d in ref["decisions"]
    ) or "<li>No refactoring decisions recorded.</li>"

    recs_html = "".join(f"<li>{esc(r)}</li>" for r in recs) or "<li>No additional recommendations.</li>"

    score_after_html = (
        f"<p><strong>After Refactoring:</strong> {score_a['score']}/100 ({esc(score_a['category'])})</p>"
        if score_a
        else "<p class='muted'>After-refactoring score not yet calculated.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>{esc(info['project_title'])} — Report #{info['review_id']}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f1419; color: #e6edf3; margin: 0; padding: 32px; line-height: 1.6; }}
    .wrap {{ max-width: 1080px; margin: 0 auto; }}
    h1, h2 {{ color: #f0f6fc; border-bottom: 1px solid #26303d; padding-bottom: 6px; }}
    .card {{ background: #161d26; border: 1px solid #26303d; border-radius: 10px; padding: 18px 22px; margin-bottom: 18px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }}
    .kpi {{ background: #10161e; border: 1px solid #26303d; border-radius: 8px; padding: 14px; }}
    .kpi-val {{ font-size: 26px; font-weight: 700; color: #2dd4bf; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 14px; }}
    th, td {{ border: 1px solid #26303d; padding: 10px; text-align: left; vertical-align: top; }}
    th {{ background: #10161e; color: #9fb0c3; }}
    pre {{ background: #0b0f14; border: 1px solid #26303d; border-radius: 8px; padding: 14px; overflow-x: auto; font-size: 13px; color: #d2dce6; }}
    .badge {{ padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
    .badge-critical {{ background: #4c1d24; color: #ff7b89; }}
    .badge-high {{ background: #4a2c16; color: #ffb26b; }}
    .badge-medium {{ background: #3f3816; color: #f5d76e; }}
    .badge-low {{ background: #16382b; color: #4ade80; }}
    .muted {{ color: #8b9bb0; }}
    .disclaimer {{ border-left: 3px solid #2dd4bf; padding-left: 12px; color: #a7b6c8; font-size: 13px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>{esc(info['project_title'])}</h1>
    <p class="muted">{esc(info['project_subtitle'])} &bull; Review #{info['review_id']} &bull; File: <code>{esc(info['filename'])}</code> ({esc(info['language'])})</p>

    <div class="card">
      <h2>1. Project &amp; Source Information &amp; 2. Summary</h2>
      <p><strong>Mode:</strong> {esc(info['analysis_mode'])} &bull; <strong>SHA-256:</strong> <code>{esc(info['sha256'])}</code> &bull; <strong>Reviewed:</strong> {esc(info['reviewed_at'])}</p>
      <p>{esc(data['2_review_summary'])}</p>
    </div>

    <div class="grid">
      <div class="kpi"><div>3. Total Issues</div><div class="kpi-val">{data['3_total_issues_detected']}</div></div>
      <div class="kpi"><div>4. Critical / High</div><div class="kpi-val">{sev.get('Critical', 0)} / {sev.get('High', 0)}</div></div>
      <div class="kpi"><div>14. Quality Score (Before)</div><div class="kpi-val">{score_b['score']}/100</div><div>{esc(score_b['category'])}</div></div>
      <div class="kpi"><div>14. Quality Score (After)</div><div class="kpi-val">{score_a['score'] if score_a else 'N/A'}</div><div>{esc(score_a['category']) if score_a else 'Pending'}</div></div>
    </div>

    <div class="card" style="margin-top:18px;">
      <h2>4. Severity Distribution &amp; 5. Bug Classification</h2>
      <p><strong>Severities:</strong> Critical: {sev.get('Critical',0)} | High: {sev.get('High',0)} | Medium: {sev.get('Medium',0)} | Low: {sev.get('Low',0)}</p>
      <p><strong>Categories:</strong> Syntax: {cat.get('syntax',0)} | Logic: {cat.get('logic',0)} | Security: {cat.get('security',0)} | Performance: {cat.get('performance',0)} | Style: {cat.get('style',0)}</p>
    </div>

    <div class="card">
      <h2>6. Detailed Findings</h2>
      {findings_html}
    </div>

    <div class="card">
      <h2>7. Original Source Code</h2>
      <pre><code>{esc(data['7_original_source_code'])}</code></pre>
    </div>

    <div class="card">
      <h2>8. Refactoring Suggestions &amp; 9. Refactored Source Code</h2>
      <p><strong>Status:</strong> {esc(ref['status'])}</p>
      <p>{esc(ref['summary'])}</p>
      <ul>{decisions_html}</ul>
      <pre><code>{esc(data['9_refactored_source_code'] or 'Not yet refactored.')}</code></pre>
    </div>

    <div class="card">
      <h2>10. Complexity, 11. Maintainability &amp; 12. Duplication</h2>
      <p><strong>Complexity Before:</strong> Avg {cc['before']['average']}, Max {cc['before']['max']}, SLOC {cc['lines_of_code_before']['sloc']}</p>
      <p><strong>Complexity After:</strong> {f"Avg {cc['after']['average']}, Max {cc['after']['max']}, SLOC {cc['lines_of_code_after']['sloc']}" if cc['after'] else 'N/A'}</p>
      <p><strong>Maintainability Before:</strong> {mi['before']['index'] if mi['before'].get('available') else esc(mi['before'].get('note', 'Unavailable'))}</p>
      <p><strong>Maintainability After:</strong> {(mi['after']['index'] if mi['after'].get('available') else esc(mi['after'].get('note', 'Unavailable'))) if mi['after'] else 'N/A'}</p>
      <p><strong>Duplication Before:</strong> {dup['before']['duplicate_percentage']}% &bull; <strong>After:</strong> {f"{dup['after']['duplicate_percentage']}%" if dup['after'] else 'N/A'}</p>
    </div>

    <div class="card">
      <h2>13. Verification Results</h2>
      <p><strong>Performed:</strong> {'Yes' if ver['performed'] else 'No'} &bull; <strong>Appears Successful:</strong> {ver['appears_successful'] if ver['performed'] else 'N/A'}</p>
      <p><strong>Resolved:</strong> {len(ver['resolved_issues'])} | <strong>Remaining:</strong> {len(ver['remaining_issues'])} | <strong>Newly Introduced:</strong> {len(ver['newly_introduced_issues'])}</p>
      <p>{esc(ver['verification_note'])}</p>
      <p class="disclaimer">{esc(ver['limitations'])}</p>
    </div>

    <div class="card">
      <h2>14. Final Quality Score &amp; 15. Recommendations</h2>
      <p><strong>Before Refactoring:</strong> {score_b['score']}/100 ({esc(score_b['category'])})</p>
      {score_after_html}
      <p class="disclaimer">{esc(score_b['formula'])}<br>{esc(score_b['disclaimer'])}</p>
      <ul>{recs_html}</ul>
    </div>
  </div>
</body>
</html>
"""


def generate_and_save_report(
    review: dict[str, Any],
    fmt: str,
    reports_dir: Path | None = None,
) -> tuple[Path, str, str]:
    """Generate a report in 'json', 'markdown'/'md', or 'html' and save safely in reports/."""
    fmt_norm = (fmt or "").strip().lower()
    if fmt_norm in ("md", "markdown"):
        ext = "md"
        mime = "text/markdown; charset=utf-8"
        content = render_report_markdown(review)
    elif fmt_norm == "json":
        ext = "json"
        mime = "application/json; charset=utf-8"
        content = render_report_json(review)
    elif fmt_norm == "html":
        ext = "html"
        mime = "text/html; charset=utf-8"
        content = render_report_html(review)
    else:
        raise ValueError(f"Unsupported report format '{fmt}'. Choose json, markdown, or html.")

    target_dir = Path(reports_dir or Config.REPORTS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = secure_filename(Path(review["filename"]).stem) or "source"
    out_name = f"review_{review['id']}_{safe_stem}.{ext}"
    out_path = (target_dir / out_name).resolve()

    # Prevent path traversal outside reports_dir
    if target_dir.resolve() not in out_path.parents:
        raise ValueError("Invalid report output path.")

    out_path.write_text(content, encoding="utf-8")
    return out_path, mime, content
