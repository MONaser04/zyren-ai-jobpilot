"""Unified Scoped Pipeline Orchestrator & n8n Webhook Bridge for ŽYREN AI JobPilot v2.0."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Sequence

import httpx

from backend.core.config import get_secret, load_settings
from backend.core.database import (
    backup_ledger,
    build_scope_filters,
    connect,
    init_schema,
    utc_now_iso,
)
from backend.core.events import event_bus
from backend.core.providers import UniversalModelRouter
from backend.services.cover_letter import draft_and_verify_cover_letter
from backend.services.eligibility import run_optional_decision_gate, run_stage5_eligibility
from backend.services.exporter import cleanup_rejected_bundle, export_job_bundle
from backend.services.harvesters import run_async_harvest
from backend.services.scoring import score_and_rerank_jobs

logger = logging.getLogger(__name__)


def _open_run(conn: sqlite3.Connection, run_type: str, trigger_src: str, scope: dict[str, Any] | None = None) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO runs (started_at, run_type, trigger_src, status, scope_json) VALUES (?, ?, ?, 'running', ?)",
            (utc_now_iso(), run_type, trigger_src, json.dumps(scope or {}, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


def _close_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str = "completed",
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    with conn:
        conn.execute(
            "UPDATE runs SET ended_at = ?, status = ?, result_json = ?, error = ? WHERE id = ?",
            (utc_now_iso(), status, json.dumps(result or {}, ensure_ascii=False), error, int(run_id)),
        )


def resolve_scoped_job_ids(
    conn: sqlite3.Connection,
    scope: dict[str, Any],
    *,
    settings: dict[str, Any],
    limit: int = 250,
) -> list[int]:
    """Return job IDs matching any dynamic user scope (multi-date, relative hours/days, companies, sources)."""
    tz_name = str((settings.get("freshness") or {}).get("timezone", "Europe/Berlin"))
    joins_sql, clauses, params = build_scope_filters(
        q=scope.get("q"),
        date_mode=str(scope.get("date_mode") or scope.get("dateMode") or "all"),
        relative_hours=scope.get("relative_hours") if scope.get("relative_hours") is not None else scope.get("relativeHours"),
        relative_days=scope.get("relative_days") if scope.get("relative_days") is not None else scope.get("relativeDays"),
        specific_dates=scope.get("specific_dates") or scope.get("specificDates"),
        date_from=scope.get("date_from") or scope.get("dateFrom"),
        date_to=scope.get("date_to") or scope.get("dateTo"),
        sources=scope.get("sources"),
        company_mode=str(scope.get("company_mode") or scope.get("companyMode") or "all_unmuted"),
        companies=scope.get("companies"),
        exclude_companies=scope.get("exclude_companies") or scope.get("excludeCompanies"),
        work_modes=scope.get("work_modes") or scope.get("workModes"),
        employment_types=scope.get("employment_types") or scope.get("employmentTypes"),
        triage_statuses=scope.get("triage_statuses") or scope.get("triageStatuses") or ["new", "shortlisted"],
        tiers=scope.get("tiers"),
        include_noise=bool(scope.get("include_noise", scope.get("includeNoise", False))),
        tz_name=tz_name,
    )
    where_sql = " AND ".join(clauses) if clauses else "1 = 1"
    rows = conn.execute(
        f"""
        SELECT j.id
          FROM jobs j
          {joins_sql}
         WHERE {where_sql}
         ORDER BY COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) DESC, j.id DESC
         LIMIT ?
        """,
        [*params, max(1, int(limit))],
    ).fetchall()
    return [int(r["id"]) for r in rows]


def execute_harvest(
    conn: sqlite3.Connection,
    *,
    settings: dict[str, Any] | None = None,
    source_ids: list[str] | None = None,
    trigger_src: str = "ui",
) -> dict[str, Any]:
    eff = settings or load_settings()
    run_id = _open_run(conn, "harvest", trigger_src, {"source_ids": source_ids or []})
    try:
        res = asyncio.run(run_async_harvest(conn, settings=eff, source_ids=source_ids, run_id=run_id))
        _close_run(conn, run_id, status="completed", result=res)
        return {"run_id": run_id, **res}
    except Exception as exc:
        _close_run(conn, run_id, status="failed", error=f"{type(exc).__name__}: {exc}")
        raise


def execute_scoped_evaluation(
    conn: sqlite3.Connection,
    *,
    scope: dict[str, Any] | None = None,
    job_ids: Sequence[int] | None = None,
    settings: dict[str, Any] | None = None,
    router: UniversalModelRouter | None = None,
    ai_cap: int = 25,
    trigger_src: str = "ui",
) -> dict[str, Any]:
    """Run tiered AI evaluation ONLY on the user's selected scope or explicit job IDs."""
    eff = settings or load_settings()
    active_router = router or UniversalModelRouter()
    run_id = _open_run(conn, "evaluate", trigger_src, scope or {"job_ids": list(job_ids or [])})
    try:
        target_ids = list(job_ids) if job_ids else resolve_scoped_job_ids(conn, scope or {}, settings=eff, limit=250)
        event_bus.publish("evaluate_started", {"target_jobs": len(target_ids)}, run_id=run_id, conn=conn)

        dg_res = run_optional_decision_gate(conn, target_ids, settings=eff, router=active_router, run_id=run_id)
        sc_res = score_and_rerank_jobs(conn, target_ids, settings=eff, router=active_router, run_id=run_id)
        # Only run Stage 5 deep eligibility on top-scored A/B jobs up to ai_cap!
        top_for_elig = [
            item["job_id"]
            for item in sc_res["results"]
            if item["tier"] in ("A", "B")
        ][: max(1, int(ai_cap))]
        elig_res = run_stage5_eligibility(
            conn, top_for_elig, settings=eff, router=active_router, limit=ai_cap, run_id=run_id
        )

        summary = {
            "run_id": run_id,
            "target_jobs": len(target_ids),
            "decision_gate": dg_res,
            "scoring": {"scored_count": sc_res["scored_count"], "tier_counts": sc_res["tier_counts"]},
            "eligibility": elig_res,
        }
        _close_run(conn, run_id, status="completed", result=summary)
        event_bus.publish("evaluate_completed", summary, run_id=run_id, conn=conn)
        return summary
    except Exception as exc:
        _close_run(conn, run_id, status="failed", error=f"{type(exc).__name__}: {exc}")
        raise


def execute_approve_and_draft(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    settings: dict[str, Any] | None = None,
    router: UniversalModelRouter | None = None,
    language_override: str | None = None,
    trigger_src: str = "ui",
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Approve-First -> On-Demand Cover Letter Drafting + Gate 1/2 + Atomic Export."""
    eff = settings or load_settings()
    active_router = router or UniversalModelRouter()
    row = conn.execute(
        """
        SELECT j.*, ev.tier, ev.calibrated_score, ev.eligibility_verdict
          FROM jobs j
          LEFT JOIN job_evaluations ev ON ev.job_id = j.id
         WHERE j.id = ?
        """,
        (int(job_id),),
    ).fetchone()
    if row is None:
        raise KeyError(f"Job id={job_id} not found")

    job = dict(row)
    now_iso = utc_now_iso()
    with conn:
        conn.execute(
            "UPDATE jobs SET triage_status = 'drafting', triage_updated_at = ? WHERE id = ?",
            (now_iso, int(job_id)),
        )

    run_id = _open_run(conn, "draft", trigger_src, {"job_id": int(job_id)})
    try:
        draft_res = draft_and_verify_cover_letter(
            conn, job, settings=eff, router=active_router, language_override=language_override, run_id=run_id
        )
        export_res = export_job_bundle(conn, job, draft_res, settings=eff, out_dir=out_dir)
        out = {"run_id": run_id, "draft": draft_res, "export": export_res}
        _close_run(conn, run_id, status="completed", result={"export": export_res, "passed": draft_res["passed"]})
        return out
    except Exception as exc:
        with conn:
            conn.execute("UPDATE jobs SET triage_status = 'approved', triage_updated_at = ? WHERE id = ?", (utc_now_iso(), int(job_id)))
        _close_run(conn, run_id, status="failed", error=f"{type(exc).__name__}: {exc}")
        raise


def execute_scoped_auto(
    conn: sqlite3.Connection,
    *,
    preset_id: int | None = None,
    settings: dict[str, Any] | None = None,
    router: UniversalModelRouter | None = None,
    trigger_src: str = "n8n_schedule",
) -> dict[str, Any]:
    """Run user-configured Scoped Auto preset (Harvest -> Scoped Eval -> optional Tier-A Auto-Draft)."""
    eff = settings or load_settings()
    if preset_id is not None:
        preset_row = conn.execute("SELECT * FROM scope_presets WHERE id = ?", (int(preset_id),)).fetchone()
    else:
        preset_row = conn.execute("SELECT * FROM scope_presets WHERE is_auto_default = 1 LIMIT 1").fetchone()

    if preset_row is not None:
        scope = json.loads(preset_row["scope_json"] or "{}")
        auto_draft = bool(preset_row["auto_draft"])
        auto_tiers = set(json.loads(preset_row["auto_draft_tiers_json"] or '["A"]'))
        ai_cap = int(preset_row["daily_ai_cap"] or 25)
        draft_cap = int(preset_row["daily_draft_cap"] or 5)
    else:
        sa = eff.get("scopedAuto") or {}
        scope = dict(sa.get("defaultScope") or {"dateMode": "relative_hours", "relativeHours": 24})
        auto_draft = bool(sa.get("autoDraftEnabled", False))
        auto_tiers = set(sa.get("autoDraftTiers") or ["A"])
        ai_cap = int(sa.get("dailyAiCap", 25))
        draft_cap = int(sa.get("dailyDraftCap", 5))

    harvest_res = execute_harvest(conn, settings=eff, trigger_src=trigger_src)
    eval_res = execute_scoped_evaluation(conn, scope=scope, settings=eff, router=router, ai_cap=ai_cap, trigger_src=trigger_src)

    drafted: list[dict[str, Any]] = []
    if auto_draft and draft_cap > 0:
        tier_ph = ", ".join("?" for _ in auto_tiers)
        cand_rows = conn.execute(
            f"""
            SELECT j.id
              FROM jobs j
              JOIN job_evaluations ev ON ev.job_id = j.id
              LEFT JOIN outputs o ON o.job_id = j.id AND o.kind = 'letter'
             WHERE j.closed_at IS NULL
               AND j.triage_status IN ('new', 'shortlisted')
               AND ev.tier IN ({tier_ph})
               AND ev.eligibility_verdict = 'ELIGIBLE'
               AND o.id IS NULL
             ORDER BY ev.calibrated_score DESC
             LIMIT ?
            """,
            [*sorted(auto_tiers), draft_cap],
        ).fetchall()
        for r in cand_rows:
            try:
                drafted.append(execute_approve_and_draft(conn, int(r["id"]), settings=eff, router=router, trigger_src=trigger_src))
            except Exception as exc:
                logger.warning("Scoped auto draft failed for job %s: %s", r["id"], exc)

    return {
        "harvest": harvest_res,
        "evaluation": eval_res,
        "auto_draft_enabled": auto_draft,
        "drafted_count": len(drafted),
    }


def execute_maintenance(conn: sqlite3.Connection, *, backup_path: Path | None = None) -> dict[str, Any]:
    """Prune stale vectors for closed/rejected jobs, checkpoint WAL, VACUUM, and write clean snapshot."""
    with conn:
        pruned_vecs = conn.execute(
            """
            DELETE FROM job_chunks
             WHERE job_id IN (
                SELECT id FROM jobs WHERE closed_at IS NOT NULL OR triage_status IN ('rejected', 'archived')
             )
            """
        ).rowcount
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    bkp = backup_ledger(conn, backup_path=backup_path)
    return {"ok": integrity == "ok", "integrity": integrity, "pruned_vectors": int(pruned_vecs or 0), "backup_path": str(bkp)}


def trigger_n8n_webhook(
    action: str,
    payload: dict[str, Any],
    *,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Optionally dispatch an orchestration event into n8n's authenticated Webhook endpoint."""
    eff = settings or load_settings()
    n8n_cfg = eff.get("n8n") or {}
    if not n8n_cfg.get("enabled", True):
        return {"dispatched": False, "reason": "n8n_disabled"}
    base_url = str(n8n_cfg.get("baseUrl") or "http://n8n:5678").rstrip("/")
    secret = get_secret("N8N_WEBHOOK_SECRET")
    url = f"{base_url}/webhook/jobpilot-orchestrator"
    headers = {"Content-Type": "application/json"}
    if secret:
        headers["X-JobPilot-Secret"] = secret
    try:
        with httpx.Client(timeout=httpx.Timeout(4.0)) as client:
            resp = client.post(url, headers=headers, json={"action": action, **payload})
            return {"dispatched": resp.status_code < 400, "status_code": resp.status_code, "url": url}
    except Exception as exc:
        return {"dispatched": False, "reason": str(exc), "url": url}
