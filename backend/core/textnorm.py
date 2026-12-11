"""Text normalization, PII scrubbing, company normalization, and URL canonicalization."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_SOFT_HYPHEN: Final[str] = "\u00ad"
_ZERO_WIDTH_RE: Final[re.Pattern[str]] = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_WHITESPACE_RE: Final[re.Pattern[str]] = re.compile(r"\s+")

_EMAIL_RE: Final[re.Pattern[str]] = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
)
_PHONE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?<!\w)(?:\+|00)\d[\d\s().\-]{7,18}\d\b|\b0\d{2,4}[\s/\-]\d{3,}[\s/\-]?\d{2,}\b"
)
_STREET_RE: Final[re.Pattern[str]] = re.compile(
    r"\b[A-ZÄÖÜ][a-zäöüßA-ZÄÖÜ\-]{2,}(?:straße|strasse|str\.|weg|allee|platz|ring|gasse)\s+\d+[a-zA-Z]?\b",
    re.IGNORECASE,
)

_COMPANY_SUFFIX_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:gmbh\s*&\s*co\.?\s*kg|gmbh|ag|se|kg|ohg|ug|mbh|inc\.?|llc|ltd\.?|limited|"
    r"corp\.?|corporation|plc|s\.a\.?|b\.v\.?|n\.v\.?|group|holding|technologies|technology)\b"
)

_TRACKING_QUERY_PARAMS: Final[frozenset[str]] = frozenset(
    {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "gh_src", "lever-source", "source", "ref", "fbclid", "gclid", "mc_cid", "mc_eid",
    }
)


def normalize_text(text: str | None) -> str:
    """Strip soft hyphens / zero-width chars and collapse whitespace."""
    if not text:
        return ""
    cleaned = str(text).replace(_SOFT_HYPHEN, "")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned)
    return cleaned.strip()


def normalized_hash(text: str | None) -> str:
    """Compute SHA-256 hex digest of normalized text."""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def normalize_company_name(company: str | None) -> str:
    """Normalize company name for grouping, deduplication, and watchlist/mute rules."""
    base = normalize_text(company).lower()
    if not base:
        return "unknown"
    stripped = _COMPANY_SUFFIX_RE.sub("", base)
    stripped = re.sub(r"[^a-z0-9äöüß]+", " ", stripped).strip()
    return stripped or re.sub(r"[^a-z0-9äöüß]+", " ", base).strip() or "unknown"


def scrub_contact_pii(text: str) -> str:
    """Remove personal email, phone numbers, and street addresses prior to LLM prompts."""
    if not text:
        return ""
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    out = _STREET_RE.sub("[REDACTED_ADDRESS]", out)
    return out


def slugify(value: str, *, fallback: str = "item", max_len: int = 40) -> str:
    """Create a lowercase ASCII filesystem-safe slug."""
    cleaned = normalize_text(value)
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("Ä", "ae"), ("Ö", "oe"), ("Ü", "ue")):
        cleaned = cleaned.replace(src, dst)
    ascii_text = unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text.lower()).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or fallback


def canonical_apply_url_key(url: str) -> str:
    """Canonicalize an application URL for deterministic deduplication."""
    raw = normalize_text(url)
    if not raw:
        return ""
    parts = urlsplit(raw)
    scheme = parts.scheme.lower() or "https"
    netloc = parts.netloc.lower().rstrip(".")
    path = parts.path.rstrip("/") or "/"
    kept_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    kept_query.sort()
    return urlunsplit((scheme, netloc, path, urlencode(kept_query), ""))


def canonical_title_key(company: str, title: str) -> str:
    """Compute case- and whitespace-normalized SHA-256 key for (company, title) dedup."""
    norm_company = normalize_company_name(company)
    norm_title = normalize_text(title).casefold()
    if not norm_company and not norm_title:
        return ""
    return normalized_hash(f"{norm_company}|{norm_title}")
