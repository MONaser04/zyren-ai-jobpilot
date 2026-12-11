"""Self-contained CV Onboarding Wizard: strict PDF/DOCX CV parsing, supplemental docs/links, Career Vault & auto-profile."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any, Final

import docx
import httpx
from pypdf import PdfReader

from backend.core.config import UPLOADS_DIR, load_settings, save_local_settings
from backend.core.database import utc_now_iso
from backend.core.events import event_bus
from backend.core.providers import UniversalModelRouter
from backend.core.textnorm import normalize_text, normalized_hash, scrub_contact_pii

logger = logging.getLogger(__name__)

ALLOWED_PRIMARY_CV_EXTS: Final[frozenset[str]] = frozenset({".pdf", ".docx"})
ALLOWED_SUPPLEMENTAL_EXTS: Final[frozenset[str]] = frozenset({".pdf", ".docx", ".txt", ".md"})

_PII_PREFIXES: Final[tuple[str, ...]] = (
    "name:", "anschrift:", "adresse:", "address:", "telefon", "tel:", "phone:",
    "whatsapp", "email:", "e-mail:", "geburtsdatum", "date of birth", "dob:",
)
_EMAIL_FIND_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_GITHUB_URL_RE = re.compile(r"https?://(?:www\.)?github\.com/([A-Za-z0-9\-_]+)", re.IGNORECASE)
_LINKEDIN_URL_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/in/([A-Za-z0-9\-_%]+)", re.IGNORECASE)

_SECTION_MAP: Final[dict[str, str]] = {
    "education": "education",
    "akademische ausbildung": "education",
    "ausbildung": "education",
    "experience": "experience",
    "work experience": "experience",
    "berufserfahrung": "experience",
    "projects": "projects",
    "weiterbildung & selbststudium": "projects",
    "skills": "skills",
    "skills & languages": "skills",
    "it-kenntnisse und sprachen": "skills",
    "languages": "languages",
    "sprachen": "languages",
    "certifications": "certifications",
    "zertifikate": "certifications",
    "volunteering": "volunteering",
    "ehrenamtliches engagement": "volunteering",
}


def extract_text_from_docx(raw_bytes: bytes) -> tuple[str, list[dict[str, str]]]:
    """Extract full text and atomic fact candidates from a .docx CV/document."""
    doc = docx.Document(io.BytesIO(raw_bytes))
    lines: list[str] = []
    facts: list[dict[str, str]] = []
    section = "general"

    def _add_fact(txt: str, sec: str) -> None:
        clean = normalize_text(txt)
        if not clean or len(clean) < 6:
            return
        low = clean.lower()
        if any(low.startswith(p) for p in _PII_PREFIXES):
            return
        scrubbed = scrub_contact_pii(clean)
        if scrubbed and "[REDACTED_" not in scrubbed:
            facts.append({"text": scrubbed, "category": sec, "source": f"primary_cv:{sec}"})

    for block in doc.element.body.iterchildren():
        tag = block.tag.split("}")[-1]
        if tag == "p":
            txt = normalize_text("".join(block.itertext()))
            if not txt:
                continue
            lines.append(txt)
            mapped = _SECTION_MAP.get(txt.lower().rstrip(":"))
            if mapped:
                section = mapped
                continue
            _add_fact(txt, section)
        elif tag == "tbl":
            for tr in block.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr"):
                cells_txt: list[str] = []
                seen_tc: set[int] = set()
                for tc in tr.findall("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tc"):
                    if id(tc) in seen_tc:
                        continue
                    seen_tc.add(id(tc))
                    paras = [
                        normalize_text("".join(p.itertext()))
                        for p in tc.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
                    ]
                    paras = [p for p in paras if p]
                    if paras:
                        cells_txt.append(" | ".join(paras))
                if not cells_txt:
                    continue
                row_line = " — ".join(cells_txt)
                lines.append(row_line)
                if section == "skills" and len(cells_txt) >= 2:
                    cat_label = cells_txt[0].rstrip(":")
                    for part in re.split(r"[,|;]\s*", cells_txt[1]):
                        if part.strip():
                            _add_fact(f"{cat_label}: {part.strip()}", "skills")
                elif len(cells_txt) >= 2:
                    period = cells_txt[0]
                    for sub in cells_txt[1].split(" | "):
                        _add_fact(f"{period}: {sub}", section)
                else:
                    _add_fact(row_line, section)

    return "\n".join(lines), facts


def extract_text_from_pdf(raw_bytes: bytes) -> tuple[str, list[dict[str, str]]]:
    """Extract readable text and atomic fact candidates from a .pdf CV/document."""
    reader = PdfReader(io.BytesIO(raw_bytes))
    all_lines: list[str] = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        for ln in page_text.splitlines():
            clean = normalize_text(ln)
            if clean:
                all_lines.append(clean)

    facts: list[dict[str, str]] = []
    section = "general"
    for ln in all_lines:
        mapped = _SECTION_MAP.get(ln.lower().rstrip(":"))
        if mapped:
            section = mapped
            continue
        low = ln.lower()
        if any(low.startswith(p) for p in _PII_PREFIXES):
            continue
        if len(ln) < 8:
            continue
        cleaned = re.sub(r"^[•\-\*▪◦]\s*", "", ln).strip()
        scrubbed = scrub_contact_pii(cleaned)
        if scrubbed and "[REDACTED_" not in scrubbed:
            facts.append({"text": scrubbed, "category": section, "source": f"primary_cv:{section}"})

    return "\n".join(all_lines), facts


def _deduplicate_facts(raw_facts: list[dict[str, str]], *, max_facts: int = 80) -> list[dict[str, str]]:
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in raw_facts:
        txt = normalize_text(item.get("text"))
        if not txt or len(txt) < 6:
            continue
        h = normalized_hash(txt)
        if h in seen:
            continue
        seen.add(h)
        unique.append({
            "text": txt,
            "category": str(item.get("category") or "general"),
            "source": str(item.get("source") or "primary_cv"),
        })
        if len(unique) >= max_facts:
            break
    return unique


def _heuristic_profile_from_cv(raw_text: str, facts: list[dict[str, str]]) -> dict[str, Any]:
    """Domain-agnostic zero-API profile inference fallback when no LLM key is configured yet."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    display_name = ""
    for ln in lines[:6]:
        if 2 <= len(ln.split()) <= 4 and "@" not in ln and not re.search(r"\d", ln):
            if ln.lower() not in _SECTION_MAP and "lebenslauf" not in ln.lower() and "curriculum" not in ln.lower() and "resume" not in ln.lower():
                display_name = ln
                break

    email_m = _EMAIL_FIND_RE.search(raw_text)
    email = email_m.group(0) if email_m else ""
    gh_m = _GITHUB_URL_RE.search(raw_text)
    github_url = f"https://github.com/{gh_m.group(1)}" if gh_m else ""
    li_m = _LINKEDIN_URL_RE.search(raw_text)
    linkedin_url = f"https://linkedin.com/in/{li_m.group(1)}" if li_m else ""

    # Extract top meaningful words/skills from skills/experience facts
    skill_tokens: list[str] = []
    seen_kw: set[str] = set()
    for f in facts:
        if f.get("category") in ("skills", "projects", "experience"):
            val = f["text"].split(":", 1)[-1]
            for piece in re.split(r"[,/|;()]+", val):
                tok = piece.strip()
                if 2 <= len(tok) <= 28 and tok.lower() not in seen_kw and not tok.isdigit():
                    seen_kw.add(tok.lower())
                    skill_tokens.append(tok)
                    if len(skill_tokens) >= 14:
                        break
        if len(skill_tokens) >= 14:
            break

    header_parts = [p for p in (display_name, email, github_url.replace("https://", "")) if p]
    return {
        "displayName": display_name,
        "headerLine": " | ".join(header_parts),
        "senderCity": "",
        "headline": " / ".join(skill_tokens[:4]) if skill_tokens else "",
        "summary": (lines[1] if len(lines) > 1 else "")[:240],
        "targetRoles": [],
        "preferredDomains": skill_tokens[:5],
        "primaryTrackKeywords": skill_tokens[:8],
        "secondaryTrackKeywords": skill_tokens[8:14],
        "links": {"github": github_url, "linkedin": linkedin_url, "portfolio": ""},
    }


def _llm_analyze_cv(
    conn: sqlite3.Connection,
    raw_text: str,
    supplemental_text: str,
    router: UniversalModelRouter | None = None,
) -> dict[str, Any] | None:
    """Use configured onboarding LLM (any BYO provider) with bounded 25s timeout so UI never hangs."""
    active_router = router or UniversalModelRouter(timeout_seconds=25.0)
    if not active_router.is_role_enabled("onboarding"):
        return None
    scrubbed_cv = scrub_contact_pii(raw_text)[:12000]
    scrubbed_sup = scrub_contact_pii(supplemental_text)[:4000]
    prompt = (
        "You are an expert career intake analyst for ANY profession worldwide.\n"
        "Analyze the uploaded CV (and optional supplemental context) and return a single strict JSON object with:\n"
        "1. `profile`: {\n"
        '   "displayName": "string (candidate name if present, else empty)",\n'
        '   "senderCity": "string (city if present, else empty)",\n'
        '   "headline": "concise professional headline matching their field",\n'
        '   "summary": "2-sentence truthful professional summary",\n'
        '   "targetRoles": ["3 to 6 realistic job titles they qualify for"],\n'
        '   "preferredDomains": ["3 to 6 domain/industry areas"],\n'
        '   "primaryTrackKeywords": ["8 to 12 core skills/tools/credentials from the CV"],\n'
        '   "secondaryTrackKeywords": ["5 to 8 adjacent/supporting skills"],\n'
        '   "completedDegrees": ["completed degrees if any"],\n'
        '   "studentStatus": "current student/enrollment status if any, else empty",\n'
        '   "languages": [{"language": "e.g. German", "cefr": "A1..C2 or Native"}],\n'
        '   "suggestedSearchQuery": "short 2-4 word search query for job boards"\n'
        "}\n"
        "2. `atomic_facts`: array of 15 to 45 single-claim, 100% factual statements strictly grounded in the CV "
        "(zero fabrication, zero contact PII like email/phone/street address). Each item:\n"
        '   {"text": "atomic claim with dates/numbers preserved", "category": "education|experience|projects|skills|languages|certifications|general"}\n'
        "Return ONLY valid JSON."
    )
    user_msg = f"PRIMARY CV TEXT:\n{scrubbed_cv}"
    if scrubbed_sup:
        user_msg += f"\n\nSUPPLEMENTAL CONTEXT:\n{scrubbed_sup}"

    try:
        res = active_router.complete_json(
            conn,
            "onboarding",
            [{"role": "system", "content": prompt}, {"role": "user", "content": user_msg}],
            schema=None,
            temperature=0.0,
        )
        return res.parsed if isinstance(res.parsed, dict) else None
    except Exception as exc:
        logger.info("LLM onboarding analysis unavailable (%s); using deterministic CV parser fallback", exc)
        return None


def _sync_facts_to_db(
    conn: sqlite3.Connection,
    facts_items: list[dict[str, str]],
    *,
    cv_filename: str,
    cv_sha256: str,
) -> tuple[int, list[dict[str, Any]]]:
    now_iso = utc_now_iso()
    records: list[dict[str, Any]] = []
    for idx, item in enumerate(facts_items, start=1):
        fid = f"FACT-{idx}"
        txt = normalize_text(item["text"])
        records.append({
            "id": fid,
            "text": txt,
            "confirmed": True,
            "category": str(item.get("category") or "general"),
            "source": str(item.get("source") or f"primary_cv:{cv_filename}"),
            "role_id": f"{item.get('category', 'general')}-{idx}",
            "content_hash": normalized_hash(txt),
        })

    blob_hash = hashlib.sha256(
        json.dumps([(r["id"], r["text"], r["confirmed"]) for r in records], ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    meta = conn.execute("SELECT facts_version FROM facts_meta WHERE id = 1").fetchone()
    next_ver = (int(meta["facts_version"]) if meta else 0) + 1

    with conn:
        conn.execute("DELETE FROM facts")
        conn.executemany(
            """
            INSERT INTO facts (id, text, confirmed, source, category, role_id, content_hash, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (r["id"], r["text"], 1, r["source"], r["category"], r["role_id"], r["content_hash"], now_iso)
                for r in records
            ],
        )
        conn.execute(
            """
            UPDATE facts_meta
               SET facts_version = ?,
                   facts_blob_hash = ?,
                   cv_filename = ?,
                   cv_sha256 = ?,
                   embed_vec = NULL,
                   updated_at = ?
             WHERE id = 1
            """,
            (next_ver, blob_hash, cv_filename, cv_sha256, now_iso),
        )
    return next_ver, records


def ingest_primary_cv(
    conn: sqlite3.Connection,
    *,
    filename: str,
    raw_bytes: bytes,
    use_llm: bool = True,
    router: UniversalModelRouter | None = None,
) -> dict[str, Any]:
    """Validate and process mandatory primary CV (.pdf or .docx ONLY), build Career Vault & auto-profile."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_PRIMARY_CV_EXTS:
        raise ValueError("Primary CV must strictly be a .pdf or .docx file.")
    if not raw_bytes or len(raw_bytes) < 64:
        raise ValueError("Uploaded CV file is empty or unreadable.")

    cv_sha = hashlib.sha256(raw_bytes).hexdigest()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    saved_path = UPLOADS_DIR / f"primary_cv{ext}"
    saved_path.write_bytes(raw_bytes)

    event_bus.publish("cv_processing", {"stage": "extracting", "filename": Path(filename).name})
    if ext == ".docx":
        raw_text, parsed_facts = extract_text_from_docx(raw_bytes)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raw_text, parsed_facts = extract_text_from_pdf(raw_bytes)
        mime = "application/pdf"

    if len(normalize_text(raw_text)) < 40:
        raise ValueError("Could not extract readable text from the uploaded CV. Please ensure it is not a scanned image-only PDF.")

    now_iso = utc_now_iso()
    with conn:
        conn.execute("DELETE FROM profile_documents WHERE doc_role = 'primary_cv'")
        conn.execute(
            """
            INSERT INTO profile_documents (doc_role, title, filename, mime_type, url, sha256, text_excerpt, created_at)
            VALUES ('primary_cv', ?, ?, ?, '', ?, ?, ?)
            """,
            (Path(filename).name, saved_path.name, mime, cv_sha, raw_text[:8000], now_iso),
        )

    # Pull any existing supplemental docs/links to enrich profile analysis
    sup_rows = conn.execute(
        "SELECT title, text_excerpt FROM profile_documents WHERE doc_role != 'primary_cv'"
    ).fetchall()
    sup_text = "\n\n".join(f"[{r['title']}] {r['text_excerpt']}" for r in sup_rows if r["text_excerpt"])

    heuristic_prof = _heuristic_profile_from_cv(raw_text, parsed_facts)
    if use_llm:
        event_bus.publish("cv_processing", {"stage": "ai_analyzing", "filename": Path(filename).name})
    ai_result = _llm_analyze_cv(conn, raw_text, sup_text, router=router) if use_llm else None

    if ai_result and isinstance(ai_result.get("atomic_facts"), list) and len(ai_result["atomic_facts"]) >= 5:
        final_facts_raw = _deduplicate_facts([
            {
                "text": str(f.get("text") or ""),
                "category": str(f.get("category") or "general"),
                "source": f"primary_cv:{f.get('category') or 'general'}",
            }
            for f in ai_result["atomic_facts"]
            if isinstance(f, dict) and f.get("text")
        ])
        used_ai = True
    else:
        final_facts_raw = _deduplicate_facts(parsed_facts)
        used_ai = False

    facts_ver, saved_facts = _sync_facts_to_db(
        conn, final_facts_raw, cv_filename=Path(filename).name, cv_sha256=cv_sha
    )

    ai_prof = (ai_result.get("profile") if isinstance(ai_result, dict) else None) or {}
    merged_profile: dict[str, Any] = {
        "displayName": str(ai_prof.get("displayName") or heuristic_prof.get("displayName") or ""),
        "headerLine": heuristic_prof.get("headerLine") or str(ai_prof.get("displayName") or ""),
        "senderCity": str(ai_prof.get("senderCity") or heuristic_prof.get("senderCity") or ""),
        "headline": str(ai_prof.get("headline") or heuristic_prof.get("headline") or ""),
        "summary": str(ai_prof.get("summary") or heuristic_prof.get("summary") or ""),
        "targetRoles": list(ai_prof.get("targetRoles") or heuristic_prof.get("targetRoles") or []),
        "preferredDomains": list(ai_prof.get("preferredDomains") or heuristic_prof.get("preferredDomains") or []),
        "primaryTrackKeywords": list(ai_prof.get("primaryTrackKeywords") or heuristic_prof.get("primaryTrackKeywords") or []),
        "secondaryTrackKeywords": list(ai_prof.get("secondaryTrackKeywords") or heuristic_prof.get("secondaryTrackKeywords") or []),
        "completedDegrees": list(ai_prof.get("completedDegrees") or []),
        "studentStatus": str(ai_prof.get("studentStatus") or ""),
        "links": heuristic_prof.get("links") or {},
    }

    save_local_settings({"profile": merged_profile, "onboarding": {"completed": True}})

    # Also update Arbeitsagentur search query automatically if suggested and user hasn't set one
    suggested_q = str(ai_prof.get("suggestedSearchQuery") or "").strip()
    if suggested_q:
        row = conn.execute("SELECT config_json FROM sources WHERE id = 'arbeitsagentur-de'").fetchone()
        if row:
            cfg_j = json.loads(row["config_json"] or "{}")
            params = dict(cfg_j.get("params") or {})
            if not params.get("was"):
                params["was"] = suggested_q
                cfg_j["params"] = params
                with conn:
                    conn.execute(
                        "UPDATE sources SET config_json = ? WHERE id = 'arbeitsagentur-de'",
                        (json.dumps(cfg_j, ensure_ascii=False),),
                    )

    event_bus.publish("cv_ready", {"filename": Path(filename).name, "facts_count": len(saved_facts), "used_ai": used_ai})
    return {
        "ok": True,
        "filename": Path(filename).name,
        "cv_filename": Path(filename).name,
        "cv_sha256": cv_sha,
        "used_ai_analysis": used_ai,
        "facts_version": facts_ver,
        "facts_count": len(saved_facts),
        "facts": saved_facts,
        "profile": merged_profile,
        "suggested_search_query": suggested_q,
    }


def _append_extra_facts(
    conn: sqlite3.Connection,
    candidates: list[dict[str, str]],
) -> int:
    """Append deduplicated facts from supplemental documents or profile links without wiping existing vault facts."""
    if not candidates:
        return 0
    existing_hashes = {
        str(r["content_hash"])
        for r in conn.execute("SELECT content_hash FROM facts").fetchall()
    }
    rows = conn.execute("SELECT id FROM facts").fetchall()
    nums = [
        int(str(r["id"]).split("-")[1])
        for r in rows
        if "-" in str(r["id"]) and str(r["id"]).split("-")[1].isdigit()
    ]
    next_num = (max(nums) if nums else 0) + 1
    now_iso = utc_now_iso()
    to_insert: list[tuple[str, str, int, str, str, str, str, str]] = []
    for item in _deduplicate_facts(candidates)[:12]:
        txt = normalize_text(item.get("text") or "")
        if len(txt) < 8:
            continue
        h = normalized_hash(txt)
        if h in existing_hashes:
            continue
        existing_hashes.add(h)
        fid = f"FACT-{next_num}"
        next_num += 1
        cat = str(item.get("category") or "projects")
        src = str(item.get("source") or "supplemental")
        to_insert.append((fid, txt, 1, src, cat, f"{cat}-{next_num}", h, now_iso))

    if to_insert:
        with conn:
            conn.executemany(
                """
                INSERT INTO facts (id, text, confirmed, source, category, role_id, content_hash, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                to_insert,
            )
            conn.execute("UPDATE facts_meta SET facts_version = facts_version + 1, embed_vec = NULL WHERE id = 1")
    return len(to_insert)


def add_supplemental_document(
    conn: sqlite3.Connection,
    *,
    filename: str,
    raw_bytes: bytes,
) -> dict[str, Any]:
    """Attach optional supporting PDF/DOCX/TXT/MD document (certificates, portfolio, transcripts)."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_SUPPLEMENTAL_EXTS:
        raise ValueError(f"Unsupported supplemental document type {ext!r}; allowed: {sorted(ALLOWED_SUPPLEMENTAL_EXTS)}")
    sha = hashlib.sha256(raw_bytes).hexdigest()
    parsed_facts: list[dict[str, str]] = []
    if ext == ".docx":
        text, parsed_facts = extract_text_from_docx(raw_bytes)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif ext == ".pdf":
        text, parsed_facts = extract_text_from_pdf(raw_bytes)
        mime = "application/pdf"
    else:
        text = normalize_text(raw_bytes.decode("utf-8", errors="replace"))
        mime = "text/plain"
        for line in text.splitlines():
            clean = scrub_contact_pii(normalize_text(line))
            if len(clean) >= 12 and "[REDACTED_" not in clean:
                parsed_facts.append({"text": clean, "category": "certifications", "source": f"doc:{Path(filename).name}"})

    now_iso = utc_now_iso()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO profile_documents (doc_role, title, filename, mime_type, url, sha256, text_excerpt, created_at)
            VALUES ('supplemental_doc', ?, ?, ?, '', ?, ?, ?)
            """,
            (Path(filename).name, Path(filename).name, mime, sha, text[:4000], now_iso),
        )
        doc_id = int(cur.lastrowid)

    facts_added = _append_extra_facts(conn, parsed_facts[:8])
    return {
        "ok": True,
        "id": doc_id,
        "filename": Path(filename).name,
        "title": Path(filename).name,
        "chars_extracted": len(text),
        "facts_added": facts_added,
    }


def add_profile_link(
    conn: sqlite3.Connection,
    *,
    url: str,
    label: str = "",
) -> dict[str, Any]:
    """Attach one or more public profile links (GitHub / LinkedIn / Portfolio); enriches public GitHub profile automatically."""
    raw_lines = [normalize_text(x) for x in re.split(r"[\r\n,]+", url or "") if normalize_text(x)]
    if not raw_lines:
        raise ValueError("Please enter a valid URL.")

    added_items: list[dict[str, Any]] = []
    total_facts_added = 0

    for idx, item_url in enumerate(raw_lines):
        clean_url = item_url
        if not clean_url.startswith(("http://", "https://")):
            clean_url = f"https://{clean_url}"
        excerpt = ""
        item_label = label.strip() if len(raw_lines) == 1 else ""
        title = item_label or clean_url
        extra_fact_candidates: list[dict[str, str]] = []

        gh_m = _GITHUB_URL_RE.search(clean_url)
        li_m = _LINKEDIN_URL_RE.search(clean_url)
        if gh_m:
            username = gh_m.group(1)
            title = item_label or f"GitHub ({username})"
            try:
                with httpx.Client(timeout=6.0, headers={"User-Agent": "ZYREN-AI-JobPilot/2.0"}) as client:
                    u_resp = client.get(f"https://api.github.com/users/{username}")
                    r_resp = client.get(f"https://api.github.com/users/{username}/repos?sort=updated&per_page=6")
                    parts: list[str] = []
                    if u_resp.status_code == 200:
                        u = u_resp.json()
                        if u.get("bio"):
                            parts.append(f"GitHub bio: {u['bio']}")
                            extra_fact_candidates.append(
                                {"text": f"GitHub profile bio: {normalize_text(str(u['bio']))}", "category": "projects", "source": "link:github"}
                            )
                    if r_resp.status_code == 200 and isinstance(r_resp.json(), list):
                        repos = []
                        for r in r_resp.json()[:6]:
                            rname = str(r.get("name") or "")
                            rlang = str(r.get("language") or "code")
                            rdesc = normalize_text(str(r.get("description") or ""))
                            repos.append(f"{rname} ({rlang}): {rdesc}")
                            if rname and rdesc:
                                extra_fact_candidates.append(
                                    {"text": f"Public GitHub project {rname} ({rlang}): {rdesc}", "category": "projects", "source": "link:github"}
                                )
                        if repos:
                            parts.append("Public repositories: " + "; ".join(repos))
                    excerpt = normalize_text(" | ".join(parts))[:2000]
            except Exception:
                excerpt = f"GitHub profile link: {clean_url}"
        elif li_m:
            title = item_label or f"LinkedIn ({li_m.group(1)})"
            excerpt = f"LinkedIn profile link: {clean_url}"
        else:
            host = re.sub(r"^https?://(?:www\.)?", "", clean_url).split("/")[0]
            title = item_label or host or clean_url
            excerpt = f"Portfolio / website link: {clean_url}"

        now_iso = utc_now_iso()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO profile_documents (doc_role, title, filename, mime_type, url, sha256, text_excerpt, created_at)
                VALUES ('link', ?, '', 'text/url', ?, ?, ?, ?)
                """,
                (title, clean_url, normalized_hash(clean_url), excerpt, now_iso),
            )
            doc_id = int(cur.lastrowid)

        added_f = _append_extra_facts(conn, extra_fact_candidates)
        total_facts_added += added_f
        added_items.append({"id": doc_id, "title": title, "url": clean_url, "excerpt": excerpt, "facts_added": added_f})

    first = added_items[0]
    return {
        "ok": True,
        "id": first["id"],
        "title": first["title"],
        "url": first["url"],
        "excerpt": first["excerpt"],
        "facts_added": total_facts_added,
        "added_count": len(added_items),
        "items": added_items,
    }
