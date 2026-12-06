"""PROGRAM 04 — THE REVIEW PIPELINE: Flask Application Entrypoint."""

from __future__ import annotations

import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from config import Config
from src.ai_reviewer import (
    stage1_understand_source,
    stage2_detect_bugs_ai,
    stage6_generate_summary,
)
from src.classifier import merge_and_classify_findings, summarize_findings
from src.database import (
    delete_review,
    get_dashboard_stats,
    get_review,
    get_runtime_settings,
    init_db,
    list_reviews,
    save_review,
    save_runtime_settings,
    update_review_refactoring,
)
from src.ingestion import (
    IngestedSource,
    IngestionError,
    ingest_pasted_code,
    ingest_uploaded_file,
)
from src.metrics import compare_metrics, compute_metrics
from src.reanalysis import run_reanalysis
from src.refactor import compute_side_by_side_diff, generate_refactoring
from src.report_generator import generate_and_save_report
from src.scoring import SCORING_DISCLAIMER, SCORING_FORMULA_DESCRIPTION, calculate_quality_score
from src.static_analyzer import run_static_analysis

# Server-side staging cache for confirm/cancel workflow before running analysis.
# Stores validated IngestedSource objects in memory (never executes code).
STAGED_SOURCES: dict[str, IngestedSource] = {}
MAX_STAGED_ITEMS = 50


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Application factory for PROGRAM 04 — THE REVIEW PIPELINE."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    Config.ensure_directories()
    db_path = Path(app.config.get("DATABASE_PATH", Config.DATABASE_PATH))
    init_db(db_path)

    def _get_db_path() -> Path:
        return Path(app.config.get("DATABASE_PATH", Config.DATABASE_PATH))

    def _get_reports_dir() -> Path:
        return Path(app.config.get("REPORTS_DIR", Config.REPORTS_DIR))

    def _active_model(runtime_settings: dict[str, Any]) -> str:
        return (
            runtime_settings.get("openai_model")
            or os.environ.get("OPENAI_MODEL", Config.OPENAI_MODEL)
            or "gpt-4o-mini"
        )

    def _run_full_pipeline(ingested: IngestedSource, run_refactoring: bool = True) -> dict[str, Any]:
        """Execute the 6-stage prompt-chained review pipeline on validated source code."""
        runtime = get_runtime_settings(_get_db_path())
        use_ai = bool(runtime.get("enable_ai", True))
        model = _active_model(runtime)

        # Stage 1: Source Ingestion & Understanding
        stage1 = stage1_understand_source(
            ingested.source_code,
            ingested.filename,
            ingested.language,
            model=model,
            use_ai=use_ai,
        )

        # Stage 2: Deterministic Static Analysis + AI Bug Detection
        static_res = run_static_analysis(ingested.source_code, ingested.language)
        ai_res = stage2_detect_bugs_ai(
            ingested.source_code,
            ingested.filename,
            ingested.language,
            stage1["understanding"],
            model=model,
            use_ai=use_ai,
        )

        # Stage 3: Classification, Validation & Deduplication
        merged_findings = merge_and_classify_findings(
            static_res["findings"], ai_res["findings"]
        )
        summary = summarize_findings(merged_findings)

        # Objective Metrics & Transparent Quality Score (Before)
        metrics_before = compute_metrics(ingested.source_code, ingested.language)
        score_before = calculate_quality_score(merged_findings, metrics_before)

        # Stage 4: Refactoring (only when requested & configured; static fallback not forced automatically)
        refactoring_data: dict[str, Any] | None = None
        refactored_code: str | None = None
        reanalysis_data: dict[str, Any] | None = None
        metrics_after: dict[str, Any] | None = None
        score_after: dict[str, Any] | None = None

        if run_refactoring and runtime.get("auto_refactor", True):
            refactoring_data = generate_refactoring(
                ingested.source_code,
                ingested.filename,
                ingested.language,
                merged_findings,
                model=model,
                use_ai=use_ai,
                allow_static_fallback=False,
            )
            if refactoring_data.get("available") and refactoring_data.get("refactored_code"):
                refactored_code = refactoring_data["refactored_code"]
                # Stage 5: Re-analysis & Verification
                reanalysis_data = run_reanalysis(
                    refactored_code=refactored_code,
                    filename=ingested.filename,
                    language=ingested.language,
                    original_findings=merged_findings,
                    metrics_before=metrics_before,
                    score_before=score_before,
                    model=model,
                    use_ai=use_ai,
                )
                metrics_after = reanalysis_data["metrics_after"]
                score_after = reanalysis_data["score_after"]

        # Stage 6: Executive Summary & Report Synthesis
        summary_context = {
            "filename": ingested.filename,
            "language": ingested.language,
            "total_findings": summary["total"],
            "severity_counts": summary["severity_counts"],
            "category_counts": summary["category_counts"],
            "score_before": score_before["score"],
            "score_after": score_after["score"] if score_after else None,
            "avg_complexity_before": metrics_before["cyclomatic_complexity"]["average"],
            "duplicate_pct_before": metrics_before["duplication"]["duplicate_percentage"],
        }
        report_summary = stage6_generate_summary(summary_context, model=model, use_ai=use_ai)

        analysis_mode = (
            ai_res["status_label"]
            if ai_res["ai_used"]
            else f"{ai_res['status_label']} [{static_res['tool']}]"
        )

        review_record = {
            "filename": ingested.filename,
            "language": ingested.language,
            "input_method": ingested.input_method,
            "sha256": ingested.sha256,
            "analysis_mode": analysis_mode,
            "ai_model": ai_res.get("model") if ai_res["ai_used"] else None,
            "original_code": ingested.source_code,
            "refactored_code": refactored_code,
            "understanding": stage1["understanding"],
            "findings": merged_findings,
            "summary": summary,
            "metrics_before": metrics_before,
            "metrics_after": metrics_after,
            "score_before": score_before,
            "score_after": score_after,
            "refactoring": refactoring_data,
            "reanalysis": reanalysis_data,
            "report_summary": report_summary,
        }
        review_id = save_review(review_record, _get_db_path())
        return get_review(review_id, _get_db_path())  # type: ignore

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "app_title": Config.APP_TITLE,
            "app_subtitle": Config.APP_SUBTITLE,
            "openai_configured": Config.is_openai_configured(),
        }

    @app.errorhandler(RequestEntityTooLarge)
    def handle_too_large(_err: RequestEntityTooLarge):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"Upload exceeds maximum allowed size ({Config.MAX_UPLOAD_BYTES // 1024} KB).",
                }
            ),
            413,
        )

    # ------------------------------------------------------------------
    # Page Routes (7 Sidebar Items + Results View)
    # ------------------------------------------------------------------

    @app.route("/")
    def dashboard() -> str:
        stats = get_dashboard_stats(_get_db_path())
        return render_template("dashboard.html", active_page="dashboard", stats=stats)

    @app.route("/review")
    def new_review() -> str:
        runtime = get_runtime_settings(_get_db_path())
        return render_template("review.html", active_page="review", runtime=runtime)

    @app.route("/results/<int:review_id>")
    def review_results(review_id: int):
        review = get_review(review_id, _get_db_path())
        if not review:
            return render_template("results.html", active_page="history", review=None), 404
        numbered_original = [
            {"number": i + 1, "text": ln}
            for i, ln in enumerate(review["original_code"].splitlines())
        ]
        return render_template(
            "results.html",
            active_page="review",
            review=review,
            numbered_original=numbered_original,
            scoring_formula=SCORING_FORMULA_DESCRIPTION,
            scoring_disclaimer=SCORING_DISCLAIMER,
        )

    @app.route("/history")
    def history() -> str:
        lang = request.args.get("language", "").strip().lower()
        search = request.args.get("q", "").strip()
        reviews = list_reviews(
            limit=100,
            language=lang or None,
            search=search or None,
            db_path=_get_db_path(),
        )
        return render_template(
            "history.html",
            active_page="history",
            reviews=reviews,
            filter_language=lang,
            search_query=search,
        )

    @app.route("/refactoring")
    @app.route("/refactoring/<int:review_id>")
    def refactoring_view(review_id: int | None = None):
        all_reviews = list_reviews(limit=50, db_path=_get_db_path())
        review = (
            get_review(review_id, _get_db_path())
            if review_id is not None
            else (all_reviews[0] if all_reviews else None)
        )
        diff_data = None
        if review and review.get("refactored_code"):
            diff_data = compute_side_by_side_diff(
                review["original_code"], review["refactored_code"]
            )
        return render_template(
            "refactoring.html",
            active_page="refactoring",
            review=review,
            reviews=all_reviews,
            diff_data=diff_data,
        )

    @app.route("/metrics")
    @app.route("/metrics/<int:review_id>")
    def metrics_view(review_id: int | None = None):
        all_reviews = list_reviews(limit=50, db_path=_get_db_path())
        review = (
            get_review(review_id, _get_db_path())
            if review_id is not None
            else (all_reviews[0] if all_reviews else None)
        )
        deltas = None
        if review and review.get("metrics_after"):
            deltas = compare_metrics(review["metrics_before"], review["metrics_after"])
        return render_template(
            "metrics.html",
            active_page="metrics",
            review=review,
            reviews=all_reviews,
            deltas=deltas,
            scoring_formula=SCORING_FORMULA_DESCRIPTION,
            scoring_disclaimer=SCORING_DISCLAIMER,
        )

    @app.route("/reports")
    def reports_view() -> str:
        reviews = list_reviews(limit=100, db_path=_get_db_path())
        return render_template("reports.html", active_page="reports", reviews=reviews)

    @app.route("/settings")
    def settings_view() -> str:
        runtime = get_runtime_settings(_get_db_path())
        api_key = os.environ.get("OPENAI_API_KEY", Config.OPENAI_API_KEY).strip()
        key_configured = Config.is_openai_configured()
        masked_key = (
            f"{api_key[:5]}...{api_key[-4:]}" if key_configured and len(api_key) > 10 else "Not set"
        )
        diagnostics = {
            "python_version": sys.version.split()[0],
            "eslint_available": bool(shutil.which("eslint")),
            "database_path": str(_get_db_path()),
            "reports_dir": str(_get_reports_dir()),
            "openai_configured": key_configured,
            "masked_key": masked_key,
        }
        return render_template(
            "settings.html",
            active_page="settings",
            runtime=runtime,
            diagnostics=diagnostics,
            scoring_formula=SCORING_FORMULA_DESCRIPTION,
            scoring_disclaimer=SCORING_DISCLAIMER,
        )

    # ------------------------------------------------------------------
    # API Endpoints
    # ------------------------------------------------------------------

    @app.route("/api/dashboard", methods=["GET"])
    def api_dashboard():
        stats = get_dashboard_stats(_get_db_path())
        return jsonify({"ok": True, "stats": stats})

    @app.route("/api/examples/<name>", methods=["GET"])
    def api_get_example(name: str):
        allowed = {"vulnerable.py": "python", "vulnerable.js": "javascript"}
        if name not in allowed:
            return jsonify({"ok": False, "error": "Requested example not found."}), 404
        path = Config.EXAMPLES_DIR / name
        if not path.exists():
            return jsonify({"ok": False, "error": "Example file missing on disk."}), 404
        return jsonify(
            {
                "ok": True,
                "filename": name,
                "language": allowed[name],
                "code": path.read_text(encoding="utf-8"),
            }
        )

    @app.route("/api/ingest", methods=["POST"])
    def api_ingest():
        runtime = get_runtime_settings(_get_db_path())
        max_bytes = int(runtime.get("max_upload_kb", 256)) * 1024

        try:
            if "file" in request.files and request.files["file"].filename:
                ingested = ingest_uploaded_file(request.files["file"], max_bytes=max_bytes)
            elif request.is_json:
                payload = request.get_json(silent=True) or {}
                ingested = ingest_pasted_code(
                    source_code=payload.get("source_code"),
                    language=payload.get("language", ""),
                    filename=payload.get("filename"),
                    max_bytes=max_bytes,
                )
            elif "source_code" in request.form:
                ingested = ingest_pasted_code(
                    source_code=request.form.get("source_code"),
                    language=request.form.get("language", ""),
                    filename=request.form.get("filename"),
                    max_bytes=max_bytes,
                )
            elif "file" in request.files:
                ingested = ingest_uploaded_file(request.files["file"], max_bytes=max_bytes)
            else:
                raise IngestionError("Provide either a .py/.js file upload or pasted source code.")
        except IngestionError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

        if len(STAGED_SOURCES) >= MAX_STAGED_ITEMS:
            oldest_key = next(iter(STAGED_SOURCES))
            STAGED_SOURCES.pop(oldest_key, None)

        staged_id = uuid.uuid4().hex
        STAGED_SOURCES[staged_id] = ingested

        return jsonify(
            {
                "ok": True,
                "staged_id": staged_id,
                "source": ingested.to_dict(),
            }
        )

    @app.route("/api/ingest/cancel", methods=["POST"])
    def api_ingest_cancel():
        payload = request.get_json(silent=True) or {}
        staged_id = str(payload.get("staged_id") or "").strip()
        removed = STAGED_SOURCES.pop(staged_id, None) is not None
        return jsonify({"ok": True, "cancelled": removed})

    @app.route("/api/reviews/run", methods=["POST"])
    def api_run_review():
        payload = request.get_json(silent=True) or {}
        staged_id = str(payload.get("staged_id") or "").strip()
        run_refactoring = bool(payload.get("run_refactoring", True))

        ingested = STAGED_SOURCES.pop(staged_id, None)
        if ingested is None:
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": "No staged source found for confirmation. Please upload or paste code again.",
                    }
                ),
                404,
            )

        review = _run_full_pipeline(ingested, run_refactoring=run_refactoring)
        return jsonify(
            {
                "ok": True,
                "review_id": review["id"],
                "redirect_url": url_for("review_results", review_id=review["id"]),
                "review": review,
            }
        )

    @app.route("/api/reviews", methods=["GET"])
    def api_list_reviews():
        lang = request.args.get("language")
        search = request.args.get("q")
        reviews = list_reviews(limit=100, language=lang, search=search, db_path=_get_db_path())
        return jsonify({"ok": True, "reviews": reviews})

    @app.route("/api/reviews/<int:review_id>", methods=["GET"])
    def api_get_review(review_id: int):
        review = get_review(review_id, _get_db_path())
        if not review:
            return jsonify({"ok": False, "error": "Review not found."}), 404
        return jsonify({"ok": True, "review": review})

    @app.route("/api/reviews/<int:review_id>", methods=["DELETE"])
    def api_delete_review(review_id: int):
        deleted = delete_review(review_id, _get_db_path())
        if not deleted:
            return jsonify({"ok": False, "error": "Review not found."}), 404
        return jsonify({"ok": True, "deleted_id": review_id})

    @app.route("/api/reviews/<int:review_id>/refactor", methods=["POST"])
    def api_refactor_review(review_id: int):
        review = get_review(review_id, _get_db_path())
        if not review:
            return jsonify({"ok": False, "error": "Review not found."}), 404

        payload = request.get_json(silent=True) or {}
        mode = str(payload.get("mode") or "ai").strip().lower()
        runtime = get_runtime_settings(_get_db_path())
        model = _active_model(runtime)

        allow_static_fallback = mode == "static"
        use_ai = mode != "static" and bool(runtime.get("enable_ai", True))

        refactoring_data = generate_refactoring(
            source_code=review["original_code"],
            filename=review["filename"],
            language=review["language"],
            findings=review["findings"],
            model=model,
            use_ai=use_ai,
            allow_static_fallback=allow_static_fallback,
        )

        if not refactoring_data.get("available") or not refactoring_data.get("refactored_code"):
            return jsonify(
                {
                    "ok": False,
                    "error": refactoring_data.get("status_label") or "Refactoring unavailable.",
                    "refactoring": refactoring_data,
                }
            ), 400

        refactored_code = refactoring_data["refactored_code"]
        reanalysis_data = run_reanalysis(
            refactored_code=refactored_code,
            filename=review["filename"],
            language=review["language"],
            original_findings=review["findings"],
            metrics_before=review["metrics_before"],
            score_before=review["score_before"],
            model=model,
            use_ai=use_ai,
        )
        metrics_after = reanalysis_data["metrics_after"]
        score_after = reanalysis_data["score_after"]

        summary_context = {
            "filename": review["filename"],
            "language": review["language"],
            "total_findings": review["summary"]["total"],
            "severity_counts": review["summary"]["severity_counts"],
            "category_counts": review["summary"]["category_counts"],
            "score_before": review["score_before"]["score"],
            "score_after": score_after["score"],
            "avg_complexity_before": review["metrics_before"]["cyclomatic_complexity"]["average"],
            "duplicate_pct_before": review["metrics_before"]["duplication"]["duplicate_percentage"],
        }
        report_summary = stage6_generate_summary(summary_context, model=model, use_ai=use_ai)

        update_review_refactoring(
            review_id=review_id,
            refactored_code=refactored_code,
            refactoring_data=refactoring_data,
            metrics_after=metrics_after,
            score_after=score_after,
            reanalysis_data=reanalysis_data,
            report_summary=report_summary,
            db_path=_get_db_path(),
        )
        updated = get_review(review_id, _get_db_path())
        return jsonify({"ok": True, "review": updated})

    @app.route("/api/reviews/<int:review_id>/reanalyze", methods=["POST"])
    def api_reanalyze_review(review_id: int):
        review = get_review(review_id, _get_db_path())
        if not review:
            return jsonify({"ok": False, "error": "Review not found."}), 404

        payload = request.get_json(silent=True) or {}
        candidate_code = payload.get("refactored_code")
        if not isinstance(candidate_code, str) or not candidate_code.strip():
            return jsonify({"ok": False, "error": "Provide non-empty refactored_code to re-analyze."}), 400

        runtime = get_runtime_settings(_get_db_path())
        model = _active_model(runtime)
        use_ai = bool(runtime.get("enable_ai", True))

        diff_data = compute_side_by_side_diff(review["original_code"], candidate_code)
        refactoring_data = review.get("refactoring") or {}
        refactoring_data = {
            "available": True,
            "ai_used": bool(refactoring_data.get("ai_used", False)),
            "mode": "manual_or_edited",
            "status_label": "User-Edited Refactored Code (Original Preserved)",
            "refactored_code": candidate_code,
            "summary": refactoring_data.get("summary") or "Refactored code verified via manual submission.",
            "decisions": refactoring_data.get("decisions") or [],
            "behavioural_notes": refactoring_data.get("behavioural_notes") or "Run unit tests to confirm runtime equivalence.",
            "diff": diff_data,
        }

        reanalysis_data = run_reanalysis(
            refactored_code=candidate_code,
            filename=review["filename"],
            language=review["language"],
            original_findings=review["findings"],
            metrics_before=review["metrics_before"],
            score_before=review["score_before"],
            model=model,
            use_ai=use_ai,
        )
        metrics_after = reanalysis_data["metrics_after"]
        score_after = reanalysis_data["score_after"]

        summary_context = {
            "filename": review["filename"],
            "language": review["language"],
            "total_findings": review["summary"]["total"],
            "severity_counts": review["summary"]["severity_counts"],
            "category_counts": review["summary"]["category_counts"],
            "score_before": review["score_before"]["score"],
            "score_after": score_after["score"],
            "avg_complexity_before": review["metrics_before"]["cyclomatic_complexity"]["average"],
            "duplicate_pct_before": review["metrics_before"]["duplication"]["duplicate_percentage"],
        }
        report_summary = stage6_generate_summary(summary_context, model=model, use_ai=use_ai)

        update_review_refactoring(
            review_id=review_id,
            refactored_code=candidate_code,
            refactoring_data=refactoring_data,
            metrics_after=metrics_after,
            score_after=score_after,
            reanalysis_data=reanalysis_data,
            report_summary=report_summary,
            db_path=_get_db_path(),
        )
        updated = get_review(review_id, _get_db_path())
        return jsonify({"ok": True, "review": updated})

    @app.route("/api/reports/<int:review_id>/download/<fmt>", methods=["GET"])
    def api_download_report(review_id: int, fmt: str):
        review = get_review(review_id, _get_db_path())
        if not review:
            return jsonify({"ok": False, "error": "Review not found."}), 404
        try:
            out_path, mime, content = generate_and_save_report(
                review, fmt, reports_dir=_get_reports_dir()
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

        disposition = "inline" if request.args.get("preview") == "1" else f'attachment; filename="{out_path.name}"'
        return Response(
            content,
            mimetype=mime,
            headers={"Content-Disposition": disposition},
        )

    @app.route("/api/settings", methods=["POST"])
    def api_save_settings():
        payload = request.get_json(silent=True) or {}
        # Never accept or store API keys in database settings
        if "openai_api_key" in payload:
            return jsonify(
                {
                    "ok": False,
                    "error": "API keys must be configured via the OPENAI_API_KEY environment variable or .env file, never stored in the database.",
                }
            ), 400
        saved = save_runtime_settings(payload, _get_db_path())
        return jsonify({"ok": True, "settings": saved})

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=port, debug=debug)
