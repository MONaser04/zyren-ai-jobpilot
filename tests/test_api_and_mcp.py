"""End-to-end tests for FastAPI Control Plane API and stdio MCP Server."""

from __future__ import annotations

import io
from pathlib import Path

import docx
from fastapi.testclient import TestClient

from backend.main import app
from backend.mcp_server import TOOLS, tool_mute_or_watchlist_company, tool_search_jobs


def _docx_bytes() -> bytes:
    d = docx.Document()
    d.add_paragraph("Jordan Lee — Operations Manager in Zurich with 7 years supply chain planning.")
    d.add_paragraph("Managed ERP inventory optimization reducing stockouts by 18 percent.")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_fastapi_endpoints_and_strict_cv_upload(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "api.sqlite"
    monkeypatch.setenv("JOBPILOT_DB_PATH", str(db_file))
    monkeypatch.setattr("backend.services.cv_onboarding.UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr("backend.core.config.PROFILE_LOCAL_PATH", tmp_path / "profile.local.json")

    client = TestClient(app)

    # Health & Overview
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    assert ov.json()["onboarding_completed"] is False

    # Reject non-PDF/DOCX primary CV with HTTP 400
    bad = client.post(
        "/api/onboarding/cv?use_llm=false",
        files={"file": ("notes.txt", b"plain text resume " * 10, "text/plain")},
    )
    assert bad.status_code == 400

    # Accept valid DOCX primary CV
    good = client.post(
        "/api/onboarding/cv?use_llm=false",
        files={"file": ("jordan_cv.docx", _docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert good.status_code == 200
    assert good.json()["facts_count"] >= 1

    # Presets CRUD
    pr = client.post(
        "/api/presets",
        json={"name": "Custom 48h", "scope": {"date_mode": "relative_hours", "relative_hours": 48}, "daily_ai_cap": 15},
    )
    assert pr.status_code == 200 and pr.json()["ok"] is True
    presets = client.get("/api/presets").json()["items"]
    assert any(p["name"] == "Custom 48h" for p in presets)

    # Sources & Providers endpoints
    assert client.get("/api/sources").status_code == 200
    assert client.get("/api/providers").status_code == 200

    # Delete individual primary CV document cleanly
    vault = client.get("/api/vault").json()
    assert len(vault["documents"]) == 1
    doc_id = vault["documents"][0]["id"]
    del_doc = client.delete(f"/api/vault/documents/{doc_id}")
    assert del_doc.status_code == 200 and del_doc.json()["ok"] is True
    assert client.get("/api/vault").json()["documents"] == []

    # 1-click Reset Career Vault & Factory Reset
    monkeypatch.setattr("backend.routers.control_api.UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr("backend.routers.control_api.PROFILE_LOCAL_PATH", tmp_path / "profile.local.json")
    monkeypatch.setattr("backend.routers.control_api.OUT_DIR", tmp_path / "out")
    rv = client.post("/api/vault/reset")
    assert rv.status_code == 200 and rv.json()["vault_reset"] is True
    assert client.get("/api/vault").json()["facts"] == []
    fr = client.post("/api/system/factory-reset")
    assert fr.status_code == 200 and fr.json()["jobs_reset"] is True


def test_mcp_server_tools(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("JOBPILOT_DB_PATH", str(tmp_path / "mcp.sqlite"))

    assert {
        "jobpilot_search_jobs",
        "jobpilot_company_rule",
        "jobpilot_harvest",
        "jobpilot_evaluate_scope",
        "jobpilot_approve_and_draft",
    } <= set(TOOLS.keys())

    res = tool_search_jobs({"limit": 5})
    assert res["count"] == 0 and res["jobs"] == []

    rule = tool_mute_or_watchlist_company({"company": "Acme GmbH", "status": "watchlist"})
    assert rule["ok"] is True and rule["status"] == "watchlist"
