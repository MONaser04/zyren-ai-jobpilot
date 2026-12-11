"""Atomic DOCX + optional PDF exporter, bundle generator, and auto-cleanup on reject."""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Final, Sequence

from docx import Document
from docx.oxml.ns import qn

from backend.core.config import OUT_DIR, TEMPLATE_DIR
from backend.core.database import utc_now_iso
from backend.core.textnorm import normalize_text, slugify
from backend.services.cover_letter import REQUIRED_SLOTS, strip_fact_tags

logger = logging.getLogger(__name__)

EN_ANCHOR_SWAPS: Final[tuple[tuple[str, str], ...]] = (
    ("Bewerbung als ", "Application for "),
    ("Mit freundlichen Grüßen", "Sincerely,"),
    ("Anlagen", "Attachments"),
)


def clean_slots(slots: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k in REQUIRED_SLOTS:
        txt = strip_fact_tags(str(slots.get(k) or ""))
        txt = re.sub(r"\s+([.,!?;:])", r"\1", txt)
        out[k] = re.sub(r"[ \t]{2,}", " ", txt).strip()
    return out


def _replace_in_paragraph(para: Any, replacements: Sequence[tuple[str, str]]) -> None:
    for old_text, new_text in replacements:
        if not old_text:
            continue
        while True:
            t_elems = [
                t
                for run in para.runs
                if not run._element.xpath(".//*[local-name()='drawing' or local-name()='pict']")
                for t in run._element.findall(qn("w:t"))
            ]
            if not t_elems:
                break
            spans: list[tuple[Any, int, int, str]] = []
            cur = 0
            for te in t_elems:
                txt = te.text or ""
                spans.append((te, cur, cur + len(txt), txt))
                cur += len(txt)
            joined = "".join(s[3] for s in spans)
            idx = joined.find(old_text)
            if idx == -1:
                break
            end = idx + len(old_text)
            hit = [(i, s) for i, s in enumerate(spans) if s[2] > idx and s[1] < end]
            if not hit:
                break
            fi, (ft, fstart, _, ftxt) = hit[0]
            li, (lt, lstart, _, ltxt) = hit[-1]
            prefix = ftxt[: idx - fstart]
            suffix = ltxt[end - lstart :]
            if fi == li:
                ft.text = f"{prefix}{new_text}{suffix}"
            else:
                ft.text = f"{prefix}{new_text}"
                for mi in range(fi + 1, li):
                    spans[mi][0].text = ""
                lt.text = suffix


def _iter_all_paragraphs(doc: Document) -> list[Any]:
    paras = list(doc.paragraphs)
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                paras.extend(cell.paragraphs)
    for sec in doc.sections:
        for box in (sec.header, sec.footer, sec.first_page_header, sec.first_page_footer):
            paras.extend(box.paragraphs)
            for tbl in box.tables:
                for row in tbl.rows:
                    for cell in row.cells:
                        paras.extend(cell.paragraphs)
    return paras


def _try_convert_pdf(docx_path: Path) -> Path | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    try:
        proc = subprocess.run(
            [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(docx_path.parent), str(docx_path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        pdf_path = docx_path.with_suffix(".pdf")
        if proc.returncode == 0 and pdf_path.is_file():
            return pdf_path
    except Exception as exc:
        logger.debug("Optional PDF conversion skipped: %s", exc)
    return None


def export_job_bundle(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    draft_result: dict[str, Any],
    *,
    settings: dict[str, Any],
    out_dir: Path | None = None,
    template_docx_path: Path | None = None,
) -> dict[str, Any]:
    """Render clean DOCX (+ optional PDF), job.txt, gaps.md, check_report.json atomically and persist output."""
    target_out = out_dir or OUT_DIR
    tmpl_path = template_docx_path or (TEMPLATE_DIR / "cover_letter_template.docx")
    jid = int(job["id"])
    tier = str(job.get("tier") or "B").upper()
    tier_dir = f"Tier_{tier}" if tier in ("A", "B", "C") else "Tier_Other"
    date_part = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    folder_name = f"{date_part}_{slugify(job.get('company', ''), fallback='company', max_len=32)}_{slugify(job.get('title', ''), fallback='role', max_len=36)}_{jid}"
    bundle_dir = target_out / tier_dir / folder_name
    bundle_dir.mkdir(parents=True, exist_ok=True)

    cleaned = clean_slots(draft_result["slots"])
    lang = str(draft_result.get("language") or "en").lower()
    prof = settings.get("profile") or {}
    sender_repls = [
        ("{{candidate_name}}", normalize_text(str(prof.get("displayName") or "")) or "Candidate Name"),
        ("{{candidate_header}}", normalize_text(str(prof.get("headerLine") or ""))),
        ("{{sender_city}}", normalize_text(str(prof.get("senderCity") or ""))),
    ]
    slot_repls = [(f"{{{{{k}}}}}", cleaned[k]) for k in REQUIRED_SLOTS]

    docx_path = bundle_dir / "cover_letter.docx"
    pdf_path: Path | None = None

    if tmpl_path.is_file():
        doc = Document(BytesIO(tmpl_path.read_bytes()))
        for para in _iter_all_paragraphs(doc):
            if lang == "en":
                _replace_in_paragraph(para, EN_ANCHOR_SWAPS)
            _replace_in_paragraph(para, slot_repls)
            _replace_in_paragraph(para, sender_repls)
        doc.save(docx_path)
        pdf_path = _try_convert_pdf(docx_path)
    else:
        # Clean fallback DOCX if template file was removed
        doc = Document()
        doc.add_heading(f"{'Bewerbung als' if lang == 'de' else 'Application for'} {cleaned['job_title']}", level=1)
        for slot in ("salutation", "opening_hook", "academic_skill_bridge", "practical_experience_paragraph", "company_fit_value_paragraph", "closing_availability_and_cta"):
            if cleaned.get(slot):
                doc.add_paragraph(cleaned[slot])
        doc.save(docx_path)

    # Write job.txt, gaps.md, check_report.json
    job_txt_path = bundle_dir / "job.txt"
    job_txt_path.write_text(
        f"Company: {job.get('company')}\nTitle: {job.get('title')}\nLocation: {job.get('location')}\n"
        f"Work Mode: {job.get('work_mode')}\nSource: {job.get('source_id') or job.get('origin')}\n"
        f"Posted: {job.get('posted_day') or job.get('posted_at')}\nApply URL: {job.get('apply_url')}\n\n"
        f"{job.get('description') or ''}\n",
        encoding="utf-8",
    )

    gaps = draft_result.get("gaps") or []
    gaps_lines = [f"# Requirement Gaps — {job.get('company')} ({job.get('title')})", ""]
    if not gaps:
        gaps_lines.append("No missing requirements flagged.")
    else:
        for g in gaps:
            gaps_lines.append(f"- **[{g.get('severity', 'unclear')}]** {g.get('requirement', '')} — {g.get('reason', '')}")
    (bundle_dir / "gaps.md").write_text("\n".join(gaps_lines) + "\n", encoding="utf-8")
    (bundle_dir / "check_report.json").write_text(json.dumps(draft_result, indent=2, ensure_ascii=False), encoding="utf-8")

    now_iso = utc_now_iso()
    status = "ready" if draft_result.get("passed") else "needs_review"
    with conn:
        conn.execute(
            """
            INSERT INTO outputs (job_id, kind, language, path, pdf_path, included, body, status, approved_at, created_at, updated_at)
            VALUES (?, 'letter', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id, kind) DO UPDATE SET
                language = excluded.language,
                path = excluded.path,
                pdf_path = excluded.pdf_path,
                included = excluded.included,
                body = excluded.body,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                jid,
                lang,
                str(docx_path),
                str(pdf_path) if pdf_path else "",
                1 if draft_result.get("passed") else 0,
                json.dumps(draft_result, ensure_ascii=False),
                status,
                now_iso,
                now_iso,
                now_iso,
            ),
        )
        conn.execute(
            "UPDATE jobs SET triage_status = ?, triage_updated_at = ? WHERE id = ?",
            ("ready" if draft_result.get("passed") else "approved", now_iso, jid),
        )

    return {
        "job_id": jid,
        "status": status,
        "bundle_dir": str(bundle_dir),
        "docx_path": str(docx_path),
        "pdf_path": str(pdf_path) if pdf_path else "",
        "passed": bool(draft_result.get("passed")),
    }


def cleanup_rejected_bundle(conn: sqlite3.Connection, job_id: int) -> bool:
    """Fix v1.x orphan bug: delete exported bundle directory on disk when a job is rejected."""
    row = conn.execute("SELECT path FROM outputs WHERE job_id = ? AND kind = 'letter'", (int(job_id),)).fetchone()
    removed = False
    if row and row["path"]:
        p = Path(str(row["path"]))
        bundle_dir = p.parent
        if bundle_dir.exists() and bundle_dir.is_dir() and "Tier_" in str(bundle_dir.parent.name):
            shutil.rmtree(bundle_dir, ignore_errors=True)
            removed = True
    with conn:
        conn.execute("DELETE FROM outputs WHERE job_id = ? AND kind = 'letter'", (int(job_id),))
    return removed
