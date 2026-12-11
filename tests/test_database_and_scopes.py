"""Tests for SQLite WAL + FTS5, Dynamic Multi-Date/Company/Source Scopes, and Atomic Backup."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.core.database import (
    backup_ledger,
    build_scope_filters,
    connect,
    init_schema,
    utc_now_iso,
)
from backend.core.textnorm import normalize_company_name


def _seed_sample_jobs(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    rows = [
        ("Acme GmbH", "Python Backend Engineer", "Berlin, Germany", "remote", "full_time", "2026-12-10", "2026-12-10T09:00:00Z", "arbeitsagentur", "arbeitsagentur-de", "Python FastAPI SQLite distributed systems", "[]"),
        ("Beta AG", "Clinical Nurse Specialist", "Munich, Germany", "onsite", "full_time", "2026-12-09", "2026-12-09T11:00:00Z", "arbeitnow", "arbeitnow-eu", "Patient care oncology hospital Munich", "[]"),
        ("Gamma Inc.", "Frontend React Engineer", "Remote", "remote", "full_time", "2026-12-08", "2026-12-08T15:00:00Z", "remoteok", "remoteok", "React TypeScript Tailwind Vite SPA", "[]"),
        ("SpamCo Ltd", "Unpaid Commission Sales", "Remote", "remote", "full_time", "2026-12-10", "2026-12-10T10:00:00Z", "remoteok", "remoteok", "Commission only unpaid role", '["talent_pool_or_unsolicited"]'),
    ]
    with conn:
        for idx, (comp, title, loc, wm, emp, pday, pat, origin, sid, desc, nflags) in enumerate(rows, start=1):
            conn.execute(
                """
                INSERT INTO jobs (
                    apply_url_key, apply_url, title_key, company, company_norm, title, location,
                    work_mode, employment_type, posted_at, posted_day, first_seen_at,
                    origin, source_id, description, noise_flags_json, triage_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new')
                """,
                (
                    f"https://example.com/j/{idx}", f"https://example.com/j/{idx}", f"tk-{idx}",
                    comp, normalize_company_name(comp), title, loc, wm, emp,
                    pat, pday, pat, origin, sid, desc, nflags,
                ),
            )
        conn.execute(
            "INSERT INTO company_rules (company_norm, display_name, status, updated_at) VALUES (?, ?, 'watchlist', ?)",
            (normalize_company_name("Acme GmbH"), "Acme GmbH", now),
        )
        conn.execute(
            "INSERT INTO company_rules (company_norm, display_name, status, updated_at) VALUES (?, ?, 'muted', ?)",
            (normalize_company_name("SpamCo Ltd"), "SpamCo Ltd", now),
        )


def test_fts5_and_dynamic_scope_filtering(tmp_path: Path):
    db_file = tmp_path / "test.sqlite"
    conn = connect(db_file)
    init_schema(conn)
    _seed_sample_jobs(conn)

    try:
        # 1. Default all_unmuted excludes SpamCo Ltd
        joins, clauses, params = build_scope_filters(company_mode="all_unmuted")
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert {r["company"] for r in rows} == {"Acme GmbH", "Beta AG", "Gamma Inc."}

        # 2. Multi-date specific calendar filter (Dec 9 + Dec 10)
        joins, clauses, params = build_scope_filters(
            date_mode="specific_dates",
            specific_dates=["2026-12-09", "2026-12-10"],
            company_mode="all_unmuted",
        )
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert {r["company"] for r in rows} == {"Acme GmbH", "Beta AG"}

        # 3. Date range filter
        joins, clauses, params = build_scope_filters(
            date_mode="range", date_from="2026-12-08", date_to="2026-12-09", company_mode="all"
        )
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert {r["company"] for r in rows} == {"Beta AG", "Gamma Inc."}

        # 4. Watchlist-only company mode
        joins, clauses, params = build_scope_filters(company_mode="watchlist_only")
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert [r["company"] for r in rows] == ["Acme GmbH"]

        # 5. Source filter
        joins, clauses, params = build_scope_filters(sources=["arbeitnow-eu"], company_mode="all")
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert [r["company"] for r in rows] == ["Beta AG"]

        # 6. FTS5 instant full-text search
        joins, clauses, params = build_scope_filters(q="FastAPI", company_mode="all")
        rows = conn.execute(f"SELECT j.company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert [r["company"] for r in rows] == ["Acme GmbH"]

        # 7. Hide flagged noise non-destructively
        joins, clauses, params = build_scope_filters(company_mode="all", include_noise=False)
        rows = conn.execute(f"SELECT company FROM jobs j {joins} WHERE {' AND '.join(clauses)}", params).fetchall()
        assert "SpamCo Ltd" not in {r["company"] for r in rows}

        # 8. Atomic online backup works cleanly
        backup_file = backup_ledger(conn, tmp_path / "backups" / "snap.sqlite")
        assert backup_file.is_file() and backup_file.stat().st_size > 0
    finally:
        conn.close()
