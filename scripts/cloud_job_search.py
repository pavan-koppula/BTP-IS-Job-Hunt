"""Cloud job search and Gemini classification pipeline for SAP BTP Integration Suite roles."""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin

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

MATCH_ORDER = {"Strong Match": 0, "Suitable Match": 1, "Stretch Match": 2}


def normalize_text(value: str) -> str:
    """Normalize text for cross-platform deduplication."""
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def dedup_key(company: str, role: str, location: str) -> tuple[str, str, str]:
    """Build normalized (company, role, city) tuple for duplicate detection."""
    loc_norm = normalize_text(location.split(",")[0])
    return (normalize_text(company), normalize_text(role), loc_norm)


def location_rank(location: str) -> int:
    """Rank locations: Hyderabad -> Remote -> Blr/Pune/Chennai -> Other India -> Mumbai."""
    loc = (location or "").lower()
    if "hyderabad" in loc:
        return 0
    if "remote" in loc or "wfh" in loc:
        return 1
    if any(city in loc for city in ("bengaluru", "bangalore", "pune", "chennai")):
        return 2
    if "mumbai" in loc or "maharashtra" in loc:
        return 4
    return 3


def is_target_india_location(location: str) -> bool:
    """Check whether location falls within Phase 1 India target cities/remote."""
    loc = (location or "").lower()
    allowed = (
        "hyderabad",
        "bengaluru",
        "bangalore",
        "pune",
        "chennai",
        "mumbai",
        "remote",
        "india",
        "work from home",
        "pan india",
    )
    return any(token in loc for token in allowed)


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


def fetch_deloitte_south_asia(notes: list[str], seen_urls: set[str] | None = None) -> list[dict[str, str]]:
    """Fetch public SAP CPI / Integration Suite listings from Deloitte South Asia."""
    candidates: list[dict[str, str]] = []
    seen_local: set[str] = set(seen_urls or ())
    base = "https://southasiacareers.deloitte.com"
    queries = ["SAP CPI", "SAP Integration Suite", "SAP BTP Integration"]

    for query in queries:
        url = f"{base}/search/?createNewAlert=false&q={quote_plus(query)}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as exc:
            notes.append(f"Deloitte Careers ({query}): {exc}")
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

            if not is_target_india_location(location):
                continue

            snippet = fetch_job_snippet(href)
            candidates.append(
                {
                    "company": "Deloitte India",
                    "role_title": title,
                    "location": location,
                    "posted_date": posted,
                    "source_portal": "Deloitte Careers",
                    "apply_link": href,
                    "raw_text": snippet,
                }
            )
    return candidates


def fetch_job_snippet(url: str) -> str:
    """Fetch plain-text excerpt from a job detail page for experience/skill extraction."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException:
        return ""
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return text[:4500]


def fetch_serper_jobs(notes: list[str]) -> list[dict[str, str]]:
    """Optional cloud web/board search when SERPER_API_KEY secret is configured."""
    api_key = os.getenv("SERPER_API_KEY", "").strip()
    if not api_key:
        notes.append(
            "Broad aggregator scan (Naukri/LinkedIn/Indeed/Glassdoor/Foundit) skipped in cloud "
            "(optional SERPER_API_KEY secret not set)."
        )
        return []

    queries = [
        '("SAP BTP Integration Suite" OR "SAP CPI" OR "SAP Cloud Integration") ("Hyderabad" OR "Bengaluru" OR "Pune" OR "Chennai" OR "Remote") (site:naukri.com OR site:in.indeed.com OR site:in.linkedin.com/jobs)',
        '("SAP BTP Integration Suite" OR "SAP CPI" OR "SAP API Management" OR "SAP PI/PO to CPI" OR "SAP Event Mesh") India (site:foundit.in OR site:glassdoor.co.in OR site:instahyre.com OR site:hirist.tech OR site:cutshort.io)',
        '("SAP CPI" OR "SAP BTP Integration Suite" OR "SAP Integration Developer" OR "SAP B2B") ("Hyderabad" OR "Bengaluru" OR "Pune" OR "Chennai" OR "India") (site:myworkdayjobs.com OR site:boards.greenhouse.io OR site:jobs.lever.co OR site:jobs.smartrecruiters.com)',
    ]
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    for query in queries:
        try:
            resp = requests.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json={"q": query, "gl": "in", "num": 10, "tbs": "qdr:w"},
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            notes.append(f"Serper web search error: {exc}")
            continue

        for item in data.get("organic", []):
            link = (item.get("link") or "").strip().rstrip("/")
            if not link or link in seen:
                continue
            seen.add(link)
            candidates.append(
                {
                    "company": "Not specified.",
                    "role_title": item.get("title", ""),
                    "location": "India",
                    "posted_date": item.get("date") or "Not specified.",
                    "source_portal": infer_portal(link),
                    "apply_link": link,
                    "raw_text": item.get("snippet", ""),
                }
            )
    return candidates


def infer_portal(url: str) -> str:
    """Map URL host to readable source portal name."""
    lower = url.lower()
    mapping = [
        ("naukri.com", "Naukri"),
        ("linkedin.com", "LinkedIn"),
        ("indeed.com", "Indeed India"),
        ("glassdoor.", "Glassdoor"),
        ("foundit.in", "Foundit"),
        ("instahyre.com", "Instahyre"),
        ("hirist.", "Hirist"),
        ("cutshort.io", "Cutshort"),
        ("deloitte.com", "Deloitte Careers"),
    ]
    for domain, label in mapping:
        if domain in lower:
            return label
    return "Employer Portal"


_RESOLVED_MODEL: str | None = None


def sanitize_error(message: str) -> str:
    """Strip any API key tokens or query secrets from logged diagnostic messages."""
    cleaned = re.sub(r"([?&](?:key|api_key)=)[^&\s'\"]+", r"\1[REDACTED]", message, flags=re.I)
    cleaned = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "[REDACTED]", cleaned)
    return cleaned


def resolve_gemini_model(api_key: str) -> str:
    """Resolve an active generateContent-capable Gemini Flash model via v1beta/models."""
    global _RESOLVED_MODEL
    if _RESOLVED_MODEL:
        return _RESOLVED_MODEL

    env_model = os.getenv("GEMINI_MODEL", "").strip()
    if env_model:
        _RESOLVED_MODEL = env_model
        return _RESOLVED_MODEL

    fallback_candidates = [
        "gemini-3.8-flash",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
        "gemini-2.5-flash",
    ]
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        models = resp.json().get("models", [])
        usable = []
        any_gen = []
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
                    usable.append(name)
        pool = usable or any_gen
        if pool:
            # Prefer stable, non-lite, highest numeric version
            def score(n: str) -> tuple[int, int, list[int], str]:
                ln = n.lower()
                is_stable = 1 if ("preview" not in ln and "exp" not in ln) else 0
                is_full = 1 if "lite" not in ln else 0
                nums = [int(x) for x in re.findall(r"\d+", ln)]
                return (is_stable, is_full, nums, n)

            pool.sort(key=score, reverse=True)
            _RESOLVED_MODEL = pool[0]
            return _RESOLVED_MODEL
    except requests.RequestException:
        pass

    _RESOLVED_MODEL = fallback_candidates[0]
    return _RESOLVED_MODEL


def classify_with_gemini(candidate: dict[str, str], notes: list[str]) -> dict[str, Any] | None:
    """Use Gemini API to evaluate relevance, extract 9-column fields, and enforce exp cap."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is required.")

    model = resolve_gemini_model(api_key)
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req_headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    prompt = f"""Evaluate this job posting for an SAP BTP Integration Suite / SAP CPI consultant with ~3 years of experience in India.

Return ONLY valid JSON with these exact keys:
{{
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
  "match_level": "Strong Match | Suitable Match | Stretch Match | Exclude",
  "reason": "short 1-line note"
}}

Rules:
- Target skills: SAP BTP Integration Suite (prioritize), SAP CPI / Cloud Integration, SAP Cloud Platform Integration, SAP PI/PO to CPI Migration, SAP CPI Neo to Cloud Foundry Migration, SAP CPI and API Management, SAP B2B / EDI / TPM, SAP Event Mesh, SAP Enterprise Integration, SAP Integration Development / Support.
- Employment type: Full-time and Contract only.
- Target locations: Hyderabad, Bengaluru, Pune, Chennai, Mumbai, or Remote India. If outside India or only non-target cities, set relevant=false.
- Experience rule (strict 3-4 years cap):
  - Prioritize ~3 years (1-3, 2-4, 2-5, 3-5).
  - If minimum required years >= 5 (e.g., 5+, 5-8, 6-9, 7+, 8+ years), set match_level="Exclude" and relevant=false.
  - If minimum required years == 4 (e.g., 4+, 4-6 years), set match_level="Stretch Match".
  - Strong Match = direct SAP BTP Integration Suite or CPI role accepting ~3 yrs (min <= 3).
  - Suitable Match = aligned SAP integration role or unspecified experience Consultant-level role.
- Do NOT filter out by salary or shift. Mark unavailable fields as "Not specified.".

Candidate input:
{json.dumps(candidate, ensure_ascii=False)}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }

    last_err = "Unknown error"
    for attempt, delay in enumerate((0, 5, 15), start=1):
        if delay:
            time.sleep(delay)
        try:
            time.sleep(GEMINI_PACE_SECONDS)
            resp = requests.post(endpoint, headers=req_headers, json=payload, timeout=GEMINI_TIMEOUT)
            if resp.status_code in (429, 503) and attempt < 3:
                last_err = f"HTTP {resp.status_code} ({model})"
                continue
            resp.raise_for_status()
            data = resp.json()
            raw = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(raw)
            break
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_err = sanitize_error(str(exc))
            if attempt < 3:
                continue
            notes.append(f"Gemini classification skipped for {candidate.get('role_title')}: {last_err}")
            return None
        except (requests.RequestException, KeyError, IndexError, json.JSONDecodeError) as exc:
            err_detail = sanitize_error(str(exc))
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                err_detail = f"HTTP {exc.response.status_code} ({model})"
            notes.append(f"Gemini classification skipped for {candidate.get('role_title')}: {err_detail}")
            return None
    else:
        notes.append(f"Gemini classification skipped for {candidate.get('role_title')}: {last_err}")
        return None

    min_years = parsed.get("min_years")
    if isinstance(min_years, (int, float)) and min_years >= 5:
        return None
    if not parsed.get("relevant") or parsed.get("match_level") == "Exclude":
        return None
    if isinstance(min_years, (int, float)) and min_years == 4:
        parsed["match_level"] = "Stretch Match"
    if not is_target_india_location(parsed.get("location", "")):
        return None
    return parsed


def update_dashboard_html(rows: list[dict[str, str]]) -> None:
    """Sync INITIAL_JOBS inside job_dashboard.html and write index.html for GitHub Pages."""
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
            "Status": r.get("Status", "Shortlisted"),
            "Notes": r.get("Notes", ""),
        }
        for r in rows
    ]

    html = DASHBOARD_PATH.read_text(encoding="utf-8")
    serialized = json.dumps(dashboard_rows, indent=6, ensure_ascii=False)
    updated_html, count = re.subn(
        r"const INITIAL_JOBS = \[[\s\S]*?\n\s*\];",
        f"const INITIAL_JOBS = {serialized};",
        html,
        count=1,
    )
    if count == 0:
        raise RuntimeError("Could not locate INITIAL_JOBS block in job_dashboard.html")

    ist_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M IST")
    updated_html = re.sub(
        r'const LAST_UPDATED = ".*?";',
        f'const LAST_UPDATED = "{ist_now}";',
        updated_html,
        count=1,
    )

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
    today_str: str, new_rows: list[dict[str, str]], notes: list[str]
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
    stretch_n = sum(1 for r in ordered if r.get("Match_Level") == "Stretch Match")

    lines = [
        f"# Daily SAP BTP Integration Suite Job Report — {today_str}",
        "",
        f"- **Total new vacancies:** {len(ordered)}",
        f"- **Strong matches:** {strong_n}",
        f"- **Suitable matches:** {suitable_n}",
        f"- **Stretch matches:** {stretch_n}",
        "",
    ]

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
            lines.append(
                f"| {role_comp} | {r['Location']} | {r['Work_Mode']} | {r['Employment_Type']} | "
                f"{r['Required_Experience']} | {r['Key_Skills']} | {r['Posted_Date']} | "
                f"{r['Match_Level']} | {link} |"
            )

    if notes:
        lines.extend(["", "## Source & Access Notes"])
        lines.extend(f"- {note}" for note in notes)

    return "\n".join(lines) + "\n"


def main() -> int:
    """Run cloud job discovery, Gemini filtering, persistence, and report generation."""
    today_str = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
    notes: list[str] = []

    existing_rows, seen_urls, seen_keys = load_existing_tracker()
    candidates = fetch_deloitte_south_asia(notes, seen_urls) + fetch_serper_jobs(notes)

    new_rows: list[dict[str, str]] = []
    for cand in candidates:
        url = cand["apply_link"].strip().rstrip("/")
        if url in seen_urls:
            continue
        prelim_key = dedup_key(cand["company"], cand["role_title"], cand["location"])
        if prelim_key in seen_keys:
            continue

        classified = classify_with_gemini(cand, notes)
        if not classified:
            continue

        final_key = dedup_key(
            classified.get("company", cand["company"]),
            classified.get("role_title", cand["role_title"]),
            classified.get("location", cand["location"]),
        )
        if final_key in seen_keys:
            continue

        row = {
            "Date_Found": today_str,
            "Company": classified.get("company") or cand["company"],
            "Role_Title": classified.get("role_title") or cand["role_title"],
            "Location": classified.get("location") or cand["location"],
            "Work_Mode": classified.get("work_mode") or "Not specified.",
            "Employment_Type": classified.get("employment_type") or "Not specified.",
            "Required_Experience": classified.get("required_experience") or "Not specified (check seniority)",
            "Key_Skills": classified.get("key_skills") or "SAP BTP Integration Suite",
            "Posted_Date": classified.get("posted_date") or cand["posted_date"] or "Not specified.",
            "Match_Level": classified.get("match_level") or "Suitable Match",
            "Shift_Salary": classified.get("shift_salary") or "Not specified.",
            "Source_Portal": cand["source_portal"],
            "Apply_Link": url,
            "Status": "Shortlisted",
            "Applied_Date": "",
            "Recruiter_Contact": "",
            "Next_Follow_Up": "",
            "Notes": classified.get("reason") or "",
        }
        new_rows.append(row)
        seen_urls.add(url)
        seen_keys.add(final_key)

    combined = new_rows + existing_rows
    write_tracker_csv(combined)
    update_dashboard_html(combined)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_md = build_daily_report(today_str, new_rows, notes)
    (REPORTS_DIR / f"{today_str}.md").write_text(report_md, encoding="utf-8")

    summary_path = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report_md)

    print(report_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
