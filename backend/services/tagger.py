"""Fast 0ms non-destructive deterministic job tagger & soft-filter classifier."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Final, Sequence

from backend.core.textnorm import normalize_text

_REMOTE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:100\s*%\s*remote|fully?\s*remote|remote|home[\s-]*office|mobiles\s+arbeiten|telecommute|work\s+from\s+home)\b"
)
_HYBRID_RE: Final[re.Pattern[str]] = re.compile(r"(?i)\b(?:hybrid|teilweise\s+remote|days?\s+in\s+office|tage\s+im\s+büro)\b")
_ONSITE_RE: Final[re.Pattern[str]] = re.compile(r"(?i)\b(?:on[\s-]*site|vor\s+ort|präsenz|in[\s-]*office)\b")

_DE_WORDS_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:und|für|mit|wir|sie|ihre|aufgaben|profil|kenntnisse|bewerbung|stelle|erfahrung|studium|deutschland|arbeitszeit)\b"
)
_EN_WORDS_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(?:and|the|for|with|you|your|our|responsibilities|requirements|experience|apply|skills|position|team|company)\b"
)

_SALARY_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)(?:(?:€|eur|\$|usd|£|gbp|chf)\s*\d[\d.,kK\s\-–]*(?:/\s*(?:year|yr|month|mo|hour|hr|jahr|monat|stunde))?|"
    r"\d[\d.,]{2,6}\s*(?:€|eur|\$|usd|£|gbp|chf)(?:\s*[-–]\s*\d[\d.,]{2,6}\s*(?:€|eur|\$|usd|£|gbp|chf)?)?)"
)

_SENIORITY_RULES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("student_entry", re.compile(r"(?i)\b(?:werkstudent\w*|working\s+student|hiwi|studentische\s+hilfskraft|minijob|intern(?:ship)?|praktik\w*|trainee|ausbildung|apprentice|junior|entry[\s-]*level|graduate)\b")),
    ("executive", re.compile(r"(?i)\b(?:vp|vice\s+president|head\s+of|director|chief|ceo|cto|cfo|coo|cpo|geschäftsführer\w*)\b")),
    ("lead_staff", re.compile(r"(?i)\b(?:staff|principal|team\s*lead\w*|tech\s*lead|architect|leiter\w*)\b")),
    ("senior", re.compile(r"(?i)\b(?:senior|sr\.?(?=\s|$|,|/|\)))\b")),
    ("mid", re.compile(r"(?i)\b(?:mid[\s-]*level|regular|experienced|professional)\b")),
)

_EMP_RULES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("minijob", re.compile(r"(?i)\b(?:mini[\s-]*job|geringfügig|520|538|556)\b")),
    ("hiwi", re.compile(r"(?i)\b(?:hiwi|studentische\s+hilfskraft|wissenschaftliche\s+hilfskraft|student\s+research\s+assistant)\b")),
    ("working_student", re.compile(r"(?i)\b(?:werkstudent\w*|working\s+student)\b")),
    ("internship", re.compile(r"(?i)\b(?:intern(?:ship)?|praktik\w*)\b")),
    ("part_time", re.compile(r"(?i)\b(?:part[\s-]*time|teilzeit|(?:[5-9]|1[0-9]|20)\s*(?:h|std\.?|stunden|hours)\s*(?:/|pro|per)\s*(?:woche|week))\b")),
    ("freelance", re.compile(r"(?i)\b(?:freelanc\w*|freiberuflich\w*|b2b\s+contract|independent\s+contractor|honorarkraft|selbstst(?:ä|ae)ndig)\b")),
    ("full_time", re.compile(r"(?i)\b(?:full[\s-]*time|vollzeit|3[89]\s*h|40\s*h)\b")),
)

_SPAM_RE: Final[re.Pattern[str]] = re.compile(r"(?i)\b(?:talent\s+pool|initiativbewerbung|unsolicited\s+application)\b")
_NEGATION_PREFIX_RE: Final[re.Pattern[str]] = re.compile(r"(?i)\b(?:kein\w*|nicht|ohne|not|no|without)\b")
_COUNTRY_HINTS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("DE", re.compile(r"(?i)\b(?:germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|saarbrücken|düsseldorf|leipzig|dresden|karlsruhe|bonn|hannover|nürnberg)\b")),
    ("AT", re.compile(r"(?i)\b(?:austria|österreich|vienna|wien|graz|linz|salzburg)\b")),
    ("CH", re.compile(r"(?i)\b(?:switzerland|schweiz|zurich|zürich|geneva|basel|bern)\b")),
    ("UK", re.compile(r"(?i)\b(?:united\s+kingdom|london|manchester|edinburgh|uk)\b")),
    ("US", re.compile(r"(?i)\b(?:united\s+states|usa|u\.s\.a?\.|new\s+york|san\s+francisco|california|texas|seattle|austin|boston)\b")),
    ("EU", re.compile(r"(?i)\b(?:europe|eu\b|emea|cet|cest)\b")),
    ("GLOBAL", re.compile(r"(?i)\b(?:worldwide|global|anywhere)\b")),
)

_CEFR_ORDER: Final[dict[str, int]] = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}


@dataclass(frozen=True, slots=True)
class JobTags:
    work_mode: str
    employment_type: str
    seniority: str
    language: str
    country: str
    salary_text: str
    track_tags: list[str]
    noise_flags: list[str]
    priority_hint: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_valid_through_expired(valid_through: str | None, *, now: datetime | None = None) -> bool:
    if not valid_through or not str(valid_through).strip():
        return False
    raw = str(valid_through).strip().replace("Z", "+00:00")
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
        return dt < ref
    except ValueError:
        return False


def _detect_language(text: str) -> str:
    de_hits = len(_DE_WORDS_RE.findall(text))
    en_hits = len(_EN_WORDS_RE.findall(text))
    if de_hits == 0 and en_hits == 0:
        return "unknown"
    return "de" if de_hits > en_hits else "en"


def _detect_country(location: str, description: str) -> str:
    header = location or ""
    for code, pat in _COUNTRY_HINTS:
        if pat.search(header):
            return code
    head = (description or "")[:700]
    for code, pat in _COUNTRY_HINTS:
        if pat.search(head):
            return code
    return ""


def _match_non_negated(pat: re.Pattern[str], text: str) -> re.Match[str] | None:
    for m in pat.finditer(text):
        ctx = text[max(0, m.start() - 28) : m.start()]
        if not _NEGATION_PREFIX_RE.search(ctx):
            return m
    return None


def tag_job(job: dict[str, Any], settings: dict[str, Any] | None = None) -> JobTags:
    """Classify a job posting non-destructively in <1ms using config-driven rules."""
    title = normalize_text(str(job.get("title") or ""))
    location = normalize_text(str(job.get("location") or ""))
    emp_raw = normalize_text(str(job.get("employment_type") or ""))
    desc = normalize_text(str(job.get("description") or ""))
    skills = normalize_text(str(job.get("skills") or ""))
    remote_flag = job.get("remote")

    header = f"{title} | {location} | {emp_raw}"
    combined = f"{header}\n{skills}\n{desc}"

    # Work mode
    if _HYBRID_RE.search(header) or (_HYBRID_RE.search(desc[:1000]) and not remote_flag):
        work_mode = "hybrid"
    elif remote_flag is True or _REMOTE_RE.search(header) or _REMOTE_RE.search(desc[:800]):
        work_mode = "remote"
    elif _ONSITE_RE.search(combined) or location:
        work_mode = "onsite"
    else:
        work_mode = "unknown"

    # Employment type
    employment_type = "unspecified"
    for label, pat in _EMP_RULES:
        if _match_non_negated(pat, f"{title} | {emp_raw}"):
            employment_type = label
            break
    if employment_type == "unspecified":
        for label, pat in _EMP_RULES:
            if _match_non_negated(pat, desc[:1500]):
                employment_type = label
                break

    # Seniority
    seniority = "unspecified"
    for label, pat in _SENIORITY_RULES:
        if pat.search(title):
            seniority = label
            break

    language = _detect_language(f"{title} {desc[:1200]}")
    country = _detect_country(location, desc)
    sal_match = _SALARY_RE.search(f"{title} {desc[:1500]}")
    salary_text = normalize_text(sal_match.group(0)) if sal_match else ""

    # Domain / Track tags & Noise flags driven by settings (non-destructive!)
    cfg = settings or {}
    profile = cfg.get("profile") or {}
    filters = cfg.get("filters") or {}
    emp_cfg = filters.get("employment") or {}
    loc_cfg = filters.get("location") or {}
    lang_cfg = filters.get("languageCeiling") or {}

    track_tags: list[str] = []
    primary_kws = [str(k).strip() for k in (profile.get("primaryTrackKeywords") or []) if str(k).strip()]
    secondary_kws = [str(k).strip() for k in (profile.get("secondaryTrackKeywords") or []) if str(k).strip()]
    off_kws = [str(k).strip() for k in (profile.get("offTrackTitleKeywords") or []) if str(k).strip()]

    low_all = combined.lower()
    low_title = title.lower()
    if primary_kws and any(k.lower() in low_all for k in primary_kws):
        track_tags.append("primary_track")
    if secondary_kws and any(k.lower() in low_all for k in secondary_kws):
        track_tags.append("secondary_track")

    noise_flags: list[str] = []
    if len(desc) < 40:
        noise_flags.append("short_description")
    if _SPAM_RE.search(title):
        noise_flags.append("talent_pool_or_unsolicited")
    if off_kws and any(k.lower() in low_title for k in off_kws) and "primary_track" not in track_tags:
        noise_flags.append("off_track_title")

    # Forbidden employment terms
    forbidden_terms = [str(x).strip().lower() for x in (emp_cfg.get("forbidden") or []) if str(x).strip()]
    if forbidden_terms and any(re.search(rf"(?i)(?<!\w){re.escape(term)}(?!\w)", f"{title} {emp_raw}") for term in forbidden_terms):
        noise_flags.append("forbidden_contract")
    elif employment_type == "freelance" and any(x in forbidden_terms for x in ("freelance", "freiberuflich", "b2b", "contractor")):
        noise_flags.append("forbidden_contract")

    if bool(emp_cfg.get("excludeFulltimeUnlessStudentOrPartTime", False)):
        if employment_type == "full_time":
            noise_flags.append("fulltime_only")
        elif seniority in ("senior", "lead_staff", "executive"):
            noise_flags.append("senior_or_executive")

    # Location soft-check
    allowed_cities = [str(c).strip().lower() for c in (loc_cfg.get("onsiteHybridAllowedCities") or []) if str(c).strip()]
    allowed_countries = [str(c).strip().lower() for c in (loc_cfg.get("remoteAllowedCountries") or []) if str(c).strip()]
    allow_any_onsite = bool(loc_cfg.get("allowAnyOnsite", not bool(allowed_cities)))
    allow_any_remote = bool(loc_cfg.get("allowAnyRemote", not bool(allowed_countries)))

    if not allow_any_onsite and work_mode in ("onsite", "hybrid"):
        if allowed_cities and not any(c in f"{location} {title}".lower() for c in allowed_cities):
            noise_flags.append("location_outside_allowed")
    if not allow_any_remote and work_mode == "remote":
        if allowed_countries and not any(c in low_all for c in allowed_countries):
            noise_flags.append("remote_outside_allowed")

    # CEFR ceiling soft-check
    if bool(lang_cfg.get("enabled", False)):
        max_cefr = str(lang_cfg.get("maxCefr") or "C2").upper()
        max_rank = _CEFR_ORDER.get(max_cefr, 6)
        disallowed = [lvl for lvl, rk in _CEFR_ORDER.items() if rk > max_rank]
        if disallowed:
            lvl_re = re.compile(rf"(?i)\b(?:{'|'.join(disallowed)}|muttersprach\w*|native\s+speaker)\b")
            checked = [str(x).lower() for x in (lang_cfg.get("checkedLanguages") or ["deutsch", "german"])]
            for lang_tok in checked:
                if re.search(rf"(?i)\b{re.escape(lang_tok)}\b.{{0,40}}{lvl_re.pattern}", desc):
                    noise_flags.append("language_above_ceiling")
                    break

    # Priority hint (1 = priority1 match, 2 = priority2 match, 3 = normal)
    p1_terms = [str(x).strip().lower() for x in (emp_cfg.get("priority1") or []) if str(x).strip()]
    p2_terms = [str(x).strip().lower() for x in (emp_cfg.get("priority2") or []) if str(x).strip()]
    priority_hint = 3
    if p1_terms and any(t in low_all for t in p1_terms):
        priority_hint = 1
    elif p2_terms and any(t in low_all for t in p2_terms):
        priority_hint = 2

    return JobTags(
        work_mode=work_mode,
        employment_type=employment_type,
        seniority=seniority,
        language=language,
        country=country,
        salary_text=salary_text,
        track_tags=track_tags,
        noise_flags=noise_flags,
        priority_hint=priority_hint,
    )
