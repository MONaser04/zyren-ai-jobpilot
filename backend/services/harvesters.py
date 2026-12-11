"""High-speed async job harvesters (ATS APIs, Bundesagentur für Arbeit, Remote Boards, CDX Discovery, optional JobSpy)."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import sqlite3
from typing import Any, Final
from urllib.parse import urlsplit

from lxml import etree as lxml_etree
from lxml import html as lxml_html

from backend.core.database import normalize_posted_at, rolling_cutoff_day, utc_now_iso
from backend.core.events import event_bus
from backend.core.ratelimit import AsyncAtsLimiter, BlockedHostError
from backend.core.textnorm import (
    canonical_apply_url_key,
    canonical_title_key,
    normalize_company_name,
    normalize_text,
)
from backend.services.tagger import is_valid_through_expired, tag_job

logger = logging.getLogger(__name__)

_XML_SAFE_PARSER: Final[lxml_etree.XMLParser] = lxml_etree.XMLParser(
    resolve_entities=False, no_network=True, huge_tree=True, recover=True
)
_SLUG_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_RESERVED_SLUGS: Final[frozenset[str]] = frozenset({
    "www", "api", "app", "static", "assets", "cdn", "help", "support", "blog",
    "docs", "status", "embed", "en", "de", "recruitee", "workable", "personio",
    "greenhouse", "lever", "ashbyhq",
})


def html_to_text(raw_html: str) -> str:
    if not raw_html or not str(raw_html).strip():
        return ""
    decoded = html.unescape(html.unescape(str(raw_html)))
    if "<" not in decoded or ">" not in decoded:
        return normalize_text(decoded)
    try:
        doc = lxml_html.fromstring(decoded)
        for bad in doc.xpath("//script | //style | //noscript | //svg | //template"):
            p = bad.getparent()
            if p is not None:
                p.remove(bad)
        return normalize_text(" ".join(doc.itertext()))
    except Exception:
        return normalize_text(decoded)


def _join_list(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return normalize_text(val)
    if isinstance(val, dict):
        for k in ("name", "label", "title", "value"):
            if val.get(k):
                return normalize_text(str(val[k]))
        return ""
    if isinstance(val, list):
        parts = [_join_list(x) for x in val]
        return ", ".join(dict.fromkeys(p for p in parts if p))
    return normalize_text(str(val))


def _parse_rss(xml_text: str) -> list[dict[str, str]]:
    if not xml_text.strip():
        return []
    try:
        root = lxml_etree.fromstring(xml_text.encode("utf-8"), parser=_XML_SAFE_PARSER)
    except Exception:
        return []
    if root is None:
        return []
    items: list[dict[str, str]] = []
    for elem in root.iter():
        lname = str(elem.tag).split("}")[-1].lower()
        if lname not in ("item", "entry"):
            continue
        entry: dict[str, str] = {}
        cats: list[str] = []
        for child in elem:
            cname = str(child.tag).split("}")[-1].lower()
            if cname == "link":
                href = normalize_text(str(child.attrib.get("href") or ""))
                val = href or normalize_text("".join(child.itertext()))
                if val:
                    entry["link"] = val
            elif cname == "category":
                cval = normalize_text(str(child.attrib.get("term") or "".join(child.itertext())))
                if cval:
                    cats.append(cval)
            else:
                val = normalize_text("".join(child.itertext()))
                if val and cname not in entry:
                    entry[cname] = val
        if cats:
            entry["category"] = ", ".join(cats)
        if entry.get("title") or entry.get("link"):
            items.append(entry)
    return items


# ---------------------------------------------------------------------------
# Async Source Adapters
# ---------------------------------------------------------------------------

async def _fetch_arbeitsagentur(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    """Fetch official German Bundesagentur für Arbeit public Jobsuche REST API."""
    url = str(board["url"])
    cfg = board.get("config") or {}
    base_params = dict(cfg.get("params") or {})
    max_pages = max(1, min(5, int(cfg.get("maxPages", 2))))
    headers = {"X-API-Key": "jobboerse-jobsuche", "Accept": "application/json"}
    results: list[dict[str, Any]] = []

    for page in range(1, max_pages + 1):
        params = {k: v for k, v in base_params.items() if v not in ("", None)}
        params["page"] = page
        params.setdefault("size", 50)
        resp = await limiter.get(url, headers=headers, params=params)
        if resp.status_code != 200:
            break
        data = json.loads(resp.text)
        jobs = data.get("stellenangebote") or []
        if not jobs:
            break
        for it in jobs:
            refnr = str(it.get("refnr") or it.get("hashId") or "")
            title = normalize_text(str(it.get("titel") or it.get("beruf") or ""))
            company = normalize_text(str(it.get("arbeitgeber") or "Employer (DE)"))
            loc_obj = it.get("arbeitsort") or {}
            loc_parts = [
                str(loc_obj.get("plz") or ""),
                str(loc_obj.get("ort") or ""),
                str(loc_obj.get("region") or ""),
                str(loc_obj.get("land") or "Deutschland"),
            ]
            location = ", ".join(p.strip() for p in loc_parts if p and p.strip())
            ext_url = str(it.get("externeUrl") or "").strip()
            apply_url = ext_url if ext_url.startswith("http") else f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
            if not title or not refnr or limiter.is_blocked_host(apply_url):
                continue
            beruf = normalize_text(str(it.get("beruf") or ""))
            desc = f"{title} — {beruf}. Employer: {company}. Location: {location}."
            results.append({
                "source_id": board["id"],
                "external_id": refnr,
                "title": title,
                "company": company,
                "location": location,
                "remote": None,
                "employment_type": "",
                "description": desc,
                "skills": beruf,
                "posted_at": it.get("aktuelleVeroeffentlichungsdatum") or it.get("modifikationsTimestamp"),
                "apply_url": apply_url,
                "listing_url": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}",
                "origin": "arbeitsagentur",
                "liveness_status": 200,
            })
        if len(jobs) < int(params.get("size", 50)):
            break
    return results


async def _fetch_arbeitnow(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    cfg = board.get("config") or {}
    max_pages = max(1, min(6, int(cfg.get("maxPages", 3))))
    base_url = str(board["url"]).split("?")[0]
    results: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        resp = await limiter.get(f"{base_url}?page={page}")
        if resp.status_code != 200:
            break
        data = json.loads(resp.text)
        rows = data.get("data") or []
        if not rows:
            break
        for it in rows:
            title = normalize_text(str(it.get("title") or ""))
            apply_url = normalize_text(str(it.get("url") or ""))
            if not title or not apply_url or limiter.is_blocked_host(apply_url):
                continue
            results.append({
                "source_id": board["id"],
                "external_id": str(it.get("slug") or apply_url),
                "title": title,
                "company": normalize_text(str(it.get("company_name") or "Unknown")),
                "location": normalize_text(str(it.get("location") or "")),
                "remote": bool(it.get("remote")),
                "employment_type": _join_list(it.get("job_types")),
                "description": html_to_text(str(it.get("description") or "")),
                "skills": _join_list(it.get("tags")),
                "posted_at": it.get("created_at"),
                "apply_url": apply_url,
                "listing_url": apply_url,
                "origin": "arbeitnow",
                "liveness_status": 200,
            })
    return results


async def _fetch_himalayas(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    cfg = board.get("config") or {}
    max_pages = max(1, min(4, int(cfg.get("maxPages", 2))))
    limit = int(cfg.get("pageLimit", 50))
    base_url = str(board["url"]).split("?")[0]
    results: list[dict[str, Any]] = []
    for page in range(max_pages):
        resp = await limiter.get(f"{base_url}?limit={limit}&offset={page * limit}")
        if resp.status_code != 200:
            break
        jobs = json.loads(resp.text).get("jobs") or []
        if not jobs:
            break
        for it in jobs:
            title = normalize_text(str(it.get("title") or ""))
            apply_url = normalize_text(str(it.get("applicationLink") or it.get("guid") or ""))
            if not title or not apply_url or limiter.is_blocked_host(apply_url):
                continue
            results.append({
                "source_id": board["id"],
                "external_id": str(it.get("guid") or apply_url),
                "title": title,
                "company": normalize_text(str(it.get("companyName") or "Unknown")),
                "location": _join_list(it.get("locationRestrictions")) or "Remote",
                "remote": True,
                "employment_type": normalize_text(str(it.get("employmentType") or "")),
                "description": html_to_text(str(it.get("description") or it.get("excerpt") or "")),
                "skills": _join_list(it.get("categories")),
                "posted_at": it.get("pubDate"),
                "valid_through": it.get("expiryDate"),
                "apply_url": apply_url,
                "listing_url": normalize_text(str(it.get("guid") or apply_url)),
                "origin": "himalayas",
                "liveness_status": 200,
            })
    return results


async def _fetch_jobicy(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("jobs") or []:
        title = normalize_text(str(it.get("jobTitle") or ""))
        apply_url = normalize_text(str(it.get("url") or ""))
        if not title or not apply_url or limiter.is_blocked_host(apply_url):
            continue
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": normalize_text(str(it.get("companyName") or "Unknown")),
            "location": normalize_text(str(it.get("jobGeo") or "Remote")),
            "remote": True,
            "employment_type": _join_list(it.get("jobType")),
            "description": html_to_text(str(it.get("jobDescription") or it.get("jobExcerpt") or "")),
            "skills": _join_list(it.get("jobIndustry")),
            "posted_at": it.get("pubDate"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "jobicy",
            "liveness_status": 200,
        })
    return results


async def _fetch_remoteok(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    raw = json.loads(resp.text)
    if not isinstance(raw, list):
        return []
    results: list[dict[str, Any]] = []
    for it in raw:
        if not isinstance(it, dict) or not it.get("position"):
            continue
        title = normalize_text(str(it.get("position") or ""))
        apply_url = normalize_text(str(it.get("apply_url") or it.get("url") or ""))
        if not title or not apply_url or limiter.is_blocked_host(apply_url):
            continue
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": normalize_text(str(it.get("company") or "Unknown")),
            "location": normalize_text(str(it.get("location") or "Remote")),
            "remote": True,
            "employment_type": "",
            "description": html_to_text(str(it.get("description") or "")),
            "skills": _join_list(it.get("tags")),
            "posted_at": it.get("date") or it.get("epoch"),
            "apply_url": apply_url,
            "listing_url": normalize_text(str(it.get("url") or apply_url)),
            "origin": "remoteok",
            "liveness_status": 200,
        })
    return results


async def _fetch_remotive(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("jobs") or []:
        title = normalize_text(str(it.get("title") or ""))
        apply_url = normalize_text(str(it.get("url") or ""))
        if not title or not apply_url or limiter.is_blocked_host(apply_url):
            continue
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": normalize_text(str(it.get("company_name") or "Unknown")),
            "location": normalize_text(str(it.get("candidate_required_location") or "Remote")),
            "remote": True,
            "employment_type": normalize_text(str(it.get("job_type") or "")),
            "description": html_to_text(str(it.get("description") or "")),
            "skills": _join_list(it.get("tags")),
            "posted_at": it.get("publication_date"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "remotive",
            "liveness_status": 200,
        })
    return results


async def _fetch_4dayweek(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    cfg = board.get("config") or {}
    max_pages = max(1, min(4, int(cfg.get("maxPages", 2))))
    base_url = str(board["url"]).split("?")[0]
    results: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        resp = await limiter.get(f"{base_url}?page={page}")
        if resp.status_code != 200:
            break
        data = json.loads(resp.text)
        jobs = data.get("jobs") or data.get("data") or (data if isinstance(data, list) else [])
        if not jobs:
            break
        for it in jobs:
            if not isinstance(it, dict):
                continue
            title = normalize_text(str(it.get("title") or ""))
            apply_url = normalize_text(str(it.get("url") or it.get("apply_url") or ""))
            if not title or not apply_url or limiter.is_blocked_host(apply_url):
                continue
            comp = it.get("company")
            comp_name = comp.get("name") if isinstance(comp, dict) else (it.get("company_name") or comp or "Unknown")
            results.append({
                "source_id": board["id"],
                "external_id": str(it.get("id") or it.get("slug") or apply_url),
                "title": title,
                "company": normalize_text(str(comp_name)),
                "location": normalize_text(str(it.get("location") or it.get("country") or "")),
                "remote": bool(it.get("remote")),
                "employment_type": normalize_text(str(it.get("type") or "")),
                "description": html_to_text(str(it.get("description") or "")),
                "skills": _join_list(it.get("tags") or it.get("category")),
                "posted_at": it.get("posted") or it.get("created_at") or it.get("published_at"),
                "apply_url": apply_url,
                "listing_url": apply_url,
                "origin": "4dayweek",
                "liveness_status": 200,
            })
    return results


async def _fetch_rss(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    origin = str(board.get("type") or "rss")
    results: list[dict[str, Any]] = []
    for it in _parse_rss(resp.text):
        raw_title = it.get("title", "")
        apply_url = it.get("link", "")
        if not raw_title or not apply_url or limiter.is_blocked_host(apply_url):
            continue
        if ":" in raw_title and origin == "weworkremotely":
            company, title = [p.strip() for p in raw_title.split(":", 1)]
        else:
            company = str(board.get("company") or "Unknown")
            title = raw_title
        results.append({
            "source_id": board["id"],
            "external_id": it.get("guid") or apply_url,
            "title": title,
            "company": company,
            "location": it.get("region") or ("Remote" if origin == "weworkremotely" else ""),
            "remote": True if origin == "weworkremotely" else None,
            "employment_type": it.get("type") or "",
            "description": html_to_text(it.get("description") or it.get("summary") or ""),
            "skills": it.get("category") or "",
            "posted_at": it.get("pubdate") or it.get("published") or it.get("updated"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": origin,
            "liveness_status": 200,
        })
    return results


async def _fetch_greenhouse(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("jobs") or []:
        title = normalize_text(str(it.get("title") or ""))
        apply_url = normalize_text(str(it.get("absolute_url") or ""))
        if not title or not apply_url:
            continue
        loc = _join_list(it.get("location"))
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": company,
            "location": loc,
            "remote": "remote" in loc.lower() or None,
            "employment_type": "",
            "description": html_to_text(str(it.get("content") or "")),
            "skills": _join_list(it.get("departments")),
            "posted_at": it.get("updated_at") or it.get("first_published"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "greenhouse",
            "liveness_status": 200,
        })
    return results


async def _fetch_lever(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    raw = json.loads(resp.text)
    if not isinstance(raw, list):
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in raw:
        title = normalize_text(str(it.get("text") or ""))
        apply_url = normalize_text(str(it.get("hostedUrl") or it.get("applyUrl") or ""))
        if not title or not apply_url:
            continue
        cats = it.get("categories") or {}
        loc = normalize_text(str(cats.get("location") or ""))
        lists_txt = " ".join(html_to_text(str(lst.get("content") or "")) for lst in (it.get("lists") or []))
        desc = normalize_text(f"{html_to_text(str(it.get('description') or ''))} {lists_txt}")
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": company,
            "location": loc,
            "remote": (str(it.get("workplaceType") or "").lower() == "remote") or ("remote" in loc.lower()) or None,
            "employment_type": normalize_text(str(cats.get("commitment") or "")),
            "description": desc,
            "skills": _join_list([cats.get("team"), cats.get("department")]),
            "posted_at": it.get("createdAt"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "lever",
            "liveness_status": 200,
        })
    return results


async def _fetch_ashby(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("jobs") or []:
        title = normalize_text(str(it.get("title") or ""))
        apply_url = normalize_text(str(it.get("applyUrl") or it.get("jobUrl") or ""))
        if not title or not apply_url:
            continue
        loc = normalize_text(str(it.get("location") or ""))
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or apply_url),
            "title": title,
            "company": company,
            "location": loc,
            "remote": bool(it.get("isRemote")) if it.get("isRemote") is not None else None,
            "employment_type": normalize_text(str(it.get("employmentType") or "")),
            "description": html_to_text(str(it.get("descriptionHtml") or it.get("descriptionPlain") or "")),
            "skills": _join_list([it.get("department"), it.get("team")]),
            "posted_at": it.get("publishedAt"),
            "apply_url": apply_url,
            "listing_url": normalize_text(str(it.get("jobUrl") or apply_url)),
            "origin": "ashby",
            "liveness_status": 200,
        })
    return results


async def _fetch_personio(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    try:
        root = lxml_etree.fromstring(resp.content, parser=_XML_SAFE_PARSER)
    except Exception:
        return []
    host = urlsplit(str(board["url"])).netloc
    company = str(board.get("company") or host.split(".")[0].replace("-", " ").title())
    results: list[dict[str, Any]] = []
    for pos in root.xpath(".//position"):
        pid = normalize_text(pos.findtext("id") or "")
        title = normalize_text(pos.findtext("name") or "")
        if not title or not pid:
            continue
        desc_parts = [html_to_text(d.findtext("value") or "") for d in pos.xpath(".//jobDescription")]
        apply_url = f"https://{host}/job/{pid}"
        results.append({
            "source_id": board["id"],
            "external_id": pid,
            "title": title,
            "company": normalize_text(pos.findtext("subcompany") or company),
            "location": normalize_text(pos.findtext("office") or ""),
            "remote": None,
            "employment_type": normalize_text(f"{pos.findtext('employmentType') or ''} {pos.findtext('schedule') or ''}"),
            "description": normalize_text(" ".join(p for p in desc_parts if p)),
            "skills": normalize_text(pos.findtext("department") or ""),
            "posted_at": pos.findtext("createdAt"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "personio",
            "liveness_status": 200,
        })
    return results


async def _fetch_workable(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("jobs") or []:
        title = normalize_text(str(it.get("title") or ""))
        apply_url = normalize_text(str(it.get("application_url") or it.get("url") or ""))
        if not title or not apply_url:
            continue
        loc = _join_list([it.get("city"), it.get("country")])
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("shortcode") or apply_url),
            "title": title,
            "company": company,
            "location": loc,
            "remote": bool(it.get("telecommuting")),
            "employment_type": normalize_text(str(it.get("employment_type") or "")),
            "description": html_to_text(str(it.get("description") or "")),
            "skills": normalize_text(str(it.get("department") or "")),
            "posted_at": it.get("published_on") or it.get("created_at"),
            "apply_url": apply_url,
            "listing_url": normalize_text(str(it.get("url") or apply_url)),
            "origin": "workable",
            "liveness_status": 200,
        })
    return results


async def _fetch_recruitee(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("offers") or []:
        title = normalize_text(str(it.get("title") or ""))
        apply_url = normalize_text(str(it.get("careers_apply_url") or it.get("careers_url") or ""))
        if not title or not apply_url:
            continue
        results.append({
            "source_id": board["id"],
            "external_id": str(it.get("id") or it.get("slug") or apply_url),
            "title": title,
            "company": normalize_text(str(it.get("company_name") or company)),
            "location": normalize_text(str(it.get("location") or "")),
            "remote": bool(it.get("remote")),
            "employment_type": normalize_text(str(it.get("employment_type_code") or "")),
            "description": normalize_text(
                f"{html_to_text(str(it.get('description') or ''))} {html_to_text(str(it.get('requirements') or ''))}"
            ),
            "skills": normalize_text(str(it.get("department") or "")),
            "posted_at": it.get("published_at") or it.get("created_at"),
            "valid_through": it.get("close_at"),
            "apply_url": apply_url,
            "listing_url": normalize_text(str(it.get("careers_url") or apply_url)),
            "origin": "recruitee",
            "liveness_status": 200,
        })
    return results


async def _fetch_smartrecruiters(board: dict[str, Any], limiter: AsyncAtsLimiter) -> list[dict[str, Any]]:
    resp = await limiter.get(str(board["url"]))
    if resp.status_code != 200:
        return []
    company = str(board.get("company") or board["id"])
    results: list[dict[str, Any]] = []
    for it in json.loads(resp.text).get("content") or []:
        title = normalize_text(str(it.get("name") or ""))
        jid = str(it.get("id") or "")
        comp_id = (it.get("company") or {}).get("identifier") or company.lower()
        apply_url = f"https://jobs.smartrecruiters.com/{comp_id}/{jid}" if jid else ""
        if not title or not apply_url:
            continue
        loc = _join_list([(it.get("location") or {}).get("city"), (it.get("location") or {}).get("country")])
        results.append({
            "source_id": board["id"],
            "external_id": jid,
            "title": title,
            "company": normalize_text(str((it.get("company") or {}).get("name") or company)),
            "location": loc,
            "remote": bool((it.get("location") or {}).get("remote")),
            "employment_type": normalize_text(str((it.get("typeOfEmployment") or {}).get("label") or "")),
            "description": normalize_text(f"{title} — {loc}."),
            "skills": normalize_text(str((it.get("department") or {}).get("label") or "")),
            "posted_at": it.get("releasedDate"),
            "apply_url": apply_url,
            "listing_url": apply_url,
            "origin": "smartrecruiters",
            "liveness_status": 200,
        })
    return results


ADAPTERS: Final[dict[str, Any]] = {
    "arbeitsagentur": _fetch_arbeitsagentur,
    "arbeitnow": _fetch_arbeitnow,
    "himalayas": _fetch_himalayas,
    "jobicy": _fetch_jobicy,
    "remoteok": _fetch_remoteok,
    "remotive": _fetch_remotive,
    "4dayweek": _fetch_4dayweek,
    "weworkremotely": _fetch_rss,
    "rss": _fetch_rss,
    "greenhouse": _fetch_greenhouse,
    "lever": _fetch_lever,
    "ashby": _fetch_ashby,
    "personio": _fetch_personio,
    "workable": _fetch_workable,
    "recruitee": _fetch_recruitee,
    "smartrecruiters": _fetch_smartrecruiters,
}


def upsert_harvested_jobs(
    conn: sqlite3.Connection,
    records: list[dict[str, Any]],
    *,
    settings: dict[str, Any],
    max_age_days: int = 30,
    tz_name: str = "Europe/Berlin",
) -> dict[str, int]:
    """Deduplicate, non-destructively tag, and persist harvested jobs into SQLite + FTS5."""
    now_iso = utc_now_iso()
    cutoff_day = rolling_cutoff_day(now_iso, max_age_days=max_age_days, tz_name=tz_name)
    stats = {"processed": 0, "inserted": 0, "updated": 0, "skipped_stale": 0, "closed": 0}

    with conn:
        for rec in records:
            apply_url = normalize_text(str(rec.get("apply_url") or ""))
            title = normalize_text(str(rec.get("title") or ""))
            company = normalize_text(str(rec.get("company") or "Unknown"))
            if not apply_url or not title:
                continue

            stats["processed"] += 1
            posted_norm, posted_day = normalize_posted_at(rec.get("posted_at"), tz_name=tz_name)
            if posted_day and posted_day < cutoff_day:
                stats["skipped_stale"] += 1
                continue

            url_key = canonical_apply_url_key(apply_url)
            title_key = canonical_title_key(company, title)
            company_norm = normalize_company_name(company)
            valid_through = rec.get("valid_through")
            is_closed = is_valid_through_expired(str(valid_through) if valid_through else None)
            closed_at = now_iso if is_closed else None
            if is_closed:
                stats["closed"] += 1

            tags = tag_job(rec, settings)
            desc = normalize_text(str(rec.get("description") or ""))
            skills = normalize_text(str(rec.get("skills") or ""))
            location = normalize_text(str(rec.get("location") or ""))
            origin = str(rec.get("origin") or "ats")
            source_id = str(rec.get("source_id") or origin)

            existing = conn.execute(
                "SELECT id, description, skills, first_seen_at FROM jobs WHERE apply_url_key = ? OR title_key = ? LIMIT 1",
                (url_key, title_key),
            ).fetchone()

            if existing is None:
                cur = conn.execute(
                    """
                    INSERT INTO jobs (
                        apply_url_key, apply_url, title_key, company, company_norm, title,
                        description, skills, location, country, work_mode, employment_type,
                        seniority, language, salary_text, track_tags_json, noise_flags_json,
                        priority_hint, posted_at, posted_day, first_seen_at, closed_at,
                        origin, source_id, liveness_status, liveness_checked_at, valid_through
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        url_key, apply_url, title_key, company, company_norm, title,
                        desc, skills, location, tags.country, tags.work_mode, tags.employment_type,
                        tags.seniority, tags.language, tags.salary_text,
                        json.dumps(tags.track_tags), json.dumps(tags.noise_flags),
                        tags.priority_hint, posted_norm, posted_day, now_iso, closed_at,
                        origin, source_id, rec.get("liveness_status"), now_iso, valid_through,
                    ),
                )
                job_id = int(cur.lastrowid)
                first_seen = now_iso
                stats["inserted"] += 1
            else:
                job_id = int(existing["id"])
                first_seen = str(existing["first_seen_at"])
                best_desc = desc if len(desc) >= len(str(existing["description"] or "")) else str(existing["description"] or "")
                best_skills = skills if len(skills) >= len(str(existing["skills"] or "")) else str(existing["skills"] or "")
                conn.execute(
                    """
                    UPDATE jobs SET
                        description = ?, skills = ?,
                        location = CASE WHEN location = '' THEN ? ELSE location END,
                        country = CASE WHEN country = '' THEN ? ELSE country END,
                        work_mode = ?, employment_type = ?, seniority = ?, language = ?,
                        salary_text = CASE WHEN salary_text = '' THEN ? ELSE salary_text END,
                        track_tags_json = ?, noise_flags_json = ?, priority_hint = ?,
                        posted_at = COALESCE(?, posted_at), posted_day = COALESCE(?, posted_day),
                        closed_at = COALESCE(closed_at, ?)
                    WHERE id = ?
                    """,
                    (
                        best_desc, best_skills, location, tags.country,
                        tags.work_mode, tags.employment_type, tags.seniority, tags.language,
                        tags.salary_text, json.dumps(tags.track_tags), json.dumps(tags.noise_flags),
                        tags.priority_hint, posted_norm, posted_day, closed_at, job_id,
                    ),
                )
                stats["updated"] += 1

            conn.execute(
                """
                INSERT INTO job_listings (job_id, source_id, external_id, listing_url, first_seen_at, last_seen_at, closed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, external_id) DO UPDATE SET
                    job_id = excluded.job_id,
                    last_seen_at = excluded.last_seen_at,
                    closed_at = excluded.closed_at
                """,
                (job_id, source_id, str(rec.get("external_id") or url_key), str(rec.get("listing_url") or apply_url), first_seen, now_iso, closed_at),
            )
    return stats


async def run_async_harvest(
    conn: sqlite3.Connection,
    *,
    settings: dict[str, Any],
    source_ids: list[str] | None = None,
    run_id: int | None = None,
    transport: Any | None = None,
) -> dict[str, Any]:
    """Concurrently harvest all enabled (or selected) sources and tag jobs non-destructively."""
    if source_ids:
        ph = ", ".join("?" for _ in source_ids)
        rows = conn.execute(f"SELECT * FROM sources WHERE id IN ({ph})", list(source_ids)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM sources WHERE enabled = 1").fetchall()

    boards = [
        {
            "id": str(r["id"]),
            "name": str(r["name"]),
            "type": str(r["type"]).lower(),
            "company": str(r["company"]),
            "url": str(r["url"]),
            "config": json.loads(r["config_json"] or "{}"),
        }
        for r in rows
    ]

    blocked = list(settings.get("blockedHosts") or ["linkedin.com", "indeed.com"])
    freshness = settings.get("freshness") or {}
    max_age_days = int(freshness.get("maxAgeDays", 30))
    tz_name = str(freshness.get("timezone", "Europe/Berlin"))

    event_bus.publish("harvest_started", {"total_sources": len(boards)}, run_id=run_id, conn=conn)
    board_results: list[dict[str, Any]] = []
    all_records: list[dict[str, Any]] = []

    async with AsyncAtsLimiter(blocked_hosts=blocked, transport=transport) as limiter:
        async def _poll_one(b: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            adapter = ADAPTERS.get(b["type"])
            if adapter is None:
                return {"id": b["id"], "ok": False, "error": f"Unknown adapter {b['type']!r}", "extracted": 0}, []
            try:
                recs = await adapter(b, limiter)
                return {"id": b["id"], "name": b["name"], "type": b["type"], "ok": True, "extracted": len(recs)}, recs
            except BlockedHostError as exc:
                return {"id": b["id"], "ok": False, "error": str(exc), "extracted": 0}, []
            except Exception as exc:
                return {"id": b["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}", "extracted": 0}, []

        fetched = await asyncio.gather(*(_poll_one(b) for b in boards))

    now_iso = utc_now_iso()
    for summary, recs in fetched:
        board_results.append(summary)
        all_records.extend(recs)
        with conn:
            conn.execute(
                "UPDATE sources SET last_polled_at = ?, last_status = ?, last_count = ? WHERE id = ?",
                (now_iso, "ok" if summary["ok"] else str(summary.get("error", "err"))[:120], int(summary["extracted"]), summary["id"]),
            )
        event_bus.publish("harvest_source_done", summary, run_id=run_id, conn=conn)

    upsert_stats = upsert_harvested_jobs(
        conn, all_records, settings=settings, max_age_days=max_age_days, tz_name=tz_name
    )
    out = {
        "sources_polled": len(boards),
        "sources_ok": sum(1 for x in board_results if x["ok"]),
        "boards": board_results,
        "stats": upsert_stats,
    }
    event_bus.publish("harvest_completed", out["stats"], run_id=run_id, conn=conn)
    return out


async def discover_cdx_companies(
    conn: sqlite3.Connection,
    *,
    providers: list[str] | None = None,
    keyword_filter: str = "",
    limit_per_provider: int = 80,
    transport: Any | None = None,
) -> dict[str, Any]:
    """Isolated Common Crawl CDX company discovery (writes ONLY to cdx_discovered_companies)."""
    target_providers = providers or ["personio", "greenhouse", "lever", "ashby", "workable", "recruitee"]
    index_api = "https://index.commoncrawl.org/CC-MAIN-2026-43-index"
    patterns = {
        "personio": ("jobs.personio.de", "domain"),
        "greenhouse": ("boards.greenhouse.io/*", "prefix"),
        "lever": ("jobs.lever.co/*", "prefix"),
        "ashby": ("jobs.ashbyhq.com/*", "prefix"),
        "workable": ("apply.workable.com", "domain"),
        "recruitee": ("recruitee.com", "domain"),
    }
    discovered: list[tuple[str, str, str, str]] = []
    kw = keyword_filter.strip().lower()

    async with AsyncAtsLimiter(transport=transport, timeout_s=20.0) as limiter:
        try:
            cresp = await limiter.get("https://index.commoncrawl.org/collinfo.json")
            if cresp.status_code == 200:
                colls = json.loads(cresp.text)
                if isinstance(colls, list) and colls and colls[0].get("cdx-api"):
                    index_api = str(colls[0]["cdx-api"])
        except Exception:
            pass

        for prov in target_providers:
            if prov not in patterns:
                continue
            u_pat, mtype = patterns[prov]
            qurl = f"{index_api}?url={u_pat}&matchType={mtype}&output=json&limit={limit_per_provider}&filter=status:200"
            try:
                resp = await limiter.get(qurl)
                if resp.status_code != 200:
                    continue
                seen_slugs: set[str] = set()
                for line in resp.text.splitlines():
                    if not line.strip():
                        continue
                    try:
                        raw_u = str(json.loads(line).get("url") or "")
                    except json.JSONDecodeError:
                        continue
                    parts = urlsplit(raw_u)
                    host = parts.netloc.lower().split(":")[0]
                    path = parts.path.strip("/")
                    slug = ""
                    if prov == "personio" and host.endswith(".jobs.personio.de"):
                        slug = host[: -len(".jobs.personio.de")].split(".")[-1]
                    elif prov == "recruitee" and host.endswith(".recruitee.com"):
                        slug = host[: -len(".recruitee.com")].split(".")[-1]
                    elif path:
                        slug = path.split("/", 1)[0].lower()
                    if not slug or slug in _RESERVED_SLUGS or not _SLUG_RE.match(slug) or slug in seen_slugs:
                        continue
                    if kw and kw not in slug:
                        continue
                    seen_slugs.add(slug)
                    comp_name = slug.replace("-", " ").title()
                    board_url = _build_ats_board_url(prov, slug)
                    discovered.append((prov, slug, comp_name, board_url))
            except Exception as exc:
                logger.warning("CDX discovery failed for %s: %s", prov, exc)

    now_iso = utc_now_iso()
    inserted = 0
    with conn:
        for prov, slug, comp, burl in discovered:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO cdx_discovered_companies (provider, slug, company_name, board_url, status, discovered_at)
                VALUES (?, ?, ?, ?, 'discovered', ?)
                """,
                (prov, slug, comp, burl, now_iso),
            )
            inserted += int(cur.rowcount or 0)
    return {"found": len(discovered), "newly_added": inserted}


def _build_ats_board_url(provider: str, slug: str) -> str:
    if provider == "personio":
        return f"https://{slug}.jobs.personio.de/xml"
    if provider == "workable":
        return f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"
    if provider == "recruitee":
        return f"https://{slug}.recruitee.com/api/offers/"
    if provider == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    if provider == "lever":
        return f"https://api.lever.co/v0/postings/{slug}?mode=json"
    return f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
