"""End-to-end pipeline, dashboard integrity, and workflow tests for SAP Career Hub."""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import cloud_job_search as cjs  # noqa: E402

DASHBOARD_PATH = ROOT / "job_dashboard.html"
INDEX_PATH = ROOT / "index.html"
TRACKER_PATH = ROOT / "job_tracker.csv"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "daily-job-search.yml"


def _extract_initial_jobs(html: str) -> list[dict[str, str]]:
    match = re.search(
        r"/\*\s*INITIAL_JOBS_START\s*\*/\s*const\s+INITIAL_JOBS\s*=\s*(\[[\s\S]*?\]);\s*/\*\s*INITIAL_JOBS_END\s*\*/",
        html,
    )
    if not match:
        raise AssertionError("Could not locate INITIAL_JOBS_START / INITIAL_JOBS_END JSON block")
    return json.loads(match.group(1))


def _is_preferred_loc(location: str) -> bool:
    loc = (location or "").lower()
    return any(tok in loc for tok in ("hyderabad", "secunderabad", "remote", "wfh", "work from home"))


class TestEndToEndPipeline(unittest.TestCase):
    def test_main_end_to_end_linkedin_portals_csv_reports_and_dashboard(self) -> None:
        today_str = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().strftime("%Y-%m-%d")

        search_html = """
        <ul>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-dev-at-hyderabad-corp-1000000001">SAP CPI Developer</a>
              <h3 class="base-search-card__title">SAP CPI Developer</h3>
              <h4 class="base-search-card__subtitle">Hyderabad Corp</h4>
              <span class="job-search-card__location">Hyderabad, Telangana, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-29">Today</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-btp-remote-at-cloudco-1000000002">SAP BTP Integration Suite Developer</a>
              <h3 class="base-search-card__title">SAP BTP Integration Suite Developer</h3>
              <h4 class="base-search-card__subtitle">CloudCo India</h4>
              <span class="job-search-card__location">Remote</span>
              <time class="job-search-card__listdate" datetime="2026-12-29">Today</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-blr-at-blrco-1000000003">SAP CPI Consultant</a>
              <h3 class="base-search-card__title">SAP CPI Consultant</h3>
              <h4 class="base-search-card__subtitle">BLR Co</h4>
              <span class="job-search-card__location">Bengaluru, Karnataka, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-28">1 day ago</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-chennai-at-chennaico-1000000004">SAP Cloud Integration Specialist</a>
              <h3 class="base-search-card__title">SAP Cloud Integration Specialist</h3>
              <h4 class="base-search-card__subtitle">Chennai Tech</h4>
              <span class="job-search-card__location">Chennai, Tamil Nadu, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-28">1 day ago</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-mumbai-at-mumbaico-1000000005">SAP CPI Integration Analyst</a>
              <h3 class="base-search-card__title">SAP CPI Integration Analyst</h3>
              <h4 class="base-search-card__subtitle">Mumbai Systems</h4>
              <span class="job-search-card__location">Mumbai, Maharashtra, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-27">2 days ago</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-excluded-at-oldco-1000000006">SAP CPI Consultant</a>
              <h3 class="base-search-card__title">SAP CPI Consultant</h3>
              <h4 class="base-search-card__subtitle">OldCo</h4>
              <span class="job-search-card__location">Pune, Maharashtra, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-27">2 days ago</time>
            </div>
          </li>
        </ul>
        """

        details_by_id = {
            "1000000001": "SAP BTP Integration Suite & CPI developer with 2-4 years experience in Hyderabad.",
            "1000000002": "SAP Cloud Integration (CPI) role requiring 3-4 years experience. Fully remote in India.",
            "1000000003": "SAP CPI and PI/PO migration consultant with 3-5 years experience in Bengaluru.",
            "1000000004": "SAP Cloud Integration Suite iFlow developer requiring 2-3 years experience in Chennai.",
            "1000000005": "SAP CPI integration analyst requiring 3-4 years experience in Mumbai.",
            "1000000006": "SAP CPI consultant requiring 6-8 years experience in Pune.",
        }

        greenhouse_payload = {
            "jobs": [
                {
                    "id": 201,
                    "title": "SAP CPI Integration Engineer",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/201",
                    "location": {"name": "Pune, India"},
                    "updated_at": "2026-12-29T08:00:00Z",
                    "content": "<p>SAP BTP Integration Suite (CPI) with 2-4 years experience.</p>",
                },
                {
                    "id": 202,
                    "title": "SAP CPI Integration Engineer",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/202",
                    "location": {"name": "Munich, Germany"},
                    "updated_at": "2026-12-29T08:00:00Z",
                    "content": "<p>SAP BTP Integration Suite (CPI) with 2-3 years experience.</p>",
                },
                {
                    "id": 203,
                    "title": "SAP CPI Integration Engineer",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/203",
                    "location": {"name": "Remote"},
                    "updated_at": "2026-12-29T08:00:00Z",
                    "content": "<p>SAP CPI with 2-3 years experience.</p>",
                },
            ]
        }

        def fake_get(url, headers=None, params=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            if "seeMoreJobPostings/search" in url:
                qs = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
                if params:
                    qs.update({k: str(v) for k, v in params.items()})
                resp.text = search_html if qs.get("start", "0") == "0" else ""
                return resp
            if "jobs-guest/jobs/api/jobPosting/" in url:
                jid = url.rstrip("/").split("/")[-1]
                body = details_by_id.get(jid, "")
                resp.text = (
                    f'<div class="show-more-less-html__markup">{body}</div>'
                    '<ul class="description__job-criteria-list"><li class="description__job-criteria-item">'
                    '<h3 class="description__job-criteria-subheader">Employment type</h3>'
                    '<span class="description__job-criteria-text">Full-time</span></li></ul>'
                )
                return resp
            if "boards-api.greenhouse.io" in url:
                resp.json.return_value = greenhouse_payload
                return resp
            if "generativelanguage.googleapis.com/v1beta/models" in url:
                resp.json.return_value = {
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash-lite",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ]
                }
                return resp
            resp.text = ""
            return resp

        def fake_post(url, headers=None, json=None, timeout=None):
            import json as _json

            prompt_text = json["contents"][0]["parts"][0]["text"]
            cands_marker = "Candidates:\n"
            cands_tail = prompt_text.split(cands_marker, 1)[1].lstrip()
            batch, _ = _json.JSONDecoder().raw_decode(cands_tail)

            classified = []
            for item in batch:
                loc = item.get("location", "")
                comp = item.get("company", "")
                raw = item.get("raw_text", "")
                min_yrs = 3
                req_exp = "3-4 years"
                if "2-4 years" in raw:
                    min_yrs, req_exp = 2, "2-4 years"
                elif "3-5 years" in raw:
                    min_yrs, req_exp = 3, "3-5 years"
                elif "2-3 years" in raw:
                    min_yrs, req_exp = 2, "2-3 years"

                # Simulate Gemini returning "Not specified." for Chennai metadata and over-optimistic Strong Match
                out_comp = "Not specified." if "Chennai" in loc else comp
                out_loc = "Not specified." if "Chennai" in loc else loc
                classified.append(
                    {
                        "idx": item["idx"],
                        "relevant": True,
                        "company": out_comp,
                        "role_title": item["role_title"],
                        "location": out_loc,
                        "work_mode": "Remote / WFH" if "Remote" in loc else "Hybrid",
                        "employment_type": item.get("employment_type") or "Full-time",
                        "required_experience": req_exp,
                        "min_years": min_yrs,
                        "key_skills": "SAP BTP Integration Suite, SAP CPI",
                        "posted_date": item.get("posted_date") or "2026-12-29",
                        "shift_salary": "Not specified.",
                        "match_level": "Strong Match",
                        "reason": f"Core SAP CPI ({req_exp}).",
                    }
                )
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"text": _json.dumps(classified)}]}}]
            }
            return resp

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            tmp_tracker = tmp_dir / "job_tracker.csv"
            tmp_dashboard = tmp_dir / "job_dashboard.html"
            tmp_index = tmp_dir / "index.html"
            tmp_reports = tmp_dir / "daily_reports"
            tmp_summary = tmp_dir / "step_summary.md"

            # Seed tracker with legacy Stretch Match + Airbus Lead (3-5 years) to verify preservation & normalization
            with tmp_tracker.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=cjs.CSV_HEADERS)
                writer.writeheader()
                writer.writerow(
                    {
                        "Date_Found": "2026-12-28",
                        "Company": "Airbus",
                        "Role_Title": "Lead Technology Analyst , SAP BTP",
                        "Location": "Bengaluru",
                        "Work_Mode": "Not specified.",
                        "Employment_Type": "Full-time",
                        "Required_Experience": "3-5 years",
                        "Key_Skills": "SAP Integration Suite (CPI)",
                        "Posted_Date": "2026-12-20",
                        "Match_Level": "Suitable Match",
                        "Shift_Salary": "Not specified.",
                        "Source_Portal": "Workday (Airbus)",
                        "Apply_Link": "https://ag.wd3.myworkdayjobs.com/Airbus/job/Bangalore/JR10422852",
                        "Status": "Open",
                        "Applied_Date": "",
                        "Recruiter_Contact": "",
                        "Next_Follow_Up": "",
                        "Notes": "Existing 3-5 yrs row",
                    }
                )
                writer.writerow(
                    {
                        "Date_Found": "2026-12-28",
                        "Company": "Danaher / Pall",
                        "Role_Title": "CPI Integration Developer, Customer Integrations",
                        "Location": "Pune",
                        "Work_Mode": "Office / On-site",
                        "Employment_Type": "Full-time",
                        "Required_Experience": "4-6 years",
                        "Key_Skills": "SAP CPI",
                        "Posted_Date": "2026-12-20",
                        "Match_Level": "Stretch Match",
                        "Shift_Salary": "Not specified.",
                        "Source_Portal": "Workday (Danaher)",
                        "Apply_Link": "https://danaher.wd1.myworkdayjobs.com/DanaherJobs/job/Pune/R1323032",
                        "Status": "Open",
                        "Applied_Date": "",
                        "Recruiter_Contact": "",
                        "Next_Follow_Up": "",
                        "Notes": "Legacy Stretch Match row",
                    }
                )

            tmp_dashboard.write_text(DASHBOARD_PATH.read_text(encoding="utf-8"), encoding="utf-8")

            with patch.object(cjs, "TRACKER_PATH", tmp_tracker), \
                 patch.object(cjs, "DASHBOARD_PATH", tmp_dashboard), \
                 patch.object(cjs, "INDEX_PATH", tmp_index), \
                 patch.object(cjs, "REPORTS_DIR", tmp_reports), \
                 patch.object(cjs, "RMK_PORTALS", []), \
                 patch.object(cjs, "SMARTRECRUITERS_PORTALS", []), \
                 patch.object(cjs, "LEVER_PORTALS", []), \
                 patch.object(
                     cjs,
                     "GREENHOUSE_PORTALS",
                     [{"company": "Celonis", "portal": "Greenhouse (Celonis)", "slug": "celonis"}],
                 ), \
                 patch.object(cjs, "GEMINI_PACE_SECONDS", 0), \
                 patch.object(cjs, "LINKEDIN_PACE_SECONDS", 0, create=True), \
                 patch.object(cjs, "_MODEL_POOL", None), \
                 patch.dict(
                     "os.environ",
                     {
                         "GEMINI_API_KEY": "test-gemini-key",
                         "SERPER_API_KEY": "",
                         "GITHUB_STEP_SUMMARY": str(tmp_summary),
                     },
                 ), \
                 patch("cloud_job_search.time.sleep"), \
                 patch("cloud_job_search.requests.get", side_effect=fake_get), \
                 patch("cloud_job_search.requests.post", side_effect=fake_post):
                rc = cjs.main()

            self.assertEqual(rc, 0)
            self.assertTrue(tmp_tracker.exists())
            self.assertTrue(tmp_dashboard.exists())
            self.assertTrue(tmp_index.exists())

            with tmp_tracker.open("r", encoding="utf-8", newline="") as handle:
                csv_rows = list(csv.DictReader(handle))

            # 6 new India-wide (<5 yrs) rows + 2 preserved existing rows = 8
            self.assertEqual(len(csv_rows), 8)
            links = {r["Apply_Link"] for r in csv_rows}
            self.assertNotIn("https://in.linkedin.com/jobs/view/sap-cpi-excluded-at-oldco-1000000006", links)
            self.assertNotIn("https://boards.greenhouse.io/celonis/jobs/202", links)
            self.assertNotIn("https://boards.greenhouse.io/celonis/jobs/203", links)
            self.assertIn("https://ag.wd3.myworkdayjobs.com/Airbus/job/Bangalore/JR10422852", links)

            self.assertFalse(any(r["Match_Level"] == "Stretch Match" for r in csv_rows))
            by_link = {r["Apply_Link"]: r for r in csv_rows}
            self.assertEqual(
                by_link["https://in.linkedin.com/jobs/view/sap-cpi-dev-at-hyderabad-corp-1000000001"]["Match_Level"],
                "Strong Match",
            )
            remote_row = by_link["https://in.linkedin.com/jobs/view/sap-btp-remote-at-cloudco-1000000002"]
            self.assertEqual(remote_row["Location"], "Remote, India")
            self.assertEqual(remote_row["Match_Level"], "Strong Match")

            chennai_row = by_link["https://in.linkedin.com/jobs/view/sap-cpi-chennai-at-chennaico-1000000004"]
            self.assertEqual(chennai_row["Company"], "Chennai Tech")
            self.assertIn("Chennai", chennai_row["Location"])
            self.assertEqual(chennai_row["Match_Level"], "Suitable Match")

            self.assertEqual(
                by_link["https://in.linkedin.com/jobs/view/sap-cpi-blr-at-blrco-1000000003"]["Match_Level"],
                "Suitable Match",
            )
            self.assertEqual(
                by_link["https://in.linkedin.com/jobs/view/sap-cpi-mumbai-at-mumbaico-1000000005"]["Match_Level"],
                "Suitable Match",
            )
            self.assertEqual(
                by_link["https://boards.greenhouse.io/celonis/jobs/201"]["Match_Level"],
                "Suitable Match",
            )

            # Daily report & GITHUB_STEP_SUMMARY verification
            report_path = tmp_reports / f"{today_str}.md"
            self.assertTrue(report_path.exists())
            self.assertTrue(tmp_summary.exists())
            report_text = report_path.read_text(encoding="utf-8")
            self.assertEqual(report_text, tmp_summary.read_text(encoding="utf-8"))
            self.assertIn("Strong matches:", report_text)
            self.assertIn("Suitable matches:", report_text)
            self.assertRegex(report_text, r"3[–-]4")
            self.assertIn("Hyderabad Corp", report_text)
            self.assertIn("Chennai Tech", report_text)
            self.assertIn("Celonis", report_text)

            # Dashboard & index.html parity + JSON integrity
            dash_html = tmp_dashboard.read_text(encoding="utf-8")
            index_html = tmp_index.read_text(encoding="utf-8")
            self.assertEqual(dash_html, index_html)
            self.assertIn("6 new added", dash_html)
            embedded = _extract_initial_jobs(dash_html)
            self.assertEqual(len(embedded), 8)
            self.assertFalse(any(j["Match_Level"] == "Stretch Match" for j in embedded))


class TestDashboardAndWorkflowIntegrity(unittest.TestCase):
    def test_dashboard_and_index_are_synced_and_valid(self) -> None:
        self.assertTrue(DASHBOARD_PATH.exists(), "job_dashboard.html is missing")
        self.assertTrue(INDEX_PATH.exists(), "index.html is missing")
        dash_html = DASHBOARD_PATH.read_text(encoding="utf-8")
        index_html = INDEX_PATH.read_text(encoding="utf-8")
        self.assertEqual(dash_html, index_html, "index.html and job_dashboard.html must be byte-identical")

        jobs = _extract_initial_jobs(dash_html)
        self.assertGreater(len(jobs), 0)
        for job in jobs:
            self.assertIn(job.get("Match_Level"), ("Strong Match", "Suitable Match"))
            if not _is_preferred_loc(job.get("Location", "")):
                self.assertEqual(
                    job.get("Match_Level"),
                    "Suitable Match",
                    msg=f"Non-preferred India location must be Suitable Match: {job.get('Role_Title')} ({job.get('Location')})",
                )

        # Required DOM IDs, JS city filter, and ~3-4 yrs highlight markers
        required_ids = (
            "totalCount",
            "strongCount",
            "suitableCount",
            "appliedCount",
            "interviewCount",
            "searchBox",
            "lastUpdatedLabel",
            "visibleSummary",
            "tableHead",
            "jobBody",
            "detailBackdrop",
            "barStrong",
            "barSuitable",
        )
        for dom_id in required_ids:
            self.assertIn(f'id="{dom_id}"', dash_html, msg=f"Missing required DOM id={dom_id}")

        for token in (
            "INITIAL_JOBS_START",
            "INITIAL_JOBS_END",
            "LAST_UPDATED",
            "activeCityFilter",
            "renderCityChips",
            "resetFilters",
            "iterExperienceMatches",
            "NEGATIVE_EXP_PREFIX_RE",
            "NON_EXP_SUFFIX_RE",
            "parseFloat",
        ):
            self.assertIn(token, dash_html, msg=f"Missing required JS/marker token: {token}")

        self.assertRegex(dash_html, r"3(?:&ndash;|[–-])4\s*[Yy]rs")

    def test_dashboard_js_experience_parity_with_python(self) -> None:
        cases = [
            ("3.5 years", False, True),
            ("4.5 years", False, True),
            ("2.5-4.5 years", False, True),
            ("2.5 to 4 years", False, True),
            ("maximum of 5 years", False, False),
            ("<= 5 years", False, False),
            ("up to 4 years", False, False),
            ("not more than 5 years", False, False),
            ("5 years ago", False, False),
            ("5.5 years", True, False),
            ("1.5-2.5 years", False, False),
        ]
        for text, exp_5plus, exp_highlight in cases:
            self.assertEqual(cjs.has_5plus_years_requirement(text), exp_5plus, msg=f"Python 5+ mismatch: {text}")
            self.assertEqual(cjs.is_target_exp_highlight(text), exp_highlight, msg=f"Python highlight mismatch: {text}")

        js_runner = shutil.which("deno") or shutil.which("node")
        if js_runner:
            dash_html = DASHBOARD_PATH.read_text(encoding="utf-8")
            script_m = re.search(r"<script>([\s\S]*?)</script>", dash_html)
            self.assertIsNotNone(script_m)
            js_probe = f"""
const __els = new Map();
const __mk = (id) => {{
  const o = {{ id, textContent: "", innerHTML: "", value: "", href: "", style: {{}}, dataset: {{}},
    classList: {{ toggle() {{}}, add() {{}}, remove() {{}} }}, children: [], appendChild(c) {{ this.children.push(c); }} }};
  __els.set(id, o); return o;
}};
["themeBtn","totalCount","strongCount","suitableCount","appliedCount","interviewCount","lastUpdatedLabel",
 "barStrong","barSuitable","matchSummaryPct","visibleSummary","tableHead","jobBody","searchBox",
 "cityChips","cityFilterSummary","toast","detailBackdrop","drawerMatch","drawerRole","drawerCompany",
 "drawerDetails","drawerSkills","drawerStatus","drawerNotes","drawerApplyBtn"].forEach(__mk);
const __def = (k, v) => Object.defineProperty(globalThis, k, {{ value: v, configurable: true, writable: true }});
__def("localStorage", {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }});
__def("document", {{ documentElement: __mk("html"), getElementById: (id) => __els.get(id) || null,
  querySelectorAll: () => [], createElement: () => __mk("tr"), addEventListener() {{}} }});
__def("navigator", {{ clipboard: {{ writeText: async () => {{}} }} }});
{script_m.group(1)}
const cases = {json.dumps([c[0] for c in cases])};
console.log(JSON.stringify(cases.map(t => ({{
  text: t,
  has5Plus: has5PlusYears(t),
  highlight: isTargetExpHighlight(t),
}}))));
"""
            with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as tmpf:
                tmpf.write(js_probe)
                probe_path = Path(tmpf.name)
            try:
                cmd = [js_runner, "run", str(probe_path)] if Path(js_runner).stem.lower() == "deno" else [js_runner, str(probe_path)]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, msg=f"JS runner failed: {proc.stderr}")
                js_results = json.loads(proc.stdout.strip().splitlines()[-1])
                for item, (text, exp_5plus, exp_highlight) in zip(js_results, cases):
                    self.assertEqual(item["has5Plus"], exp_5plus, msg=f"JS has5PlusYears mismatch for {text}")
                    self.assertEqual(item["highlight"], exp_highlight, msg=f"JS isTargetExpHighlight mismatch for {text}")
            finally:
                probe_path.unlink(missing_ok=True)

    def test_tracker_csv_normalized_and_free_of_stretch_match(self) -> None:
        self.assertTrue(TRACKER_PATH.exists(), "job_tracker.csv is missing")
        with TRACKER_PATH.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertGreater(len(rows), 0)
        for row in rows:
            self.assertIn(row.get("Match_Level"), ("Strong Match", "Suitable Match"))
            if not _is_preferred_loc(row.get("Location", "")):
                self.assertEqual(row.get("Match_Level"), "Suitable Match")

    def test_github_workflow_runs_tests_and_publishes_both_dashboards(self) -> None:
        self.assertTrue(WORKFLOW_PATH.exists(), ".github/workflows/daily-job-search.yml is missing")
        wf = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("python -m unittest discover -s tests -v", wf)
        self.assertIn("python scripts/cloud_job_search.py", wf)
        self.assertIn("_site/index.html", wf)
        self.assertIn("_site/job_dashboard.html", wf)


if __name__ == "__main__":
    unittest.main()
