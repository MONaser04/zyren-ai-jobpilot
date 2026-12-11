"""Jobs Inbox (FTS5 + Multi-Date + Company + Source Facets), Companies, Sources, Discovery & Applications API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core.config import load_settings
from backend.core.database import build_scope_filters, connect, init_schema, utc_now_iso
from backend.core.textnorm import normalize_company_name, normalize_text
from backend.services.cover_letter import validate_gate1
from backend.services.exporter import cleanup_rejected_bundle, export_job_bundle
from backend.services.harvesters import discover_cdx_companies
from backend.services.pipeline import execute_approve_and_draft, trigger_n8n_webhook
from backend.services.scoring import load_confirmed_facts

router = APIRouter(prefix="/api", tags=["jobs"])


def _get_conn():
    settings = load_settings()
    conn = connect()
    init_schema(conn, settings=settings)
    return conn, settings


def _parse_csv_param(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [p.strip() for p in raw.split(",") if p.strip()]


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    conn, settings = _get_conn()
    try:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_jobs,
                COALESCE(SUM(CASE WHEN closed_at IS NULL THEN 1 ELSE 0 END), 0) AS open_jobs,
                COALESCE(SUM(CASE WHEN closed_at IS NULL AND triage_status = 'new' THEN 1 ELSE 0 END), 0) AS inbox_new,
                COALESCE(SUM(CASE WHEN closed_at IS NULL AND triage_status = 'shortlisted' THEN 1 ELSE 0 END), 0) AS shortlisted,
                COALESCE(SUM(CASE WHEN closed_at IS NULL AND triage_status IN ('approved', 'drafting', 'ready') THEN 1 ELSE 0 END), 0) AS active_apps,
                COALESCE(SUM(CASE WHEN triage_status = 'applied' THEN 1 ELSE 0 END), 0) AS applied,
                COUNT(DISTINCT CASE WHEN closed_at IS NULL THEN company_norm END) AS active_companies
              FROM jobs
            """
        ).fetchone()
        tiers = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN ev.tier = 'A' THEN 1 ELSE 0 END), 0) AS tier_a,
                COALESCE(SUM(CASE WHEN ev.tier = 'B' THEN 1 ELSE 0 END), 0) AS tier_b,
                COALESCE(SUM(CASE WHEN ev.tier = 'C' THEN 1 ELSE 0 END), 0) AS tier_c,
                COALESCE(SUM(CASE WHEN ev.eligibility_verdict = 'ELIGIBLE' THEN 1 ELSE 0 END), 0) AS eligible,
                COALESCE(SUM(CASE WHEN ev.eligibility_verdict = 'UNCLEAR' THEN 1 ELSE 0 END), 0) AS unclear
              FROM job_evaluations ev
              JOIN jobs j ON j.id = ev.job_id
             WHERE j.closed_at IS NULL
            """
        ).fetchone()
        today = utc_now_iso()[:10]
        spend = conn.execute("SELECT * FROM daily_spend WHERE utc_date = ?", (today,)).fetchone()
        facts_cnt = int(conn.execute("SELECT COUNT(*) FROM facts WHERE confirmed = 1").fetchone()[0])
        sources_enabled = int(conn.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1").fetchone()[0])
        recent_runs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, started_at, ended_at, run_type, trigger_src, status, error FROM runs ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
        # Jobs posted in last 24h
        joins_24, clauses_24, params_24 = build_scope_filters(date_mode="relative_hours", relative_hours=24)
        fresh_24h = int(
            conn.execute(
                f"SELECT COUNT(*) FROM jobs j {joins_24} WHERE {' AND '.join(clauses_24)}",
                params_24,
            ).fetchone()[0]
        )

        return {
            "onboarding_completed": bool((settings.get("onboarding") or {}).get("completed", False)) and facts_cnt > 0,
            "confirmed_facts": facts_cnt,
            "sources_enabled": sources_enabled,
            "fresh_24h": fresh_24h,
            "totals": dict(totals) if totals else {},
            "tiers": dict(tiers) if tiers else {},
            "today_spend": dict(spend) if spend else {"utc_date": today, "llm_calls": 0, "retrieval_calls": 0, "ai_passes": 0, "drafts_created": 0},
            "recent_runs": recent_runs,
        }
    finally:
        conn.close()


@router.get("/jobs")
def list_jobs(
    q: str | None = None,
    date_mode: str = "all",
    relative_hours: int | None = None,
    relative_days: int | None = None,
    specific_dates: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sources: str | None = None,
    company_mode: str = "all_unmuted",
    companies: str | None = None,
    exclude_companies: str | None = None,
    work_modes: str | None = None,
    employment_types: str | None = None,
    triage_statuses: str | None = None,
    tiers: str | None = None,
    eligibility_verdicts: str | None = None,
    include_noise: bool = True,
    sort: str = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=5, le=100),
) -> dict[str, Any]:
    conn, settings = _get_conn()
    try:
        tz_name = str((settings.get("freshness") or {}).get("timezone", "Europe/Berlin"))
        joins_sql, clauses, params = build_scope_filters(
            q=q,
            date_mode=date_mode,
            relative_hours=relative_hours,
            relative_days=relative_days,
            specific_dates=_parse_csv_param(specific_dates),
            date_from=date_from,
            date_to=date_to,
            sources=_parse_csv_param(sources),
            company_mode=company_mode,
            companies=_parse_csv_param(companies),
            exclude_companies=_parse_csv_param(exclude_companies),
            work_modes=_parse_csv_param(work_modes),
            employment_types=_parse_csv_param(employment_types),
            triage_statuses=_parse_csv_param(triage_statuses),
            tiers=_parse_csv_param(tiers),
            eligibility_verdicts=_parse_csv_param(eligibility_verdicts),
            include_noise=include_noise,
            tz_name=tz_name,
        )
        where_sql = " AND ".join(clauses) if clauses else "1 = 1"

        order_map = {
            "newest": "COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) DESC, COALESCE(ev.calibrated_score, -1) DESC, j.id DESC",
            "score": "COALESCE(ev.calibrated_score, -1) DESC, COALESCE(j.posted_day, '') DESC, j.id DESC",
            "company": "j.company ASC, COALESCE(j.posted_day, '') DESC",
        }
        order_sql = order_map.get(sort, order_map["newest"])

        total = int(
            conn.execute(f"SELECT COUNT(*) FROM jobs j {joins_sql} WHERE {where_sql}", params).fetchone()[0]
        )
        offset = (page - 1) * page_size
        rows = conn.execute(
            f"""
            SELECT j.id, j.company, j.company_norm, j.title, j.location, j.country,
                   j.work_mode, j.employment_type, j.seniority, j.language, j.salary_text,
                   j.track_tags_json, j.noise_flags_json, j.posted_at, j.posted_day,
                   j.first_seen_at, j.origin, j.source_id, j.apply_url, j.triage_status,
                   substr(j.description, 1, 320) AS snippet,
                   COALESCE(cr.status, 'neutral') AS company_status,
                   ev.calibrated_score, ev.tier, ev.eligibility_verdict, ev.eligibility_reason,
                   ev.decision_verdict,
                   o.status AS output_status, o.path AS docx_path, o.pdf_path
              FROM jobs j
              {joins_sql}
             WHERE {where_sql}
             ORDER BY {order_sql}
             LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

        items = []
        for r in rows:
            d = dict(r)
            d["track_tags"] = json.loads(d.pop("track_tags_json") or "[]")
            d["noise_flags"] = json.loads(d.pop("noise_flags_json") or "[]")
            items.append(d)

        # Compute fast live facets over open jobs for interactive calendar / companies / sources sidebars
        date_facets = [
            {"date": str(r["day"]), "count": int(r["c"])}
            for r in conn.execute(
                """
                SELECT COALESCE(posted_day, substr(first_seen_at, 1, 10)) AS day, COUNT(*) AS c
                  FROM jobs
                 WHERE closed_at IS NULL
                 GROUP BY day
                 ORDER BY day DESC
                 LIMIT 45
                """
            ).fetchall()
            if r["day"]
        ]
        company_facets = [
            {
                "company_norm": str(r["company_norm"]),
                "company": str(r["company"]),
                "count": int(r["c"]),
                "status": str(r["status"]),
            }
            for r in conn.execute(
                """
                SELECT j.company_norm, MIN(j.company) AS company, COUNT(*) AS c,
                       COALESCE(cr.status, 'neutral') AS status
                  FROM jobs j
                  LEFT JOIN company_rules cr ON cr.company_norm = j.company_norm
                 WHERE j.closed_at IS NULL
                 GROUP BY j.company_norm
                 ORDER BY CASE COALESCE(cr.status, 'neutral') WHEN 'watchlist' THEN 0 WHEN 'neutral' THEN 1 ELSE 2 END,
                          c DESC
                 LIMIT 80
                """
            ).fetchall()
        ]
        source_facets = [
            {"source_id": str(r["sid"]), "origin": str(r["origin"]), "count": int(r["c"])}
            for r in conn.execute(
                """
                SELECT COALESCE(NULLIF(source_id, ''), origin) AS sid, origin, COUNT(*) AS c
                  FROM jobs
                 WHERE closed_at IS NULL
                 GROUP BY sid
                 ORDER BY c DESC
                """
            ).fetchall()
        ]

        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": items,
            "facets": {
                "dates": date_facets,
                "companies": company_facets,
                "sources": source_facets,
            },
        }
    finally:
        conn.close()


@router.get("/jobs/{job_id}")
def get_job_detail(job_id: int) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        row = conn.execute(
            """
            SELECT j.*, COALESCE(cr.status, 'neutral') AS company_status,
                   ev.calibrated_score, ev.tier, ev.bm25_score, ev.cosine_score, ev.rerank_logit,
                   ev.decision_verdict, ev.decision_quote,
                   ev.eligibility_verdict, ev.eligibility_quote, ev.eligibility_reason, ev.requirements_json,
                   ev.analyzer_model, ev.same_family_degraded,
                   o.status AS output_status, o.path AS docx_path, o.pdf_path, o.body AS output_body, o.language AS output_language
              FROM jobs j
              LEFT JOIN company_rules cr ON cr.company_norm = j.company_norm
              LEFT JOIN job_evaluations ev ON ev.job_id = j.id
              LEFT JOIN outputs o ON o.job_id = j.id AND o.kind = 'letter'
             WHERE j.id = ?
            """,
            (int(job_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        d = dict(row)
        d["track_tags"] = json.loads(d.pop("track_tags_json") or "[]")
        d["noise_flags"] = json.loads(d.pop("noise_flags_json") or "[]")
        d["requirements"] = json.loads(d.pop("requirements_json") or "[]")
        d["output"] = json.loads(d.pop("output_body") or "null") if d.get("output_body") else None
        listings = [
            dict(r)
            for r in conn.execute(
                "SELECT source_id, listing_url, first_seen_at, last_seen_at FROM job_listings WHERE job_id = ?",
                (int(job_id),),
            ).fetchall()
        ]
        d["listings"] = listings
        return d
    finally:
        conn.close()


class TriageAction(BaseModel):
    status: str = Field(..., pattern="^(new|shortlisted|approved|applied|rejected|archived)$")
    notes: str | None = None


@router.post("/jobs/{job_id}/triage")
def update_job_triage(job_id: int, body: TriageAction) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT id FROM jobs WHERE id = ?", (int(job_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        cleaned_disk = False
        if body.status == "rejected":
            cleaned_disk = cleanup_rejected_bundle(conn, job_id)
        now_iso = utc_now_iso()
        with conn:
            if body.notes is not None:
                conn.execute(
                    "UPDATE jobs SET triage_status = ?, triage_updated_at = ?, user_notes = ? WHERE id = ?",
                    (body.status, now_iso, body.notes, int(job_id)),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET triage_status = ?, triage_updated_at = ? WHERE id = ?",
                    (body.status, now_iso, int(job_id)),
                )
        return {"ok": True, "job_id": job_id, "triage_status": body.status, "cleaned_bundle": cleaned_disk}
    finally:
        conn.close()


class BulkTriageBody(BaseModel):
    job_ids: list[int]
    status: str = Field(..., pattern="^(new|shortlisted|approved|applied|rejected|archived)$")


@router.post("/jobs/bulk-triage")
def bulk_triage(body: BulkTriageBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        now_iso = utc_now_iso()
        for jid in body.job_ids:
            if body.status == "rejected":
                cleanup_rejected_bundle(conn, jid)
        if body.job_ids:
            ph = ", ".join("?" for _ in body.job_ids)
            with conn:
                conn.execute(
                    f"UPDATE jobs SET triage_status = ?, triage_updated_at = ? WHERE id IN ({ph})",
                    [body.status, now_iso, *[int(x) for x in body.job_ids]],
                )
        return {"ok": True, "updated": len(body.job_ids), "status": body.status}
    finally:
        conn.close()


class DraftRequest(BaseModel):
    language: str | None = None
    via_n8n: bool = False


@router.post("/jobs/{job_id}/draft")
def approve_and_draft(job_id: int, body: DraftRequest, bg: BackgroundTasks) -> dict[str, Any]:
    """Approve-First -> On-Demand Cover Letter Generation (via n8n webhook or instant background worker)."""
    conn, settings = _get_conn()
    try:
        row = conn.execute("SELECT id, title, company FROM jobs WHERE id = ?", (int(job_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        with conn:
            conn.execute(
                "UPDATE jobs SET triage_status = 'drafting', triage_updated_at = ? WHERE id = ?",
                (utc_now_iso(), int(job_id)),
            )
    finally:
        conn.close()

    if body.via_n8n:
        hook = trigger_n8n_webhook("draft", {"job_id": job_id, "language": body.language}, settings=settings)
        if hook.get("dispatched"):
            return {"ok": True, "job_id": job_id, "dispatched_via": "n8n", "status": "drafting"}

    def _run_bg() -> None:
        c, st = _get_conn()
        try:
            execute_approve_and_draft(c, job_id, settings=st, language_override=body.language, trigger_src="ui")
        finally:
            c.close()

    bg.add_task(_run_bg)
    return {"ok": True, "job_id": job_id, "dispatched_via": "worker", "status": "drafting"}


@router.get("/applications")
def list_applications() -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT j.id AS job_id, j.company, j.title, j.location, j.work_mode, j.apply_url,
                   j.triage_status, j.posted_day, j.source_id,
                   ev.tier, ev.calibrated_score, ev.eligibility_verdict,
                   o.status AS output_status, o.language, o.path AS docx_path, o.pdf_path,
                   o.body AS output_body, o.updated_at AS output_updated_at
              FROM jobs j
              LEFT JOIN job_evaluations ev ON ev.job_id = j.id
              LEFT JOIN outputs o ON o.job_id = j.id AND o.kind = 'letter'
             WHERE j.triage_status IN ('shortlisted', 'approved', 'drafting', 'ready', 'applied')
                OR o.id IS NOT NULL
             ORDER BY COALESCE(o.updated_at, j.triage_updated_at, j.first_seen_at) DESC
            """
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["output"] = json.loads(d.pop("output_body") or "null") if d.get("output_body") else None
            items.append(d)
        return {"items": items}
    finally:
        conn.close()


class SlotUpdateBody(BaseModel):
    language: str = "en"
    slots: dict[str, str]


@router.put("/applications/{job_id}/slots")
def update_application_slots(job_id: int, body: SlotUpdateBody) -> dict[str, Any]:
    """Allow user to edit Cover Letter text inline in UI, re-verify Gate 1, and re-render DOCX/PDF."""
    conn, settings = _get_conn()
    try:
        row = conn.execute(
            """
            SELECT j.*, ev.tier, o.body AS existing_body
              FROM jobs j
              LEFT JOIN job_evaluations ev ON ev.job_id = j.id
              LEFT JOIN outputs o ON o.job_id = j.id AND o.kind = 'letter'
             WHERE j.id = ?
            """,
            (int(job_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        existing = json.loads(row["existing_body"] or "{}") if row["existing_body"] else {}
        _, facts_list = load_confirmed_facts(conn)
        facts_by_id = {str(f["id"]): f for f in facts_list}
        gate1 = validate_gate1(
            {
                "language": body.language,
                "salary_requested": bool(existing.get("salary_requested", False)),
                "slots": body.slots,
            },
            facts_by_id=facts_by_id,
        )
        merged_draft = {
            **existing,
            "job_id": job_id,
            "language": body.language,
            "slots": body.slots,
            "gate1": gate1,
            "passed": bool(gate1["passed"]),
            "edited_by_user": True,
        }
        exp = export_job_bundle(conn, dict(row), merged_draft, settings=settings)
        return {"ok": True, "gate1": gate1, "export": exp}
    finally:
        conn.close()


@router.get("/applications/{job_id}/download/{fmt}")
def download_application_file(job_id: int, fmt: str):
    if fmt not in ("docx", "pdf"):
        raise HTTPException(status_code=400, detail="Format must be docx or pdf")
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT path, pdf_path FROM outputs WHERE job_id = ? AND kind = 'letter'", (int(job_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="No cover letter exported for this job")
        target = Path(str(row["path"] if fmt == "docx" else row["pdf_path"]))
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"{fmt.upper()} file not available")
        media = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return FileResponse(str(target), media_type=media, filename=target.name)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Companies Directory (Include / Watchlist / Mute)
# ---------------------------------------------------------------------------

@router.get("/companies")
def list_companies(q: str | None = None, status: str | None = None) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        clauses = ["j.closed_at IS NULL"]
        params: list[Any] = []
        if q:
            clauses.append("LOWER(j.company) LIKE ?")
            params.append(f"%{q.strip().lower()}%")
        if status in ("neutral", "watchlist", "muted"):
            clauses.append("COALESCE(cr.status, 'neutral') = ?")
            params.append(status)

        rows = conn.execute(
            f"""
            SELECT j.company_norm, MIN(j.company) AS company,
                   COUNT(*) AS total_jobs,
                   MAX(COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10))) AS latest_day,
                   GROUP_CONCAT(DISTINCT j.origin) AS origins,
                   COALESCE(cr.status, 'neutral') AS status,
                   COALESCE(cr.reason, '') AS reason
              FROM jobs j
              LEFT JOIN company_rules cr ON cr.company_norm = j.company_norm
             WHERE {' AND '.join(clauses)}
             GROUP BY j.company_norm
             ORDER BY CASE COALESCE(cr.status, 'neutral') WHEN 'watchlist' THEN 0 WHEN 'neutral' THEN 1 ELSE 2 END,
                      total_jobs DESC
             LIMIT 200
            """,
            params,
        ).fetchall()
        return {"items": [dict(r) for r in rows]}
    finally:
        conn.close()


class CompanyRuleBody(BaseModel):
    display_name: str = ""
    status: str = Field(..., pattern="^(neutral|watchlist|muted)$")
    reason: str = ""


@router.put("/companies/{company_norm}")
def set_company_rule(company_norm: str, body: CompanyRuleBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        norm = normalize_company_name(company_norm)
        now_iso = utc_now_iso()
        with conn:
            conn.execute(
                """
                INSERT INTO company_rules (company_norm, display_name, status, reason, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(company_norm) DO UPDATE SET
                    display_name = CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE company_rules.display_name END,
                    status = excluded.status,
                    reason = excluded.reason,
                    updated_at = excluded.updated_at
                """,
                (norm, body.display_name or company_norm, body.status, body.reason, now_iso),
            )
        return {"ok": True, "company_norm": norm, "status": body.status}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sources CRUD + Isolated CDX Company Discovery
# ---------------------------------------------------------------------------

@router.get("/sources")
def list_sources() -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        rows = conn.execute("SELECT * FROM sources ORDER BY enabled DESC, name ASC").fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["config"] = json.loads(d.pop("config_json") or "{}")
            d["enabled"] = bool(d["enabled"])
            items.append(d)
        return {"items": items}
    finally:
        conn.close()


class SourceCreateBody(BaseModel):
    id: str = ""
    name: str
    type: str
    company: str = ""
    url: str
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


@router.post("/sources")
def create_source(body: SourceCreateBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        sid = body.id.strip() or f"{body.type.lower()}-{normalize_company_name(body.name or body.company).replace(' ', '-')}"
        now_iso = utc_now_iso()
        with conn:
            conn.execute(
                """
                INSERT INTO sources (id, name, type, company, url, config_json, enabled, is_discovered, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name, type = excluded.type, company = excluded.company,
                    url = excluded.url, config_json = excluded.config_json, enabled = excluded.enabled
                """,
                (sid, body.name, body.type.lower(), body.company, body.url, json.dumps(body.config), 1 if body.enabled else 0, now_iso),
            )
        return {"ok": True, "id": sid}
    finally:
        conn.close()


class SourcePatchBody(BaseModel):
    enabled: bool | None = None
    name: str | None = None
    url: str | None = None
    config: dict[str, Any] | None = None


@router.patch("/sources/{source_id}")
def patch_source(source_id: str, body: SourcePatchBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Source not found")
        with conn:
            conn.execute(
                "UPDATE sources SET enabled = ?, name = ?, url = ?, config_json = ? WHERE id = ?",
                (
                    (1 if body.enabled else 0) if body.enabled is not None else row["enabled"],
                    body.name if body.name is not None else row["name"],
                    body.url if body.url is not None else row["url"],
                    json.dumps(body.config) if body.config is not None else row["config_json"],
                    source_id,
                ),
            )
        return {"ok": True, "id": source_id}
    finally:
        conn.close()


@router.delete("/sources/{source_id}")
def delete_source(source_id: str) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        return {"ok": True, "id": source_id}
    finally:
        conn.close()


@router.get("/discovery")
def list_discovered_companies(status: str = "discovered") -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM cdx_discovered_companies WHERE status = ? ORDER BY discovered_at DESC LIMIT 120",
            (status,),
        ).fetchall()
        return {"items": [dict(r) for r in rows]}
    finally:
        conn.close()


class DiscoveryRunBody(BaseModel):
    providers: list[str] = Field(default_factory=lambda: ["personio", "greenhouse", "ashby", "lever"])
    keyword: str = ""


@router.post("/discovery/run")
def run_discovery(body: DiscoveryRunBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        res = asyncio.run(discover_cdx_companies(conn, providers=body.providers, keyword_filter=body.keyword))
        return {"ok": True, **res}
    finally:
        conn.close()


class DiscoveryActionBody(BaseModel):
    action: str = Field(..., pattern="^(add|ignore)$")


@router.post("/discovery/{disc_id}/action")
def act_on_discovered_company(disc_id: int, body: DiscoveryActionBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT * FROM cdx_discovered_companies WHERE id = ?", (int(disc_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovery item not found")
        now_iso = utc_now_iso()
        with conn:
            if body.action == "add":
                sid = f"cdx-{row['provider']}-{row['slug']}"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sources (id, name, type, company, url, config_json, enabled, is_discovered, created_at)
                    VALUES (?, ?, ?, ?, ?, '{}', 1, 1, ?)
                    """,
                    (sid, f"{row['company_name']} ({row['provider'].title()})", row["provider"], row["company_name"], row["board_url"], now_iso),
                )
                conn.execute("UPDATE cdx_discovered_companies SET status = 'added' WHERE id = ?", (int(disc_id),))
            else:
                conn.execute("UPDATE cdx_discovered_companies SET status = 'ignored' WHERE id = ?", (int(disc_id),))
        return {"ok": True, "id": disc_id, "action": body.action}
    finally:
        conn.close()
