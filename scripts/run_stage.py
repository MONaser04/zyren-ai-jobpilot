"""Unified CLI & n8n Task Runner (Path B) entrypoint for ŽYREN AI JobPilot v2.0."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core.config import load_settings
from backend.core.database import connect, init_schema
from backend.services.pipeline import (
    execute_approve_and_draft,
    execute_harvest,
    execute_maintenance,
    execute_scoped_auto,
    execute_scoped_evaluation,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ŽYREN AI JobPilot v2.0 n8n Task Runner CLI")
    parser.add_argument(
        "--action",
        required=True,
        choices=["harvest", "evaluate", "draft", "scoped_auto", "maintenance", "digest_summary"],
    )
    parser.add_argument("--payload-json", type=str, default="{}")
    parser.add_argument("--trigger", type=str, default="n8n")
    args = parser.parse_args(argv)

    payload = json.loads(args.payload_json or "{}")
    settings = load_settings()
    conn = connect()
    try:
        init_schema(conn, settings=settings)
        if args.action == "harvest":
            res = execute_harvest(conn, settings=settings, source_ids=payload.get("source_ids"), trigger_src=args.trigger)
        elif args.action == "evaluate":
            res = execute_scoped_evaluation(
                conn,
                scope=payload.get("scope") or {},
                job_ids=payload.get("job_ids"),
                settings=settings,
                ai_cap=int(payload.get("ai_cap", 25)),
                trigger_src=args.trigger,
            )
        elif args.action == "draft":
            res = execute_approve_and_draft(
                conn,
                int(payload["job_id"]),
                settings=settings,
                language_override=payload.get("language"),
                trigger_src=args.trigger,
            )
        elif args.action == "scoped_auto":
            res = execute_scoped_auto(
                conn,
                preset_id=payload.get("preset_id"),
                settings=settings,
                trigger_src=args.trigger,
            )
        elif args.action == "maintenance":
            res = execute_maintenance(conn)
        else:
            # digest_summary for optional Gmail daily digest workflow
            top_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT j.id, j.company, j.title, j.location, j.work_mode, j.posted_day, j.apply_url,
                           ev.tier, ev.calibrated_score, ev.eligibility_verdict
                      FROM jobs j
                      JOIN job_evaluations ev ON ev.job_id = j.id
                     WHERE j.closed_at IS NULL
                       AND j.triage_status IN ('new', 'shortlisted', 'ready')
                       AND ev.tier IN ('A', 'B')
                     ORDER BY ev.calibrated_score DESC
                     LIMIT 15
                    """
                ).fetchall()
            ]
            notif = settings.get("notifications") or {}
            res = {
                "digest_enabled": bool(notif.get("gmailDigestEnabled", False)),
                "recipient_email": str(notif.get("recipientEmail") or ""),
                "top_matches_count": len(top_rows),
                "top_matches": top_rows,
                "dashboard_url": "http://127.0.0.1:8080",
            }
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
