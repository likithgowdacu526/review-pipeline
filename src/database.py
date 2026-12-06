"""SQLite persistence using strictly parameterized queries (never stores API keys)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import Config


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path or Config.DATABASE_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Create tables if they do not already exist."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                filename TEXT NOT NULL,
                language TEXT NOT NULL,
                input_method TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                analysis_mode TEXT NOT NULL,
                ai_model TEXT,
                original_code TEXT NOT NULL,
                refactored_code TEXT,
                understanding_json TEXT NOT NULL,
                findings_json TEXT NOT NULL,
                severity_counts_json TEXT NOT NULL,
                category_counts_json TEXT NOT NULL,
                total_findings INTEGER NOT NULL,
                critical_count INTEGER NOT NULL,
                metrics_before_json TEXT NOT NULL,
                metrics_after_json TEXT,
                score_before REAL NOT NULL,
                score_after REAL,
                quality_category TEXT NOT NULL,
                score_details_json TEXT NOT NULL,
                score_after_details_json TEXT,
                refactoring_json TEXT,
                reanalysis_json TEXT,
                report_summary_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_review(review_data: dict[str, Any], db_path: Path | None = None) -> int:
    """Insert a completed review record and return its primary key ID."""
    init_db(db_path)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    sev_counts = review_data["summary"]["severity_counts"]
    cat_counts = review_data["summary"]["category_counts"]

    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO reviews (
                created_at, filename, language, input_method, sha256,
                analysis_mode, ai_model, original_code, refactored_code,
                understanding_json, findings_json, severity_counts_json,
                category_counts_json, total_findings, critical_count,
                metrics_before_json, metrics_after_json,
                score_before, score_after, quality_category,
                score_details_json, score_after_details_json,
                refactoring_json, reanalysis_json, report_summary_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                review_data.get("created_at") or now_iso,
                review_data["filename"],
                review_data["language"],
                review_data["input_method"],
                review_data["sha256"],
                review_data["analysis_mode"],
                review_data.get("ai_model"),
                review_data["original_code"],
                review_data.get("refactored_code"),
                json.dumps(review_data["understanding"]),
                json.dumps(review_data["findings"]),
                json.dumps(sev_counts),
                json.dumps(cat_counts),
                int(review_data["summary"]["total"]),
                int(sev_counts.get("Critical", 0)),
                json.dumps(review_data["metrics_before"]),
                json.dumps(review_data["metrics_after"]) if review_data.get("metrics_after") else None,
                float(review_data["score_before"]["score"]),
                float(review_data["score_after"]["score"]) if review_data.get("score_after") else None,
                review_data["score_before"]["category"],
                json.dumps(review_data["score_before"]),
                json.dumps(review_data["score_after"]) if review_data.get("score_after") else None,
                json.dumps(review_data["refactoring"]) if review_data.get("refactoring") else None,
                json.dumps(review_data["reanalysis"]) if review_data.get("reanalysis") else None,
                json.dumps(review_data["report_summary"]),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def update_review_refactoring(
    review_id: int,
    refactored_code: str,
    refactoring_data: dict[str, Any],
    metrics_after: dict[str, Any],
    score_after: dict[str, Any],
    reanalysis_data: dict[str, Any],
    report_summary: dict[str, Any],
    db_path: Path | None = None,
) -> bool:
    """Update an existing review with new refactoring and re-analysis outputs without modifying original_code."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE reviews
            SET refactored_code = ?,
                refactoring_json = ?,
                metrics_after_json = ?,
                score_after = ?,
                score_after_details_json = ?,
                reanalysis_json = ?,
                report_summary_json = ?
            WHERE id = ?
            """,
            (
                refactored_code,
                json.dumps(refactoring_data),
                json.dumps(metrics_after),
                float(score_after["score"]),
                json.dumps(score_after),
                json.dumps(reanalysis_data),
                json.dumps(report_summary),
                int(review_id),
            ),
        )
        conn.commit()
        return cur.rowcount > 0


def _hydrate_review(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite Row into a structured dictionary."""
    sev_counts = json.loads(row["severity_counts_json"])
    cat_counts = json.loads(row["category_counts_json"])
    score_before = json.loads(row["score_details_json"])
    score_after = json.loads(row["score_after_details_json"]) if row["score_after_details_json"] else None
    metrics_before = json.loads(row["metrics_before_json"])
    metrics_after = json.loads(row["metrics_after_json"]) if row["metrics_after_json"] else None

    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "filename": row["filename"],
        "language": row["language"],
        "input_method": row["input_method"],
        "sha256": row["sha256"],
        "analysis_mode": row["analysis_mode"],
        "ai_model": row["ai_model"],
        "original_code": row["original_code"],
        "refactored_code": row["refactored_code"],
        "understanding": json.loads(row["understanding_json"]),
        "findings": json.loads(row["findings_json"]),
        "summary": {
            "total": row["total_findings"],
            "severity_counts": sev_counts,
            "category_counts": cat_counts,
        },
        "metrics_before": metrics_before,
        "metrics_after": metrics_after,
        "score_before": score_before,
        "score_after": score_after,
        "quality_category": row["quality_category"],
        "refactoring": json.loads(row["refactoring_json"]) if row["refactoring_json"] else None,
        "reanalysis": json.loads(row["reanalysis_json"]) if row["reanalysis_json"] else None,
        "report_summary": json.loads(row["report_summary_json"]),
    }


def get_review(review_id: int, db_path: Path | None = None) -> dict[str, Any] | None:
    """Fetch a single review by ID."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM reviews WHERE id = ?", (int(review_id),)).fetchone()
        return _hydrate_review(row) if row else None


def list_reviews(
    limit: int = 50,
    language: str | None = None,
    search: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return reviews ordered newest-first with optional language and filename filtering."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if language and language.lower() in ("python", "javascript"):
        clauses.append("language = ?")
        params.append(language.lower())

    if search and search.strip():
        clauses.append("filename LIKE ?")
        params.append(f"%{search.strip()}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"SELECT * FROM reviews {where_sql} ORDER BY id DESC LIMIT ?"
    params.append(int(limit))

    with _connect(db_path) as conn:
        rows = conn.execute(query, tuple(params)).fetchall()
        return [_hydrate_review(r) for r in rows]


def delete_review(review_id: int, db_path: Path | None = None) -> bool:
    """Delete a review by ID."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM reviews WHERE id = ?", (int(review_id),))
        conn.commit()
        return cur.rowcount > 0


def get_dashboard_stats(db_path: Path | None = None) -> dict[str, Any]:
    """Compute real aggregated dashboard statistics directly from saved reviews."""
    reviews = list_reviews(limit=200, db_path=db_path)
    total_reviews = len(reviews)

    severity_totals = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}
    category_totals = {"syntax": 0, "logic": 0, "security": 0, "performance": 0, "style": 0}
    total_bugs = 0
    critical_issues = 0
    score_sum = 0.0

    score_history: list[dict[str, Any]] = []
    before_after_series: list[dict[str, Any]] = []

    for rev in reversed(reviews):
        total_bugs += rev["summary"]["total"]
        sev = rev["summary"]["severity_counts"]
        cat = rev["summary"]["category_counts"]

        for k in severity_totals:
            severity_totals[k] += int(sev.get(k, 0))
        for k in category_totals:
            category_totals[k] += int(cat.get(k, 0))

        critical_issues += int(sev.get("Critical", 0))
        s_before = float(rev["score_before"]["score"])
        score_sum += s_before

        score_history.append(
            {
                "id": rev["id"],
                "label": f"#{rev['id']} {rev['filename']}",
                "score": s_before,
                "score_after": float(rev["score_after"]["score"]) if rev.get("score_after") else None,
            }
        )

        if rev.get("score_after"):
            before_after_series.append(
                {
                    "id": rev["id"],
                    "label": f"#{rev['id']} {rev['filename']}",
                    "before": s_before,
                    "after": float(rev["score_after"]["score"]),
                    "issues_before": rev["summary"]["total"],
                    "issues_after": (rev.get("reanalysis") or {}).get("total_after", rev["summary"]["total"]),
                }
            )

    avg_score = round(score_sum / total_reviews, 1) if total_reviews > 0 else 0.0

    return {
        "total_reviews": total_reviews,
        "total_bugs": total_bugs,
        "critical_issues": critical_issues,
        "average_quality_score": avg_score,
        "severity_distribution": severity_totals,
        "category_distribution": category_totals,
        "score_history": score_history[-15:],
        "before_after": before_after_series[-10:],
        "recent_reviews": reviews[:8],
    }


def get_runtime_settings(db_path: Path | None = None) -> dict[str, Any]:
    """Return non-secret runtime settings merged with defaults."""
    init_db(db_path)
    defaults = {
        "openai_model": Config.OPENAI_MODEL,
        "enable_ai": "true",
        "max_upload_kb": str(Config.MAX_UPLOAD_BYTES // 1024),
        "auto_refactor": "true",
    }
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for r in rows:
            if r["key"] in defaults:
                defaults[r["key"]] = r["value"]

    return {
        "openai_model": defaults["openai_model"],
        "enable_ai": defaults["enable_ai"].lower() == "true",
        "max_upload_kb": max(16, min(2048, int(defaults["max_upload_kb"]))),
        "auto_refactor": defaults["auto_refactor"].lower() == "true",
    }


def save_runtime_settings(updates: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    """Persist safe non-secret runtime preferences (never stores API keys)."""
    init_db(db_path)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    allowed_keys = {"openai_model", "enable_ai", "max_upload_kb", "auto_refactor"}

    with _connect(db_path) as conn:
        for key, val in updates.items():
            if key not in allowed_keys:
                continue
            if key == "enable_ai" or key == "auto_refactor":
                str_val = "true" if str(val).lower() in ("true", "1", "yes", "on") else "false"
            elif key == "max_upload_kb":
                try:
                    kb = max(16, min(2048, int(val)))
                except (TypeError, ValueError):
                    kb = 256
                str_val = str(kb)
            else:
                str_val = str(val).strip()[:64] or Config.OPENAI_MODEL

            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, str_val, now_iso),
            )
        conn.commit()
    return get_runtime_settings(db_path)
