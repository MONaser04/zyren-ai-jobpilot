"""Tests for Strict Primary CV Onboarding (.pdf/.docx only) & Non-Destructive Tagger."""

from __future__ import annotations

import io
from pathlib import Path

import docx
import pytest

from backend.core.database import connect, init_schema
from backend.services.cv_onboarding import ALLOWED_PRIMARY_CV_EXTS, ingest_primary_cv
from backend.services.tagger import tag_job


def _make_sample_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_heading("Alex Rivera", level=1)
    doc.add_paragraph("Berlin, Germany | alex@example.com")
    doc.add_paragraph("Senior Product Designer with 6 years of experience in B2B SaaS design systems and Figma.")
    doc.add_paragraph("Led accessibility overhaul across 14 enterprise web modules, raising WCAG compliance to AA.")
    doc.add_paragraph("Skills: Figma, Design Systems, Prototyping, User Research, HTML, CSS, Accessibility.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_strict_primary_cv_extension_validation(tmp_path: Path, monkeypatch):
    assert ALLOWED_PRIMARY_CV_EXTS == frozenset({".pdf", ".docx"})
    monkeypatch.setattr("backend.services.cv_onboarding.UPLOADS_DIR", tmp_path / "uploads")
    conn = connect(tmp_path / "val.sqlite")
    init_schema(conn)
    try:
        for bad_name in ("resume.txt", "cv.png", "profile.md", "malware.exe", "notes.html", ""):
            with pytest.raises(ValueError):
                ingest_primary_cv(conn, filename=bad_name, raw_bytes=b"hello world " * 20, use_llm=False)

        with pytest.raises(ValueError):
            ingest_primary_cv(conn, filename="empty.pdf", raw_bytes=b"", use_llm=False)
    finally:
        conn.close()


def test_ingest_primary_cv_docx_builds_vault(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("backend.services.cv_onboarding.UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr("backend.core.config.PROFILE_LOCAL_PATH", tmp_path / "profile.local.json")

    conn = connect(tmp_path / "vault.sqlite")
    init_schema(conn)
    try:
        raw = _make_sample_docx_bytes()
        res = ingest_primary_cv(conn, filename="alex_cv.docx", raw_bytes=raw, use_llm=False)
        assert res["ok"] is True
        assert res["facts_count"] >= 2
        facts = conn.execute("SELECT id, text, confirmed FROM facts").fetchall()
        assert len(facts) >= 2
        assert all(int(f["confirmed"]) == 1 for f in facts)
        docs = conn.execute("SELECT doc_role, filename FROM profile_documents").fetchall()
        assert len(docs) == 1 and docs[0]["doc_role"] == "primary_cv"
    finally:
        conn.close()


def test_non_destructive_tagger():
    tags = tag_job(
        {
            "title": "Werkstudent Data Analyst (m/w/d) - 100% Remote",
            "location": "Berlin / Remote",
            "description": "Wir suchen einen Werkstudenten für SQL und Python Analysen im Homeoffice.",
        }
    )
    assert tags.work_mode == "remote"
    assert tags.employment_type == "working_student"
    assert tags.language == "de"
    assert isinstance(tags.noise_flags, list)

    pool_tags = tag_job(
        {
            "title": "Initiativbewerbung / Talent Pool General",
            "location": "Berlin",
            "description": "Allgemeine Initiativbewerbung für unseren Talent Pool.",
        }
    )
    assert "talent_pool_or_unsolicited" in pool_tags.noise_flags
