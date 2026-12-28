"""Unit and integration tests for scripts/cloud_job_search.py."""

from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import cloud_job_search as cjs  # noqa: E402


class TestExperienceAndTitleFilters(unittest.TestCase):
    def test_excludes_5plus_years(self) -> None:
        for text in (
            "Experience: 5-8 Years",
            "5 to 10 years of SAP CPI",
            "Minimum 5 years",
            "At least 6 yrs",
            "5+ yr experience",
            "more than 5 years",
        ):
            self.assertTrue(cjs.has_5plus_years_requirement(text), msg=f"Should exclude: {text}")

    def test_allows_up_to_4_years(self) -> None:
        for text in ("1-3 years", "2-4 years", "3-5 years", "4+ years", "4-6 years", "Minimum 3 years", ""):
            self.assertFalse(cjs.has_5plus_years_requirement(text), msg=f"Should allow: {text}")

    def test_validate_classified_item_enforces_cap_and_location(self) -> None:
        self.assertIsNone(
            cjs.validate_classified_item(
                {
                    "relevant": True,
                    "min_years": 5,
                    "required_experience": "5-8 years",
                    "role_title": "SAP CPI Developer",
                    "location": "Hyderabad",
                    "match_level": "Suitable Match",
                }
            )
        )
        self.assertIsNone(
            cjs.validate_classified_item(
                {
                    "relevant": True,
                    "min_years": 3,
                    "required_experience": "2-4 years",
                    "role_title": "SAP CPI Developer",
                    "location": "Pune",
                    "match_level": "Strong Match",
                }
            )
        )
        kept_4yr = cjs.validate_classified_item(
            {
                "relevant": True,
                "min_years": 4,
                "required_experience": "4+ years",
                "role_title": "SAP CPI Developer",
                "location": "Bengaluru",
                "match_level": "Strong Match",
            }
        )
        self.assertIsNotNone(kept_4yr)
        self.assertEqual(kept_4yr["match_level"], "Suitable Match")
        self.assertNotIn("Stretch Match", cjs.MATCH_ORDER)

        kept_3yr = cjs.validate_classified_item(
            {
                "relevant": True,
                "min_years": 3,
                "required_experience": "2-3 years",
                "role_title": "SAP BTP Integration Suite Consultant",
                "location": "Hyderabad",
                "match_level": "Strong Match",
            }
        )
        self.assertIsNotNone(kept_3yr)
        self.assertEqual(kept_3yr["match_level"], "Strong Match")

        # Even if LLM returns Stretch Match, validate_classified_item normalizes it to Suitable Match
        normalized = cjs.validate_classified_item(
            {
                "relevant": True,
                "min_years": None,
                "required_experience": "Not specified (check seniority)",
                "role_title": "SAP CPI Consultant",
                "location": "Hyderabad",
                "match_level": "Stretch Match",
            }
        )
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized["match_level"], "Suitable Match")

    def test_excludes_non_sap_roles_and_truncated_senior_titles(self) -> None:
        self.assertTrue(
            cjs.should_pre_exclude(
                "Software Engineer - Food Ingredients",
                "Looking for food science and SAP CPI awareness in Hyderabad.",
            )
        )
        self.assertIsNone(
            cjs.validate_classified_item(
                {
                    "relevant": True,
                    "min_years": 2,
                    "required_experience": "2-3 years",
                    "role_title": "Software Engineer - Food Ingredients",
                    "key_skills": "Python, Food Science",
                    "location": "Hyderabad",
                    "match_level": "Strong Match",
                }
            )
        )
        self.assertTrue(
            cjs.should_pre_exclude(
                "SAP CPI Developer with 8",
                "SAP BTP Integration Suite role in Bengaluru.",
            )
        )
        self.assertIsNone(
            cjs.validate_classified_item(
                {
                    "relevant": True,
                    "min_years": None,
                    "required_experience": "Not specified",
                    "role_title": "SAP CPI Developer with 8",
                    "key_skills": "SAP CPI",
                    "location": "Bengaluru",
                    "match_level": "Suitable Match",
                }
            )
        )


class TestUrlsAndDedup(unittest.TestCase):
    def test_normalize_url_strips_tracking_params(self) -> None:
        u1 = "https://in.linkedin.com/jobs/view/sap-cpi-123/?trk=public_jobs&utm_source=test"
        u2 = "https://in.linkedin.com/jobs/view/sap-cpi-123"
        self.assertEqual(cjs.normalize_url(u1), cjs.normalize_url(u2))

    def test_resolve_redirect_url_unwraps_google_goto(self) -> None:
        wrapped = "https://www.google.com/goto?url=https%3A%2F%2Fcareers.wipro.com%2Fjob%2F123%2F%3Futm_source%3Dx"
        self.assertEqual(cjs.resolve_redirect_url(wrapped), "https://careers.wipro.com/job/123")

    def test_dedup_key_normalizes_bangalore_and_company_suffixes(self) -> None:
        k1 = cjs.dedup_key("Deloitte India", "SAP CPI Consultant", "Bangalore, KA")
        k2 = cjs.dedup_key("Deloitte", "SAP CPI Consultant", "Bengaluru, IN")
        self.assertEqual(k1, k2)

    def test_fetch_job_snippet_preserves_late_experience(self) -> None:
        long_body = ("SAP BTP Integration Suite Hyderabad " * 400) + " Mandatory Experience: 5-8 Years."
        html = f"<html><body><nav>Menu</nav><main>{long_body}</main><footer>Foot</footer></body></html>"
        with patch("cloud_job_search.requests.get") as mock_get:
            mock_get.return_value.text = html
            mock_get.return_value.raise_for_status = lambda: None
            snippet = cjs.fetch_job_snippet("https://example.com/job")
        self.assertLessEqual(len(snippet), 12000)
        self.assertTrue(cjs.has_5plus_years_requirement(snippet))


class TestJobDiscoveryAndEmails(unittest.TestCase):
    def test_fetch_greenhouse_portal_filters_and_parses(self) -> None:
        payload = {
            "jobs": [
                {
                    "id": 1,
                    "title": "SAP CPI Integration Consultant",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/1?utm_source=test",
                    "location": {"name": "Bengaluru, India"},
                    "updated_at": "2026-04-01T09:00:00Z",
                    "content": "&lt;p&gt;SAP BTP Integration Suite with 2-4 years experience.&lt;/p&gt;",
                },
                {
                    "id": 2,
                    "title": "SAP CPI Integration Consultant",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/2",
                    "location": {"name": "Munich, Germany"},
                    "updated_at": "2026-04-01T09:00:00Z",
                    "content": "<p>SAP CPI 2-3 years</p>",
                },
                {
                    "id": 3,
                    "title": "SAP CPI Developer with 8",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/3",
                    "location": {"name": "Hyderabad, India"},
                    "updated_at": "2026-04-01T09:00:00Z",
                    "content": "<p>SAP CPI role</p>",
                },
            ]
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status = lambda: None
        notes: list[str] = []
        with patch("cloud_job_search.requests.get", return_value=mock_resp):
            results = cjs.fetch_greenhouse_portal(
                {"company": "Celonis", "portal": "Greenhouse (Celonis)", "slug": "celonis"},
                notes,
                set(),
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["apply_link"], "https://boards.greenhouse.io/celonis/jobs/1")
        self.assertEqual(results[0]["posted_date"], "2026-04-01")
        self.assertIn("SAP BTP Integration Suite", results[0]["raw_text"])

    def test_fetch_lever_portal_filters_and_parses(self) -> None:
        payload = [
            {
                "id": "abc",
                "text": "SAP BTP Integration Suite Developer",
                "hostedUrl": "https://jobs.lever.co/highradius/abc?utm_medium=web",
                "createdAt": 1775001600000,
                "categories": {"location": "Hyderabad, India", "commitment": "Full-time"},
                "descriptionPlain": "Develop SAP CPI iFlows with 2-3 years experience.",
                "lists": [{"text": "Requirements", "content": "<li>SAP Cloud Integration</li>"}],
                "additionalPlain": "",
            },
            {
                "id": "def",
                "text": "SAP CPI Lead",
                "hostedUrl": "https://jobs.lever.co/highradius/def",
                "createdAt": 1775001600000,
                "categories": {"location": "Hyderabad, India", "commitment": "Full-time"},
                "descriptionPlain": "SAP CPI",
            },
        ]
        mock_resp = MagicMock()
        mock_resp.json.return_value = payload
        mock_resp.raise_for_status = lambda: None
        notes: list[str] = []
        with patch("cloud_job_search.requests.get", return_value=mock_resp):
            results = cjs.fetch_lever_portal(
                {"company": "HighRadius", "portal": "Lever (HighRadius)", "slug": "highradius"},
                notes,
                set(),
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["apply_link"], "https://jobs.lever.co/highradius/abc")
        self.assertEqual(results[0]["employment_type"], "Full-time")
        self.assertRegex(results[0]["posted_date"], r"^\d{4}-\d{2}-\d{2}$")

    def test_extract_recruiter_emails_and_serper_hcl_coverage(self) -> None:
        text = "Hiring SAP CPI Developer! Send resume to Priya.Sharma@hcltech.com or noreply@linkedin.com."
        self.assertEqual(cjs.extract_recruiter_emails(text), "Priya.Sharma@hcltech.com")

        captured_queries: list[str] = []

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_queries.append(json["q"])
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            if "linkedin.com/posts" in json["q"]:
                resp.json.return_value = {
                    "organic": [
                        {
                            "title": "Hiring SAP CPI Developer in Hyderabad",
                            "link": "https://www.linkedin.com/posts/recruiter_sap-cpi-123",
                            "snippet": "2-3 yrs SAP CPI. Email hr.team@examplecorp.in",
                            "date": "2 days ago",
                        }
                    ]
                }
            else:
                resp.json.return_value = {"organic": []}
            return resp

        notes: list[str] = []
        with patch.dict("os.environ", {"SERPER_API_KEY": "test-key"}):
            with patch("cloud_job_search.requests.post", side_effect=fake_post):
                with patch("cloud_job_search.fetch_job_snippet", return_value=""):
                    cands = cjs.fetch_serper_jobs(notes, set())

        self.assertTrue(any("site:hcltech.com" in q and "site:tcs.com" not in q for q in captured_queries))
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["recruiter_contact"], "hr.team@examplecorp.in")


class TestSafeRepostHandling(unittest.TestCase):
    def _make_row(self, **overrides: str) -> dict[str, str]:
        base = {
            "Date_Found": "2026-03-20",
            "Company": "Deloitte India",
            "Role_Title": "SAP CPI Developer",
            "Location": "Hyderabad",
            "Work_Mode": "Hybrid",
            "Employment_Type": "Full-time",
            "Required_Experience": "2-4 years",
            "Key_Skills": "SAP CPI, BTP Integration Suite",
            "Posted_Date": "2026-03-19",
            "Match_Level": "Strong Match",
            "Shift_Salary": "Not specified.",
            "Source_Portal": "Deloitte Careers",
            "Apply_Link": "https://southasiacareers.deloitte.com/job/100",
            "Status": "Open",
            "Applied_Date": "",
            "Recruiter_Contact": "",
            "Next_Follow_Up": "",
            "Notes": "Initial note",
        }
        base.update(overrides)
        return base

    def test_repost_by_apply_link_updates_in_place_when_7plus_days_newer(self) -> None:
        existing = [self._make_row(Posted_Date="2026-03-19")]
        target = cjs.find_repost_target(
            existing,
            "https://southasiacareers.deloitte.com/job/100?utm_source=x",
            "Deloitte India",
            "SAP CPI Developer",
            "Hyderabad",
            "2026-03-27",
            reference_date=dt.date(2026, 3, 28),
        )
        self.assertIs(target, existing[0])
        cjs.apply_repost_update(
            target,
            {
                "Posted_Date": "2026-03-27",
                "Apply_Link": "https://southasiacareers.deloitte.com/job/100",
                "Match_Level": "Strong Match",
            },
            "2026-03-28",
        )
        self.assertEqual(target["Posted_Date"], "2026-03-27")
        self.assertIn("Reposted 2026-03-28", target["Notes"])
        report = cjs.build_daily_report("2026-03-28", [], [], reposted_rows=[target])
        self.assertIn("Reposted Vacancies (Updated In-Place)", report)
        self.assertIn("Reposted 2026-03-28", report)

    def test_repost_rejected_when_less_than_7_days_or_non_open(self) -> None:
        existing_open = [self._make_row(Posted_Date="2026-03-22")]
        self.assertIsNone(
            cjs.find_repost_target(
                existing_open,
                "https://southasiacareers.deloitte.com/job/100",
                "Deloitte India",
                "SAP CPI Developer",
                "Hyderabad",
                "2026-03-27",
            )
        )
        existing_applied = [self._make_row(Posted_Date="2026-03-10", Status="Applied")]
        self.assertIsNone(
            cjs.find_repost_target(
                existing_applied,
                "https://southasiacareers.deloitte.com/job/100",
                "Deloitte India",
                "SAP CPI Developer",
                "Hyderabad",
                "2026-03-27",
            )
        )

    def test_never_merges_two_different_openings_at_same_company_or_unspecified_company(self) -> None:
        existing = [
            self._make_row(
                Company="Deloitte India",
                Role_Title="SAP CPI Developer",
                Location="Hyderabad",
                Apply_Link="https://southasiacareers.deloitte.com/job/100",
                Posted_Date="2026-03-10",
            ),
            self._make_row(
                Company="Not specified.",
                Role_Title="SAP BTP Integration Consultant",
                Location="Bengaluru",
                Apply_Link="https://in.linkedin.com/jobs/view/999",
                Posted_Date="2026-03-10",
            ),
        ]
        # Different role at the same company with different Apply_Link MUST NOT match
        self.assertIsNone(
            cjs.find_repost_target(
                existing,
                "https://southasiacareers.deloitte.com/job/200",
                "Deloitte India",
                "SAP BTP Integration Consultant",
                "Hyderabad",
                "2026-03-27",
            )
        )
        # Same role/city when company is 'Not specified.' and Apply_Link differs MUST NOT match
        self.assertIsNone(
            cjs.find_repost_target(
                existing,
                "https://in.linkedin.com/jobs/view/888",
                "Not specified.",
                "SAP BTP Integration Consultant",
                "Bengaluru",
                "2026-03-27",
            )
        )
        # Exact normalized (company, role, city) with real company DOES match even if Apply_Link changed
        matched = cjs.find_repost_target(
            existing,
            "https://southasiacareers.deloitte.com/job/101",
            "Deloitte",
            "SAP CPI Developer",
            "Hyderabad, Telangana",
            "2026-03-27",
        )
        self.assertIs(matched, existing[0])


if __name__ == "__main__":
    unittest.main()
