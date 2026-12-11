"""Onboarding (Strict CV PDF/DOCX), Career Vault, Scope Presets, BYO Providers, Pipeline & Live SSE API."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.core.config import (
    OUT_DIR,
    PROFILE_LOCAL_PATH,
    PROVIDERS_LOCAL_PATH,
    UPLOADS_DIR,
    get_secret,
    load_providers_config,
    load_settings,
    save_local_providers_config,
    save_local_settings,
    set_secret,
)
from backend.core.database import connect, init_schema, utc_now_iso
from backend.core.events import event_bus
from backend.core.providers import UniversalModelRouter
from backend.core.textnorm import normalize_text, normalized_hash
from backend.services.cv_onboarding import (
    add_profile_link,
    add_supplemental_document,
    ingest_primary_cv,
    reanalyze_existing_cv,
)
from backend.services.pipeline import (
    execute_harvest,
    execute_maintenance,
    execute_scoped_auto,
    execute_scoped_evaluation,
    trigger_n8n_webhook,
)

router = APIRouter(prefix="/api", tags=["control"])


def _get_conn():
    settings = load_settings()
    conn = connect()
    init_schema(conn, settings=settings)
    return conn, settings


# ---------------------------------------------------------------------------
# Onboarding Wizard & Career Vault
# ---------------------------------------------------------------------------

@router.post("/onboarding/cv")
async def upload_primary_cv(file: UploadFile = File(...), use_llm: bool = True) -> dict[str, Any]:
    """Mandatory Primary CV upload endpoint — strictly accepts .pdf or .docx ONLY (non-blocking threadpool)."""
    raw = await file.read()
    fname = file.filename or ""

    def _work() -> dict[str, Any]:
        conn, _ = _get_conn()
        try:
            return ingest_primary_cv(conn, filename=fname, raw_bytes=raw, use_llm=use_llm)
        finally:
            conn.close()

    try:
        return await run_in_threadpool(_work)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/onboarding/document")
async def upload_supplemental_doc(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    fname = file.filename or ""

    def _work() -> dict[str, Any]:
        conn, _ = _get_conn()
        try:
            return add_supplemental_document(conn, filename=fname, raw_bytes=raw)
        finally:
            conn.close()

    try:
        return await run_in_threadpool(_work)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class LinkBody(BaseModel):
    url: str
    label: str = ""


@router.post("/onboarding/link")
async def attach_link(body: LinkBody) -> dict[str, Any]:
    def _work() -> dict[str, Any]:
        conn, _ = _get_conn()
        try:
            return add_profile_link(conn, url=body.url, label=body.label)
        finally:
            conn.close()

    try:
        return await run_in_threadpool(_work)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/onboarding/reanalyze")
async def reanalyze_cv_endpoint() -> dict[str, Any]:
    """Re-synthesize Primary CV + all attached docs/links using configured onboarding AI model."""
    def _work() -> dict[str, Any]:
        conn, _ = _get_conn()
        try:
            return reanalyze_existing_cv(conn)
        finally:
            conn.close()

    try:
        return await run_in_threadpool(_work)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/vault")
def get_career_vault() -> dict[str, Any]:
    conn, settings = _get_conn()
    try:
        meta = conn.execute("SELECT * FROM facts_meta WHERE id = 1").fetchone()
        facts = [
            {**dict(r), "confirmed": bool(r["confirmed"])}
            for r in conn.execute("SELECT id, text, confirmed, source, category, role_id, updated_at FROM facts ORDER BY rowid ASC").fetchall()
        ]
        docs = [
            dict(r)
            for r in conn.execute("SELECT id, doc_role, title, filename, mime_type, url, created_at FROM profile_documents ORDER BY id DESC").fetchall()
        ]
        return {
            "meta": {
                "facts_version": int(meta["facts_version"]) if meta else 0,
                "cv_filename": str(meta["cv_filename"]) if meta else "",
                "updated_at": str(meta["updated_at"]) if meta else "",
            },
            "profile": settings.get("profile") or {},
            "documents": docs,
            "facts": facts,
        }
    finally:
        conn.close()


class FactPatchBody(BaseModel):
    text: str | None = None
    confirmed: bool | None = None
    category: str | None = None


@router.put("/vault/facts/{fact_id}")
def update_fact(fact_id: str, body: FactPatchBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Fact not found")
        new_text = normalize_text(body.text) if body.text is not None else str(row["text"])
        new_conf = (1 if body.confirmed else 0) if body.confirmed is not None else int(row["confirmed"])
        new_cat = body.category if body.category is not None else str(row["category"])
        with conn:
            conn.execute(
                "UPDATE facts SET text = ?, confirmed = ?, category = ?, content_hash = ?, updated_at = ? WHERE id = ?",
                (new_text, new_conf, new_cat, normalized_hash(new_text), utc_now_iso(), fact_id),
            )
            conn.execute("UPDATE facts_meta SET facts_version = facts_version + 1, embed_vec = NULL WHERE id = 1")
        return {"ok": True, "id": fact_id}
    finally:
        conn.close()


class FactCreateBody(BaseModel):
    text: str
    category: str = "general"


@router.post("/vault/facts")
def create_fact(body: FactCreateBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        clean = normalize_text(body.text)
        if len(clean) < 4:
            raise HTTPException(status_code=400, detail="Fact text is too short")
        rows = conn.execute("SELECT id FROM facts").fetchall()
        nums = [int(str(r["id"]).split("-")[1]) for r in rows if "-" in str(r["id"]) and str(r["id"]).split("-")[1].isdigit()]
        next_id = f"FACT-{(max(nums) if nums else 0) + 1}"
        with conn:
            conn.execute(
                "INSERT INTO facts (id, text, confirmed, source, category, role_id, content_hash, updated_at) VALUES (?, ?, 1, 'manual', ?, ?, ?, ?)",
                (next_id, clean, body.category, f"manual-{next_id}", normalized_hash(clean), utc_now_iso()),
            )
            conn.execute("UPDATE facts_meta SET facts_version = facts_version + 1, embed_vec = NULL WHERE id = 1")
        return {"ok": True, "id": next_id, "text": clean, "category": body.category, "confirmed": True}
    finally:
        conn.close()


@router.delete("/vault/facts/{fact_id}")
def delete_fact(fact_id: str) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
            conn.execute("UPDATE facts_meta SET facts_version = facts_version + 1, embed_vec = NULL WHERE id = 1")
        return {"ok": True, "id": fact_id}
    finally:
        conn.close()


@router.delete("/vault/documents/{doc_id}")
def delete_vault_document(doc_id: int) -> dict[str, Any]:
    """Delete any uploaded CV, supplemental document, or attached link cleanly."""
    conn, _ = _get_conn()
    try:
        row = conn.execute("SELECT * FROM profile_documents WHERE id = ?", (int(doc_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Document not found")
        fname = str(row["filename"] or "").strip()
        doc_role = str(row["doc_role"] or "")
        if fname:
            candidate = (UPLOADS_DIR / fname).resolve()
            if candidate.is_file() and candidate.is_relative_to(UPLOADS_DIR.resolve()):
                candidate.unlink(missing_ok=True)
        with conn:
            conn.execute("DELETE FROM profile_documents WHERE id = ?", (int(doc_id),))
            if doc_role == "primary_cv":
                conn.execute(
                    "UPDATE facts_meta SET cv_filename = '', cv_sha256 = '', embed_vec = NULL, updated_at = ? WHERE id = 1",
                    (utc_now_iso(),),
                )
        if doc_role == "primary_cv":
            save_local_settings({"onboarding": {"completed": False}})
        return {"ok": True, "id": doc_id, "doc_role": doc_role}
    finally:
        conn.close()


def _wipe_vault_data(conn) -> dict[str, Any]:
    with conn:
        conn.execute("DELETE FROM facts")
        conn.execute("DELETE FROM profile_documents")
        conn.execute(
            """
            UPDATE facts_meta
               SET facts_version = 0, facts_blob_hash = '', cv_filename = '', cv_sha256 = '',
                   embed_vec = NULL, embed_model = '', updated_at = ?
             WHERE id = 1
            """,
            (utc_now_iso(),),
        )
    if UPLOADS_DIR.is_dir():
        for child in UPLOADS_DIR.iterdir():
            if child.name == ".gitkeep":
                continue
            if child.is_file():
                child.unlink(missing_ok=True)
            elif child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
    if PROFILE_LOCAL_PATH.is_file():
        PROFILE_LOCAL_PATH.unlink(missing_ok=True)
    return {"ok": True, "vault_reset": True}


def _wipe_jobs_data(conn) -> dict[str, Any]:
    with conn:
        for tbl in ("outputs", "job_evaluations", "job_chunks", "job_listings", "jobs", "company_rules", "cdx_discovered_companies", "run_events", "runs", "daily_spend"):
            conn.execute(f"DELETE FROM {tbl}")
    if OUT_DIR.is_dir():
        for child in OUT_DIR.iterdir():
            if child.name == ".gitkeep":
                continue
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            elif child.is_file():
                child.unlink(missing_ok=True)
    return {"ok": True, "jobs_reset": True}


@router.post("/vault/reset")
def reset_career_vault() -> dict[str, Any]:
    """Wipe uploaded CV, supplemental docs/links, all facts, and local profile overrides cleanly."""
    conn, _ = _get_conn()
    try:
        return _wipe_vault_data(conn)
    finally:
        conn.close()


@router.post("/system/reset-jobs")
def reset_all_jobs() -> dict[str, Any]:
    """Wipe all harvested jobs, evaluations, exported cover letters, and run history (keeps Career Vault & API keys)."""
    conn, _ = _get_conn()
    try:
        return _wipe_jobs_data(conn)
    finally:
        conn.close()


@router.post("/system/factory-reset")
def factory_reset_data() -> dict[str, Any]:
    """Clean-slate reset of Career Vault + Jobs/Applications (preserves API keys in .env)."""
    conn, _ = _get_conn()
    try:
        _wipe_vault_data(conn)
        _wipe_jobs_data(conn)
        return {"ok": True, "vault_reset": True, "jobs_reset": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Configurable Scope Presets & Scoped Auto
# ---------------------------------------------------------------------------

@router.get("/presets")
def list_presets() -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        rows = conn.execute("SELECT * FROM scope_presets ORDER BY is_auto_default DESC, id ASC").fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["scope"] = json.loads(d.pop("scope_json") or "{}")
            d["auto_draft_tiers"] = json.loads(d.pop("auto_draft_tiers_json") or '["A"]')
            d["is_auto_default"] = bool(d["is_auto_default"])
            d["auto_draft"] = bool(d["auto_draft"])
            items.append(d)
        return {"items": items}
    finally:
        conn.close()


class PresetBody(BaseModel):
    name: str
    description: str = ""
    is_auto_default: bool = False
    scope: dict[str, Any] = Field(default_factory=dict)
    auto_draft: bool = False
    auto_draft_tiers: list[str] = Field(default_factory=lambda: ["A"])
    daily_ai_cap: int = 25
    daily_draft_cap: int = 5


@router.post("/presets")
def create_preset(body: PresetBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        now_iso = utc_now_iso()
        with conn:
            if body.is_auto_default:
                conn.execute("UPDATE scope_presets SET is_auto_default = 0")
            cur = conn.execute(
                """
                INSERT INTO scope_presets (
                    name, description, is_auto_default, scope_json, auto_draft,
                    auto_draft_tiers_json, daily_ai_cap, daily_draft_cap, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    body.name.strip(),
                    body.description,
                    1 if body.is_auto_default else 0,
                    json.dumps(body.scope, ensure_ascii=False),
                    1 if body.auto_draft else 0,
                    json.dumps(body.auto_draft_tiers),
                    max(1, body.daily_ai_cap),
                    max(0, body.daily_draft_cap),
                    now_iso,
                ),
            )
            pid = int(cur.lastrowid)
        return {"ok": True, "id": pid}
    finally:
        conn.close()


@router.put("/presets/{preset_id}")
def update_preset(preset_id: int, body: PresetBody) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        with conn:
            if body.is_auto_default:
                conn.execute("UPDATE scope_presets SET is_auto_default = 0")
            conn.execute(
                """
                UPDATE scope_presets
                   SET name = ?, description = ?, is_auto_default = ?, scope_json = ?,
                       auto_draft = ?, auto_draft_tiers_json = ?, daily_ai_cap = ?,
                       daily_draft_cap = ?, updated_at = ?
                 WHERE id = ?
                """,
                (
                    body.name.strip(),
                    body.description,
                    1 if body.is_auto_default else 0,
                    json.dumps(body.scope, ensure_ascii=False),
                    1 if body.auto_draft else 0,
                    json.dumps(body.auto_draft_tiers),
                    max(1, body.daily_ai_cap),
                    max(0, body.daily_draft_cap),
                    utc_now_iso(),
                    int(preset_id),
                ),
            )
        return {"ok": True, "id": preset_id}
    finally:
        conn.close()


@router.delete("/presets/{preset_id}")
def delete_preset(preset_id: int) -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM scope_presets WHERE id = ?", (int(preset_id),))
        return {"ok": True, "id": preset_id}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Settings & BYO AI Providers / Per-Stage Model Routing
# ---------------------------------------------------------------------------

@router.get("/settings")
def get_settings_endpoint() -> dict[str, Any]:
    return load_settings()


@router.put("/settings")
def put_settings_endpoint(patch: dict[str, Any]) -> dict[str, Any]:
    return save_local_settings(patch)


@router.get("/providers")
def get_providers_endpoint() -> dict[str, Any]:
    cfg = load_providers_config()
    providers_out: dict[str, Any] = {}
    for pid, meta in (cfg.get("providers") or {}).items():
        env_var = str(meta.get("api_key_env") or "")
        providers_out[pid] = {
            **meta,
            "key_configured": True if not env_var else bool(get_secret(env_var)),
        }
    return {"providers": providers_out, "routing": cfg.get("routing") or {}}


@router.put("/providers")
def put_providers_endpoint(patch: dict[str, Any]) -> dict[str, Any]:
    updated = save_local_providers_config(patch)
    return {"ok": True, "providers": updated.get("providers"), "routing": updated.get("routing")}


class SecretBody(BaseModel):
    env_var: str
    value: str


@router.post("/providers/secret")
def save_provider_secret(body: SecretBody) -> dict[str, Any]:
    allowed = {
        "NVIDIA_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
        "OPENROUTER_API_KEY", "CUSTOM_OPENAI_API_KEY", "CUSTOM_OPENAI_BASE_URL",
        "OLLAMA_BASE_URL", "APPROVAL_EMAIL",
    }
    if body.env_var not in allowed and not re.match(r"^CUSTOM_[A-Z0-9_]+_API_KEY$", body.env_var):
        raise HTTPException(status_code=400, detail=f"Unsupported secret key {body.env_var!r}")
    set_secret(body.env_var, body.value)
    UniversalModelRouter._LIVE_MODELS_CACHE.clear()
    return {"ok": True, "env_var": body.env_var, "configured": bool(body.value.strip())}


@router.get("/providers/{provider_id}/models")
async def list_provider_models(provider_id: str, refresh: bool = False) -> dict[str, Any]:
    """Fetch ALL live available models directly from the selected provider's API."""
    def _work() -> dict[str, Any]:
        router_inst = UniversalModelRouter()
        return router_inst.list_live_models(provider_id, force_refresh=refresh)

    return await run_in_threadpool(_work)


class CustomProviderBody(BaseModel):
    label: str
    base_url: str
    protocol: str = "openai_compatible"
    api_key: str = ""
    rpm_limit: int = 120


@router.post("/providers/custom")
async def create_custom_provider(body: CustomProviderBody) -> dict[str, Any]:
    """Add any custom BYO provider (Groq, DeepSeek, Together, vLLM, LM Studio, etc.) and immediately pull its live models."""
    slug = re.sub(r"[^a-z0-9]+", "_", body.label.strip().lower()).strip("_")
    if not slug:
        raise HTTPException(status_code=400, detail="Provider name is required.")
    pid = f"custom_{slug}" if not slug.startswith("custom_") else slug
    env_var = f"CUSTOM_{slug.upper()}_API_KEY" if body.api_key.strip() else ""
    if env_var:
        set_secret(env_var, body.api_key.strip())

    save_local_providers_config({
        "providers": {
            pid: {
                "label": body.label.strip(),
                "protocol": body.protocol if body.protocol in ("openai_compatible", "google_gemini", "anthropic") else "openai_compatible",
                "base_url": body.base_url.strip().rstrip("/"),
                "api_key_env": env_var,
                "rpm_limit": max(1, int(body.rpm_limit)),
                "enabled": True,
                "is_custom": True,
                "models": [],
            }
        }
    })
    UniversalModelRouter._LIVE_MODELS_CACHE.pop(pid, None)
    live = await run_in_threadpool(lambda: UniversalModelRouter().list_live_models(pid, force_refresh=True))
    return {"ok": True, "provider_id": pid, "live_models": live}


@router.delete("/providers/custom/{provider_id}")
def delete_custom_provider(provider_id: str) -> dict[str, Any]:
    if not provider_id.startswith("custom_"):
        raise HTTPException(status_code=400, detail="Only custom providers can be deleted.")
    if PROVIDERS_LOCAL_PATH.is_file():
        data = yaml.safe_load(PROVIDERS_LOCAL_PATH.read_text(encoding="utf-8")) or {}
        if isinstance(data.get("providers"), dict):
            data["providers"].pop(provider_id, None)
            PROVIDERS_LOCAL_PATH.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    UniversalModelRouter._LIVE_MODELS_CACHE.pop(provider_id, None)
    return {"ok": True, "provider_id": provider_id}


class ProviderTestBody(BaseModel):
    provider_id: str
    model_id: str | None = None
    stage: str | None = None


@router.post("/providers/test")
async def test_provider_endpoint(body: ProviderTestBody) -> dict[str, Any]:
    def _work() -> dict[str, Any]:
        router_inst = UniversalModelRouter()
        return router_inst.test_provider(body.provider_id, body.model_id, stage=body.stage)

    return await run_in_threadpool(_work)


# ---------------------------------------------------------------------------
# Pipeline Execution (Direct or Event-Driven via n8n) + Live SSE Stream
# ---------------------------------------------------------------------------

class HarvestBody(BaseModel):
    source_ids: list[str] | None = None
    via_n8n: bool = False


@router.post("/pipeline/harvest")
def trigger_harvest(body: HarvestBody, bg: BackgroundTasks) -> dict[str, Any]:
    settings = load_settings()
    if body.via_n8n:
        hook = trigger_n8n_webhook("harvest", {"source_ids": body.source_ids or []}, settings=settings)
        if hook.get("dispatched"):
            return {"ok": True, "dispatched_via": "n8n"}

    def _run_bg() -> None:
        c, st = _get_conn()
        try:
            execute_harvest(c, settings=st, source_ids=body.source_ids, trigger_src="ui")
        finally:
            c.close()

    bg.add_task(_run_bg)
    return {"ok": True, "dispatched_via": "worker"}


class EvaluateBody(BaseModel):
    scope: dict[str, Any] = Field(default_factory=dict)
    job_ids: list[int] | None = None
    ai_cap: int = 25
    via_n8n: bool = False


@router.post("/pipeline/evaluate")
def trigger_evaluate(body: EvaluateBody, bg: BackgroundTasks) -> dict[str, Any]:
    settings = load_settings()
    if body.via_n8n:
        hook = trigger_n8n_webhook(
            "evaluate",
            {"scope": body.scope, "job_ids": body.job_ids, "ai_cap": body.ai_cap},
            settings=settings,
        )
        if hook.get("dispatched"):
            return {"ok": True, "dispatched_via": "n8n"}

    def _run_bg() -> None:
        c, st = _get_conn()
        try:
            execute_scoped_evaluation(c, scope=body.scope, job_ids=body.job_ids, settings=st, ai_cap=body.ai_cap, trigger_src="ui")
        finally:
            c.close()

    bg.add_task(_run_bg)
    return {"ok": True, "dispatched_via": "worker"}


class ScopedAutoBody(BaseModel):
    preset_id: int | None = None
    via_n8n: bool = False


@router.post("/pipeline/scoped-auto")
def trigger_scoped_auto(body: ScopedAutoBody, bg: BackgroundTasks) -> dict[str, Any]:
    settings = load_settings()
    if body.via_n8n:
        hook = trigger_n8n_webhook("scoped_auto", {"preset_id": body.preset_id}, settings=settings)
        if hook.get("dispatched"):
            return {"ok": True, "dispatched_via": "n8n"}

    def _run_bg() -> None:
        c, st = _get_conn()
        try:
            execute_scoped_auto(c, preset_id=body.preset_id, settings=st, trigger_src="ui_auto")
        finally:
            c.close()

    bg.add_task(_run_bg)
    return {"ok": True, "dispatched_via": "worker"}


@router.post("/pipeline/maintenance")
def trigger_maintenance() -> dict[str, Any]:
    conn, _ = _get_conn()
    try:
        return execute_maintenance(conn)
    finally:
        conn.close()


@router.get("/events/stream")
async def stream_events():
    async def _gen():
        async for evt in event_bus.subscribe():
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
