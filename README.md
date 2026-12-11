<div align="center">

<img src="frontend/public/brand/zyren-mark-2d.png" alt="ŽYREN Isometric Mark" width="76" />

# ŽYREN AI JobPilot

### Sovereign, Local-First AI Career Copilot · Part of the [ŽYREN FRAME](https://zyrenframe.com) Engineering Ecosystem

[![ŽYREN FRAME](https://img.shields.io/badge/%C5%BDYREN_FRAME-Unified_Brand-6366F1?style=for-the-badge)](https://zyrenframe.com/brand/)
[![Version](https://img.shields.io/badge/version-2.0.0-8B5CF6?style=for-the-badge)](UPGRADE_PLAN_V2.md)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white)](requirements.txt)
[![React 19 + TS](https://img.shields.io/badge/React_19-TypeScript_5-61DAFB?style=for-the-badge&logo=react&logoColor=black)](frontend/package.json)
[![FastAPI](https://img.shields.io/badge/FastAPI-SQLite_FTS5-10B981?style=for-the-badge&logo=fastapi&logoColor=white)](backend/main.py)
[![n8n 2.45](https://img.shields.io/badge/n8n-2.45_Task_Runners-EA4B71?style=for-the-badge&logo=n8n&logoColor=white)](workflows/)
[![MCP Ready](https://img.shields.io/badge/MCP-Stdio_Server-0B101E?style=for-the-badge)](backend/mcp_server.py)

**Stop wasting LLM tokens on 10,000-job blind scrapes and unwanted cover letters.**  
Upload your CV (`.pdf` or `.docx`), filter jobs dynamically by **exact calendar days, hours, companies, or job boards**, and draft zero-hallucination DIN A4 cover letters **only after you approve the role**.

[Quickstart](#-quickstart-5-minutes) • [Screenshots](#-live-interface-showcase) • [Architecture](#-hybrid-architecture) • [BYO AI Providers](#-byo-ai-providers--per-stage-routing) • [MCP Server](#-mcp-server-integration)

</div>

---

## ✨ Why ŽYREN AI JobPilot v2.0?

Most open-source job bots scrape thousands of roles blindly, lock you into one provider, and burn tokens writing generic cover letters before you even look at the role. **ŽYREN AI JobPilot v2.0** is engineered from the ground up for **precision, speed, domain neutrality, and human control**:

- **Zero-Friction CV Onboarding (Any Profession Worldwide):** Drop your Primary CV (strictly `.pdf` or `.docx`) + optional supplemental docs or GitHub/LinkedIn links. The built-in wizard extracts an atomic `[FACT-n]` **Career Vault** and auto-configures your search profile — works equally well for engineers, designers, nurses, finance analysts, or operations leads.
- **Dynamic Multi-Date, Company & Source Triage (`< 10 ms` via SQLite WAL + FTS5):**
  - Filter by **relative hours** (`6h`, `12h`, `24h`, `48h`), **relative days** (`3d`, `7d`, `30d`), **exact multi-date calendar picks** (e.g., Dec 9 & Dec 10), or custom `From..To` ranges.
  - Every job preserves its exact **Source** (`arbeitsagentur`, `greenhouse`, `lever`, `ashby`, `personio`, `arbeitnow`, `himalayas`, `jobicy`, `remoteok`, `remotive`, `4dayweek`, `rss`, etc.) and normalized **Company** with 1-click **Watchlist ★** or **Mute** rules.
  - Non-destructive tagging flags noise without silently deleting jobs behind your back; **Common Crawl CDX Company Discovery** runs in an isolated tab so discovered portals never flood your inbox.
- **Approve-First → On-Demand Cover Letters (~79% Token Savings):**
  - Cover letters are **never** drafted speculatively. Clicking **Approve & Write Cover Letter** drafts a grounded 1-page DIN A4 letter strictly citing your verified `[FACT-n]` Career Vault, passes **Gate 1** (deterministic citation, numeric, length, cliché, and salary-request audit) + optional **Cross-Family Gate 2 Critic**, and exports `.docx` / `.pdf` (edit any slot inline and re-render anytime).
  - Rejecting a job automatically cleans up any previously exported bundle from disk.
- **Configurable Scoped Auto + Event-Driven `n8n` Hybrid:**
  - Save unlimited **Scope Presets** (e.g., *Last 24h Fresh Daily*, *Last 48h Watchlist*, *Weekend 3-Day Catch-up*) with hard daily AI caps.
  - `n8n 2.45.0` + external Python Task Runners handle durable schedules, retries, and optional Gmail notifications, while the lean FastAPI Control Plane + React 19 SPA deliver sub-10ms browsing and live SSE progress updates.
- **Bring Your Own AI (BYO) & Per-Stage Model Router:** Plug in **NVIDIA NIM**, **Google Gemini** (including optional `gemini-decision-1`), **OpenAI**, **Anthropic Claude**, **OpenRouter**, or **Local Ollama / LM Studio** — toggle stages ON/OFF or swap models independently from the UI.
- **Accessible 2026 ŽYREN FRAME UI:** Built on the unified **ŽYREN FRAME** visual system (`#070B14` Void Canvas, `#0B101E` Deep Surface, `#6366F1` Indigo Core, `#8B5CF6` Violet Core, Space Grotesk + Inter + JetBrains Mono + Cairo RTL, blueprint grid & spotlight frame cards) with **Dark / Light** toggle, instant **English (LTR) ↔ العربية (RTL)** mirroring, and **Simple vs Advanced** modes.

---

## 🖼️ Live Interface Showcase

### Command Center (ŽYREN FRAME Dark Mode — Void & Indigo/Violet)
![Overview Command Center](assets/overview-dark.png)

### Dynamic Job Inbox — Multi-Date Calendar Picker, Company/Source Facets & Approve-First Reader
![Job Inbox with Multi-Date Calendar](assets/inbox-calendar-dark.png)

### Native Arabic RTL + Light Mode
![Arabic RTL Light Mode](assets/inbox-arabic-rtl-light.png)

### BYO AI Providers & Per-Stage Model Router (Advanced Mode)
![BYO AI Providers and Per-Stage Routing](assets/providers-dark.png)

---

## 🏗️ Hybrid Architecture

```mermaid
flowchart LR
    UI["React 19 + TS + Tailwind v4 SPA\n(Dark/Light · EN/AR RTL · Simple/Advanced)"]
    API["FastAPI Control Plane (~60 MB RAM)\nREST API + Live SSE Stream"]
    DB[("SQLite WAL + FTS5\n(Shared Named Volume)")]
    N8N["n8n 2.45.0 Orchestrator\nSchedules · Webhooks · Optional Gmail"]
    RUN["External Python Task Runners\n(scripts/run_stage.py)"]
    AI["Universal BYO Model Router\nNVIDIA · Gemini · OpenAI · Claude · OpenRouter · Ollama"]
    MCP["Stdio MCP Server\n(backend/mcp_server.py)"]

    UI <-->|REST + SSE| API
    API <--> DB
    API -->|Optional Webhook Trigger| N8N
    N8N <--> RUN
    RUN <--> DB
    API <--> AI
    RUN <--> AI
    MCP <--> DB
```

### Key Architectural Improvements (v1.x → v2.0)

| Dimension | Legacy v1.x | ŽYREN AI JobPilot v2.0 |
| :--- | :--- | :--- |
| **Job Harvesting** | Sequential synchronous scraping + unisolated CDX flooding (`13,681+` unsorted rows) | Concurrent `httpx.AsyncClient` harvesters + Bundesagentur für Arbeit (`Arbeitsagentur` REST API) + isolated CDX Discovery tab |
| **Filtering & Triage** | Blind batch execution, no date/company/source slicing | Sub-10ms SQLite FTS5 + multi-date calendar picker + Watchlist/Mute Company Directory + Source facets |
| **Cover Letter Flow** | Speculative drafting before review (~79% wasted tokens on rejected jobs) | **Approve-First → On-Demand Drafting** + inline slot editor + auto-cleanup on reject |
| **Scoring & Tiering** | Batch-relative min-max normalization (promoted weak batches to Tier A) | Calibrated absolute 0–100 scoring (`FTS5 BM25` + NumPy cosine + optional reranker) |
| **Gate 1 Audit** | `salary_requested` vs `posting_requests_salary` mismatch bug | Unified deterministic verification for `[FACT-n]` citations, numeric parity, PII, clichés & salary mentions |
| **AI Providers** | Hardcoded NVIDIA NIM + YAML edits | Full BYO provider registry + per-stage routing UI + live connection testing |
| **Onboarding** | Manual external script & hardcoded personal profile | Self-contained 3-step Web Onboarding Wizard (strict `.pdf`/`.docx` Primary CV + links/docs) |

---

## 🔌 BYO AI Providers & Per-Stage Routing

Out of the box, ŽYREN AI JobPilot ships with sensible defaults in [`config/providers.yaml`](config/providers.yaml) and lets you save keys and override any stage directly in **Settings & AI** (persisted safely in gitignored `.env` and `config/providers.local.yaml`):

| Provider | Protocol | Key Env Var | Example Models |
| :--- | :--- | :--- | :--- |
| **NVIDIA NIM** | `openai_compatible` | `NVIDIA_API_KEY` | `minimaxai/minimax-m3.1-flash`, `mistralai/mistral-large-4-1t-a52b`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-embed-8b`, `nvidia/nemotron-3.5-rerank-8b` |
| **Google Gemini** | `google_gemini` | `GEMINI_API_KEY` | `gemini-decision-1` (optional fast gate), `gemini-2.5-flash`, `gemini-2.5-pro`, `text-embedding-004` |
| **OpenAI** | `openai_compatible` | `OPENAI_API_KEY` | `gpt-4o-mini`, `gpt-4o`, `text-embedding-3-small` |
| **Anthropic Claude** | `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514`, `claude-haiku-4-5-20251001` |
| **OpenRouter** | `openai_compatible` | `OPENROUTER_API_KEY` | `google/gemini-2.5-flash`, `anthropic/claude-sonnet-4`, `deepseek/deepseek-chat` |
| **Ollama / LM Studio** | `openai_compatible` | *(none — local)* | `llama3.1:8b`, `qwen2.5:14b`, `nomic-embed-text` |

---

## 🚀 Quickstart (5 Minutes)

### Prerequisites
- Docker Desktop (or Docker Engine + Docker Compose v2)
- At least one AI API key (or a local Ollama/LM Studio server) — you can also run basic harvesting & FTS5 triage completely offline without an API key.

### 1. Clone & Configure Environment
```bash
git clone https://github.com/MONaser04/zyren-ai-jobpilot.git
cd zyren-ai-jobpilot
cp .env.example .env
```
Edit `.env` and set `N8N_RUNNERS_AUTH_TOKEN` (any random 32+ char string) and optionally your preferred provider key (`NVIDIA_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, etc. — keys can also be entered later in the Web UI).

### 2. Launch the Full Stack
```bash
docker compose up -d --build
```

| Service | Local URL | Purpose |
| :--- | :--- | :--- |
| **ŽYREN AI JobPilot Web UI** | `http://127.0.0.1:8080` | Command Center, Onboarding Wizard, Job Inbox, Applications, Career Vault, BYO AI Settings |
| **n8n Workflow Engine** | `http://127.0.0.1:5678` | Optional visual workflow orchestration (`workflows/01..04*.json`) |

### 3. Complete 60-Second Onboarding
1. Open `http://127.0.0.1:8080` and click **Start Setup Wizard**.
2. Drop your Primary CV (`.pdf` or `.docx`) and optionally attach certificates or your GitHub/LinkedIn URL.
3. Review your auto-extracted `[FACT-n]` Career Vault, click **Pull Fresh Jobs**, filter by exact dates or companies, and click **Approve & Write Cover Letter** on the roles you actually want.

---

## ⚙️ n8n 2.45 Event-Driven Workflows

Import any of the 4 modular workflows from [`workflows/`](workflows/) into `http://127.0.0.1:5678`:

- [`01_scheduled_scoped_auto.json`](workflows/01_scheduled_scoped_auto.json) — Durable daily schedule running your chosen default **Scoped Auto** preset.
- [`02_on_demand_orchestrator.json`](workflows/02_on_demand_orchestrator.json) — Authenticated webhook (`X-JobPilot-Secret`) executing `harvest`, `evaluate`, `draft`, `scoped_auto`, or `maintenance` via external Python Task Runners.
- [`03_optional_gmail_hitl.json`](workflows/03_optional_gmail_hitl.json) — Optional Daily Gmail Digest & Remote Approval webhook (disabled by default; everything works inside the Web UI).
- [`04_weekly_maintenance.json`](workflows/04_weekly_maintenance.json) — Weekly atomic SQLite online backup & stale job cleanup.

---

## 🤖 MCP Server Integration

Connect **Antigravity**, **Claude Desktop**, or **Cursor** directly to your local JobPilot ledger via stdio MCP (`backend/mcp_server.py`):

```json
{
  "mcpServers": {
    "zyren-jobpilot": {
      "command": "python",
      "args": ["-m", "backend.mcp_server"],
      "cwd": "/path/to/zyren-ai-jobpilot"
    }
  }
}
```

Exposed tools:
- `jobpilot_search_jobs` — FTS5 + multi-date + company + source + tier search
- `jobpilot_company_rule` — Watchlist, mute, or reset any company
- `jobpilot_harvest` — Trigger concurrent async job harvesting
- `jobpilot_evaluate_scope` — Run AI scoring & Stage 5 eligibility audit on a focused scope
- `jobpilot_approve_and_draft` — Approve a role and generate a Gate 1/2 verified DIN A4 cover letter bundle

---

## 🧪 Running Automated Tests

```bash
docker compose run --rm app /opt/runners/task-runner-python/.venv/bin/python -m pytest -v tests/
```

---

## 🔒 Privacy & Local Sovereignty

- **100% Local Data:** Your CV (`data/uploads/`), extracted Career Vault, local profile (`config/profile.local.json`), provider overrides (`config/providers.local.yaml`), API keys (`.env`), SQLite ledger, and exported cover letters (`out/`) are strictly gitignored and never leave your machine unless you explicitly send a prompt to your chosen AI provider.
- **No Account-Risk Scraping:** Built on official public ATS & job board APIs (including Germany's Bundesagentur für Arbeit REST API). The optional guest-only `JobSpy` toggle is disabled by default and never uses personal LinkedIn/Indeed logins.

---

## 📄 License & Architecture Notes

- Full forensic v1→v2 engineering plan: [`UPGRADE_PLAN_V2.md`](UPGRADE_PLAN_V2.md)
- Architecture overview: [`PLAN.md`](PLAN.md)
- Part of **[ŽYREN FRAME](https://zyrenframe.com)** — built by [Mohamed Abouzaid (@MONaser04)](https://github.com/MONaser04).
