"""ŽYREN AI JobPilot v2.0 — FastAPI Control Plane & Built SPA Host."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.core.config import WORKSPACE_ROOT, load_settings, resolve_db_path
from backend.core.database import connect, init_schema
from backend.routers.control_api import router as control_router
from backend.routers.jobs_api import router as jobs_router

STATIC_DIR = WORKSPACE_ROOT / "backend" / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = load_settings()
    conn = connect()
    try:
        init_schema(conn, settings=settings)
    finally:
        conn.close()
    yield


app = FastAPI(
    title="ŽYREN AI JobPilot API",
    version="2.0.0",
    description="Event-driven hybrid job intelligence, triage & verified cover-letter drafting platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(jobs_router)
app.include_router(control_router)


@app.get("/api/health")
def healthz() -> dict[str, Any]:
    db_path = resolve_db_path()
    conn = connect(db_path)
    try:
        mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        return {
            "ok": True,
            "app": "ŽYREN AI JobPilot",
            "version": "2.0.0",
            "db_path": str(db_path),
            "journal_mode": mode,
        }
    finally:
        conn.close()


if (STATIC_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(STATIC_DIR / "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API route not found")
    index_file = STATIC_DIR / "index.html"
    if index_file.is_file():
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file() and candidate.resolve().is_relative_to(STATIC_DIR.resolve()):
            return FileResponse(str(candidate))
        return FileResponse(str(index_file))
    return {
        "app": "ŽYREN AI JobPilot API v2.0",
        "message": "Frontend SPA not built yet. Run `cd frontend && npm run build` or start Vite dev server.",
        "docs": "/docs",
    }
