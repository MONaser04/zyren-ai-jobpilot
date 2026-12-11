"""SQLite WAL + FTS5 v2 database layer, dynamic scope queries, facets, and cross-platform locking."""

from __future__ import annotations

import contextlib
import email.utils
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final, Iterator, Sequence
from zoneinfo import ZoneInfo

from .config import resolve_backup_path, resolve_db_path

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS: Final[int] = 15000
DEFAULT_TIMEZONE: Final[str] = "Europe/Berlin"
DEFAULT_FRESHNESS_DAYS: Final[int] = 30

_DATE_ONLY_RE: Final[re.Pattern[str]] = re.compile(r"^(\d{4}-\d{2}-\d{2})$")
_NUMERIC_RE: Final[re.Pattern[str]] = re.compile(r"^-?\d+(?:\.\d+)?$")
_FTS_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9ÄÖÜäöüß+#]{2,}")

SCHEMA_V2_SQL: Final[str] = """
CREATE TABLE IF NOT EXISTS jobs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    apply_url_key       TEXT NOT NULL UNIQUE,
    apply_url           TEXT NOT NULL,
    title_key           TEXT NOT NULL,
    company             TEXT NOT NULL,
    company_norm        TEXT NOT NULL,
    title               TEXT NOT NULL,
    description         TEXT NOT NULL,
    skills              TEXT NOT NULL DEFAULT '',
    location            TEXT NOT NULL DEFAULT '',
    country             TEXT NOT NULL DEFAULT '',
    work_mode           TEXT NOT NULL DEFAULT 'unknown',
    employment_type     TEXT NOT NULL DEFAULT 'unspecified',
    seniority           TEXT NOT NULL DEFAULT 'unspecified',
    language            TEXT NOT NULL DEFAULT 'unknown',
    salary_text         TEXT NOT NULL DEFAULT '',
    track_tags_json     TEXT NOT NULL DEFAULT '[]',
    noise_flags_json    TEXT NOT NULL DEFAULT '[]',
    priority_hint       INTEGER NOT NULL DEFAULT 3,
    posted_at           TEXT,
    posted_day          TEXT,
    first_seen_at       TEXT NOT NULL,
    closed_at           TEXT,
    origin              TEXT NOT NULL,
    source_id           TEXT NOT NULL DEFAULT '',
    liveness_status     INTEGER,
    liveness_checked_at TEXT,
    valid_through       TEXT,
    triage_status       TEXT NOT NULL DEFAULT 'new',
    triage_updated_at   TEXT,
    user_notes          TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_jobs_title_key ON jobs(title_key);
CREATE INDEX IF NOT EXISTS idx_jobs_closed_at ON jobs(closed_at);
CREATE INDEX IF NOT EXISTS idx_jobs_posted_day ON jobs(posted_day DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_company_norm ON jobs(company_norm);
CREATE INDEX IF NOT EXISTS idx_jobs_source_id ON jobs(source_id);
CREATE INDEX IF NOT EXISTS idx_jobs_triage_status ON jobs(triage_status);
CREATE INDEX IF NOT EXISTS idx_jobs_work_mode ON jobs(work_mode);

CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(
    title,
    company,
    location,
    skills,
    description,
    content='jobs',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS jobs_fts_ai AFTER INSERT ON jobs BEGIN
    INSERT INTO jobs_fts(rowid, title, company, location, skills, description)
    VALUES (new.id, new.title, new.company, new.location, new.skills, new.description);
END;

CREATE TRIGGER IF NOT EXISTS jobs_fts_ad AFTER DELETE ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company, location, skills, description)
    VALUES ('delete', old.id, old.title, old.company, old.location, old.skills, old.description);
END;

CREATE TRIGGER IF NOT EXISTS jobs_fts_au AFTER UPDATE OF title, company, location, skills, description ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company, location, skills, description)
    VALUES ('delete', old.id, old.title, old.company, old.location, old.skills, old.description);
    INSERT INTO jobs_fts(rowid, title, company, location, skills, description)
    VALUES (new.id, new.title, new.company, new.location, new.skills, new.description);
END;

CREATE TABLE IF NOT EXISTS job_listings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source_id     TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    listing_url   TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    closed_at     TEXT,
    UNIQUE(source_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_job_listings_job_id ON job_listings(job_id);
CREATE INDEX IF NOT EXISTS idx_job_listings_source ON job_listings(source_id);

CREATE TABLE IF NOT EXISTS job_chunks (
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    idx         INTEGER NOT NULL CHECK (idx >= 0),
    text        TEXT NOT NULL,
    vec         BLOB,
    embed_model TEXT,
    dimensions  INTEGER,
    token_est   INTEGER,
    PRIMARY KEY (job_id, idx)
);

CREATE TABLE IF NOT EXISTS company_rules (
    company_norm TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('neutral', 'watchlist', 'muted')) DEFAULT 'neutral',
    reason       TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_evaluations (
    job_id               INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    decision_verdict     TEXT,
    decision_confidence  REAL,
    decision_quote       TEXT,
    decision_meta_json   TEXT,
    decision_fp          TEXT,
    decision_at          TEXT,
    bm25_score           REAL,
    cosine_score         REAL,
    rerank_logit         REAL,
    calibrated_score     REAL,
    tier                 TEXT,
    rank_fp              TEXT,
    ranked_at            TEXT,
    eligibility_verdict  TEXT CHECK (eligibility_verdict IS NULL OR eligibility_verdict IN ('ELIGIBLE', 'INELIGIBLE', 'UNCLEAR')),
    eligibility_quote    TEXT,
    eligibility_reason   TEXT,
    requirements_json    TEXT,
    eligibility_fp       TEXT,
    eligibility_at       TEXT,
    analyzer_model       TEXT,
    same_family_degraded INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_job_eval_tier ON job_evaluations(tier, calibrated_score DESC);
CREATE INDEX IF NOT EXISTS idx_job_eval_elig ON job_evaluations(eligibility_verdict);

CREATE TABLE IF NOT EXISTS facts (
    id           TEXT PRIMARY KEY,
    text         TEXT NOT NULL,
    confirmed    INTEGER NOT NULL DEFAULT 1 CHECK (confirmed IN (0, 1)),
    source       TEXT NOT NULL DEFAULT '',
    category     TEXT NOT NULL DEFAULT 'general',
    role_id      TEXT,
    content_hash TEXT,
    updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_facts_confirmed ON facts(confirmed);

CREATE TABLE IF NOT EXISTS facts_meta (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    facts_version    INTEGER NOT NULL DEFAULT 0,
    facts_blob_hash  TEXT NOT NULL DEFAULT '',
    cv_filename      TEXT NOT NULL DEFAULT '',
    cv_sha256        TEXT NOT NULL DEFAULT '',
    embed_model      TEXT,
    embed_dimensions INTEGER,
    embed_vec        BLOB,
    updated_at       TEXT
);

CREATE TABLE IF NOT EXISTS profile_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_role    TEXT NOT NULL CHECK (doc_role IN ('primary_cv', 'supplemental_doc', 'link')),
    title       TEXT NOT NULL,
    filename    TEXT NOT NULL DEFAULT '',
    mime_type   TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL DEFAULT '',
    sha256      TEXT NOT NULL DEFAULT '',
    text_excerpt TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outputs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'letter',
    language    TEXT NOT NULL DEFAULT 'en',
    path        TEXT NOT NULL DEFAULT '',
    pdf_path    TEXT NOT NULL DEFAULT '',
    included    INTEGER NOT NULL DEFAULT 0 CHECK (included IN (0, 1)),
    body        TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'drafting',
    reviewed_at TEXT,
    approved_at TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE(job_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_outputs_status ON outputs(status);

CREATE TABLE IF NOT EXISTS output_facts (
    output_id          INTEGER NOT NULL REFERENCES outputs(id) ON DELETE CASCADE,
    fact_id            TEXT NOT NULL,
    fact_text_snapshot TEXT NOT NULL,
    PRIMARY KEY (output_id, fact_id)
);

CREATE TABLE IF NOT EXISTS sources (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    type         TEXT NOT NULL,
    company      TEXT NOT NULL DEFAULT '',
    url          TEXT NOT NULL,
    config_json  TEXT NOT NULL DEFAULT '{}',
    enabled      INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    is_discovered INTEGER NOT NULL DEFAULT 0 CHECK (is_discovered IN (0, 1)),
    last_polled_at TEXT,
    last_status  TEXT NOT NULL DEFAULT '',
    last_count   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cdx_discovered_companies (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provider      TEXT NOT NULL,
    slug          TEXT NOT NULL,
    company_name  TEXT NOT NULL,
    board_url     TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('discovered', 'added', 'ignored')) DEFAULT 'discovered',
    discovered_at TEXT NOT NULL,
    UNIQUE(provider, slug)
);

CREATE TABLE IF NOT EXISTS scope_presets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL UNIQUE,
    description     TEXT NOT NULL DEFAULT '',
    is_auto_default INTEGER NOT NULL DEFAULT 0 CHECK (is_auto_default IN (0, 1)),
    scope_json      TEXT NOT NULL DEFAULT '{}',
    auto_draft      INTEGER NOT NULL DEFAULT 0 CHECK (auto_draft IN (0, 1)),
    auto_draft_tiers_json TEXT NOT NULL DEFAULT '["A"]',
    daily_ai_cap    INTEGER NOT NULL DEFAULT 25,
    daily_draft_cap INTEGER NOT NULL DEFAULT 5,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    run_type    TEXT NOT NULL,
    trigger_src TEXT NOT NULL DEFAULT 'ui',
    status      TEXT NOT NULL DEFAULT 'running',
    scope_json  TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);

CREATE TABLE IF NOT EXISTS run_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    event_type   TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events(run_id, id);

CREATE TABLE IF NOT EXISTS api_rate_state (
    provider_id     TEXT PRIMARY KEY,
    next_allowed_at REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS daily_spend (
    utc_date        TEXT PRIMARY KEY,
    spend_usd       REAL NOT NULL DEFAULT 0.0,
    llm_calls       INTEGER NOT NULL DEFAULT 0,
    retrieval_calls INTEGER NOT NULL DEFAULT 0,
    decision_calls  INTEGER NOT NULL DEFAULT 0,
    ai_passes       INTEGER NOT NULL DEFAULT 0,
    drafts_created  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS source_state (
    source_id      TEXT PRIMARY KEY,
    daily_date     TEXT NOT NULL DEFAULT '',
    daily_requests INTEGER NOT NULL DEFAULT 0,
    discovered_at  TEXT,
    payload_json   TEXT NOT NULL DEFAULT ''
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(db_path: Path | str | None = None, *, require_wal: bool = False) -> sqlite3.Connection:
    """Open a durable SQLite WAL connection (safe across Linux Docker and Windows local host)."""
    target = Path(db_path) if db_path is not None else resolve_db_path()
    is_mem = str(target) == ":memory:"
    if not is_mem:
        target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=BUSY_TIMEOUT_MS / 1000.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys=ON")
    if not is_mem:
        mode = str(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
        if require_wal and mode != "wal":
            conn.close()
            raise RuntimeError(f"Expected WAL mode, got {mode!r}")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-4000")
        conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def init_schema(conn: sqlite3.Connection, *, settings: dict[str, Any] | None = None) -> None:
    """Initialize all v2 tables, FTS5 indexes, triggers, and default seeds idempotently."""
    conn.executescript(SCHEMA_V2_SQL)
    now_iso = utc_now_iso()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO facts_meta (id, facts_version, facts_blob_hash, updated_at) VALUES (1, 0, '', ?)",
            (now_iso,),
        )
        # Seed default scope presets if empty
        preset_cnt = int(conn.execute("SELECT COUNT(*) FROM scope_presets").fetchone()[0])
        if preset_cnt == 0:
            default_presets = [
                (
                    "Last 24 Hours (Fresh Daily)",
                    "Focus strictly on jobs posted within the last 24 hours from unmuted companies.",
                    1,
                    json.dumps({
                        "date_mode": "relative_hours",
                        "relative_hours": 24,
                        "company_mode": "all_unmuted",
                        "include_noise": False,
                    }),
                    0,
                    '["A"]',
                    25,
                    5,
                    now_iso,
                ),
                (
                    "Last 3 Days (Weekend Catch-up)",
                    "Review postings from the last 72 hours across all enabled sources.",
                    0,
                    json.dumps({
                        "date_mode": "relative_days",
                        "relative_days": 3,
                        "company_mode": "all_unmuted",
                        "include_noise": False,
                    }),
                    0,
                    '["A"]',
                    40,
                    8,
                    now_iso,
                ),
                (
                    "Watchlist Companies Only (7 Days)",
                    "Prioritize your favorite watchlisted companies from the past week.",
                    0,
                    json.dumps({
                        "date_mode": "relative_days",
                        "relative_days": 7,
                        "company_mode": "watchlist_only",
                        "include_noise": False,
                    }),
                    0,
                    '["A", "B"]',
                    30,
                    10,
                    now_iso,
                ),
            ]
            conn.executemany(
                """
                INSERT INTO scope_presets (
                    name, description, is_auto_default, scope_json,
                    auto_draft, auto_draft_tiers_json, daily_ai_cap, daily_draft_cap, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                default_presets,
            )

        # Seed default sources from settings.json if sources table is empty
        if settings and int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]) == 0:
            for board in settings.get("boards") or []:
                bid = str(board.get("id") or "").strip()
                url = str(board.get("url") or "").strip()
                if not bid or not url:
                    continue
                extra = {
                    k: v
                    for k, v in board.items()
                    if k not in ("id", "name", "type", "company", "url", "enabled")
                }
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sources (
                        id, name, type, company, url, config_json, enabled, is_discovered, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        bid,
                        str(board.get("name") or board.get("company") or bid),
                        str(board.get("type") or "jsonld").lower(),
                        str(board.get("company") or ""),
                        url,
                        json.dumps(extra, ensure_ascii=False),
                        1 if board.get("enabled", True) else 0,
                        now_iso,
                    ),
                )


def normalize_posted_at(
    raw_value: Any,
    *,
    tz_name: str = DEFAULT_TIMEZONE,
) -> tuple[str | None, str | None]:
    """Normalize publication timestamp/date into (ISO-8601 in tz_name, YYYY-MM-DD)."""
    if raw_value is None or isinstance(raw_value, bool):
        return None, None
    target_tz = ZoneInfo(tz_name)

    if isinstance(raw_value, (int, float)):
        epoch = float(raw_value)
        if epoch > 1e12:
            epoch /= 1000.0
        if epoch <= 0:
            return None, None
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone(target_tz)
        return dt.isoformat(), dt.date().isoformat()

    raw_str = str(raw_value).strip()
    if not raw_str:
        return None, None

    m_date = _DATE_ONLY_RE.match(raw_str)
    if m_date:
        day = m_date.group(1)
        return f"{day}T00:00:00+00:00", day

    if _NUMERIC_RE.match(raw_str):
        try:
            epoch = float(raw_str)
            if epoch > 1e12:
                epoch /= 1000.0
            if epoch > 0:
                dt = datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone(target_tz)
                return dt.isoformat(), dt.date().isoformat()
        except (OSError, OverflowError, ValueError):
            pass

    iso = raw_str
    if iso.endswith(" UTC"):
        iso = iso[:-4].strip() + "+00:00"
    elif iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"

    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(raw_str)
        except (TypeError, ValueError):
            dt = None

    if dt is None:
        prefix = raw_str[:10]
        if _DATE_ONLY_RE.match(prefix):
            return raw_str, prefix
        return raw_str, None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local_dt = dt.astimezone(target_tz)
    return local_dt.isoformat(), local_dt.date().isoformat()


def rolling_cutoff_day(
    now: datetime | str | None = None,
    *,
    max_age_days: int = DEFAULT_FRESHNESS_DAYS,
    tz_name: str = DEFAULT_TIMEZONE,
) -> str:
    """Compute inclusive oldest allowed YYYY-MM-DD in tz_name."""
    target_tz = ZoneInfo(tz_name)
    if isinstance(now, datetime):
        ref = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    elif isinstance(now, str) and now.strip():
        iso = now.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(iso)
        ref = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    else:
        ref = datetime.now(timezone.utc)
    return (ref.astimezone(target_tz).date() - timedelta(days=max_age_days)).isoformat()


def build_fts_query(raw_query: str) -> str:
    """Convert free-text user search into a safe SQLite FTS5 prefix MATCH expression."""
    tokens = _FTS_TOKEN_RE.findall(raw_query or "")
    if not tokens:
        return ""
    safe_terms = [f'"{t.replace(chr(34), "")}"*' for t in tokens[:12]]
    return " AND ".join(safe_terms)


def build_scope_filters(
    *,
    q: str | None = None,
    date_mode: str = "all",
    relative_hours: int | None = None,
    relative_days: int | None = None,
    specific_dates: Sequence[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sources: Sequence[str] | None = None,
    company_mode: str = "all_unmuted",
    companies: Sequence[str] | None = None,
    exclude_companies: Sequence[str] | None = None,
    work_modes: Sequence[str] | None = None,
    employment_types: Sequence[str] | None = None,
    triage_statuses: Sequence[str] | None = None,
    tiers: Sequence[str] | None = None,
    eligibility_verdicts: Sequence[str] | None = None,
    include_noise: bool = True,
    include_closed: bool = False,
    tz_name: str = DEFAULT_TIMEZONE,
) -> tuple[str, list[str], list[Any]]:
    """Build parameterized SQL JOIN + WHERE clauses for dynamic multi-date/company/source triage."""
    joins: list[str] = [
        "LEFT JOIN job_evaluations ev ON ev.job_id = j.id",
        "LEFT JOIN company_rules cr ON cr.company_norm = j.company_norm",
        "LEFT JOIN outputs o ON o.job_id = j.id AND o.kind = 'letter'",
    ]
    clauses: list[str] = []
    params: list[Any] = []

    if not include_closed:
        clauses.append("j.closed_at IS NULL")

    if not include_noise:
        clauses.append("(j.noise_flags_json = '[]' OR j.noise_flags_json IS NULL)")

    # FTS5 full-text search
    fts_expr = build_fts_query(q or "")
    if fts_expr:
        joins.insert(0, "JOIN jobs_fts ON jobs_fts.rowid = j.id")
        clauses.append("jobs_fts MATCH ?")
        params.append(fts_expr)

    # Dynamic Date Filtering: relative_hours, relative_days, specific_dates, date_range, or all
    target_tz = ZoneInfo(tz_name)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(target_tz)

    norm_dmode = (date_mode or "all").strip().lower()
    if norm_dmode == "relative_hours" and relative_hours and int(relative_hours) > 0:
        cutoff_dt = now_utc - timedelta(hours=int(relative_hours))
        cutoff_iso = cutoff_dt.isoformat()
        cutoff_day = cutoff_dt.astimezone(target_tz).date().isoformat()
        clauses.append(
            "((j.posted_at IS NOT NULL AND j.posted_at >= ?) OR "
            "(j.posted_at IS NULL AND j.posted_day >= ?) OR "
            "(j.posted_day IS NULL AND j.first_seen_at >= ?))"
        )
        params.extend([cutoff_iso, cutoff_day, cutoff_iso])
    elif norm_dmode == "relative_days" and relative_days and int(relative_days) > 0:
        cutoff_day = (now_local.date() - timedelta(days=int(relative_days) - 1)).isoformat()
        clauses.append("COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) >= ?")
        params.append(cutoff_day)
    elif norm_dmode == "specific_dates" and specific_dates:
        clean_days = [d.strip() for d in specific_dates if _DATE_ONLY_RE.match(str(d).strip())]
        if clean_days:
            ph = ", ".join("?" for _ in clean_days)
            clauses.append(f"COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) IN ({ph})")
            params.extend(clean_days)
    elif norm_dmode in ("date_range", "range"):
        if date_from and _DATE_ONLY_RE.match(date_from.strip()):
            clauses.append("COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) >= ?")
            params.append(date_from.strip())
        if date_to and _DATE_ONLY_RE.match(date_to.strip()):
            clauses.append("COALESCE(j.posted_day, substr(j.first_seen_at, 1, 10)) <= ?")
            params.append(date_to.strip())

    # Source / Site filtering
    clean_sources = [str(s).strip() for s in (sources or []) if str(s).strip()]
    if clean_sources:
        ph = ", ".join("?" for _ in clean_sources)
        clauses.append(
            f"(j.source_id IN ({ph}) OR j.origin IN ({ph}) OR EXISTS ("
            f"SELECT 1 FROM job_listings jl WHERE jl.job_id = j.id AND jl.source_id IN ({ph})))"
        )
        params.extend(clean_sources * 3)

    # Company mode + explicit include/exclude
    norm_cmode = (company_mode or "all_unmuted").strip().lower()
    if norm_cmode == "all_unmuted":
        clauses.append("COALESCE(cr.status, 'neutral') != 'muted'")
    elif norm_cmode == "watchlist_only":
        clauses.append("cr.status = 'watchlist'")

    clean_inc_cos = [str(c).strip().lower() for c in (companies or []) if str(c).strip()]
    if clean_inc_cos:
        ph = ", ".join("?" for _ in clean_inc_cos)
        clauses.append(f"j.company_norm IN ({ph})")
        params.extend(clean_inc_cos)

    clean_exc_cos = [str(c).strip().lower() for c in (exclude_companies or []) if str(c).strip()]
    if clean_exc_cos:
        ph = ", ".join("?" for _ in clean_exc_cos)
        clauses.append(f"j.company_norm NOT IN ({ph})")
        params.extend(clean_exc_cos)

    # Work mode, employment type, triage status, tier, eligibility
    clean_wm = [str(x).strip().lower() for x in (work_modes or []) if str(x).strip()]
    if clean_wm:
        ph = ", ".join("?" for _ in clean_wm)
        clauses.append(f"j.work_mode IN ({ph})")
        params.extend(clean_wm)

    clean_emp = [str(x).strip().lower() for x in (employment_types or []) if str(x).strip()]
    if clean_emp:
        ph = ", ".join("?" for _ in clean_emp)
        clauses.append(f"LOWER(j.employment_type) IN ({ph})")
        params.extend(clean_emp)

    clean_triage = [str(x).strip().lower() for x in (triage_statuses or []) if str(x).strip()]
    if clean_triage:
        ph = ", ".join("?" for _ in clean_triage)
        clauses.append(f"j.triage_status IN ({ph})")
        params.extend(clean_triage)

    clean_tiers = [str(x).strip().upper() for x in (tiers or []) if str(x).strip()]
    if clean_tiers:
        if "UNRANKED" in clean_tiers:
            other = [t for t in clean_tiers if t != "UNRANKED"]
            if other:
                ph = ", ".join("?" for _ in other)
                clauses.append(f"(ev.tier IS NULL OR ev.tier IN ({ph}))")
                params.extend(other)
            else:
                clauses.append("ev.tier IS NULL")
        else:
            ph = ", ".join("?" for _ in clean_tiers)
            clauses.append(f"ev.tier IN ({ph})")
            params.extend(clean_tiers)

    clean_elig = [str(x).strip().upper() for x in (eligibility_verdicts or []) if str(x).strip()]
    if clean_elig:
        ph = ", ".join("?" for _ in clean_elig)
        clauses.append(f"ev.eligibility_verdict IN ({ph})")
        params.extend(clean_elig)

    where_sql = " AND ".join(clauses) if clauses else "1 = 1"
    return "\n".join(joins), clauses, params


def backup_ledger(conn: sqlite3.Connection, backup_path: Path | None = None) -> Path:
    """Atomically snapshot the SQLite database using online backup API."""
    target = Path(backup_path) if backup_path is not None else resolve_backup_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        dst = sqlite3.connect(str(tmp_path))
        try:
            conn.backup(dst)
            dst.commit()
        finally:
            dst.close()
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


@contextlib.contextmanager
def cross_platform_file_lock(lock_path: Path, *, wait_seconds: float = 5.0) -> Iterator[None]:
    """Cross-platform advisory file lock (fcntl on POSIX, msvcrt on Windows)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+b")
    locked = False
    deadline = time.monotonic() + max(0.0, wait_seconds)
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except (BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Another pipeline process holds lock {lock_path}")
                time.sleep(0.2)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()
