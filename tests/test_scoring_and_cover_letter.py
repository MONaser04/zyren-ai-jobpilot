"""Tests for Calibrated Tiering, Fixed Gate 1 Salary/Citation Audit, Export & Bundle Cleanup."""

from __future__ import annotations

from pathlib import Path

from backend.core.database import connect, init_schema, utc_now_iso
from backend.services.cover_letter import validate_gate1
from backend.services.exporter import cleanup_rejected_bundle, export_job_bundle
from backend.services.scoring import calibrate_score_and_tier, score_and_rerank_jobs


def test_calibrated_tiering_prevents_false_tier_a():
    cfg = {"scoring": {"tierAMinScore": 78.0, "tierBMinScore": 58.0}}
    low_score, low_tier = calibrate_score_and_tier(bm25=1.5, cosine=0.22, rerank_logit=-2.5, settings=cfg)
    assert low_tier == "C" and low_score < 58.0

    hi_score, hi_tier = calibrate_score_and_tier(
        bm25=18.0, cosine=0.78, rerank_logit=2.5, priority_hint=1, track_tags=["primary_track"], settings=cfg
    )
    assert hi_tier == "A" and hi_score >= 78.0


def test_gate1_salary_bug_fixed_and_fact_grounding():
    facts = {"FACT-1": {"id": "FACT-1", "text": "Built REST APIs in Python and SQL for 4 years.", "confirmed": True}}

    base_slots = {
        "company_name": "Acme GmbH",
        "department_name": "Engineering",
        "contact_person": "Hiring Team",
        "company_street": "Torstraße 1",
        "postal_code": "10119",
        "city": "Berlin",
        "current_date": "11.12.2026",
        "job_title": "Backend Engineer",
        "reference_and_source_line": "Job Posting via Greenhouse",
        "salutation": "Dear Hiring Team,",
        "opening_hook": "I am applying for the Backend Engineer role based on my Python API background [FACT-1].",
        "academic_skill_bridge": "My technical foundation combines reliable backend architecture with disciplined Python and SQL delivery [FACT-1].",
        "practical_experience_paragraph": "Over 4 years I built REST APIs in Python and SQL, focusing on clean design and predictable performance [FACT-1].",
        "company_fit_value_paragraph": "I look forward to contributing dependable backend services to Acme GmbH's engineering team [FACT-1].",
        "closing_availability_and_cta": "I am available to start immediately and would welcome the opportunity to discuss the role.",
    }

    # Case 1: Clean draft, no salary requested, no salary mentioned -> PASS
    g1 = validate_gate1({"language": "en", "salary_requested": False, "slots": base_slots}, facts_by_id=facts)
    assert g1["passed"] is True, g1["violations"]

    # Case 2: Salary NOT requested, but salary mentioned -> FAIL (v1.x bug fixed!)
    bad_salary = {
        **base_slots,
        "closing_availability_and_cta": "My expected salary is 65,000 EUR and I am available immediately.",
    }
    g2 = validate_gate1({"language": "en", "posting_requests_salary": False, "slots": bad_salary}, facts_by_id=facts)
    assert g2["passed"] is False
    assert any("salary" in str(v).lower() for v in g2["violations"])

    # Case 3: Salary IS requested -> PASS
    g3 = validate_gate1({"language": "en", "posting_requests_salary": True, "slots": bad_salary}, facts_by_id=facts)
    assert g3["passed"] is True, g3["violations"]

    # Case 4: Unknown [FACT-99] citation -> FAIL
    bad_fact = {**base_slots, "practical_experience_paragraph": base_slots["practical_experience_paragraph"] + " [FACT-99]"}
    g4 = validate_gate1({"language": "en", "salary_requested": False, "slots": bad_fact}, facts_by_id=facts)
    assert g4["passed"] is False
    assert any("FACT-99" in str(v) for v in g4["violations"])


def test_export_bundle_and_cleanup_on_reject(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("backend.services.exporter.OUT_DIR", tmp_path / "out")
    conn = connect(tmp_path / "exp.sqlite")
    init_schema(conn)
    now = utc_now_iso()
    try:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO jobs (apply_url_key, apply_url, title_key, company, company_norm, title, location, first_seen_at, origin, description)
                VALUES ('u1', 'https://example.com/1', 'tk1', 'Nordic Health', 'nordic health', 'Data Analyst', 'Berlin', ?, 'greenhouse', 'Analyze SQL dashboards.')
                """,
                (now,),
            )
            jid = int(cur.lastrowid)

        job = dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone())
        draft = {
            "language": "en",
            "slots": {
                "subject_role": "Data Analyst",
                "salutation": "Dear Hiring Team,",
                "opening": "I am writing to apply for the Data Analyst position.",
                "body_1": "I have built automated SQL dashboards and reporting pipelines.",
                "body_2": "I focus on clean data quality and clear stakeholder insights.",
                "closing": "Thank you for your time and consideration.",
                "availability_line": "Available immediately.",
                "salary_line": "",
            },
            "gate1": {"passed": True, "violations": []},
            "passed": True,
        }
        exp = export_job_bundle(conn, job, draft, settings={"profile": {"displayName": "Alex Rivera", "senderCity": "Berlin"}})
        docx_path = Path(exp["docx_path"])
        assert docx_path.is_file()
        assert docx_path.parent.is_dir()

        cleaned = cleanup_rejected_bundle(conn, jid)
        assert cleaned is True
        assert not docx_path.parent.exists()
    finally:
        conn.close()


def test_score_scope_jobs_offline_fts5(tmp_path: Path):
    conn = connect(tmp_path / "score.sqlite")
    init_schema(conn)
    now = utc_now_iso()
    try:
        with conn:
            conn.execute(
                "INSERT INTO facts (id, text, confirmed, source, category, role_id, content_hash, updated_at) VALUES ('FACT-1', 'Python FastAPI SQLite Docker engineer with 5 years backend experience', 1, 'cv', 'experience', 'r1', 'h1', ?)",
                (now,),
            )
            conn.execute(
                """
                INSERT INTO jobs (apply_url_key, apply_url, title_key, company, company_norm, title, location, first_seen_at, origin, description)
                VALUES ('u1', 'https://example.com/1', 'tk1', 'TechCo', 'techco', 'Python Backend Developer', 'Remote', ?, 'greenhouse', 'Build Python FastAPI SQLite services in Docker containers.')
                """,
                (now,),
            )
            conn.execute(
                """
                INSERT INTO jobs (apply_url_key, apply_url, title_key, company, company_norm, title, location, first_seen_at, origin, description)
                VALUES ('u2', 'https://example.com/2', 'tk2', 'BakeryCo', 'bakeryco', 'Pastry Chef', 'Vienna', ?, 'arbeitnow', 'Bake artisan sourdough bread and croissants every morning.')
                """,
                (now,),
            )
        res = score_and_rerank_jobs(
            conn,
            [1, 2],
            settings={
                "profile": {"primaryTrackKeywords": ["Python", "FastAPI", "Docker"], "targetRoles": ["Backend Developer"]},
                "stages": {"embeddingsEnabled": False, "rerankEnabled": False},
            },
        )
        results = res["results"]
        assert len(results) == 2
        assert results[0]["job_id"] == 1
        assert results[0]["calibrated_score"] > results[1]["calibrated_score"]
    finally:
        conn.close()
