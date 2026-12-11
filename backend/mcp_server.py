"""Lightweight stdio MCP Server exposing ŽYREN AI JobPilot to Antigravity, OpenCode & Claude."""

from __future__ import annotations

import json
import sys
from typing import Any

from backend.core.config import load_settings
from backend.core.database import build_scope_filters, connect, init_schema
from backend.core.textnorm import normalize_company_name
from backend.services.pipeline import (
    execute_approve_and_draft,
    execute_harvest,
    execute_scoped_evaluation,
)


def _open():
    settings = load_settings()
    conn = connect()
    init_schema(conn, settings=settings)
    return conn, settings


def tool_search_jobs(args: dict[str, Any]) -> dict[str, Any]:
    conn, settings = _open()
    try:
        tz = str((settings.get("freshness") or {}).get("timezone", "Europe/Berlin"))
        joins, clauses, params = build_scope_filters(
            q=args.get("query"),
            date_mode=str(args.get("date_mode") or "all"),
            relative_hours=args.get("relative_hours"),
            relative_days=args.get("relative_days"),
            specific_dates=args.get("specific_dates"),
            sources=args.get("sources"),
            companies=args.get("companies"),
            work_modes=args.get("work_modes"),
            tiers=args.get("tiers"),
            tz_name=tz,
        )
        limit = min(50, max(1, int(args.get("limit", 15))))
        rows = conn.execute(
            f"""
            SELECT j.id, j.company, j.title, j.location, j.work_mode, j.posted_day, j.source_id,
                   j.triage_status, j.apply_url, ev.calibrated_score, ev.tier, ev.eligibility_verdict
              FROM jobs j
              {joins}
             WHERE {' AND '.join(clauses) if clauses else '1=1'}
             ORDER BY COALESCE(ev.calibrated_score, -1) DESC, COALESCE(j.posted_day, '') DESC
             LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return {"count": len(rows), "jobs": [dict(r) for r in rows]}
    finally:
        conn.close()


def tool_mute_or_watchlist_company(args: dict[str, Any]) -> dict[str, Any]:
    conn, _ = _open()
    try:
        comp = str(args.get("company") or "")
        status = str(args.get("status") or "muted")
        norm = normalize_company_name(comp)
        with conn:
            conn.execute(
                """
                INSERT INTO company_rules (company_norm, display_name, status, reason, updated_at)
                VALUES (?, ?, ?, 'mcp', datetime('now'))
                ON CONFLICT(company_norm) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at
                """,
                (norm, comp, status),
            )
        return {"ok": True, "company_norm": norm, "status": status}
    finally:
        conn.close()


def tool_trigger_harvest(args: dict[str, Any]) -> dict[str, Any]:
    conn, settings = _open()
    try:
        return execute_harvest(conn, settings=settings, source_ids=args.get("source_ids"), trigger_src="mcp")
    finally:
        conn.close()


def tool_evaluate_scope(args: dict[str, Any]) -> dict[str, Any]:
    conn, settings = _open()
    try:
        return execute_scoped_evaluation(
            conn,
            scope=args.get("scope") or {},
            job_ids=args.get("job_ids"),
            settings=settings,
            ai_cap=int(args.get("ai_cap", 15)),
            trigger_src="mcp",
        )
    finally:
        conn.close()


def tool_approve_and_draft(args: dict[str, Any]) -> dict[str, Any]:
    conn, settings = _open()
    try:
        return execute_approve_and_draft(
            conn,
            int(args["job_id"]),
            settings=settings,
            language_override=args.get("language"),
            trigger_src="mcp",
        )
    finally:
        conn.close()


TOOLS = {
    "jobpilot_search_jobs": {
        "description": "Search and filter harvested jobs by query (FTS5), relative hours/days, specific calendar dates, companies, sources, work mode, and tier.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "date_mode": {"type": "string", "enum": ["all", "relative_hours", "relative_days", "specific_dates"]},
                "relative_hours": {"type": "integer"},
                "relative_days": {"type": "integer"},
                "specific_dates": {"type": "array", "items": {"type": "string"}},
                "sources": {"type": "array", "items": {"type": "string"}},
                "companies": {"type": "array", "items": {"type": "string"}},
                "work_modes": {"type": "array", "items": {"type": "string"}},
                "tiers": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer"},
            },
        },
        "handler": tool_search_jobs,
    },
    "jobpilot_company_rule": {
        "description": "Set a company's rule to watchlist, muted, or neutral.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "company": {"type": "string"},
                "status": {"type": "string", "enum": ["watchlist", "muted", "neutral"]},
            },
            "required": ["company", "status"],
        },
        "handler": tool_mute_or_watchlist_company,
    },
    "jobpilot_harvest": {
        "description": "Concurrently harvest fresh jobs from all enabled (or selected) ATS & job board sources.",
        "inputSchema": {
            "type": "object",
            "properties": {"source_ids": {"type": "array", "items": {"type": "string"}}},
        },
        "handler": tool_trigger_harvest,
    },
    "jobpilot_evaluate_scope": {
        "description": "Run AI scoring and Stage 5 eligibility audit strictly on a scoped set of jobs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "object"},
                "job_ids": {"type": "array", "items": {"type": "integer"}},
                "ai_cap": {"type": "integer"},
            },
        },
        "handler": tool_evaluate_scope,
    },
    "jobpilot_approve_and_draft": {
        "description": "Approve a job and generate a verified 1-page DIN A4 cover letter bundle on demand.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "integer"},
                "language": {"type": "string", "enum": ["en", "de"]},
            },
            "required": ["job_id"],
        },
        "handler": tool_approve_and_draft,
    },
}


def run_stdio_server() -> None:
    """Minimal JSON-RPC 2.0 MCP stdio loop (zero extra dependencies)."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "zyren-ai-jobpilot-mcp", "version": "2.0.0"},
                },
            }
        elif method == "tools/list":
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {"name": k, "description": v["description"], "inputSchema": v["inputSchema"]}
                        for k, v in TOOLS.items()
                    ]
                },
            }
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            spec = TOOLS.get(tname)
            if not spec:
                resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool {tname}"}}
            else:
                try:
                    data = spec["handler"](targs)
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}]},
                    }
                except Exception as exc:
                    resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
        elif req_id is None:
            continue
        else:
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}

        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
