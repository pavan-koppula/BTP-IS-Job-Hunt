"""Cloud job search and Gemini classification pipeline for SAP BTP Integration Suite roles."""

from __future__ import annotations

import csv
import datetime as dt
import html as html_lib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlencode, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "job_tracker.csv"
DASHBOARD_PATH = ROOT / "job_dashboard.html"
INDEX_PATH = ROOT / "index.html"
REPORTS_DIR = ROOT / "daily_reports"

REQUEST_TIMEOUT = 20
GEMINI_TIMEOUT = 45
GEMINI_PACE_SECONDS = 1.5
BATCH_SIZE = 8
MAX_LINKEDIN_DETAILS = 20
LINKEDIN_PACE_SECONDS = 1.5

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

CSV_HEADERS = [
    "Date_Found",
    "Company",
    "Role_Title",
    "Location",
    "Work_Mode",
    "Employment_Type",
    "Required_Experience",
    "Key_Skills",
    "Posted_Date",
    "Match_Level",
    "Shift_Salary",
    "Source_Portal",
    "Apply_Link",
    "Status",
    "Applied_Date",
    "Recruiter_Contact",
    "Next_Follow_Up",
    "Notes",
]

MATCH_ORDER = {"Strong Match": 0, "Suitable Match": 1}

GREENHOUSE_PORTALS = [
    {"company": "Celonis", "portal": "Greenhouse (Celonis)", "slug": "celonis"},
    {"company": "Trintech", "portal": "Greenhouse (Trintech)", "slug": "trintech"},
    {"company": "Coupa", "portal": "Greenhouse (Coupa)", "slug": "coupa"},
    {"company": "Conga", "portal": "Greenhouse (Conga)", "slug": "conga"},
    {"company": "UiPath", "portal": "Greenhouse (UiPath)", "slug": "uipath"},
]

LEVER_PORTALS = [
    {"company": "HighRadius", "portal": "Lever (HighRadius)", "slug": "highradius"},
    {"company": "Birlasoft", "portal": "Lever (Birlasoft)", "slug": "birlasoft"},
]

RMK_PORTALS = [
    {
        "company": "Deloitte India",
        "portal": "Deloitte Careers",
        "base": "https://southasiacareers.deloitte.com",
        "search_path": "/search/",
        "queries": ["SAP CPI", "SAP Integration Suite", "SAP BTP Integration"],
    },
    {
        "company": "EY",
        "portal": "EY Careers",
        "base": "https://careers.ey.com",
        "search_path": "/ey/search/",
        "queries": ["SAP CPI", "SAP Integration Suite", "SAP BTP"],
    },
    {
        "company": "YASH Technologies",
        "portal": "YASH Careers",
        "base": "https://careers.yash.com",
        "search_path": "/search/",
        "queries": ["SAP CPI", "SAP Integration Suite", "SAP BTP"],
    },
]

SMARTRECRUITERS_PORTALS = [
    {"company": "Bosch (BGSW)", "portal": "Bosch Careers", "slug": "BoschGroup"},
    {"company": "Nagarro", "portal": "Nagarro Careers", "slug": "Nagarro1"},
]

EXEC_MGMT_TITLE_RE = re.compile(
    r"\b(associate director|director|vice president|vp|partner|manager|assistant manager|sr\.?\s*manager|senior manager|principal)\b",
    re.I,
)
SENIOR_TITLE_RE = re.compile(
    r"\b(lead\s+consultant|team\s+lead|tech\s+lead|\blead\b|architect)\b",
    re.I,
)
TRUNCATED_SENIOR_TITLE_RE = re.compile(
    r"(?:\b(?:with|having|min\.?|minimum|at\s+least|over|more\s+than|exp\.?|experience)\s+(?:[5-9]|[1-2]\d)\+?(?:\s|$)|\b(?:[5-9]|[1-2]\d)\s*\+\s*(?:$|yrs?|years?|exp\b)|\b(?:[5-9]|[1-2]\d)\s*[-–]\s*(?:[5-9]|[1-2]\d)?\s*$)",
    re.I,
)
SAP_ROLE_TITLE_RE = re.compile(
    r"\b(sap|cpi|btp|integration|pi\s*/?\s*po|po\s*/?\s*pi|xi\s*/?\s*pi|iflow|middleware|api\s+management|event\s+mesh)\b",
    re.I,
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
IGNORED_EMAIL_PREFIXES = ("noreply", "no-reply", "donotreply", "do-not-reply")
IGNORED_EMAIL_DOMAINS = ("example.com", "sentry.io", "wixpress.com")
IGNORED_EMAIL_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
INTEGRATION_TOKEN_RE = re.compile(
    r"\b(sap\s+cpi|cloud\s+integration|cloud\s+platform\s+integration|integration\s+suite|pi/po|pi\s+po|po/pi|xi/pi|iflow|sap\s+api\s+management|sap\s+event\s+mesh|sap\s+b2b|sap\s+tpm|trading\s+partner\s+management)\b",
    re.I,
)
NON_INTEGRATION_TITLE_RE = re.compile(
    r"\b(sap\s+(?:basis|abap|hcm|pm|fiori|ui5|capm|sd|mm|fico|pp|qm|ewm|gts|mdg|bw|sac|bpa|fsm|fsa|work\s*zone)|abap|basis|fiori|ariba|datasphere|successfactors|mulesoft|boomi|informatica|workato|workzone|build process automation|s/4\s*hana|s4\s*hana|s4hana|functional\s+consultant|others)\b",
    re.I,
)
EXPIRED_JOB_RE = re.compile(
    r"(job\s+(?:is\s+)?(?:no\s+longer\s+available|expired|closed|not\s+found|filled|removed)"
    r"|no\s+longer\s+accepting\s+applications"
    r"|position\s+has\s+been\s+filled"
    r"|page\s+not\s+found|404\s+not\s+found)",
    re.I,
)
DIRECT_AUDIT_PORTALS = ("deloitte", "ey.com", "yash.com", "smartrecruiters.com", "wipro.com")
EXP_RANGE_OR_MIN_RE = re.compile(
    r"(?:(?<!\w)(?:minimum(?:\s+of)?|min\.?|at\s+least|more\s+than|over|>=?)\s*)?"
    r"(?<![.\d])(?:(\d{1,2}(?:\.\d+)?)\s*(?:[-–]|to)\s*(\d{1,2}(?:\.\d+)?)|(\d{1,2}(?:\.\d+)?)\+?)\s*"
    r"(?:years?|yrs?|yr)\+?\b",
    re.I,
)
NEGATIVE_EXP_PREFIX_RE = re.compile(
    r"(?:\b(?:under|less\s+than|up\s+to|upto|max\.?|maximum(?:\s+of)?|below|within|not\s+more\s+than|no\s+more\s+than|not|no)"
    r"|<=?|(?:\b(?:in|over|for|during)\s+the\s+(?:last|past|next)|\b(?:last|past|celebrat(?:ing|ed)|founded|established|marking)))\s*$",
    re.I,
)
NON_EXP_SUFFIX_RE = re.compile(
    r"^\s*(?:ago\b|old\b|older\b|of\s+age\b"
    r"|in\s+(?:business|the\s+industry|operation|operations|existence|the\s+market)\b"
    r"|of\s+(?:company|corporate|business|industry|our|proven|rich|combined)?\s*"
    r"(?:history|heritage|legacy|excellence|innovation|growth|success|operation|operations|partnership|trust|service|tradition)\b"
    r"|of\s+(?:company|corporate|business|our)\s+leadership\b"
    r"|(?:integrated\s+)?(?:bachelor'?s?|master'?s?|university|college)?\s*degree\b"
    r"|(?:warranty|validity|bond|lock[- ]in|subscription)\b)",
    re.I,
)
BARE_EXP_RANGE_RE = re.compile(
    r"^\s*(\d{1,2}(?:\.\d+)?)\s*(?:[-–]|to)\s*(\d{1,2}(?:\.\d+)?)\s*$", re.I
)
BARE_EXP_SINGLE_RE = re.compile(r"^\s*(\d{1,2}(?:\.\d+)?)\+?\s*$", re.I)
INDIA_COUNTRY_RE = re.compile(r"\b(?:pan[-\s]*india|anywhere\s+in\s+india|india)\b", re.I)
INDIA_CITY_STATE_RE = re.compile(
    r"\b(?:"
    r"hyderabad|secunderabad|bengaluru|bangalore|pune|chennai|mumbai|navi\s+mumbai|thane|"
    r"gurugram|gurgaon|noida|greater\s+noida|new\s+delhi|delhi(?:\s+ncr)?|ncr|faridabad|ghaziabad|"
    r"kolkata|ahmedabad|gandhinagar|vadodara|surat|kochi|cochin|thiruvananthapuram|trivandrum|"
    r"coimbatore|indore|jaipur|chandigarh|mohali|nagpur|bhubaneswar|visakhapatnam|vizag|vijayawada|"
    r"mysuru|mysore|mangaluru|mangalore|lucknow|bhopal|nashik|madurai|"
    r"telangana|karnataka|maharashtra|tamil\s+nadu|haryana|uttar\s+pradesh|gujarat|"
    r"west\s+bengal|kerala|rajasthan|madhya\s+pradesh|andhra\s+pradesh|odisha|punjab|goa"
    r")\b",
    re.I,
)
INDIA_CODE_SEGMENT_RE = re.compile(r"(?:,\s*in\b|\(\s*in\s*\))", re.I)
NON_INDIA_CONTEXT_RE = re.compile(
    r"\b(?:indiana|indianapolis|fort\s+wayne|evansville|south\s+bend|bloomington|"
    r"usa|u\.s\.a?\.?|united\s+states|germany|munich|berlin|frankfurt|uk|united\s+kingdom|"
    r"london|manchester|singapore|uae|dubai|abu\s+dhabi|canada|toronto|vancouver|"
    r"australia|sydney|melbourne|poland|warsaw|krakow|romania|bucharest|"
    r"philippines|manila|cebu|ireland|dublin|netherlands|amsterdam|france|paris|switzerland|zurich)\b",
    re.I,
)
HYDERABAD_RE = re.compile(r"\b(?:hyderabad|secunderabad)\b", re.I)
REMOTE_INDIA_RE = re.compile(r"\b(?:remote|wfh|work\s+from\s+home|anywhere\s+in\s+india)\b", re.I)
BARE_REMOTE_RE = re.compile(r"^(?:remote|wfh|work\s+from\s+home)$", re.I)
TRACKING_QUERY_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "trk", "trkinfo", "refid", "src", "source", "fbclid", "gclid", "si"}


def _parse_exp_num(raw: str) -> int | float:
    """Parse numeric string into int when whole-valued, else float."""
    val = float(raw)
    return int(val) if val.is_integer() else val


def _iter_experience_matches(text: str) -> list[tuple[int | float, int | float | None]]:
    """Extract candidate experience (min_years, max_years) pairs, skipping upper-bound and prose false positives."""
    src = text or ""
    matches: list[tuple[int | float, int | float | None]] = []
    for m in EXP_RANGE_OR_MIN_RE.finditer(src):
        prefix = src[max(0, m.start() - 35) : m.start()]
        if NEGATIVE_EXP_PREFIX_RE.search(prefix):
            continue
        suffix = src[m.end() : min(len(src), m.end() + 60)]
        if NON_EXP_SUFFIX_RE.search(suffix):
            continue
        lo_str, hi_str, single_str = m.groups()
        lo = _parse_exp_num(lo_str if lo_str is not None else single_str)
        hi = _parse_exp_num(hi_str) if hi_str is not None else None
        matches.append((lo, hi))
    return matches


def extract_min_years(text: str) -> float | int | None:
    """Return the minimum candidate experience years stated in text, or None if unspecified."""
    matches = _iter_experience_matches(text)
    if not matches:
        return None
    return min(lo for lo, _ in matches)


def has_5plus_years_requirement(text: str) -> bool:
    """Return True if text states a minimum experience requirement of 5 or more years."""
    return any(lo >= 5 for lo, _ in _iter_experience_matches(text))


def is_target_exp_highlight(req_exp: str) -> bool:
    """Return True if req_exp aligns with the ~3-4 yrs target highlight window (excluding >=5 and <=2 max)."""
    raw = (req_exp or "").strip()
    if not raw or has_5plus_years_requirement(raw):
        return False
    matches = _iter_experience_matches(raw)
    if matches:
        lo, hi = matches[0]
    else:
        m_range = BARE_EXP_RANGE_RE.match(raw)
        if m_range:
            lo, hi = _parse_exp_num(m_range.group(1)), _parse_exp_num(m_range.group(2))
        else:
            m_single = BARE_EXP_SINGLE_RE.match(raw)
            if not m_single:
                return False
            lo, hi = _parse_exp_num(m_single.group(1)), None
    if lo >= 5:
        return False
    return lo < 5 and (hi >= 3 if hi is not None else 3 <= lo < 5)

_MODEL_POOL: list[str] | None = None


def normalize_text(value: str) -> str:
    """Normalize text for cross-platform deduplication."""
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def normalize_url(url: str) -> str:
    """Strip tracking query parameters and trailing slashes for reliable URL deduplication."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw.rstrip("/")
    qs = parse_qs(parsed.query, keep_blank_values=False)
    cleaned_qs = {k: v for k, v in qs.items() if k.lower() not in TRACKING_QUERY_PARAMS}
    new_query = urlencode(cleaned_qs, doseq=True)
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", new_query, ""))


def resolve_redirect_url(url: str) -> str:
    """Unwrap google.com/goto redirects or return empty string if unresolvable."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if "google.com/goto" not in raw.lower():
        return normalize_url(raw)
    qs = parse_qs(urlparse(raw).query)
    for key in ("url", "q"):
        if qs.get(key) and qs[key][0].startswith("http"):
            return normalize_url(qs[key][0])
    try:
        resp = requests.head(raw, headers=HEADERS, timeout=10, allow_redirects=True)
        if resp.url and "google.com/goto" not in resp.url.lower():
            return normalize_url(resp.url)
    except requests.RequestException:
        pass
    return ""


def dedup_key(company: str, role: str, location: str) -> tuple[str, str, str]:
    """Build normalized (company, role, city) tuple for duplicate detection."""
    loc_city = normalize_text(location.split(",")[0]).replace("bangalore", "bengaluru")
    comp = normalize_text(company)
    comp = re.sub(r"\b(india|private|limited|pvt|ltd|inc)\b", "", comp).strip()
    comp = re.sub(r"\s+", " ", comp)
    return (comp, normalize_text(role), loc_city)


def location_rank(location: str) -> int:
    """Rank locations within a match tier: 0=Hyderabad, 1=Remote India, 2=Other Indian cities/Pan India."""
    loc = (location or "").strip()
    if HYDERABAD_RE.search(loc):
        return 0
    if REMOTE_INDIA_RE.search(loc):
        return 1
    return 2


def is_india_location(location: str) -> bool:
    """Return True for any Indian city, state, Pan India, or Remote India location (excluding Indiana/USA/non-India)."""
    loc = (location or "").strip()
    if not loc or loc.lower().startswith("not specified"):
        return False
    if INDIA_COUNTRY_RE.search(loc) or INDIA_CITY_STATE_RE.search(loc):
        return True
    if INDIA_CODE_SEGMENT_RE.search(loc) and not NON_INDIA_CONTEXT_RE.search(loc):
        return True
    return False


def is_preferred_location(location: str) -> bool:
    """Return True when location is inside India AND is Hyderabad/Secunderabad or Remote/WFH in India."""
    loc = (location or "").strip()
    if not is_india_location(loc):
        return False
    return bool(HYDERABAD_RE.search(loc) or REMOTE_INDIA_RE.search(loc))


is_target_india_location = is_india_location


def extract_linkedin_job_id(url: str) -> str | None:
    """Extract numeric LinkedIn job posting ID from a LinkedIn job URL, or return None."""
    raw = (url or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if "linkedin.com" not in parsed.netloc.lower():
        return None
    m = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d{6,})(?:/|$)", parsed.path, re.I)
    if m:
        return m.group(1)
    m = re.search(r"/jobs-guest/jobs/api/jobPosting/(\d{6,})(?:/|$)", parsed.path, re.I)
    if m:
        return m.group(1)
    qs = parse_qs(parsed.query)
    cur_id = (qs.get("currentJobId") or [""])[0].strip()
    if cur_id.isdigit() and len(cur_id) >= 6:
        return cur_id
    return None


def _normalize_linkedin_job_url(url: str, job_id: str | None = None) -> str:
    """Preserve clean slugged LinkedIn job URL normalized to https://in.linkedin.com/jobs/view/..."""
    norm = normalize_url(url)
    if norm:
        parsed = urlparse(norm)
        if "linkedin.com" in parsed.netloc.lower() and "/jobs/view/" in parsed.path.lower():
            return urlunparse(("https", "in.linkedin.com", parsed.path.rstrip("/"), "", "", ""))
    if job_id:
        return f"https://in.linkedin.com/jobs/view/{job_id}"
    return norm


def _has_senior_title_without_under5(title: str, text_for_exp: str) -> bool:
    """Return True if title is hard exec/mgmt, truncated senior, or lead/architect without explicit <5 yrs."""
    if EXEC_MGMT_TITLE_RE.search(title or "") or TRUNCATED_SENIOR_TITLE_RE.search(title or ""):
        return True
    if SENIOR_TITLE_RE.search(title or ""):
        min_yrs = extract_min_years(text_for_exp or "")
        if min_yrs is None or min_yrs >= 5:
            return True
    return False


def should_pre_exclude(title: str, raw_text: str) -> bool:
    """Drop expired, senior/management, truncated senior, or non-Integration-Suite listings before calling Gemini."""
    if is_listing_expired(raw_text):
        return True
    if _has_senior_title_without_under5(title or "", raw_text or ""):
        return True
    if title and not SAP_ROLE_TITLE_RE.search(title):
        return True
    if NON_INTEGRATION_TITLE_RE.search(title or "") and not INTEGRATION_TOKEN_RE.search(title or ""):
        return True
    combined = f"{title} {raw_text}"
    if not INTEGRATION_TOKEN_RE.search(combined) or not re.search(r"\bsap\b", combined, re.I):
        return True
    if has_5plus_years_requirement(combined):
        return True
    return False


def prune_expired_and_non_cpi(
    rows: list[dict[str, str]], notes: list[str]
) -> tuple[list[dict[str, str]], set[str], set[tuple[str, str, str]]]:
    """Verify direct-portal tracker links are active, India-wide <5 yrs CPI, and normalized to R3 Match_Level."""
    kept: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    pruned_count = 0

    for row in rows:
        url = normalize_url(row.get("Apply_Link") or "")
        title = row.get("Role_Title", "")
        status = (row.get("Status") or "Open").strip()
        if status == "Open":
            req_exp = row.get("Required_Experience", "")
            loc = row.get("Location", "")
            if (
                not url
                or "google.com/goto" in url.lower()
                or _has_senior_title_without_under5(title, req_exp)
                or (NON_INTEGRATION_TITLE_RE.search(title) and not INTEGRATION_TOKEN_RE.search(title))
                or has_5plus_years_requirement(req_exp)
                or not is_india_location(loc)
            ):
                pruned_count += 1
                continue
            if any(host in url.lower() for host in DIRECT_AUDIT_PORTALS):
                try:
                    resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
                    if resp.status_code in (404, 410):
                        pruned_count += 1
                        continue
                    if resp.ok:
                        text = strip_html(resp.text)
                        if (
                            is_listing_expired(text)
                            or has_5plus_years_requirement(text)
                            or (len(text) > 500 and not INTEGRATION_TOKEN_RE.search(f"{title} {text}"))
                        ):
                            pruned_count += 1
                            continue
                except requests.RequestException:
                    pass
            norm_level = determine_match_level(
                {
                    "relevant": True,
                    "role_title": title,
                    "location": loc,
                    "required_experience": req_exp,
                    "min_years": extract_min_years(req_exp),
                    "key_skills": row.get("Key_Skills", ""),
                    "match_level": row.get("Match_Level", "Suitable Match"),
                }
            )
            if norm_level is None:
                pruned_count += 1
                continue
            row["Match_Level"] = norm_level

        kept.append(row)
        if url:
            seen_urls.add(url)
        seen_keys.add(
            dedup_key(
                row.get("Company", ""),
                title,
                row.get("Location", ""),
            )
        )

    if pruned_count:
        notes.append(f"Pruned {pruned_count} expired or non-CPI direct-portal row(s).")
    return kept, seen_urls, seen_keys


def sanitize_error(message: str) -> str:
    """Strip any API key tokens or query secrets from logged diagnostic messages."""
    cleaned = re.sub(r"([?&](?:key|api_key)=)[^&\s'\"]+", r"\1[REDACTED]", message, flags=re.I)
    cleaned = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "[REDACTED]", cleaned)
    return cleaned


def is_listing_expired(text: str) -> bool:
    """Detect whether a fetched job page indicates the vacancy is closed or expired."""
    return bool(EXPIRED_JOB_RE.search((text or "")[:8000]))


def strip_html(html_text: str) -> str:
    """Convert HTML fragment to compact plain text, stripping boilerplate tags."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "aside"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True))


def load_existing_tracker() -> tuple[list[dict[str, str]], set[str], set[tuple[str, str, str]]]:
    """Load existing rows and deduplication sets from job_tracker.csv."""
    if not TRACKER_PATH.exists():
        return [], set(), set()

    rows: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()

    with TRACKER_PATH.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows.append(row)
            url = (row.get("Apply_Link") or "").strip().rstrip("/")
            if url:
                seen_urls.add(url)
            seen_keys.add(
                dedup_key(
                    row.get("Company", ""),
                    row.get("Role_Title", ""),
                    row.get("Location", ""),
                )
            )
    return rows, seen_urls, seen_keys


def _compact_raw_text(full_text: str) -> str:
    """Compact long job descriptions to <=12000 chars while preserving experience mentions."""
    if len(full_text) <= 12000:
        return full_text
    exp_matches = [
        full_text[max(0, m.start() - 60) : min(len(full_text), m.end() + 60)]
        for m in EXP_RANGE_OR_MIN_RE.finditer(full_text)
    ]
    exp_tail = " | ".join(exp_matches[:10])
    return f"{full_text[:10500]} ... {exp_tail}"[:12000]


def extract_recruiter_emails(text: str) -> str:
    """Extract unique recruiter/hiring email addresses from text (e.g., LinkedIn hiring posts)."""
    seen: list[str] = []
    for match in EMAIL_RE.findall(text or ""):
        lower = match.lower()
        local, _, domain = lower.partition("@")
        if any(local.startswith(prefix) for prefix in IGNORED_EMAIL_PREFIXES):
            continue
        if domain in IGNORED_EMAIL_DOMAINS or domain.endswith(IGNORED_EMAIL_EXTS):
            continue
        if match not in seen:
            seen.append(match)
    return ", ".join(seen[:3])


def parse_posted_date(value: str, reference_date: dt.date | None = None) -> dt.date | None:
    """Parse absolute or relative Posted_Date strings into a date object, or return None."""
    raw = (value or "").strip()
    if not raw or "not specified" in raw.lower():
        return None
    iso_match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if iso_match:
        try:
            return dt.date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            return None
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    rel_match = re.search(r"\b(\d+)\s+(hour|day|week|month)s?\s+ago\b", raw, re.I)
    if rel_match:
        ref = reference_date or dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
        amount = int(rel_match.group(1))
        unit = rel_match.group(2).lower()
        if unit == "hour":
            return ref
        if unit == "day":
            return ref - dt.timedelta(days=amount)
        if unit == "week":
            return ref - dt.timedelta(days=7 * amount)
        if unit == "month":
            return ref - dt.timedelta(days=30 * amount)
    return None


def find_repost_target(
    existing_rows: list[dict[str, str]],
    apply_link: str,
    company: str,
    role_title: str,
    location: str,
    new_posted_date: str,
    reference_date: dt.date | None = None,
) -> dict[str, str] | None:
    """Return matching Open row for safe in-place repost update (>=7 days newer), else None."""
    new_dt = parse_posted_date(new_posted_date, reference_date)
    if new_dt is None:
        return None

    norm_url = normalize_url(apply_link)
    cand_key = dedup_key(company, role_title, location)
    has_real_company = bool(cand_key[0] and cand_key[0] != "not specified")

    for row in existing_rows:
        if (row.get("Status") or "Open").strip() != "Open":
            continue
        row_url = normalize_url(row.get("Apply_Link") or "")
        row_key = dedup_key(row.get("Company", ""), row.get("Role_Title", ""), row.get("Location", ""))
        url_match = bool(norm_url and row_url and norm_url == row_url)
        key_match = bool(has_real_company and row_key == cand_key)
        if not (url_match or key_match):
            continue
        old_dt = parse_posted_date(row.get("Posted_Date") or "", reference_date)
        if old_dt is not None and (new_dt - old_dt).days >= 7:
            return row
    return None


def apply_repost_update(target_row: dict[str, str], new_data: dict[str, str], today_str: str) -> None:
    """Update an existing Open tracker row in-place for a verified repost and mark Notes."""
    target_row["Date_Found"] = today_str
    target_row["Posted_Date"] = new_data.get("Posted_Date") or target_row.get("Posted_Date", "")
    if new_data.get("Apply_Link"):
        target_row["Apply_Link"] = new_data["Apply_Link"]
    for field in (
        "Work_Mode",
        "Employment_Type",
        "Required_Experience",
        "Key_Skills",
        "Match_Level",
        "Shift_Salary",
        "Source_Portal",
    ):
        val = (new_data.get(field) or "").strip()
        if val and val != "Not specified.":
            target_row[field] = val
    if new_data.get("Recruiter_Contact") and not (target_row.get("Recruiter_Contact") or "").strip():
        target_row["Recruiter_Contact"] = new_data["Recruiter_Contact"]

    repost_note = f"Reposted {today_str} (new posted date: {target_row['Posted_Date']})"
    existing_notes = (target_row.get("Notes") or "").strip()
    if repost_note not in existing_notes:
        target_row["Notes"] = f"{existing_notes}; {repost_note}" if existing_notes else repost_note


def fetch_job_snippet(url: str) -> str:
    """Fetch plain-text excerpt from a job detail page, preferring LinkedIn guest API for LinkedIn URLs."""
    job_id = extract_linkedin_job_id(url)
    target_url = (
        f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
        if job_id
        else url
    )
    try:
        resp = requests.get(target_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return _compact_raw_text(strip_html(resp.text))
    except requests.RequestException:
        if job_id and target_url != url:
            try:
                resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
                resp.raise_for_status()
                return _compact_raw_text(strip_html(resp.text))
            except requests.RequestException:
                return ""
        return ""


def _linkedin_guest_get(url: str, params: dict[str, str] | None = None) -> requests.Response:
    """GET a LinkedIn Guest Jobs endpoint with one 4s retry on HTTP 429/999."""
    for attempt in range(2):
        resp = requests.get(url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code in (429, 999):
            if attempt == 0:
                time.sleep(4)
                continue
            return resp
        resp.raise_for_status()
        return resp
    raise requests.RequestException("LinkedIn Guest request failed")


def fetch_linkedin_guest_jobs(notes: list[str], seen_urls: set[str]) -> list[dict[str, str]]:
    """Fetch recent India-wide SAP CPI / Integration Suite jobs from LinkedIn Guest Jobs API."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = {normalize_url(u) for u in seen_urls if u}
    seen_ids: set[str] = {
        jid for u in seen_urls if (jid := extract_linkedin_job_id(u)) is not None
    }

    search_url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    queries = ("SAP CPI", "SAP BTP Integration Suite", "SAP Cloud Integration")
    detail_fetches = 0
    rate_limited_code: int | None = None

    for query in queries:
        if detail_fetches >= MAX_LINKEDIN_DETAILS or rate_limited_code is not None:
            break
        for start in (0, 10):
            if detail_fetches >= MAX_LINKEDIN_DETAILS or rate_limited_code is not None:
                break
            params = {
                "keywords": query,
                "location": "India",
                "f_TPR": "r604800",
                "sortBy": "DD",
                "start": str(start),
            }
            try:
                resp = _linkedin_guest_get(search_url, params=params)
            except requests.RequestException as exc:
                notes.append(f"LinkedIn Guest Jobs ({query}, start={start}): {sanitize_error(str(exc))}")
                break

            if resp.status_code in (429, 999):
                rate_limited_code = resp.status_code
                notes.append(
                    f"LinkedIn Guest Jobs: HTTP {resp.status_code} rate limit/block during search "
                    f"({query}, start={start}); returning {len(candidates)} collected candidate(s)."
                )
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select("li") or soup.select(".base-card")
            if not cards:
                break

            for card in cards:
                if detail_fetches >= MAX_LINKEDIN_DETAILS or rate_limited_code is not None:
                    break
                link_el = card.select_one("a.base-card__full-link") or card.select_one("a[href*='/jobs/view/']")
                if not link_el:
                    continue
                raw_href = (link_el.get("href") or "").strip()
                job_id = extract_linkedin_job_id(raw_href)
                if not job_id:
                    urn = card.get("data-entity-urn") or ""
                    if not urn:
                        urn_el = card.select_one("[data-entity-urn]")
                        urn = (urn_el.get("data-entity-urn") or "") if urn_el else ""
                    m_urn = re.search(r"(\d{6,})", urn)
                    if m_urn:
                        job_id = m_urn.group(1)

                apply_url = _normalize_linkedin_job_url(raw_href, job_id)
                if not apply_url or apply_url in seen_local or (job_id and job_id in seen_ids):
                    continue

                title_el = card.select_one(".base-search-card__title") or card.select_one("h3")
                title = (title_el.get_text(" ", strip=True) if title_el else link_el.get_text(" ", strip=True)).strip()
                comp_el = card.select_one(".base-search-card__subtitle") or card.select_one("h4")
                company = comp_el.get_text(" ", strip=True) if comp_el else "Not specified."
                loc_el = card.select_one(".job-search-card__location")
                location = (loc_el.get_text(" ", strip=True) if loc_el else "").strip()
                if BARE_REMOTE_RE.match(location):
                    location = "Remote, India"

                time_el = card.select_one("time")
                posted_date = "Not specified."
                if time_el:
                    posted_date = (time_el.get("datetime") or time_el.get_text(" ", strip=True) or "Not specified.").strip()

                if not is_india_location(location):
                    continue
                if EXEC_MGMT_TITLE_RE.search(title) or TRUNCATED_SENIOR_TITLE_RE.search(title):
                    continue
                if title and not SAP_ROLE_TITLE_RE.search(title):
                    continue
                if NON_INTEGRATION_TITLE_RE.search(title) and not INTEGRATION_TOKEN_RE.search(title):
                    continue

                seen_local.add(apply_url)
                if job_id:
                    seen_ids.add(job_id)

                if not job_id:
                    continue

                if LINKEDIN_PACE_SECONDS > 0:
                    time.sleep(LINKEDIN_PACE_SECONDS)

                detail_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
                detail_fetches += 1
                try:
                    d_resp = _linkedin_guest_get(detail_url)
                except requests.RequestException as exc:
                    notes.append(f"LinkedIn Guest Jobs detail ({job_id}): {sanitize_error(str(exc))}")
                    continue

                if d_resp.status_code in (429, 999):
                    rate_limited_code = d_resp.status_code
                    notes.append(
                        f"LinkedIn Guest Jobs: HTTP {d_resp.status_code} rate limit/block on detail "
                        f"({job_id}); returning {len(candidates)} collected candidate(s)."
                    )
                    break

                d_soup = BeautifulSoup(d_resp.text, "html.parser")
                desc_el = d_soup.select_one(".show-more-less-html__markup") or d_soup.select_one(".description__text")
                raw_full = desc_el.get_text(" ", strip=True) if desc_el else strip_html(d_resp.text)
                raw_full = re.sub(r"\s+", " ", raw_full).strip()

                emp_type = "Not specified."
                for crit in d_soup.select(".description__job-criteria-item"):
                    sub = crit.select_one(".description__job-criteria-subheader") or crit.select_one("h3")
                    val = crit.select_one(".description__job-criteria-text") or crit.select_one("span")
                    if sub and val and "employment type" in sub.get_text(" ", strip=True).lower():
                        emp_type = val.get_text(" ", strip=True) or "Not specified."
                        break

                if should_pre_exclude(title, raw_full):
                    continue

                candidates.append(
                    {
                        "company": company or "Not specified.",
                        "role_title": title,
                        "location": location,
                        "employment_type": emp_type,
                        "posted_date": posted_date or "Not specified.",
                        "source_portal": "LinkedIn",
                        "apply_link": apply_url,
                        "recruiter_contact": extract_recruiter_emails(raw_full),
                        "raw_text": _compact_raw_text(raw_full),
                    }
                )

    if rate_limited_code is None:
        notes.append(
            f"LinkedIn Guest Jobs (linkedin.com/jobs-guest): scanned {detail_fetches} detail page(s), "
            f"{len(candidates)} candidate(s) passed pre-filters."
        )
    return candidates


def fetch_rmk_portal(portal_cfg: dict[str, Any], notes: list[str], seen_urls: set[str]) -> list[dict[str, str]]:
    """Fetch public SAP CPI / Integration Suite listings from SuccessFactors RMK career portals."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = set(seen_urls)
    base = portal_cfg["base"]
    search_path = portal_cfg["search_path"]

    for query in portal_cfg["queries"]:
        url = f"{base}{search_path}?createNewAlert=false&q={quote_plus(query)}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as exc:
            notes.append(f"{portal_cfg['portal']} ({query}): {sanitize_error(str(exc))}")
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        for row in soup.select("tr.data-row"):
            link_el = row.select_one("a.jobTitle-link")
            if not link_el:
                continue
            href = urljoin(base, link_el.get("href", "")).split("?")[0].rstrip("/")
            if not href or href in seen_local:
                continue
            seen_local.add(href)

            title = link_el.get_text(" ", strip=True)
            loc_el = row.select_one(".jobLocation")
            date_el = row.select_one(".jobDate")
            location = loc_el.get_text(" ", strip=True) if loc_el else "Not specified."
            posted = date_el.get_text(" ", strip=True) if date_el else "Not specified."

            if not is_india_location(location):
                continue
            if (
                EXEC_MGMT_TITLE_RE.search(title)
                or TRUNCATED_SENIOR_TITLE_RE.search(title)
                or (NON_INTEGRATION_TITLE_RE.search(title) and not INTEGRATION_TOKEN_RE.search(title))
            ):
                continue

            snippet = fetch_job_snippet(href)
            if should_pre_exclude(title, snippet):
                continue

            candidates.append(
                {
                    "company": portal_cfg["company"],
                    "role_title": title,
                    "location": location,
                    "posted_date": posted,
                    "source_portal": portal_cfg["portal"],
                    "apply_link": href,
                    "raw_text": snippet,
                }
            )
    return candidates


def fetch_smartrecruiters_portal(
    cfg: dict[str, str], notes: list[str], seen_urls: set[str]
) -> list[dict[str, str]]:
    """Fetch India SAP integration openings from public SmartRecruiters JSON APIs."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = set(seen_urls)
    slug = cfg["slug"]

    for query in ("SAP CPI", "SAP Integration Suite", "SAP BTP"):
        api_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?q={quote_plus(query)}&limit=25"
        try:
            resp = requests.get(api_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            items = resp.json().get("content", [])
        except (requests.RequestException, ValueError) as exc:
            notes.append(f"{cfg['portal']} ({query}): {sanitize_error(str(exc))}")
            continue

        for item in items:
            loc_obj = item.get("location") or {}
            country = (loc_obj.get("country") or "").lower()
            full_loc = (loc_obj.get("fullLocation") or loc_obj.get("city") or "").strip()
            if country == "in":
                if not full_loc:
                    full_loc = "India"
                elif BARE_REMOTE_RE.match(full_loc):
                    full_loc = "Remote, India"
                elif not is_india_location(full_loc):
                    full_loc = f"{full_loc}, India"
            elif not is_india_location(full_loc):
                continue

            posting_id = item.get("id", "")
            if not posting_id:
                continue
            title = item.get("name", "")
            if EXEC_MGMT_TITLE_RE.search(title) or TRUNCATED_SENIOR_TITLE_RE.search(title):
                continue

            detail_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{posting_id}"
            try:
                d_resp = requests.get(detail_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
                d_resp.raise_for_status()
                detail = d_resp.json()
            except (requests.RequestException, ValueError):
                continue

            apply_url = (detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{slug}/{posting_id}").split("?")[0].rstrip("/")
            if apply_url in seen_local:
                continue
            seen_local.add(apply_url)

            sections = (detail.get("jobAd") or {}).get("sections") or {}
            raw_parts = [
                strip_html((sections.get(key) or {}).get("text", ""))
                for key in ("jobDescription", "qualifications", "additionalInformation")
            ]
            raw_full = " ".join(p for p in raw_parts if p)
            if should_pre_exclude(title, raw_full):
                continue
            raw_text = _compact_raw_text(raw_full)

            released = (item.get("releasedDate") or "")[:10] or "Not specified."
            emp_type = ((item.get("typeOfEmployment") or {}).get("label") or "Not specified.")
            candidates.append(
                {
                    "company": cfg["company"],
                    "role_title": title,
                    "location": full_loc or "India",
                    "employment_type": emp_type,
                    "posted_date": released,
                    "source_portal": cfg["portal"],
                    "apply_link": apply_url,
                    "raw_text": raw_text,
                }
            )
    return candidates


def fetch_greenhouse_portal(
    cfg: dict[str, str], notes: list[str], seen_urls: set[str]
) -> list[dict[str, str]]:
    """Fetch India SAP integration openings from public Greenhouse JSON boards API."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = set(seen_urls)
    slug = cfg["slug"]
    api_url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        resp = requests.get(api_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        jobs = resp.json().get("jobs", [])
    except (requests.RequestException, ValueError) as exc:
        notes.append(f"{cfg['portal']}: {sanitize_error(str(exc))}")
        return []

    for job in jobs:
        location = ((job.get("location") or {}).get("name") or "").strip()
        if not is_india_location(location):
            continue
        title = (job.get("title") or "").strip()
        if (
            EXEC_MGMT_TITLE_RE.search(title)
            or TRUNCATED_SENIOR_TITLE_RE.search(title)
            or (NON_INTEGRATION_TITLE_RE.search(title) and not INTEGRATION_TOKEN_RE.search(title))
        ):
            continue
        apply_url = normalize_url(job.get("absolute_url") or "")
        if not apply_url or apply_url in seen_local:
            continue
        seen_local.add(apply_url)

        raw_full = strip_html(html_lib.unescape(job.get("content") or ""))
        if should_pre_exclude(title, raw_full):
            continue
        posted = (job.get("updated_at") or "")[:10] or "Not specified."
        candidates.append(
            {
                "company": cfg["company"],
                "role_title": title,
                "location": location,
                "posted_date": posted,
                "source_portal": cfg["portal"],
                "apply_link": apply_url,
                "raw_text": _compact_raw_text(raw_full),
            }
        )
    return candidates


def fetch_lever_portal(
    cfg: dict[str, str], notes: list[str], seen_urls: set[str]
) -> list[dict[str, str]]:
    """Fetch India SAP integration openings from public Lever JSON postings API."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = set(seen_urls)
    slug = cfg["slug"]
    api_url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        resp = requests.get(api_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        postings = resp.json()
    except (requests.RequestException, ValueError) as exc:
        notes.append(f"{cfg['portal']}: {sanitize_error(str(exc))}")
        return []

    if not isinstance(postings, list):
        return []

    for posting in postings:
        cats = posting.get("categories") or {}
        location = (cats.get("location") or "").strip()
        if not is_india_location(location):
            continue
        title = (posting.get("text") or "").strip()
        if (
            EXEC_MGMT_TITLE_RE.search(title)
            or TRUNCATED_SENIOR_TITLE_RE.search(title)
            or (NON_INTEGRATION_TITLE_RE.search(title) and not INTEGRATION_TOKEN_RE.search(title))
        ):
            continue
        apply_url = normalize_url(posting.get("hostedUrl") or "")
        if not apply_url or apply_url in seen_local:
            continue
        seen_local.add(apply_url)

        parts: list[str] = []
        if posting.get("descriptionPlain"):
            parts.append(str(posting["descriptionPlain"]))
        elif posting.get("description"):
            parts.append(strip_html(str(posting["description"])))
        for lst in posting.get("lists") or []:
            if isinstance(lst, dict):
                parts.append(str(lst.get("text") or ""))
                parts.append(strip_html(str(lst.get("content") or "")))
        if posting.get("additionalPlain"):
            parts.append(str(posting["additionalPlain"]))
        elif posting.get("additional"):
            parts.append(strip_html(str(posting["additional"])))
        raw_full = re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
        if should_pre_exclude(title, raw_full):
            continue

        created_ms = posting.get("createdAt")
        posted = "Not specified."
        if isinstance(created_ms, (int, float)) and created_ms > 0:
            posted = dt.datetime.fromtimestamp(created_ms / 1000, tz=dt.timezone.utc).strftime("%Y-%m-%d")
        emp_type = (cats.get("commitment") or "Not specified.").strip() or "Not specified."
        candidates.append(
            {
                "company": cfg["company"],
                "role_title": title,
                "location": location,
                "employment_type": emp_type,
                "posted_date": posted,
                "source_portal": cfg["portal"],
                "apply_link": apply_url,
                "raw_text": _compact_raw_text(raw_full),
            }
        )
    return candidates


def fetch_serper_jobs(notes: list[str], seen_urls: set[str] | None = None) -> list[dict[str, str]]:
    """Optional cloud web/board/portal search when SERPER_API_KEY secret is configured."""
    api_key = os.getenv("SERPER_API_KEY", "").strip()
    if not api_key:
        notes.append(
            "Broad aggregator & JS-portal scan (Naukri/LinkedIn/Indeed/Workday/company sites) skipped in cloud "
            "(optional SERPER_API_KEY secret not set)."
        )
        return []

    india_terms = '("India" OR "Hyderabad" OR "Bengaluru" OR "Pune" OR "Chennai" OR "Mumbai" OR "Gurugram" OR "Noida" OR "Remote")'
    queries = [
        (f'("SAP BTP Integration Suite" OR "SAP CPI" OR "SAP Cloud Integration") {india_terms} (site:naukri.com OR site:in.indeed.com)', "qdr:w", 15),
        (f'("SAP BTP Integration Suite" OR "SAP CPI" OR "SAP Cloud Integration") {india_terms} site:in.linkedin.com/jobs', "qdr:w", 15),
        (f'("SAP BTP Integration Suite" OR "SAP CPI" OR "SAP Cloud Integration" OR "SAP PI/PO to CPI") {india_terms} (site:foundit.in OR site:instahyre.com OR site:hirist.tech OR site:cutshort.io)', "qdr:w", 15),
        (f'("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Cloud Integration") {india_terms} (site:myworkdayjobs.com OR site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.smartrecruiters.com)', "qdr:m", 15),
        (f'("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Cloud Integration") {india_terms} (site:jobs.sap.com OR site:accenture.com OR site:infosys.com OR site:capgemini.com)', "qdr:m", 15),
        (f'("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Cloud Integration") {india_terms} (site:tcs.com OR site:cognizant.com OR site:wipro.com OR site:techmahindra.com OR site:ltimindtree.com)', "qdr:m", 20),
        (f'("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Cloud Integration") {india_terms} site:hcltech.com', "qdr:m", 15),
        (f'("SAP CPI" OR "SAP Integration Suite") {india_terms} (site:siemens.com OR site:novartis.com OR site:se.com OR site:shell.com OR site:unilever.com OR site:abb.com OR site:honeywell.com OR site:eursap.eu OR site:redglobal.com)', "qdr:m", 15),
        (f'("hiring" OR "looking for" OR "opening" OR "urgent requirement" OR "share your resume") ("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Cloud Integration") {india_terms} -"open to work" -"seeking" -"my resume" -"training" (site:linkedin.com/posts OR site:linkedin.com/feed/update)', "qdr:w", 15),
    ]
    candidates: list[dict[str, str]] = []
    seen: set[str] = {normalize_url(u) for u in (seen_urls or ()) if u}
    seen_ids: set[str] = {
        jid for u in (seen_urls or ()) if (jid := extract_linkedin_job_id(u)) is not None
    }

    for query, tbs_win, num_res in queries:
        data = None
        for attempt in range(2):
            try:
                resp = requests.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                    json={"q": query, "gl": "in", "num": num_res, "tbs": tbs_win},
                    timeout=REQUEST_TIMEOUT,
                )
                if resp.status_code in (429, 503) and attempt == 0:
                    time.sleep(2)
                    continue
                resp.raise_for_status()
                data = resp.json()
                break
            except requests.RequestException as exc:
                if attempt == 0 and isinstance(exc, (requests.Timeout, requests.ConnectionError)):
                    time.sleep(2)
                    continue
                notes.append(f"Serper web search error: {sanitize_error(str(exc))}")
                if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code in (401, 402, 403):
                    return candidates
                break
        if not data:
            continue

        for item in data.get("organic", []):
            raw_link = (item.get("link") or "").strip()
            link = resolve_redirect_url(raw_link)
            jid = extract_linkedin_job_id(link)
            if not link or link in seen or (jid and jid in seen_ids):
                continue
            if re.search(r"(glassdoor\.co\.in/Job/.*-jobs-SRCH_|naukri\.com/.*-jobs-in-|indeed\.co\.in/q-|linkedin\.com/jobs/search|foundit\.in/search|hirist\.tech/k/)", link, re.I):
                continue
            seen.add(link)
            if jid:
                seen_ids.add(jid)
            title = item.get("title", "")
            snippet = item.get("snippet", "")
            detail_text = fetch_job_snippet(link)
            combined_text = f"{snippet} {detail_text}".strip()
            if detail_text and should_pre_exclude(title, combined_text):
                continue
            if not detail_text and (
                _has_senior_title_without_under5(title, combined_text)
                or has_5plus_years_requirement(combined_text)
            ):
                continue
            portal_label = infer_portal(link)
            recruiter_contact = extract_recruiter_emails(combined_text) if portal_label == "LinkedIn Post" else ""
            candidates.append(
                {
                    "company": "Not specified.",
                    "role_title": title,
                    "location": "Not specified.",
                    "posted_date": item.get("date") or "Not specified.",
                    "source_portal": portal_label,
                    "apply_link": link,
                    "recruiter_contact": recruiter_contact,
                    "raw_text": combined_text[:12000],
                }
            )
    return candidates


def infer_portal(url: str) -> str:
    """Map URL host to readable source portal name."""
    lower = url.lower()
    mapping = [
        ("naukri.com", "Naukri"),
        ("linkedin.com/posts", "LinkedIn Post"),
        ("linkedin.com/feed/update", "LinkedIn Post"),
        ("linkedin.com", "LinkedIn"),
        ("indeed.com", "Indeed India"),
        ("glassdoor.", "Glassdoor"),
        ("foundit.in", "Foundit"),
        ("instahyre.com", "Instahyre"),
        ("hirist.", "Hirist"),
        ("cutshort.io", "Cutshort"),
        ("deloitte.com", "Deloitte Careers"),
        ("ey.com", "EY Careers"),
        ("yash.com", "YASH Careers"),
        ("sap.com", "SAP Careers"),
        ("smartrecruiters.com", "SmartRecruiters"),
    ]
    for domain, label in mapping:
        if domain in lower:
            return label
    return "Employer Portal"


def resolve_gemini_models(api_key: str) -> list[str]:
    """Resolve ordered list of active generateContent Gemini Flash models (preferring lite for higher quota)."""
    global _MODEL_POOL
    if _MODEL_POOL is not None:
        return _MODEL_POOL

    env_model = os.getenv("GEMINI_MODEL", "").strip()
    fallback = ["gemini-2.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"]

    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        models = resp.json().get("models", [])
        flash_models: list[str] = []
        any_gen: list[str] = []
        for m in models:
            name = (m.get("name") or "").removeprefix("models/")
            methods = m.get("supportedGenerationMethods") or []
            lower = name.lower()
            if (
                "generateContent" in methods
                and not any(skip in lower for skip in ("image", "tts", "audio", "live", "embedding", "robotics", "computer-use", "aqa"))
            ):
                any_gen.append(name)
                if "flash" in lower:
                    flash_models.append(name)

        pool = flash_models or any_gen
        if pool:
            def score(n: str) -> tuple[int, int, list[int], str]:
                ln = n.lower()
                is_lite = 1 if "lite" in ln else 0
                is_stable = 1 if ("preview" not in ln and "exp" not in ln) else 0
                nums = [int(x) for x in re.findall(r"\d+", ln)]
                return (is_lite, is_stable, nums, n)

            pool.sort(key=score, reverse=True)
            if env_model and env_model not in pool:
                pool.insert(0, env_model)
            elif env_model:
                pool = [env_model] + [m for m in pool if m != env_model]
            _MODEL_POOL = pool
            return _MODEL_POOL
    except requests.RequestException:
        pass

    _MODEL_POOL = ([env_model] if env_model else []) + [m for m in fallback if m != env_model]
    return _MODEL_POOL


def _coerce_min_years(raw_val: Any, req_exp: str) -> float | int | None:
    """Coerce numeric or numeric-string min_years before falling back to extract_min_years(req_exp)."""
    if not isinstance(raw_val, bool):
        if isinstance(raw_val, (int, float)):
            return raw_val
        if isinstance(raw_val, str):
            stripped = raw_val.strip()
            if re.fullmatch(r"\d+(?:\.\d+)?", stripped):
                num = float(stripped)
                return int(num) if num.is_integer() else num
    return extract_min_years(req_exp)


def determine_match_level(parsed: dict[str, Any], raw_text: str = "") -> str | None:
    """Enforce <5 yrs cap, India-wide location gate, and R3 Strong Match vs Suitable Match segregation."""
    if not parsed.get("relevant") or parsed.get("match_level") == "Exclude":
        return None
    req_exp = str(parsed.get("required_experience") or "")
    min_yrs = _coerce_min_years(parsed.get("min_years"), req_exp)
    if min_yrs is not None and min_yrs >= 5:
        return None
    if has_5plus_years_requirement(req_exp) or has_5plus_years_requirement(raw_text):
        return None

    role_title = str(parsed.get("role_title") or "")
    if EXEC_MGMT_TITLE_RE.search(role_title) or TRUNCATED_SENIOR_TITLE_RE.search(role_title):
        return None
    if SENIOR_TITLE_RE.search(role_title) and (min_yrs is None or min_yrs >= 5):
        return None
    if not SAP_ROLE_TITLE_RE.search(role_title):
        return None
    if NON_INTEGRATION_TITLE_RE.search(role_title) and not INTEGRATION_TOKEN_RE.search(role_title):
        return None
    combined_skills = f"{role_title} {parsed.get('key_skills', '')} {raw_text}"
    if not re.search(r"\bsap\b", combined_skills, re.I):
        return None

    location = str(parsed.get("location") or "")
    if not is_india_location(location):
        return None

    if min_yrs is not None and min_yrs <= 3 and is_preferred_location(location):
        return "Strong Match"
    return "Suitable Match"


def validate_classified_item(parsed: dict[str, Any], raw_text: str = "") -> dict[str, Any] | None:
    """Apply strict < 5 years cap, SAP Integration role check, and R3 India-wide match-level segregation."""
    match_level = determine_match_level(parsed, raw_text)
    if match_level is None:
        return None
    parsed["match_level"] = match_level
    return parsed


def classify_batch_with_gemini(
    batch: list[dict[str, str]], notes: list[str]
) -> dict[int, dict[str, Any]]:
    """Classify up to BATCH_SIZE job candidates in a single Gemini request with model rotation."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is required.")

    indexed = [{"idx": i, **cand} for i, cand in enumerate(batch)]
    prompt = f"""Evaluate each job posting below for an SAP BTP Integration Suite / SAP CPI consultant with ~3 years of experience in India.

Return ONLY a valid JSON array with one object per input item (matching its "idx"):
[
  {{
    "idx": 0,
    "relevant": true/false,
    "company": "string",
    "role_title": "string",
    "location": "string",
    "work_mode": "Remote / WFH | Hybrid | Office / On-site | Not specified.",
    "employment_type": "Full-time | Contract | Not specified.",
    "required_experience": "exact experience string or 'Not specified (check seniority)'",
    "min_years": number or null,
    "key_skills": "comma-separated relevant SAP integration skills",
    "posted_date": "string or 'Not specified.'",
    "shift_salary": "shift and/or salary if stated, else 'Not specified.'",
    "match_level": "Strong Match | Suitable Match | Exclude",
    "reason": "short 1-line note"
  }}
]

Rules:
- Target skills (STRICT core scope): Must be core SAP BTP Integration Suite / SAP CPI / Cloud Integration / PI-PO to CPI Migration / API Management / B2B-EDI-TPM / Event Mesh.
- STRICT Primary Role Requirement: SAP BTP Integration Suite / SAP CPI MUST be the PRIMARY skill and core responsibility (70%+ of the role). If SAP S/4HANA (functional, ABAP, Basis, or general S/4HANA consulting) is the main skill and Integration Suite / CPI is only a secondary or minor part, set relevant=false and match_level="Exclude".
- Exclude non-core / all-rounder roles: If the role is primarily S/4HANA functional consulting, all-rounder SAP functional/technical support, or non-Integration-Suite BTP modules (SAP Build Process Automation / BPA, Work Zone, FSM, Basis, ABAP, FI/CO/SD/MM), set relevant=false and match_level="Exclude".
- Exclude executive/management roles (Director, VP, Partner, Manager, Principal) and senior Lead/Architect titles unless explicit < 5 years experience (e.g., 3-5 years) is stated; exclude search-directory list pages (e.g., "96 Consultant SAP CPI jobs") or candidate "open to work" posts.
- Employment type: Full-time and Contract only.
- Target locations (India-wide): Accept ANY location inside India (Hyderabad, Bengaluru/Bangalore, Pune, Chennai, Mumbai, Gurugram, Noida, Delhi NCR, Ahmedabad, Kolkata, Kochi, Remote India, Pan India, etc.). ONLY set relevant=false / Exclude if the role is exclusively outside India.
- Experience rule (STRICT < 5 years cap; >= 5 years excluded; ~3-4 years highlighted):
  - Capture only roles requiring under 5 years of experience (prioritize ~3-4 years: 1-3, 2-4, 3-4, 3-5, 4, 4+ yrs).
  - If minimum required years >= 5 (e.g., 5+, 5-7, 5-8, 5-10, 6-9, 7+, 8+ years), set match_level="Exclude" and relevant=false.
  - Strong Match = core SAP BTP Integration Suite / SAP CPI primary skill + min_years <= 3 + preferred location (Hyderabad or Remote India).
  - Suitable Match = core SAP CPI / Integration Suite primary skill + < 5 yrs (or unspecified Consultant/Developer-level experience) when located elsewhere in India (e.g., Bengaluru, Pune, Chennai, Mumbai, NCR, Pan India) OR 4 <= min_years < 5 OR min_years is null. Never output "Stretch Match".
- Preserve real company, location, and posted_date values from the candidate metadata when present rather than replacing them with "Not specified.".
- Do NOT filter out by salary or shift. Mark unavailable fields as "Not specified.".

Candidates:
{json.dumps(indexed, ensure_ascii=False)}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    req_headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    models = resolve_gemini_models(api_key)
    last_err = "No active Gemini model succeeded"

    for model in models[:4]:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt, delay in enumerate((0, 4), start=1):
            if delay:
                time.sleep(delay)
            try:
                time.sleep(GEMINI_PACE_SECONDS)
                resp = requests.post(endpoint, headers=req_headers, json=payload, timeout=GEMINI_TIMEOUT)
                if resp.status_code in (429, 503):
                    last_err = f"HTTP {resp.status_code} ({model})"
                    if attempt < 2:
                        continue
                    break
                resp.raise_for_status()
                data = resp.json()
                raw = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed_list = json.loads(raw)
                if not isinstance(parsed_list, list):
                    last_err = f"Unexpected non-list JSON ({model})"
                    break
                results: dict[int, dict[str, Any]] = {}
                for item in parsed_list:
                    if not isinstance(item, dict):
                        continue
                    raw_idx = item.get("idx")
                    if isinstance(raw_idx, str) and raw_idx.isdigit():
                        raw_idx = int(raw_idx)
                    if isinstance(raw_idx, int) and 0 <= raw_idx < len(batch):
                        cand = batch[raw_idx]
                        for fld in ("company", "role_title", "location", "posted_date", "employment_type"):
                            item[fld] = _pick_field(item.get(fld), cand.get(fld))
                        valid = validate_classified_item(item, cand.get("raw_text", ""))
                        if valid:
                            results[raw_idx] = valid
                return results
            except (requests.Timeout, requests.ConnectionError, json.JSONDecodeError) as exc:
                last_err = sanitize_error(str(exc))
                if attempt < 2:
                    continue
                break
            except (requests.RequestException, KeyError, IndexError, json.JSONDecodeError) as exc:
                last_err = sanitize_error(str(exc))
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    last_err = f"HTTP {exc.response.status_code} ({model})"
                break

    titles = ", ".join(c.get("role_title", "")[:40] for c in batch)
    notes.append(f"Gemini batch classification skipped ({len(batch)} items: {titles}): {last_err}")
    return {}


def update_dashboard_html(rows: list[dict[str, str]], new_count: int) -> None:
    """Sync INITIAL_JOBS and LAST_UPDATED inside job_dashboard.html and write index.html."""
    if not DASHBOARD_PATH.exists():
        return

    dashboard_rows = [
        {
            "Date_Found": r.get("Date_Found", ""),
            "Company": r.get("Company", ""),
            "Role_Title": r.get("Role_Title", ""),
            "Location": r.get("Location", ""),
            "Work_Mode": r.get("Work_Mode", "Not specified."),
            "Employment_Type": r.get("Employment_Type", "Not specified."),
            "Required_Experience": r.get("Required_Experience", "Not specified."),
            "Key_Skills": r.get("Key_Skills", "Not specified."),
            "Posted_Date": r.get("Posted_Date", "Not specified."),
            "Match_Level": r.get("Match_Level", "Suitable Match"),
            "Shift_Salary": r.get("Shift_Salary", "Not specified."),
            "Source_Portal": r.get("Source_Portal", ""),
            "Apply_Link": r.get("Apply_Link", ""),
            "Status": r.get("Status", "Open"),
            "Notes": r.get("Notes", ""),
        }
        for r in rows
    ]

    html = DASHBOARD_PATH.read_text(encoding="utf-8")
    serialized = json.dumps(dashboard_rows, indent=6, ensure_ascii=False).replace("</", "<\\/")
    marker_pattern = r"/\* INITIAL_JOBS_START \*/[\s\S]*?/\* INITIAL_JOBS_END \*/"
    if re.search(marker_pattern, html):
        updated_html, count = re.subn(
            marker_pattern,
            lambda _: f"/* INITIAL_JOBS_START */\n    const INITIAL_JOBS = {serialized};\n    /* INITIAL_JOBS_END */",
            html,
            count=1,
        )
    else:
        updated_html, count = re.subn(
            r"const INITIAL_JOBS = \[[\s\S]*?\];(?=\s*\n\s*const MATCH_ORDER)",
            lambda _: f"const INITIAL_JOBS = {serialized};",
            html,
            count=1,
        )
    if count == 0:
        raise RuntimeError("Could not locate INITIAL_JOBS block in job_dashboard.html")

    ist_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M IST")
    run_note = f"{new_count} new added" if new_count > 0 else "No new jobs found"
    updated_html = re.subn(
        r'const LAST_UPDATED = ".*?";',
        lambda _: f'const LAST_UPDATED = "{ist_now} · {run_note}";',
        updated_html,
        count=1,
    )[0]

    DASHBOARD_PATH.write_text(updated_html, encoding="utf-8")
    INDEX_PATH.write_text(updated_html, encoding="utf-8")


def write_tracker_csv(rows: list[dict[str, str]]) -> None:
    """Write all tracked rows back to job_tracker.csv."""
    with TRACKER_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_HEADERS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in CSV_HEADERS})


def build_daily_report(
    today_str: str,
    new_rows: list[dict[str, str]],
    notes: list[str],
    reposted_rows: list[dict[str, str]] | None = None,
) -> str:
    """Format the 9-column Daily Report markdown."""
    ordered = sorted(
        new_rows,
        key=lambda r: (
            MATCH_ORDER.get(r.get("Match_Level", ""), 9),
            location_rank(r.get("Location", "")),
        ),
    )

    strong_n = sum(1 for r in ordered if r.get("Match_Level") == "Strong Match")
    suitable_n = sum(1 for r in ordered if r.get("Match_Level") == "Suitable Match")
    exp_highlight_n = sum(1 for r in ordered if is_target_exp_highlight(r.get("Required_Experience", "")))
    reposted_list = reposted_rows or []

    lines = [
        f"# Daily SAP BTP Integration Suite Job Report — {today_str}",
        "",
        f"- **Total new vacancies:** {len(ordered)}",
        f"- **Strong matches:** {strong_n}",
        f"- **Suitable matches:** {suitable_n}",
        f"- **~3–4 yrs highlighted fit:** {exp_highlight_n}",
    ]
    if reposted_list:
        lines.append(f"- **Reposted vacancies updated in-place:** {len(reposted_list)}")
    lines.append("")

    if not ordered:
        lines.append("No new matching SAP BTP Integration Suite roles found today.")
    else:
        lines.extend(
            [
                "| Role & Company | Location | Work Mode | Employment Type | Required Experience | Key Skills | Posted Date | Match Level | Apply Link |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for r in ordered:
            role_comp = f"{r['Role_Title']} — {r['Company']}".replace("|", "/")
            link = f"[Apply ({r['Source_Portal']})]({r['Apply_Link']})"
            req_exp_display = r["Required_Experience"]
            if is_target_exp_highlight(req_exp_display):
                req_exp_display = f"{req_exp_display} (~3–4 yrs fit)"
            lines.append(
                f"| {role_comp} | {r['Location']} | {r['Work_Mode']} | {r['Employment_Type']} | "
                f"{req_exp_display} | {r['Key_Skills']} | {r['Posted_Date']} | "
                f"{r['Match_Level']} | {link} |"
            )

    if reposted_list:
        lines.extend(
            [
                "",
                "## Reposted Vacancies (Updated In-Place)",
                "",
                "| Role & Company | Location | Posted Date | Match Level | Notes | Apply Link |",
                "|---|---|---|---|---|---|",
            ]
        )
        for r in reposted_list:
            role_comp = f"{r['Role_Title']} — {r['Company']}".replace("|", "/")
            link = f"[Apply ({r['Source_Portal']})]({r['Apply_Link']})"
            notes_col = (r.get("Notes") or "").replace("|", "/")
            lines.append(
                f"| {role_comp} | {r['Location']} | {r['Posted_Date']} | {r['Match_Level']} | {notes_col} | {link} |"
            )

    if notes:
        lines.extend(["", "## Source & Access Notes"])
        lines.extend(f"- {note}" for note in notes)

    return "\n".join(lines) + "\n"


def _pick_field(classified_val: Any, fallback_val: Any, default: str = "Not specified.") -> str:
    """Prefer real classified value over fallback, never overwriting real metadata with 'Not specified.'."""
    for val in (classified_val, fallback_val):
        text = str(val or "").strip()
        if text and not text.lower().startswith("not specified"):
            return text
    return default


def main() -> int:
    """Run multi-portal cloud job discovery, Gemini batch filtering, persistence, and report generation."""
    today_dt = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    today_str = today_dt.strftime("%Y-%m-%d")
    notes: list[str] = []

    existing_rows, seen_urls, seen_keys = load_existing_tracker()
    existing_rows, seen_urls, seen_keys = prune_expired_and_non_cpi(existing_rows, notes)
    seen_linkedin_ids: set[str] = {
        jid for u in seen_urls if (jid := extract_linkedin_job_id(u)) is not None
    }

    raw_candidates: list[dict[str, str]] = []
    raw_candidates.extend(fetch_linkedin_guest_jobs(notes, seen_urls))
    for portal_cfg in RMK_PORTALS:
        raw_candidates.extend(fetch_rmk_portal(portal_cfg, notes, seen_urls))
    for sr_cfg in SMARTRECRUITERS_PORTALS:
        raw_candidates.extend(fetch_smartrecruiters_portal(sr_cfg, notes, seen_urls))
    for gh_cfg in GREENHOUSE_PORTALS:
        raw_candidates.extend(fetch_greenhouse_portal(gh_cfg, notes, seen_urls))
    for lv_cfg in LEVER_PORTALS:
        raw_candidates.extend(fetch_lever_portal(lv_cfg, notes, seen_urls))
    raw_candidates.extend(fetch_serper_jobs(notes, seen_urls))

    # Deduplicate by URL and LinkedIn job_id before Gemini (allow seen items through ONLY if >=7-day repost on Open row)
    candidates: list[dict[str, str]] = []
    pending_urls: set[str] = set()
    pending_linkedin_ids: set[str] = set()
    for cand in raw_candidates:
        url = normalize_url(cand["apply_link"])
        jid = extract_linkedin_job_id(url)
        if not url or url in pending_urls or (jid and jid in pending_linkedin_ids):
            continue
        if url in seen_urls or (jid and jid in seen_linkedin_ids):
            repost_match = find_repost_target(
                existing_rows,
                url,
                cand.get("company", ""),
                cand.get("role_title", ""),
                cand.get("location", ""),
                cand.get("posted_date", ""),
                reference_date=today_dt,
            )
            if repost_match is None:
                continue
        pending_urls.add(url)
        if jid:
            pending_linkedin_ids.add(jid)
        candidates.append(cand)

    new_rows: list[dict[str, str]] = []
    reposted_rows: list[dict[str, str]] = []
    if candidates and not os.getenv("GEMINI_API_KEY", "").strip():
        notes.append(
            f"GEMINI_API_KEY not configured; skipped classification of {len(candidates)} candidate(s) "
            "while preserving existing tracker rows."
        )
    else:
        for start in range(0, len(candidates), BATCH_SIZE):
            batch = candidates[start : start + BATCH_SIZE]
            try:
                classified_map = classify_batch_with_gemini(batch, notes)
            except RuntimeError as exc:
                notes.append(sanitize_error(str(exc)))
                break
            for idx, cand in enumerate(batch):
                classified = classified_map.get(idx)
                if not classified:
                    continue

                url = normalize_url(cand["apply_link"])
                jid = extract_linkedin_job_id(url)
                company = _pick_field(classified.get("company"), cand.get("company"))
                role_title = _pick_field(classified.get("role_title"), cand.get("role_title"))
                location = _pick_field(classified.get("location"), cand.get("location"))
                posted_date = _pick_field(classified.get("posted_date"), cand.get("posted_date"))
                emp_type = _pick_field(classified.get("employment_type"), cand.get("employment_type"))
                req_exp = str(classified.get("required_experience") or "Not specified (check seniority)")
                match_level = determine_match_level(
                    {
                        **classified,
                        "company": company,
                        "role_title": role_title,
                        "location": location,
                        "required_experience": req_exp,
                    },
                    cand.get("raw_text", ""),
                )
                if match_level is None:
                    continue

                row = {
                    "Date_Found": today_str,
                    "Company": company,
                    "Role_Title": role_title,
                    "Location": location,
                    "Work_Mode": classified.get("work_mode") or "Not specified.",
                    "Employment_Type": emp_type,
                    "Required_Experience": req_exp,
                    "Key_Skills": classified.get("key_skills") or "SAP BTP Integration Suite",
                    "Posted_Date": posted_date,
                    "Match_Level": match_level,
                    "Shift_Salary": classified.get("shift_salary") or "Not specified.",
                    "Source_Portal": cand["source_portal"],
                    "Apply_Link": url,
                    "Status": "Open",
                    "Applied_Date": "",
                    "Recruiter_Contact": cand.get("recruiter_contact", ""),
                    "Next_Follow_Up": "",
                    "Notes": classified.get("reason") or "",
                }

                repost_target = find_repost_target(
                    existing_rows,
                    url,
                    company,
                    role_title,
                    location,
                    posted_date,
                    reference_date=today_dt,
                )
                if repost_target is not None:
                    apply_repost_update(repost_target, row, today_str)
                    if repost_target not in reposted_rows:
                        reposted_rows.append(repost_target)
                    continue

                final_key = dedup_key(company, role_title, location)
                if url in seen_urls or (jid and jid in seen_linkedin_ids) or final_key in seen_keys:
                    continue

                new_rows.append(row)
                seen_urls.add(url)
                if jid:
                    seen_linkedin_ids.add(jid)
                seen_keys.add(final_key)

    combined = new_rows + existing_rows
    write_tracker_csv(combined)
    update_dashboard_html(combined, len(new_rows))

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_md = build_daily_report(today_str, new_rows, notes, reposted_rows=reposted_rows)
    (REPORTS_DIR / f"{today_str}.md").write_text(report_md, encoding="utf-8")

    summary_path = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_md)

    print(report_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
