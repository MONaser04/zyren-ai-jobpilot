# ŽYREN AI JobPilot (`zyren-ai-jobpilot`) — Master v2.0 Upgrade & Rebuild Plan

**Status:** Approved & In Execution (Dec 2026)  
**Target Repository Name:** `zyren-ai-jobpilot` (renamed from `zyren-jobpilot`)  
**Architecture Paradigm:** Event-Driven Hybrid (`n8n 2.45.0` Durable Orchestration + Lightweight `FastAPI` Control Plane + `SQLite WAL + FTS5` + `React/TypeScript/Tailwind` Bilingual Command Center + `MCP Server`)

---

## 1. Executive Audit Summary (Why v1.x Was Rebuilt from the Ground Up)

Forensic inspection of the v1.x codebase and live 139.8 MB SQLite ledger (`13,681` jobs across `3,871` companies) uncovered eight critical structural and algorithmic defects:

| # | Defect | Concrete Evidence in v1.x | v2.0 Architectural Fix |
|---|---|---|---|
| **A1** | **Draft-Before-Approve Token Waste** | `57` rejected vs. `15` approved outputs (~79% of Stage 6 LLM calls wasted drafting & critiquing letters before user approval). Declining also left orphaned folders in `out/`. | **Approve-First -> On-Demand Drafting:** Zero drafting tokens spent before explicit human approval (or user-configured `Scoped Auto` Tier-A cap). Reject automatically removes any draft artifacts. |
| **A2** | **Stage 0 Hard Filter Bypass (`sanity_only`)** | Enabling `decisionGate` silently disabled free Stage 0 regex pre-filters (`stage0` dropped only 1.3% while `gemini-decision-1` made `13,278` API calls over 1–8 hour runs). | **Non-Destructive Tagging + Tiered Funnel:** Fast local tagging classifies every job in milliseconds (`contract`, `work_mode`, `seniority`, `location`, `track`, `noise_flags`) without dropping data; AI runs only on user-selected/scoped clean pools. |
| **A3** | **Monolithic Push Pipeline (Zero Triage Control)** | No ability to filter by specific calendar dates, multi-day sets, companies (include/exclude), or sources before AI evaluation. | **Decoupled 4-Phase Workspace:** Instant FTS5 Job Inbox & Triage with multi-date calendar picker, relative hour/day windows, company directory (Watchlist/Mute), source toggles, and saved Scope Presets. |
| **A4** | **Slow Synchronous Ingest & Blind CDX Crawl** | Sequential `for board in boards:` loop across 38 sources (3–6 min) + Common Crawl CDX injecting 25 irrelevant random companies per run. | **`asyncio` + `httpx.AsyncClient` Harvester** with per-host semaphores (10–25s total), official **Bundesagentur für Arbeit (`Arbeitsagentur`)** German API, optional guest-only `JobSpy` plugin, and isolated **Company Discovery (CDX)** tab. |
| **A5** | **Slow Pure-Python BM25/Cosine & Relative Tiering Trap** | Pure-Python loops over 4096-dim vectors; batch-relative min-max normalization gave Tier A to the worst job in small/weak batches; `10,546` rows polluted with `tier='P0'`. | **SQLite FTS5 (`bm25()`) + Vector Hybrid Search** (<10ms instant search) + **Calibrated Absolute/Hybrid Tiering** + clean state columns separating `triage_status`, `decision_verdict`, `rank_tier`, and `eligibility_verdict`. |
| **A6** | **Confirmed Logic Bugs** | `posting_requests_salary` vs `salary_requested` mismatch in `check_letter.py`; hardcoded 30d freshness in `export_bundle.py`; early `ranked_at` write in `score_jobs.py`; Stage 6 accepting `decision:` rows without Stage 5 audit; missing `decision` node in `daily_job_pipeline.json`; Linux-only `fcntl` lock. | All bugs eliminated at the root with strict typed Pydantic models, unified SQLite schema v2, cross-platform locks, and 100% unit/integration test coverage. |
| **A7** | **Hardcoded Provider Lock-In & External Agent Setup** | Users had to edit JSON/YAML manually or rely on an external coding agent to configure profile/keywords/facts from their CV. | **Universal BYO-Provider & Per-Stage Model Router** (NVIDIA NIM, OpenAI/Compatible, Google Gemini, Anthropic Claude, Ollama/Local) + **Self-Contained CV Onboarding Wizard** (strict `.pdf`/`.docx` primary CV upload + optional docs/links -> auto Career Vault & search profile). |
| **A8** | **Cluttered Read-Only Webhook HTML Dashboard** | 1,997-line f-string HTML served via n8n webhook; dense walls of numbers, poor navigation, unusable for non-technical job seekers. | **World-Class 2026 SPA (`React + TypeScript + Tailwind`)** served by FastAPI: Dark (black-and-gold) / Light theme, **Bilingual EN (LTR) + AR (RTL)** toggle, **Simple Mode** (for everyone of any age/field) & **Advanced Mode** (for power users), live SSE progress. |

---

## 2. Target System Architecture (Event-Driven Hybrid + n8n 2.45.0)

```mermaid
flowchart TB
    subgraph UI["Command Center SPA (React + TypeScript + Tailwind)"]
        ONB["Onboarding & CV Wizard<br/>(Strict PDF/DOCX + Links)"]
        INBOX["Job Inbox & Triage<br/>(Multi-Date • Companies • Sources • FTS5)"]
        APPS["Applications & Cover Letters<br/>(Approve-First • Live SSE • DOCX/PDF)"]
        CFG["Settings & BYO Providers<br/>(Simple / Advanced • EN/AR • Dark/Light)"]
    end

    subgraph API["FastAPI Control Plane (job-agent-app • ~60MB RAM)"]
        REST["REST API + SSE Event Stream"]
        FTS["SQLite WAL + FTS5 + Hybrid Engine"]
        MCP["MCP Server (jobpilot-mcp)"]
        ROUTER["Universal BYO Model Router<br/>(NIM • OpenAI • Gemini • Claude • Ollama)"]
    end

    subgraph N8N["n8n 2.45.0 Durable Orchestration (Path B)"]
        SCHED["Durable Scheduler<br/>(Scoped Auto Presets)"]
        HOOKS["Authenticated Webhooks<br/>(Ingest • Scoped Eval • Approve->Draft)"]
        NOTIF["Optional Notifications<br/>(Gmail Daily Digest • Remote Approval • Telegram Template)"]
        RUN["n8n Python Task Runners<br/>(Sandboxed Execution)"]
    end

    subgraph SOURCES["Job Sources (Async Harvester)"]
        ATS["Direct ATS APIs<br/>(Greenhouse • Lever • Ashby • Personio • SmartRecruiters • Workable • Recruitee)"]
        DE["German & Remote Boards<br/>(Bundesagentur für Arbeit • Arbeitnow • Himalayas • Remotive • WWR • etc.)"]
        OPT["Optional Plugins<br/>(CDX Company Discovery Tab • Guest-Only JobSpy)"]
    end

    UI <-->|"Sub-10ms REST + SSE"| REST
    REST <--> FTS
    REST <-->|"Trigger Event Workflows"| HOOKS
    SCHED --> RUN
    HOOKS --> RUN
    RUN <--> FTS
    RUN --> SOURCES
    RUN --> ROUTER
    HOOKS --> NOTIF
    MCP <--> FTS
```

### Why This Architecture Excels (Both Technically & as an Engineering Showcase)
- **`n8n 2.45.0` shines where it belongs:** Durable scheduling of user-defined **Scope Presets**, visible webhook-triggered multi-stage workflows, error handling, weekly DB maintenance, and optional Gmail/Telegram out-of-home digests/approvals — keeping Path B external Task Runners security intact.
- **`FastAPI` + React SPA delivers instant 2026 UX:** Sub-10ms FTS5 queries, multi-date/company/source faceting, live SSE progress bars, CV upload & Career Vault editing, and BYO-provider configuration — using ~60 MB RAM with zero n8n execution spam.
- **Memory-Optimized Docker Compose:** Total memory tuned tightly (`n8n`: 1.2 GB, `runners`: 1.2 GB, `app`: 512 MB) while preserving the Linux named volume `jobpilot_sqlite` for crash-proof SQLite WAL durability.

---

## 3. Clean Modern Repository Structure

```text
zyren-ai-jobpilot/
├── UPGRADE_PLAN_V2.md              # This living master architectural & upgrade plan
├── PLAN.md                         # Concise architecture contract (synced with v2.0)
├── README.md                       # Showcase-grade visual README with live UI screenshots
├── .env.example                    # Clean multi-provider env template (zero secrets)
├── .gitignore                      # Excludes .env, personal CV/facts/profile.local.json, DBs, out/
├── docker-compose.yml              # 3 lean services: n8n + task-runners + app (FastAPI + SPA)
├── Dockerfile.app                  # Multi-stage build: Node (Vite SPA) -> Python 3.13 Slim (FastAPI)
├── Dockerfile.runners              # n8n 2.45.0 Python Task Runner with v2.0 deps
├── n8n-task-runners.json           # Runner allowlist config
├── assets/                         # README screenshots & brand artwork (tracked)
├── config/
│   ├── settings.json               # 100% generic domain-agnostic defaults (GitHub-safe)
│   ├── providers.yaml              # Default provider registry & per-stage role routing
│   └── profile.local.json          # (gitignored) User's auto-generated / customized local config
├── template/
│   ├── cover_letter_template.docx  # Clean DIN A4 Word template with {{slots}}
│   ├── cover-letter.template.md    # Locked 9-section bilingual layout contract (DE/EN)
│   └── cover-letter.rules.md       # Anti-hallucination & style rules
├── backend/
│   ├── __init__.py
│   ├── main.py                     # FastAPI app, SPA static mount, SSE event bus, healthz
│   ├── mcp_server.py               # Lightweight MCP server (stdio / HTTP) for AI assistants
│   ├── core/
│   │   ├── config.py               # Merged settings + profile.local.json + providers.yaml manager
│   │   ├── database.py             # SQLite WAL v2 schema, FTS5 virtual table + triggers, locks
│   │   ├── providers.py            # Universal BYO Model Router (NIM/OpenAI/Gemini/Claude/Ollama)
│   │   ├── ratelimit.py            # DB-backed + async per-host & per-provider limiters
│   │   ├── textnorm.py             # Normalization, PII scrubbing, slugging
│   │   └── events.py               # In-process + DB-backed live progress SSE publisher
│   ├── services/
│   │   ├── cv_onboarding.py        # Strict PDF/DOCX CV parser, links/docs enricher, Career Vault + auto-profile
│   │   ├── harvesters.py           # Async httpx harvesters (ATS, Arbeitsagentur, Boards, CDX, optional JobSpy)
│   │   ├── tagger.py               # Non-destructive fast deterministic classifier (contract/remote/seniority/track)
│   │   ├── scoring.py              # SQLite FTS5 BM25 + vector hybrid RRF + calibrated absolute/hybrid tiering
│   │   ├── eligibility.py          # Optional Decision Gate + Stage 5 deep facts.json verifier + negation guard
│   │   ├── cover_letter.py         # Approve-First drafter + Gate 1 (fixed salary bug) + Gate 2 cross-family critic
│   │   ├── exporter.py             # Atomic DOCX + optional PDF export, job.txt, gaps.md, auto-clean on reject
│   │   ├── pipeline.py             # Unified Scoped Pipeline engine (Ingest / Evaluate / Approve->Draft / Maintenance)
│   │   └── n8n_bridge.py           # Authenticated webhook trigger & status bridge to n8n
│   └── routers/
│       ├── onboarding.py           # /api/onboarding (CV PDF/DOCX upload, supplemental docs/links, auto-profile)
│       ├── jobs.py                 # /api/jobs (FTS5 search, multi-date, company, source, tag facets, triage actions)
│       ├── companies.py            # /api/companies (directory, watchlist, mute/blocklist, CDX discovery)
│       ├── sources.py              # /api/sources (CRUD job boards, toggle, test/preflight, pull now)
│       ├── applications.py         # /api/applications (Approve->Draft, live SSE, preview/edit, download DOCX/PDF)
│       ├── presets.py              # /api/presets (Scope Presets + Scoped Auto schedule rules)
│       ├── pipeline.py             # /api/pipeline (trigger via n8n or direct, SSE stream, run history)
│       └── settings.py             # /api/settings (Simple/Advanced settings, BYO Providers, per-stage model picker)
├── frontend/                       # React 19 + TypeScript + Vite + Tailwind CSS v4 SPA
│   ├── package.json
│   ├── vite.config.ts
│   ├── index.html
│   └── src/
│       ├── i18n/                   # Full EN (LTR) + AR (RTL) translations with instant direction switch
│       ├── components/             # Clean minimalist UI kit (Calendar multi-date picker, Command Palette, Cards)
│       └── pages/
│           ├── OnboardingWizard.tsx
│           ├── OverviewPage.tsx
│           ├── JobInboxPage.tsx
│           ├── ApplicationsPage.tsx
│           ├── SourcesCompaniesPage.tsx
│           ├── CareerVaultPage.tsx
│           └── SettingsProvidersPage.tsx
├── scripts/                        # Thin CLI shims for n8n Task Runners & backwards-compatible CLI
│   ├── run_stage.py                # Unified n8n Task Runner entrypoint calling backend.services.pipeline
│   └── maintenance.py              # Weekly WAL checkpoint, vector prune, VACUUM & backup
├── workflows/
│   ├── 01_scheduled_scoped_auto.json    # Durable n8n Schedule -> Fetch + Scoped Auto Eval + Optional Digest
│   ├── 02_on_demand_orchestrator.json   # Webhook-triggered Ingest / Scoped Eval / Approve->Draft pipeline
│   ├── 03_optional_gmail_hitl.json      # Optional Gmail Daily Digest & Remote Per-Job Approval workflow
│   └── 04_weekly_maintenance.json       # Weekly SQLite VACUUM, stale vector cleanup & backup snapshot
├── data/
│   ├── facts.example.json          # Generic synthetic example schema
│   └── backup/.gitkeep
├── out/.gitkeep
└── tests/                          # Comprehensive automated test suite (100% network-free & deterministic)
```

---

## 4. Database Schema v2 (`SQLite WAL + FTS5`)

Core upgrades over v1.x:
- **`jobs` table (enriched metadata):** `id`, `apply_url_key` UNIQUE, `apply_url`, `title_key`, `company`, `company_norm`, `title`, `description`, `skills`, `location`, `country`, `work_mode` (`remote`/`hybrid`/`onsite`/`unknown`), `employment_type`, `seniority`, `language`, `salary_text`, `track_tags_json`, `noise_flags_json`, `posted_at`, `posted_day`, `first_seen_at`, `closed_at`, `origin`, `source_id`, `liveness_status`, `valid_through`, **`triage_status`** (`new`/`shortlisted`/`approved`/`drafting`/`ready`/`applied`/`rejected`/`archived`), `triage_updated_at`, `user_notes`.
- **`jobs_fts` (`VIRTUAL TABLE USING fts5`):** Indexed over `(title, company, location, skills, description)` with automatic `INSERT/UPDATE/DELETE` triggers -> **<5ms full-text search & BM25 ranking** across 50,000+ postings.
- **`company_rules` table:** `company_norm` PRIMARY KEY, `display_name`, `status` (`neutral`/`watchlist`/`muted`), `reason`, `updated_at`.
- **`job_evaluations` table (cleanly separated gates!):**
  - `job_id` PRIMARY KEY
  - `decision_verdict`, `decision_confidence`, `decision_quote`, `decision_fp`, `decision_at`
  - `bm25_score`, `cosine_score`, `rerank_logit`, `calibrated_score` (`0..100`), `tier` (`A`/`B`/`C`), `rank_fp`, `ranked_at`
  - `eligibility_verdict` (`ELIGIBLE`/`INELIGIBLE`/`UNCLEAR`), `eligibility_quote`, `eligibility_reason`, `requirements_json`, `eligibility_fp`, `eligibility_at`, `analyzer_model`, `same_family_degraded`
- **`scope_presets` table:** Saved user scopes (`id`, `name`, `is_auto_default`, `date_mode`: `relative_hours`/`relative_days`/`specific_dates`/`date_range`/`all`, `date_value_json`, `sources_json`, `company_mode`: `all_unmuted`/`watchlist_only`/`selected`, `companies_json`, `work_modes_json`, `auto_draft_enabled`, `auto_draft_tiers_json`, `daily_cap`).
- **`sources` table:** Dynamic board registry seeded from `config/settings.json` + manageable directly from UI (add/edit/toggle/delete ATS boards & aggregators) + `cdx_discovered_companies` table for the isolated Discovery tab.
- **`career_vault` (`facts`, `facts_meta`, `profile_documents`):** Tracks uploaded mandatory primary CV (`.pdf`/`.docx`), optional supplemental documents/links, and confirmed atomic `[FACT-n]` records.
- **`outputs` & `output_facts`:** Tracks drafted letters (`drafting`/`ready`/`blocked`/`exported`), editable slot JSON, Gate 1 & Gate 2 reports, DOCX/PDF paths, and cited fact snapshots.
- **`runs` & `run_events`:** Structured run history + real-time progress events powering UI SSE streams.

---

## 5. Universal BYO-Provider & Per-Stage Model Router

Every AI stage can be toggled **ON / OFF** and assigned to **any configured provider + model** via `config/providers.yaml` or the Settings UI:

| Provider Type | Protocol | Supported Roles | Default Included |
|---|---|---|---|
| **NVIDIA NIM** | OpenAI-compatible Chat + NIM Embed/Rerank | All roles (Analyzer, Drafter, Critic, Embed, Rerank) | Yes (Out-of-the-box default) |
| **Google Gemini** | Gemini REST + `gemini-decision-1` | Decision Gate, Analyzer, Drafter, Critic, Embed | Yes (Optional Decision Gate) |
| **OpenAI / Compatible** | OpenAI REST (OpenAI, OpenRouter, Groq, DeepSeek, Mistral, Together) | Analyzer, Drafter, Critic, Embed, Rerank | Ready to configure in 1 click |
| **Anthropic Claude** | Messages API (`/v1/messages`) | Analyzer, Drafter, Critic | Ready to configure in 1 click |
| **Local (Ollama / LM Studio / vLLM)** | Local OpenAI-compatible (`http://host.docker.internal:11434/v1`) | Analyzer, Drafter, Critic, Embed (Zero API cost) | Ready to configure in 1 click |

- Preserves **cross-family Critic separation**, **structured-output degradation (`json_schema -> json_object -> fenced JSON parser`)**, **per-provider circuit breakers**, and **DB-backed rate limiters**.

---

## 6. Clean-Slate Reset Policy

Before bringing v2.0 online:
- Delete all legacy exported bundles inside `out/Tier_A`, `out/Tier_B`, `out/Tier_C` (keeping `out/.gitkeep`).
- Delete all legacy SQLite backups in `data/backup/*.sqlite` (keeping `data/backup/.gitkeep`).
- Remove legacy Docker volume `jobpilot_sqlite` data so the v2.0 database initializes completely fresh.
- Keep `data/cv_source.docx` safely untouched (gitignored) so the user can upload it directly through the new Onboarding Wizard UI to test the full zero-code intake experience live.
- Purge any personal/domain-specific defaults from tracked repository files (`config/settings.json`, `eval/`, `README.md`, `template/`).

---

## 7. Phased Execution & Verification Checklist

- **Phase 1 — Clean Slate & Scaffold:** Wipe legacy data/outputs, remove stale Docker volumes, create clean `backend/` + `frontend/` + `workflows/` layout.
- **Phase 2 — Core Engine & SQLite FTS5:** Implement `config.py`, `database.py` (WAL + FTS5 + v2 schema), `providers.py` (BYO universal router), `ratelimit.py`, `textnorm.py`, `events.py`.
- **Phase 3 — Smart CV Onboarding & Async Harvesters:** Implement strict `.pdf`/`.docx` CV intake + supplemental docs/links + auto-profile builder; async harvesters (ATS + Bundesagentur für Arbeit + boards + CDX Discovery + optional Guest JobSpy) + non-destructive tagger.
- **Phase 4 — Hybrid Scoring, Eligibility & Approve-First Drafting:** Implement FTS5+Vector RRF + calibrated absolute/hybrid tiering, clean Decision Gate + Stage 5 analyzer, Approve-First Cover Letter drafter + fixed Gate 1 + Cross-Family Gate 2 + DOCX/PDF exporter + auto-cleanup on reject.
- **Phase 5 — FastAPI Control Plane + MCP Server:** Implement all REST routers, live SSE streaming, n8n webhook bridge, and `backend/mcp_server.py`.
- **Phase 6 — World-Class 2026 React SPA:** Build responsive, minimalist Dark/Light, Bilingual EN (LTR) / AR (RTL), Simple/Advanced UI with Onboarding Wizard, Split-Pane Job Inbox (multi-date calendar, company watchlist/mute, site filter), Applications & Live Cover Letter Preview/Editor, Sources & CDX Discovery, Career Vault, and BYO Provider Settings.
- **Phase 7 — n8n 2.45.0 Workflows & Docker Compose:** Rebuild all 4 clean event-driven `n8n` workflows + `Dockerfile.app` + `Dockerfile.runners` + `docker-compose.yml`.
- **Phase 8 — End-to-End Verification & Visual Audit:** Pass full automated test suite, build frontend + Docker stack, verify live API/UI/SSE/n8n health, capture real screenshots for `README.md`.
- **Phase 9 — Showcase README & GitHub Release:** Write publication-grade `README.md` for **ŽYREN AI JobPilot**, verify zero secrets/personal files in `git status`, rename GitHub repo to `zyren-ai-jobpilot`, and push cleanly.
