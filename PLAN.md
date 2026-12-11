# ŽYREN AI JobPilot — v2.0 Architecture Specification

> See [UPGRADE_PLAN_V2.md](UPGRADE_PLAN_V2.md) for the complete forensic audit, design decisions, and roadmap.

## Core Design Principles

1. **Zero-Friction Self-Contained Onboarding:** Strictly accepts a Primary CV (`.pdf` or `.docx` only) plus optional supplemental docs and profile links (GitHub/LinkedIn/Portfolio) to automatically build an atomic `[FACT-n]` Career Vault and domain-agnostic search profile.
2. **Dynamic Scope-First Triage:** Every harvested job retains its exact `source_id`, `company_norm`, `posted_day`, `work_mode`, and non-destructive `noise_flags`. Filter instantaneously via SQLite WAL + FTS5 across relative hours/days, multi-date calendar picks, custom ranges, Watchlist/Muted companies, and specific job boards.
3. **Approve-First -> On-Demand Cover Letter Drafting:** Cover letters are NEVER drafted speculatively before approval (eliminating ~79% wasted LLM tokens). Approving a job triggers grounded slot-based drafting -> Gate 1 deterministic audit -> optional cross-family Gate 2 critic -> DOCX/PDF export.
4. **Configurable Scoped Auto + Event-Driven n8n Hybrid:** `n8n 2.45.0` + external Python Task Runners handle durable scheduling, retries, and optional Gmail notifications, while the lean FastAPI Control Plane (`~60 MB RAM`) + React 19 SPA provide sub-10ms filtering, live SSE streaming, and inline cover letter editing.
5. **BYO AI Providers & Per-Stage Model Router:** Connect NVIDIA NIM, Google Gemini (including optional `gemini-decision-1`), OpenAI / OpenAI-compatible (OpenRouter, Groq, DeepSeek), Anthropic Claude, or Local Ollama / LM Studio — and swap models independently per stage.
6. **Accessible Bilingual UI + MCP Server:** Dark/Light theme, English (LTR) / Arabic (RTL) instant toggle, Simple vs Advanced mode, plus a local stdio MCP server (`backend/mcp_server.py`) for AI agent integration.
