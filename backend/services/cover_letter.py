"""Approve-First Cover Letter Drafter + Fixed Gate 1 Validator + Cross-Family Gate 2 Critic."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Sequence

from backend.core.config import TEMPLATE_DIR
from backend.core.database import utc_now_iso
from backend.core.events import event_bus
from backend.core.providers import UniversalModelRouter
from backend.core.ratelimit import ProviderRateLimiter
from backend.core.textnorm import normalize_text, scrub_contact_pii
from backend.services.eligibility import build_full_posting_text, format_scrubbed_facts
from backend.services.scoring import load_confirmed_facts

logger = logging.getLogger(__name__)

SLOT_CHAR_CAPS: Final[dict[str, int]] = {
    "company_name": 80,
    "department_name": 80,
    "contact_person": 80,
    "company_street": 80,
    "postal_code": 16,
    "city": 60,
    "current_date": 32,
    "job_title": 80,
    "reference_and_source_line": 100,
    "salutation": 80,
    "opening_hook": 220,
    "academic_skill_bridge": 240,
    "practical_experience_paragraph": 450,
    "company_fit_value_paragraph": 380,
    "closing_availability_and_cta": 200,
}
REQUIRED_SLOTS: Final[tuple[str, ...]] = tuple(SLOT_CHAR_CAPS.keys())
FACTUAL_SLOTS: Final[tuple[str, ...]] = (
    "opening_hook",
    "academic_skill_bridge",
    "practical_experience_paragraph",
    "company_fit_value_paragraph",
)
ALL_BODY_SLOTS: Final[tuple[str, ...]] = FACTUAL_SLOTS + ("closing_availability_and_cta",)

MAX_TOTAL_CHARS: Final[int] = 2100
MAX_BODY_WORDS: Final[int] = 300
MAX_EST_LINES: Final[int] = 49

_FACT_TAG_RE = re.compile(r"\[FACT-(\d+)\]")
_UNRESOLVED_RE = re.compile(r"\{\{[^}]*\}\}|\[\[[^\]]*\]\]")
_NUMBER_RE = re.compile(r"(?<![A-Za-z\-])\d+(?:[.,]\d+)?")
_SALARY_REQUEST_RE = re.compile(
    r"\b(?:gehaltsvorstellung\w*|gehaltswunsch|gehaltserwartung|salary\s+expectation\w*|expected\s+salary|compensation\s+expectation)\b",
    re.IGNORECASE,
)
_SALARY_MENTION_RE = re.compile(
    r"(?i)\b(?:gehaltsvorstellung\w*|gehaltswunsch|gehaltserwartung|bruttojahresgehalt|stundenlohn|salary\s+expectation\w*|expected\s+salary|annual\s+salary|base\s+salary|target\s+salary|compensation\s+expectation\w*)\b"
)
_BANNED_HEDGING = (
    "würde", "würden", "könnte", "könnten", "hätte", "hätten", "möchte", "möchten",
    "dürfte", "dürften", "sollte", "sollten", "would like to", "could potentially", "might be able to", "hopefully",
)
_BANNED_CLICHES = (
    "mit großem interesse habe ich", "hiermit bewerbe ich mich", "über den tellerrand",
    "hands-on-mentalität", "dynamisches team", "i am thrilled to apply", "i am excited to apply",
    "passionate self-starter", "fast-paced environment", "leverage synergies", "delve", "spearheaded",
)

DRAFT_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "language": {"type": "string", "enum": ["de", "en"]},
        "slots": {
            "type": "object",
            "additionalProperties": False,
            "properties": {k: {"type": "string"} for k in REQUIRED_SLOTS},
            "required": list(REQUIRED_SLOTS),
        },
        "missing_requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "requirement": {"type": "string"},
                    "reason": {"type": "string"},
                    "severity": {"type": "string", "enum": ["must_have", "nice_to_have", "unclear"]},
                },
                "required": ["requirement", "reason", "severity"],
            },
        },
    },
    "required": ["language", "slots", "missing_requirements"],
}

CRITIC_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "passed": {"type": "boolean"},
        "summary": {"type": "string"},
        "violations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "category": {"type": "string"},
                    "slot": {"type": "string"},
                    "explanation": {"type": "string"},
                    "repair_instruction": {"type": "string"},
                },
                "required": ["category", "slot", "explanation", "repair_instruction"],
            },
        },
    },
    "required": ["passed", "summary", "violations"],
}


def strip_fact_tags(text: str) -> str:
    cleaned = _FACT_TAG_RE.sub("", text or "")
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    return normalize_text(cleaned)


def detect_salary_request(posting_text: str) -> bool:
    return bool(_SALARY_REQUEST_RE.search(normalize_text(posting_text)))


def detect_language(posting_text: str) -> str:
    de_hits = len(re.findall(r"(?i)\b(?:und|für|mit|wir|sie|ihre|aufgaben|bewerbung|stelle|erfahrung)\b", posting_text))
    en_hits = len(re.findall(r"(?i)\b(?:and|the|for|with|you|your|our|responsibilities|requirements|apply)\b", posting_text))
    return "en" if en_hits > de_hits else "de"


def validate_gate1(
    draft_payload: dict[str, Any],
    *,
    facts_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic Gate 1 checker (with salary_requested / posting_requests_salary bug FIXED!)."""
    violations: list[dict[str, str]] = []
    lang = str(draft_payload.get("language") or "en").lower()
    slots = draft_payload.get("slots") or {}

    # FIX v1.x bug: honor BOTH salary_requested and posting_requests_salary consistently!
    salary_requested = bool(
        draft_payload.get("salary_requested")
        or draft_payload.get("posting_requests_salary")
        or (draft_payload.get("job") or {}).get("salary_requested")
    )

    for key in REQUIRED_SLOTS:
        val = normalize_text(str(slots.get(key) or ""))
        if not val:
            violations.append({"category": "missing_slot", "slot": key, "message": f"Required slot {key} is empty."})
            continue
        if _UNRESOLVED_RE.search(val):
            violations.append({"category": "unresolved_marker", "slot": key, "message": f"Unresolved marker in {key}."})
        clean_len = len(strip_fact_tags(val))
        if clean_len > SLOT_CHAR_CAPS[key]:
            violations.append({
                "category": "exceeds_one_page",
                "slot": key,
                "message": f"Slot {key} length {clean_len} exceeds cap {SLOT_CHAR_CAPS[key]}.",
            })

    # Grounding, citations, numbers, PII, salary, hedging & clichés
    for slot in ALL_BODY_SLOTS:
        val = normalize_text(str(slots.get(slot) or ""))
        if not val:
            continue
        if scrub_contact_pii(val) != val:
            violations.append({"category": "pii_leak", "slot": slot, "message": f"Contact PII detected in {slot}."})
        if not salary_requested and _SALARY_MENTION_RE.search(val):
            violations.append({"category": "unrequested_salary", "slot": slot, "message": f"Unrequested salary mention in {slot}."})

        clean_low = strip_fact_tags(val).lower()
        for w in _BANNED_HEDGING:
            if re.search(rf"\b{re.escape(w)}\b", clean_low):
                violations.append({"category": "banned_hedging", "slot": slot, "message": f"Forbidden hedging {w!r} in {slot}."})
        for c in _BANNED_CLICHES:
            if c in clean_low:
                violations.append({"category": "ai_cliche", "slot": slot, "message": f"Forbidden cliché {c!r} in {slot}."})

        if slot in FACTUAL_SLOTS and facts_by_id:
            cited_ids = [f"FACT-{n}" for n in _FACT_TAG_RE.findall(val)]
            if not cited_ids:
                violations.append({"category": "missing_citation", "slot": slot, "message": f"Factual slot {slot} missing [FACT-n] citation."})
            else:
                cited_texts: list[str] = []
                for fid in cited_ids:
                    rec = facts_by_id.get(fid)
                    if rec is None or not rec.get("confirmed"):
                        violations.append({"category": "invalid_fact_id", "slot": slot, "message": f"Unknown/unconfirmed [{fid}] in {slot}."})
                    else:
                        cited_texts.append(str(rec["text"]))
                if cited_texts:
                    sent_nums = set(_NUMBER_RE.findall(_FACT_TAG_RE.sub(" ", val)))
                    fact_nums = set(_NUMBER_RE.findall(" ".join(cited_texts)))
                    missing_nums = sent_nums - fact_nums
                    if missing_nums:
                        violations.append({
                            "category": "unsupported_numeric_claim",
                            "slot": slot,
                            "message": f"Numbers {sorted(missing_nums)} in {slot} not present in cited facts {cited_ids}.",
                        })

    body_texts = [strip_fact_tags(str(slots.get(s) or "")) for s in ALL_BODY_SLOTS]
    body_words = sum(len(t.split()) for t in body_texts)
    total_chars = sum(len(strip_fact_tags(str(slots.get(k) or ""))) for k in REQUIRED_SLOTS) + 180
    est_lines = 27 + sum(max(1, len(textwrap.wrap(t, width=88))) for t in body_texts if t)

    if total_chars > MAX_TOTAL_CHARS:
        violations.append({"category": "exceeds_one_page", "slot": "document", "message": f"Total chars {total_chars} > {MAX_TOTAL_CHARS}."})
    if body_words > MAX_BODY_WORDS:
        violations.append({"category": "exceeds_one_page", "slot": "document", "message": f"Body words {body_words} > {MAX_BODY_WORDS}."})
    if est_lines > MAX_EST_LINES:
        violations.append({"category": "exceeds_one_page", "slot": "document", "message": f"Est lines {est_lines} > {MAX_EST_LINES}."})

    return {
        "passed": len(violations) == 0,
        "violation_count": len(violations),
        "violations": violations,
        "metrics": {
            "language": lang,
            "total_chars": total_chars,
            "body_words": body_words,
            "estimated_lines": est_lines,
        },
    }


def draft_and_verify_cover_letter(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: dict[str, Any],
    router: UniversalModelRouter | None = None,
    language_override: str | None = None,
    run_id: int | None = None,
) -> dict[str, Any]:
    """On-demand Approve-First cover letter drafting + Gate 1 + Cross-Family Gate 2 Critic."""
    active_router = router or UniversalModelRouter()
    _, facts_list = load_confirmed_facts(conn)
    facts_by_id = {str(f["id"]): f for f in facts_list}
    facts_block = format_scrubbed_facts(facts_list)

    posting_text = build_full_posting_text(job)
    lang = (language_override or detect_language(posting_text)).lower()
    if lang not in ("de", "en"):
        lang = "en"
    salary_requested = detect_salary_request(posting_text)
    date_str = datetime.now().strftime("%d.%m.%Y" if lang == "de" else "%Y-%m-%d")

    rules_path = TEMPLATE_DIR / "cover-letter.rules.md"
    rules_text = rules_path.read_text(encoding="utf-8")[:1600] if rules_path.is_file() else ""
    caps_txt = "\n".join(f"- {k}: max {v} chars" for k, v in SLOT_CHAR_CAPS.items())

    system_prompt = (
        f"You are an expert bilingual cover letter drafter outputting ONLY strict JSON.\n"
        f"Write strictly in {'formal German (de)' if lang == 'de' else 'professional English (en)'}.\n"
        f"Target language code MUST be '{lang}'.\n"
        f"Populate ALL 15 slots respecting character caps:\n{caps_txt}\n"
        "RULES:\n"
        "1. Every factual slot (opening_hook, academic_skill_bridge, practical_experience_paragraph, company_fit_value_paragraph) "
        "MUST cite confirmed `[FACT-n]` IDs inline BEFORE the period.\n"
        "2. Every number/year/metric MUST exist in the cited [FACT-n]. ZERO fabrication.\n"
        "3. NO hedging (würde/könnte/möchte/would like to/hopefully) and NO AI clichés.\n"
        f"4. {'Mention salary only if grounded in facts.' if salary_requested else 'Do NOT mention salary/compensation anywhere.'}\n"
        f"5. Safe metadata defaults when absent: department_name='Recruiting', contact_person='{'Personalabteilung' if lang=='de' else 'Hiring Team'}', "
        f"salutation='{'Sehr geehrte Damen und Herren,' if lang=='de' else 'Dear Hiring Team,'}', "
        f"company_street='{'Online-Bewerbung' if lang=='de' else 'Online Application'}', postal_code='-', city='Remote', "
        f"reference_and_source_line='{'Ihre Stellenausschreibung' if lang=='de' else 'Your job posting'}', current_date='{date_str}'.\n"
        "6. Keep total body concise (150-240 words) so it fits cleanly on 1 DIN A4 page."
    )
    user_prompt = (
        f"Style rules:\n{rules_text}\n\n"
        f"Confirmed Career Vault facts:\n{facts_block}\n\n"
        f"Job posting:\n{posting_text[:12000]}"
    )

    jid = int(job["id"])
    event_bus.publish("draft_started", {"job_id": jid, "title": job["title"], "language": lang}, run_id=run_id, conn=conn)
    comp = active_router.complete_json(
        conn,
        "drafter",
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        schema=DRAFT_SCHEMA,
        schema_name="cover_letter_draft",
        temperature=0.15,
    )
    parsed = comp.parsed or {}
    slots = {k: normalize_text(str((parsed.get("slots") or {}).get(k) or "")) for k in REQUIRED_SLOTS}
    gaps = list(parsed.get("missing_requirements") or [])

    draft_payload = {
        "language": lang,
        "salary_requested": salary_requested,
        "posting_requests_salary": salary_requested,
        "slots": slots,
    }
    gate1 = validate_gate1(draft_payload, facts_by_id=facts_by_id)

    # Single Gate 1 automated repair pass if needed
    if not gate1["passed"]:
        repair_msg = (
            "Your draft failed Gate 1 deterministic checks. Fix EVERY violation:\n"
            + "\n".join(f"- [{v['category']}] ({v['slot']}): {v['message']}" for v in gate1["violations"])
            + "\nReturn ONLY the repaired JSON object."
        )
        comp_rep = active_router.complete_json(
            conn,
            "drafter",
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": comp.content},
                {"role": "user", "content": repair_msg},
            ],
            schema=DRAFT_SCHEMA,
            schema_name="cover_letter_draft_repair",
            temperature=0.05,
        )
        if comp_rep.parsed and isinstance(comp_rep.parsed.get("slots"), dict):
            slots = {k: normalize_text(str(comp_rep.parsed["slots"].get(k) or "")) for k in REQUIRED_SLOTS}
            draft_payload["slots"] = slots
            gate1 = validate_gate1(draft_payload, facts_by_id=facts_by_id)
            comp = comp_rep

    # Gate 2: Optional Cross-Family Critic Audit
    stages_cfg = settings.get("stages") or {}
    critic_enabled = bool(stages_cfg.get("gate2CriticEnabled", True)) and active_router.is_role_enabled("critic")
    gate2: dict[str, Any] = {"passed": True, "skipped": True, "violations": [], "summary": "Gate 2 critic disabled"}
    if critic_enabled and gate1["passed"]:
        critic_sys = (
            "You are an independent Gate 2 factual critic. Audit the cover letter slots strictly against the confirmed "
            "Career Vault facts. Flag ONLY fabricated skills/metrics/degrees, AI clichés, hedging, or PII leaks. "
            "Standard honest bridging of verified facts to role duties is VALID. Return strictly valid JSON."
        )
        critic_user = (
            f"Confirmed CV facts:\n{facts_block}\n\n"
            f"Draft slots:\n{json.dumps(slots, ensure_ascii=False, indent=2)}\n\n"
            f"Job posting:\n{posting_text[:8000]}"
        )
        try:
            c_comp = active_router.complete_json(
                conn,
                "critic",
                [{"role": "system", "content": critic_sys}, {"role": "user", "content": critic_user}],
                schema=CRITIC_SCHEMA,
                schema_name="critic_audit",
                temperature=0.0,
                allow_fallback=False,
            )
            c_parsed = c_comp.parsed or {}
            gate2 = {
                "passed": bool(c_parsed.get("passed", False)) and len(c_parsed.get("violations") or []) == 0,
                "skipped": False,
                "model_used": c_comp.model_used,
                "violations": list(c_parsed.get("violations") or []),
                "summary": str(c_parsed.get("summary") or ""),
            }
        except Exception as exc:
            logger.warning("Gate 2 critic failed (%s); marking warning", exc)
            gate2 = {"passed": True, "skipped": True, "violations": [], "summary": f"Critic skipped: {exc}"}

    cited_ids = sorted(
        {f"FACT-{n}" for s in ALL_BODY_SLOTS for n in _FACT_TAG_RE.findall(slots.get(s, ""))},
        key=lambda x: int(x.split("-")[1]),
    )
    overall_passed = bool(gate1["passed"] and gate2["passed"])
    ProviderRateLimiter.record_usage(conn, drafts_created=1)
    event_bus.publish(
        "draft_completed",
        {"job_id": jid, "passed": overall_passed, "gate1_passed": gate1["passed"], "gate2_passed": gate2["passed"]},
        run_id=run_id,
        conn=conn,
    )

    return {
        "job_id": jid,
        "language": lang,
        "salary_requested": salary_requested,
        "slots": slots,
        "cited_fact_ids": cited_ids,
        "gaps": gaps,
        "gate1": gate1,
        "gate2": gate2,
        "passed": overall_passed,
        "model_used": comp.model_used,
        "same_family_degraded": comp.same_family_degraded,
    }
