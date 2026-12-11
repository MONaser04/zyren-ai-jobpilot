"""Optional Decision Gate + Stage 5 Full-Posting Eligibility Verifier with Negation-Trap Guard."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from typing import Any, Final, Sequence

from backend.core.database import utc_now_iso
from backend.core.events import event_bus
from backend.core.providers import UniversalModelRouter
from backend.core.ratelimit import ProviderRateLimiter
from backend.core.textnorm import normalize_text, scrub_contact_pii
from backend.services.scoring import load_confirmed_facts

logger = logging.getLogger(__name__)

_NEGATION_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:nicht|kein\w*|ohne|weder|not|no|never|without|neither|nor|optional|unnecessary)\b",
    re.IGNORECASE,
)
_WAIVED_CUE_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:erforderlich|notwendig|zwingend|nötig|vorausgesetzt|pflicht|kenntnisse|erfahrung|required|needed|mandatory|experience)\b",
    re.IGNORECASE,
)
_PROHIBITION_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:nicht\s+(?:möglich|zulässig|gestattet|vorgesehen|geeignet)|not\s+(?:possible|eligible|permitted|allowed)|no\s+remote)\b",
    re.IGNORECASE,
)

ELIGIBILITY_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "eligibility_verdict": {"type": "string", "enum": ["ELIGIBLE", "INELIGIBLE", "UNCLEAR"]},
        "disqualifier_quote": {"type": ["string", "null"]},
        "reason": {"type": "string"},
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "requirement": {"type": "string"},
                    "kind": {"type": "string", "enum": ["must_have", "nice_to_have", "constraint"]},
                    "status": {"type": "string", "enum": ["met", "gap", "unclear"]},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                    "quote": {"type": ["string", "null"]},
                },
                "required": ["requirement", "kind", "status", "fact_ids", "quote"],
            },
        },
    },
    "required": ["eligibility_verdict", "disqualifier_quote", "reason", "requirements"],
}


def format_scrubbed_facts(facts: Sequence[dict[str, Any]]) -> str:
    return "\n".join(f"- [{f['id']}] {scrub_contact_pii(normalize_text(str(f['text'])))}" for f in facts)


def build_full_posting_text(job: dict[str, Any]) -> str:
    parts = [
        f"Title: {job.get('title', '')}",
        f"Company: {job.get('company', '')}",
        f"Location: {job.get('location', '')}",
        f"Work Mode: {job.get('work_mode', '')}",
        f"Employment: {job.get('employment_type', '')}",
    ]
    if job.get("skills"):
        parts.append(f"Skills: {job['skills']}")
    if job.get("description"):
        parts.append(str(job["description"]))
    return "\n\n".join(p for p in parts if p)


def verify_eligibility_verdict(
    parsed: dict[str, Any] | None,
    posting_text: str,
    confirmed_fact_ids: set[str],
) -> dict[str, Any]:
    """Enforce strict verbatim quote verification + negation-trap guard."""
    if not isinstance(parsed, dict):
        return {
            "verdict": "UNCLEAR",
            "quote": None,
            "reason": "Analyzer returned unparseable output; flagged UNCLEAR for manual review.",
            "requirements": [],
        }

    raw_verdict = str(parsed.get("eligibility_verdict") or "UNCLEAR").upper()
    reason = normalize_text(str(parsed.get("reason") or "")) or "Evaluated against Career Vault."
    raw_quote = normalize_text(str(parsed.get("disqualifier_quote") or "")).strip("\"'„“«»")

    sanitized_reqs: list[dict[str, Any]] = []
    for item in parsed.get("requirements") or []:
        if not isinstance(item, dict):
            continue
        valid_fids = [fid for fid in (item.get("fact_ids") or []) if fid in confirmed_fact_ids]
        status = str(item.get("status") or "unclear")
        if item.get("fact_ids") and not valid_fids and status == "met":
            status = "unclear"
        sanitized_reqs.append({
            "requirement": normalize_text(str(item.get("requirement") or "")),
            "kind": str(item.get("kind") or "must_have"),
            "status": status,
            "fact_ids": valid_fids,
            "quote": normalize_text(str(item.get("quote") or "")) or None,
        })

    norm_posting = normalize_text(posting_text)
    if raw_verdict == "ELIGIBLE":
        if raw_quote:
            return {"verdict": "UNCLEAR", "quote": None, "reason": f"{reason} [ELIGIBLE unexpectedly included quote]", "requirements": sanitized_reqs}
        return {"verdict": "ELIGIBLE", "quote": None, "reason": reason, "requirements": sanitized_reqs}

    if raw_verdict == "UNCLEAR":
        return {"verdict": "UNCLEAR", "quote": None, "reason": reason, "requirements": sanitized_reqs}

    # INELIGIBLE must prove verbatim disqualifier_quote + pass negation-trap check
    if not raw_quote or len(raw_quote) < 10 or len(raw_quote.split()) < 2:
        return {"verdict": "UNCLEAR", "quote": None, "reason": f"{reason} [Downgraded: missing/short disqualifier quote]", "requirements": sanitized_reqs}

    idx = norm_posting.find(raw_quote)
    if idx == -1:
        return {"verdict": "UNCLEAR", "quote": None, "reason": f"{reason} [Downgraded: quote not verbatim in posting]", "requirements": sanitized_reqs}

    window = norm_posting[max(0, idx - 45) : min(len(norm_posting), idx + len(raw_quote) + 45)]
    if _NEGATION_RE.search(window) and not (_PROHIBITION_RE.search(window) and not _WAIVED_CUE_RE.search(window)):
        return {"verdict": "UNCLEAR", "quote": None, "reason": f"{reason} [Downgraded: negation-trap guard triggered]", "requirements": sanitized_reqs}

    return {"verdict": "INELIGIBLE", "quote": raw_quote, "reason": reason, "requirements": sanitized_reqs}


def run_optional_decision_gate(
    conn: sqlite3.Connection,
    job_ids: Sequence[int],
    *,
    settings: dict[str, Any],
    router: UniversalModelRouter,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Optional fast Google gemini-decision-1 pre-screen ONLY on user-scoped clean jobs."""
    stages_cfg = settings.get("stages") or {}
    if not (bool(stages_cfg.get("decisionGateEnabled", False)) and router.is_role_enabled("decision_gate")):
        return {"enabled": False, "evaluated": 0, "ineligible": 0}
    if not job_ids:
        return {"enabled": True, "evaluated": 0, "ineligible": 0}

    ph = ", ".join("?" for _ in job_ids)
    rows = conn.execute(
        f"SELECT id, title, company, location, work_mode, employment_type, description FROM jobs WHERE id IN ({ph})",
        [int(x) for x in job_ids],
    ).fetchall()
    filters_json = json.dumps(settings.get("filters") or {}, ensure_ascii=False)
    questions = {
        "overall_verdict": {
            "type": "choice",
            "instructions": "Evaluate whether this job violates any explicit mandatory candidate hard constraint.",
            "criteria": {
                "eligible": "Compatible with candidate constraints.",
                "unclear": "Ambiguous or missing details.",
                "ineligible": "Explicitly violates >=1 mandatory constraint.",
            },
        }
    }

    evaluated = 0
    ineligible = 0
    now_iso = utc_now_iso()
    for r in rows:
        jid = int(r["id"])
        txt = f"CONSTRAINTS: {filters_json}\nJOB: {r['title']} at {r['company']} ({r['location']})\n{str(r['description'] or '')[:2200]}"
        fp = hashlib.sha256(txt.encode("utf-8")).hexdigest()[:20]
        try:
            resp = router.call_google_decision(conn, txt, questions)
            ov = (resp.get("answers") or {}).get("overall_verdict") or {}
            choice = str(ov.get("choice") or "unclear").upper()
            conf = float(ov.get("confidence") or 0.0)
            verdict = "INELIGIBLE" if (choice == "INELIGIBLE" and conf >= 0.85) else ("ELIGIBLE" if choice == "ELIGIBLE" else "UNCLEAR")
            if verdict == "INELIGIBLE":
                ineligible += 1
            evaluated += 1
            with conn:
                conn.execute(
                    """
                    INSERT INTO job_evaluations (job_id, decision_verdict, decision_confidence, decision_quote, decision_fp, decision_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET
                        decision_verdict = excluded.decision_verdict,
                        decision_confidence = excluded.decision_confidence,
                        decision_quote = excluded.decision_quote,
                        decision_fp = excluded.decision_fp,
                        decision_at = excluded.decision_at
                    """,
                    (jid, verdict, conf, f"gemini-decision-1 ({choice}, conf={conf:.2f})", fp, now_iso),
                )
        except Exception as exc:
            logger.warning("Decision gate skipped job %s: %s", jid, exc)
            break
    event_bus.publish("decision_gate_done", {"evaluated": evaluated, "ineligible": ineligible}, run_id=run_id, conn=conn)
    return {"enabled": True, "evaluated": evaluated, "ineligible": ineligible}


def run_stage5_eligibility(
    conn: sqlite3.Connection,
    job_ids: Sequence[int],
    *,
    settings: dict[str, Any],
    router: UniversalModelRouter | None = None,
    limit: int | None = None,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Run deep Stage 5 Career Vault audit strictly on scoped shortlisted jobs."""
    active_router = router or UniversalModelRouter()
    stages_cfg = settings.get("stages") or {}
    if not (bool(stages_cfg.get("eligibilityEnabled", True)) and active_router.is_role_enabled("analyzer")):
        return {"enabled": False, "processed": 0, "verdicts": {"ELIGIBLE": 0, "INELIGIBLE": 0, "UNCLEAR": 0}}
    if not job_ids:
        return {"enabled": True, "processed": 0, "verdicts": {"ELIGIBLE": 0, "INELIGIBLE": 0, "UNCLEAR": 0}}

    facts_ver, facts_list = load_confirmed_facts(conn)
    confirmed_ids = {str(f["id"]) for f in facts_list}
    facts_block = format_scrubbed_facts(facts_list)
    constraints_json = json.dumps(settings.get("filters") or {}, ensure_ascii=False)

    ph = ", ".join("?" for _ in job_ids)
    rows = conn.execute(
        f"""
        SELECT j.*, ev.calibrated_score, ev.tier, ev.eligibility_fp, ev.decision_verdict
          FROM jobs j
          LEFT JOIN job_evaluations ev ON ev.job_id = j.id
         WHERE j.id IN ({ph})
         ORDER BY COALESCE(ev.calibrated_score, 0) DESC, j.id DESC
        """,
        [int(x) for x in job_ids],
    ).fetchall()

    verdicts = {"ELIGIBLE": 0, "INELIGIBLE": 0, "UNCLEAR": 0}
    processed = 0
    errors: list[str] = []

    for r in rows:
        if limit is not None and processed >= limit:
            break
        job = dict(r)
        jid = int(job["id"])
        if str(job.get("decision_verdict") or "") == "INELIGIBLE":
            continue
        posting_text = build_full_posting_text(job)
        fp = hashlib.sha256(f"v{facts_ver}:{posting_text}".encode("utf-8")).hexdigest()[:24]
        if str(job.get("eligibility_fp") or "") == fp:
            continue

        system_prompt = (
            "You are a conservative, truthful job-eligibility auditor. Compare the job posting ONLY against "
            "the candidate's confirmed Career Vault facts and constraints JSON.\n"
            "Rules:\n"
            "- Output ELIGIBLE, INELIGIBLE, or UNCLEAR.\n"
            "- Watch for negated requirements ('no experience required', 'keine Kenntnisse nötig') — NEVER disqualify for negated terms.\n"
            "- If INELIGIBLE, `disqualifier_quote` MUST be an exact verbatim substring from the posting.\n"
            "- If ELIGIBLE, `disqualifier_quote` MUST be null.\n"
            "- Cite ONLY existing [FACT-n] IDs in `requirements[].fact_ids`.\n"
            "- Return strictly valid JSON matching the schema."
        )
        user_prompt = (
            f"Candidate constraints:\n{constraints_json}\n\n"
            f"Confirmed Career Vault facts:\n{facts_block}\n\n"
            f"Full job posting:\n{posting_text[:14000]}"
        )
        try:
            comp = active_router.complete_json(
                conn,
                "analyzer",
                [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                schema=ELIGIBILITY_SCHEMA,
                schema_name="eligibility_audit",
                temperature=0.0,
            )
            verified = verify_eligibility_verdict(comp.parsed, posting_text, confirmed_ids)
            ProviderRateLimiter.record_usage(conn, ai_passes=1)
            now_iso = utc_now_iso()
            with conn:
                conn.execute(
                    """
                    INSERT INTO job_evaluations (
                        job_id, eligibility_verdict, eligibility_quote, eligibility_reason,
                        requirements_json, eligibility_fp, eligibility_at, analyzer_model, same_family_degraded
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET
                        eligibility_verdict = excluded.eligibility_verdict,
                        eligibility_quote = excluded.eligibility_quote,
                        eligibility_reason = excluded.eligibility_reason,
                        requirements_json = excluded.requirements_json,
                        eligibility_fp = excluded.eligibility_fp,
                        eligibility_at = excluded.eligibility_at,
                        analyzer_model = excluded.analyzer_model,
                        same_family_degraded = excluded.same_family_degraded
                    """,
                    (
                        jid,
                        verified["verdict"],
                        verified["quote"],
                        verified["reason"],
                        json.dumps(verified["requirements"], ensure_ascii=False),
                        fp,
                        now_iso,
                        comp.model_used,
                        1 if comp.same_family_degraded else 0,
                    ),
                )
            verdicts[verified["verdict"]] += 1
            processed += 1
            event_bus.publish(
                "eligibility_job_done",
                {"job_id": jid, "title": job["title"], "company": job["company"], "verdict": verified["verdict"]},
                run_id=run_id,
                conn=conn,
            )
        except Exception as exc:
            errors.append(f"job {jid}: {exc}")
            logger.warning("Stage 5 eligibility failed on job %s: %s", jid, exc)
            if len(errors) >= 3:
                break

    return {"enabled": True, "processed": processed, "verdicts": verdicts, "errors": errors}
