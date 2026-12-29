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
        # Pune with 2-4 years (min 3) is a valid India-wide Suitable Match, not Strong Match
        pune_role = cjs.validate_classified_item(
            {
                "relevant": True,
                "min_years": 3,
                "required_experience": "2-4 years",
                "role_title": "SAP CPI Developer",
                "location": "Pune",
                "match_level": "Strong Match",
            }
        )
        self.assertIsNotNone(pune_role)
        self.assertEqual(pune_role["match_level"], "Suitable Match")

        # Non-India locations must still be excluded
        for non_india in ("Munich, Germany", "USA", "London, UK", "Remote"):
            self.assertIsNone(
                cjs.validate_classified_item(
                    {
                        "relevant": True,
                        "min_years": 3,
                        "required_experience": "2-4 years",
                        "role_title": "SAP CPI Developer",
                        "location": non_india,
                        "match_level": "Strong Match",
                    }
                ),
                msg=f"Non-India location should be excluded: {non_india}",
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


class TestIndiaLocationsAndExperienceHighlight(unittest.TestCase):
    def test_is_india_location_accepts_india_wide_and_rejects_non_india(self) -> None:
        valid_india = (
            "Hyderabad",
            "Secunderabad, Telangana",
            "Bengaluru",
            "Bangalore, Karnataka",
            "Pune, Maharashtra",
            "Chennai, Tamil Nadu",
            "Mumbai",
            "Gurugram",
            "Noida",
            "Delhi NCR",
            "Ahmedabad",
            "Kolkata",
            "Kochi",
            "Pan India",
            "Pan India (Ahmedabad)",
            "Remote India",
            "Remote, India",
            "Hyderabad, IN",
        )
        for loc in valid_india:
            self.assertTrue(cjs.is_india_location(loc), msg=f"Should accept India location: {loc}")

        invalid_locs = (
            "",
            "Not specified.",
            "Indiana",
            "Indianapolis, IN",
            "Indianapolis",
            "Munich, Germany",
            "London, UK",
            "USA",
            "Singapore",
            "Remote",
        )
        for loc in invalid_locs:
            self.assertFalse(cjs.is_india_location(loc), msg=f"Should reject non-India/empty location: {loc}")

    def test_is_preferred_location_and_location_rank(self) -> None:
        for loc in ("Hyderabad", "Secunderabad", "Hyderabad, Telangana", "Remote India", "Remote, India", "WFH, India"):
            self.assertTrue(cjs.is_preferred_location(loc), msg=f"Should be preferred: {loc}")
        for loc in ("Bengaluru", "Bangalore", "Pune", "Chennai", "Mumbai", "Gurugram", "Pan India (Ahmedabad)", "India"):
            self.assertFalse(cjs.is_preferred_location(loc), msg=f"Should not be preferred: {loc}")

        self.assertEqual(cjs.location_rank("Hyderabad, Telangana"), 0)
        self.assertEqual(cjs.location_rank("Secunderabad"), 0)
        self.assertEqual(cjs.location_rank("Remote, India"), 1)
        self.assertEqual(cjs.location_rank("Bengaluru"), 2)
        self.assertEqual(cjs.location_rank("Pune"), 2)
        self.assertEqual(cjs.location_rank("Mumbai"), 2)
        self.assertEqual(cjs.location_rank("Pan India"), 2)

    def test_experience_bounds_and_raw_prose_guards(self) -> None:
        excluded = (
            "5+ years",
            "5-8 years",
            "Minimum 5 years",
            "At least 6 yrs",
            "more than 5 years",
            "over 5 years",
            ">= 5 years",
        )
        for text in excluded:
            self.assertTrue(cjs.has_5plus_years_requirement(text), msg=f"Should exclude >=5 yrs: {text}")

        allowed_upper_bounds_and_prose = (
            "3-5 years",
            "4-6 years",
            "under 5 years",
            "less than 5 years",
            "up to 5 years",
            "up to 4 years",
            "max 5 years",
            "maximum of 5 years",
            "<= 5 years",
            "not more than 5 years",
            "< 5 years",
            "3.5 years",
            "4.5 years",
            "2.5-4.5 years",
            "2.5 to 4 years",
            "Founded 10 years ago, our SAP practice delivers excellence.",
            "With 50 years in business, we serve global enterprises.",
            "Bachelor's degree (4 years) or equivalent. 2-4 years SAP CPI experience.",
        )
        for text in allowed_upper_bounds_and_prose:
            self.assertFalse(cjs.has_5plus_years_requirement(text), msg=f"Should not falsely exclude: {text}")

        self.assertTrue(cjs.has_5plus_years_requirement("5.5 years"))
        self.assertEqual(cjs.extract_min_years("3-5 years"), 3)
        self.assertEqual(cjs.extract_min_years("4+ years"), 4)
        self.assertEqual(cjs.extract_min_years("5-8 years"), 5)
        self.assertEqual(cjs.extract_min_years("3.5 years"), 3.5)
        self.assertEqual(cjs.extract_min_years("4.5 years"), 4.5)
        self.assertEqual(cjs.extract_min_years("2.5-4.5 years"), 2.5)
        self.assertEqual(cjs.extract_min_years("2.5 to 4 years"), 2.5)
        self.assertEqual(cjs.extract_min_years("5.5 years"), 5.5)
        self.assertIsNone(cjs.extract_min_years("Not specified (check seniority)"))

    def test_is_target_exp_highlight(self) -> None:
        for exp, expected in (
            ("1-2 years", False),
            ("0-2 years", False),
            ("1.5-2.5 years", False),
            ("1-3 years", True),
            ("2-4 years", True),
            ("2.5-4.5 years", True),
            ("2.5 to 4 years", True),
            ("3-4 years", True),
            ("3.5 years", True),
            ("3-5 years", True),
            ("3+ years", True),
            ("4+ years", True),
            ("4.5 years", True),
            ("4-6 years", True),
            ("5-7 years", False),
            ("5+ years", False),
            ("5.5 years", False),
            ("maximum of 5 years", False),
            ("<= 5 years", False),
            ("up to 4 years", False),
            ("Not specified (check seniority)", False),
        ):
            self.assertEqual(cjs.is_target_exp_highlight(exp), expected, msg=f"Highlight mismatch for {exp}")


class TestMatchLevelSegregation(unittest.TestCase):
    def test_numeric_string_min_years_and_seniority_gates(self) -> None:
        # Numeric string "5" must be coerced and excluded
        self.assertIsNone(
            cjs.determine_match_level(
                {
                    "relevant": True,
                    "min_years": "5",
                    "required_experience": "5 years",
                    "role_title": "SAP CPI Developer",
                    "key_skills": "SAP CPI",
                    "location": "Hyderabad",
                    "match_level": "Strong Match",
                }
            )
        )
        # Hard exec/management titles always excluded even with 3-5 years
        self.assertIsNone(
            cjs.determine_match_level(
                {
                    "relevant": True,
                    "min_years": 3,
                    "required_experience": "3-5 years",
                    "role_title": "SAP CPI Manager",
                    "key_skills": "SAP CPI",
                    "location": "Hyderabad",
                    "match_level": "Strong Match",
                }
            )
        )
        # Lead / Architect excluded when no explicit < 5 yrs experience stated
        self.assertIsNone(
            cjs.determine_match_level(
                {
                    "relevant": True,
                    "min_years": None,
                    "required_experience": "Not specified (check seniority)",
                    "role_title": "SAP CPI Lead",
                    "key_skills": "SAP CPI",
                    "location": "Hyderabad",
                    "match_level": "Suitable Match",
                }
            )
        )
        # Lead / Architect kept when explicit < 5 yrs (e.g. Airbus 3-5 years) is stated
        airbus_lead = cjs.determine_match_level(
            {
                "relevant": True,
                "min_years": 3,
                "required_experience": "3-5 years",
                "role_title": "Lead Technology Analyst , SAP BTP",
                "key_skills": "SAP Integration Suite (CPI), API Management",
                "location": "Bengaluru",
                "match_level": "Strong Match",
            }
        )
        self.assertEqual(airbus_lead, "Suitable Match")

    def test_strong_vs_suitable_segregation_by_location_and_experience(self) -> None:
        cases = [
            # (min_years, req_exp, location, llm_level, expected)
            (3, "2-4 years", "Hyderabad", "Suitable Match", "Strong Match"),
            ("3", "3-5 years", "Remote, India", "Suitable Match", "Strong Match"),
            (2, "1-3 years", "Bengaluru", "Strong Match", "Suitable Match"),
            (3, "3-5 years", "Mumbai", "Strong Match", "Suitable Match"),
            (3, "3-5 years", "Chennai", "Strong Match", "Suitable Match"),
            (2, "1-3 years", "Pan India (Ahmedabad)", "Strong Match", "Suitable Match"),
            (4, "4-6 years", "Hyderabad", "Strong Match", "Suitable Match"),
            (None, "Not specified (check seniority)", "Hyderabad", "Strong Match", "Suitable Match"),
            (3, "2-4 years", "Hyderabad", "Stretch Match", "Strong Match"),
            (4, "4-6 years", "Pune", "Stretch Match", "Suitable Match"),
            (3.5, "3.5 years", "Hyderabad", "Strong Match", "Suitable Match"),
            (4.5, "4.5 years", "Hyderabad", "Strong Match", "Suitable Match"),
            (2.5, "2.5-4.5 years", "Remote, India", "Suitable Match", "Strong Match"),
        ]
        for min_yrs, req_exp, loc, llm_level, expected in cases:
            res = cjs.validate_classified_item(
                {
                    "relevant": True,
                    "min_years": min_yrs,
                    "required_experience": req_exp,
                    "role_title": "SAP BTP Integration Suite Developer",
                    "key_skills": "SAP CPI, Integration Suite",
                    "location": loc,
                    "match_level": llm_level,
                }
            )
            self.assertIsNotNone(res, msg=f"Should not exclude {(min_yrs, loc)}")
            self.assertEqual(res["match_level"], expected, msg=f"Case failed: {(min_yrs, req_exp, loc)}")
            self.assertNotEqual(res["match_level"], "Stretch Match")


class TestLinkedInGuestAndPortalAlignment(unittest.TestCase):
    def test_extract_linkedin_job_id(self) -> None:
        self.assertEqual(
            cjs.extract_linkedin_job_id("https://in.linkedin.com/jobs/view/integration-engineer-at-genpact-4503660694?trk=x"),
            "4503660694",
        )
        self.assertEqual(
            cjs.extract_linkedin_job_id("https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/4503840950"),
            "4503840950",
        )
        self.assertFalse(cjs.extract_linkedin_job_id("https://careers.deloitte.com/job/123"))

    def test_fetch_linkedin_guest_jobs_parses_paginates_dedups_and_normalizes_remote(self) -> None:
        search_page_0 = """
        <ul>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/sap-cpi-developer-at-acme-1112223334?trk=public_jobs">SAP CPI Developer</a>
              <h3 class="base-search-card__title">SAP CPI Developer</h3>
              <h4 class="base-search-card__subtitle">Acme India</h4>
              <span class="job-search-card__location">Remote</span>
              <time class="job-search-card__listdate" datetime="2026-12-28">1 day ago</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/integration-engineer-at-genpact-4503660694">Integration Engineer</a>
              <h3 class="base-search-card__title">Integration Engineer</h3>
              <h4 class="base-search-card__subtitle">Genpact</h4>
              <span class="job-search-card__location">Hyderabad, Telangana, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-21">1 week ago</time>
            </div>
          </li>
        </ul>
        """
        search_page_10 = """
        <ul>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-btp-integration-at-vois-5556667778">SAP BTP Integration Consultant</a>
              <h3 class="base-search-card__title">SAP BTP Integration Consultant</h3>
              <h4 class="base-search-card__subtitle">VOIS</h4>
              <span class="job-search-card__location">Pune, Maharashtra, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-29">Today</time>
            </div>
          </li>
          <li>
            <div class="base-card">
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/sap-cpi-senior-at-foo-9998887776">SAP CPI Consultant</a>
              <h3 class="base-search-card__title">SAP CPI Consultant</h3>
              <h4 class="base-search-card__subtitle">Foo Corp</h4>
              <span class="job-search-card__location">Chennai, Tamil Nadu, India</span>
              <time class="job-search-card__listdate" datetime="2026-12-29">Today</time>
            </div>
          </li>
        </ul>
        """
        detail_111 = """
        <div class="show-more-less-html__markup">SAP BTP Integration Suite (CPI) developer with 2-4 years experience.</div>
        <ul class="description__job-criteria-list">
          <li class="description__job-criteria-item">
            <h3 class="description__job-criteria-subheader">Employment type</h3>
            <span class="description__job-criteria-text">Full-time</span>
          </li>
        </ul>
        """
        detail_555 = """
        <div class="show-more-less-html__markup">SAP CPI &amp; API Management role requiring 3-4 years experience in Pune.</div>
        <ul class="description__job-criteria-list">
          <li class="description__job-criteria-item">
            <h3 class="description__job-criteria-subheader">Employment type</h3>
            <span class="description__job-criteria-text">Contract</span>
          </li>
        </ul>
        """
        detail_999 = """
        <div class="show-more-less-html__markup">SAP CPI role requiring Minimum 6 years of experience.</div>
        """

        seen_search_calls: list[dict[str, str]] = []
        detail_calls: list[str] = []

        def fake_get(url, headers=None, params=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            if "seeMoreJobPostings/search" in url:
                qs = {k: v[0] for k, v in cjs.parse_qs(cjs.urlparse(url).query).items()}
                if params:
                    qs.update({k: str(v) for k, v in params.items()})
                seen_search_calls.append(qs)
                if qs.get("start", "0") == "0":
                    resp.text = search_page_0
                elif qs.get("start") == "10":
                    resp.text = search_page_10
                else:
                    resp.text = ""
            elif "jobPosting/1112223334" in url:
                detail_calls.append(url)
                resp.text = detail_111
            elif "jobPosting/5556667778" in url:
                detail_calls.append(url)
                resp.text = detail_555
            elif "jobPosting/9998887776" in url:
                detail_calls.append(url)
                resp.text = detail_999
            else:
                detail_calls.append(url)
                resp.text = ""
            return resp

        notes: list[str] = []
        # Slugged existing URL with same job_id 4503660694 must prevent re-fetching detail
        seen_urls = {"https://in.linkedin.com/jobs/view/other-slug-4503660694"}
        with patch.object(cjs, "LINKEDIN_PACE_SECONDS", 0, create=True), \
             patch("cloud_job_search.time.sleep"), \
             patch("cloud_job_search.requests.get", side_effect=fake_get):
            cands = cjs.fetch_linkedin_guest_jobs(notes, seen_urls)

        self.assertTrue(any(p.get("sortBy") == "DD" for p in seen_search_calls))
        self.assertTrue(any(str(p.get("start")) == "10" for p in seen_search_calls))
        self.assertFalse(any("4503660694" in u for u in detail_calls))
        links = {c["apply_link"] for c in cands}
        self.assertEqual(
            links,
            {
                "https://in.linkedin.com/jobs/view/sap-cpi-developer-at-acme-1112223334",
                "https://in.linkedin.com/jobs/view/sap-btp-integration-at-vois-5556667778",
            },
        )
        acme = next(c for c in cands if "1112223334" in c["apply_link"])
        self.assertEqual(acme["location"], "Remote, India")
        self.assertEqual(acme["source_portal"], "LinkedIn")
        self.assertEqual(acme["posted_date"], "2026-12-28")
        self.assertEqual(acme.get("employment_type"), "Full-time")

    def test_fetch_linkedin_guest_jobs_handles_429_and_999_gracefully(self) -> None:
        def make_http_err(code: int) -> MagicMock:
            resp = MagicMock()
            resp.status_code = code
            err = cjs.requests.HTTPError(f"HTTP {code}", response=resp)
            resp.raise_for_status.side_effect = err
            return resp

        for status_code in (429, 999):
            notes: list[str] = []
            with patch.object(cjs, "LINKEDIN_PACE_SECONDS", 0, create=True), \
                 patch("cloud_job_search.time.sleep"), \
                 patch("cloud_job_search.requests.get", return_value=make_http_err(status_code)):
                cands = cjs.fetch_linkedin_guest_jobs(notes, set())
            self.assertEqual(cands, [])
            self.assertTrue(any("LinkedIn" in n for n in notes), msg=f"Missing diagnostic note for HTTP {status_code}")

    def test_fetch_job_snippet_upgrades_linkedin_url_to_guest_endpoint(self) -> None:
        called_urls: list[str] = []

        def fake_get(url, headers=None, timeout=None):
            called_urls.append(url)
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            resp.text = '<div class="show-more-less-html__markup">SAP CPI role 3-4 years in Chennai</div>'
            return resp

        with patch("cloud_job_search.requests.get", side_effect=fake_get):
            snippet = cjs.fetch_job_snippet("https://in.linkedin.com/jobs/view/sap-cpi-at-test-7778889990")

        self.assertTrue(any("jobs-guest/jobs/api/jobPosting/7778889990" in u for u in called_urls))
        self.assertIn("SAP CPI role 3-4 years", snippet)

    def test_smartrecruiters_and_greenhouse_remote_india_handling(self) -> None:
        sr_search = MagicMock()
        sr_search.raise_for_status = lambda: None
        sr_search.json.return_value = {
            "content": [
                {
                    "id": "sr-in-remote",
                    "name": "SAP CPI Consultant",
                    "location": {"country": "in", "fullLocation": "Remote"},
                    "releasedDate": "2026-12-28T00:00:00Z",
                    "typeOfEmployment": {"label": "Full-time"},
                },
                {
                    "id": "sr-us-remote",
                    "name": "SAP CPI Consultant",
                    "location": {"country": "us", "fullLocation": "Remote"},
                    "releasedDate": "2026-12-28T00:00:00Z",
                },
            ]
        }
        sr_detail = MagicMock()
        sr_detail.raise_for_status = lambda: None
        sr_detail.json.return_value = {
            "postingUrl": "https://jobs.smartrecruiters.com/Nagarro1/sr-in-remote",
            "jobAd": {"sections": {"jobDescription": {"text": "<p>SAP CPI 2-4 years experience</p>"}}},
        }

        def fake_sr_get(url, headers=None, timeout=None):
            return sr_detail if "/postings/sr-in-remote" in url else sr_search

        notes: list[str] = []
        with patch("cloud_job_search.requests.get", side_effect=fake_sr_get):
            sr_cands = cjs.fetch_smartrecruiters_portal(
                {"company": "Nagarro", "portal": "Nagarro Careers", "slug": "Nagarro1"},
                notes,
                set(),
            )
        self.assertEqual(len(sr_cands), 1)
        self.assertEqual(sr_cands[0]["location"], "Remote, India")

        # Global Greenhouse "Remote" without India must still be rejected
        gh_resp = MagicMock()
        gh_resp.raise_for_status = lambda: None
        gh_resp.json.return_value = {
            "jobs": [
                {
                    "id": 99,
                    "title": "SAP CPI Consultant",
                    "absolute_url": "https://boards.greenhouse.io/celonis/jobs/99",
                    "location": {"name": "Remote"},
                    "updated_at": "2026-12-28T00:00:00Z",
                    "content": "<p>SAP CPI 2-4 years</p>",
                }
            ]
        }
        with patch("cloud_job_search.requests.get", return_value=gh_resp):
            gh_cands = cjs.fetch_greenhouse_portal(
                {"company": "Celonis", "portal": "Greenhouse (Celonis)", "slug": "celonis"},
                notes,
                set(),
            )
        self.assertEqual(gh_cands, [])

    def test_prune_preserves_india_wide_airbus_lead_and_normalizes_match_levels(self) -> None:
        rows = [
            {
                "Company": "VOIS",
                "Role_Title": "SAP BTP Cloud Developer - VOIS",
                "Location": "Pune",
                "Required_Experience": "3-7 years",
                "Key_Skills": "SAP Cloud Integration Suite (CPI)",
                "Match_Level": "Suitable Match",
                "Apply_Link": "https://in.linkedin.com/jobs/view/sap-btp-cloud-developer-vois-at-vois-4501199026",
                "Status": "Open",
            },
            {
                "Company": "Airbus",
                "Role_Title": "Lead Technology Analyst , SAP BTP",
                "Location": "Bengaluru",
                "Required_Experience": "3-5 years",
                "Key_Skills": "SAP Integration Suite (CPI)",
                "Match_Level": "Suitable Match",
                "Apply_Link": "https://ag.wd3.myworkdayjobs.com/Airbus/job/Bangalore-Area/Lead-Technology-Analyst---SAP-BTP_JR10422852",
                "Status": "Open",
            },
            {
                "Company": "Danaher / Pall",
                "Role_Title": "CPI Integration Developer, Customer Integrations",
                "Location": "Pune",
                "Required_Experience": "4-6 years",
                "Key_Skills": "SAP CPI",
                "Match_Level": "Stretch Match",
                "Apply_Link": "https://danaher.wd1.myworkdayjobs.com/DanaherJobs/job/Pune/R1323032",
                "Status": "Open",
            },
            {
                "Company": "Deloitte India",
                "Role_Title": "Consultant | SAP CPI | Mumbai",
                "Location": "Mumbai",
                "Required_Experience": "3-5 years",
                "Key_Skills": "SAP Integration Suite (CPI)",
                "Match_Level": "Strong Match",
                "Apply_Link": "https://careers.example.com/mumbai-sap-cpi",
                "Status": "Open",
            },
            {
                "Company": "German Co",
                "Role_Title": "SAP CPI Developer",
                "Location": "Munich, Germany",
                "Required_Experience": "2-4 years",
                "Key_Skills": "SAP CPI",
                "Match_Level": "Suitable Match",
                "Apply_Link": "https://careers.example.com/munich-role",
                "Status": "Open",
            },
        ]
        notes: list[str] = []
        kept, _urls, _keys = cjs.prune_expired_and_non_cpi(rows, notes)
        self.assertEqual(len(kept), 4)
        by_company = {(r["Company"], r["Location"]): r for r in kept}
        self.assertIn(("VOIS", "Pune"), by_company)
        self.assertIn(("Airbus", "Bengaluru"), by_company)
        self.assertEqual(by_company[("Danaher / Pall", "Pune")]["Match_Level"], "Suitable Match")
        self.assertEqual(by_company[("Deloitte India", "Mumbai")]["Match_Level"], "Suitable Match")

    def test_pick_field_preserves_metadata_over_not_specified(self) -> None:
        self.assertEqual(cjs._pick_field("Not specified.", "Acme India"), "Acme India")
        self.assertEqual(cjs._pick_field("", "Pune, India"), "Pune, India")
        self.assertEqual(cjs._pick_field("Hyderabad, Telangana", "Hyderabad"), "Hyderabad, Telangana")
        self.assertEqual(cjs._pick_field("Not specified.", ""), "Not specified.")

    def test_serper_separates_linkedin_query_and_uses_india_wide_locations(self) -> None:
        captured_queries: list[str] = []

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_queries.append(json["q"])
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            resp.json.return_value = {"organic": []}
            return resp

        notes: list[str] = []
        with patch.dict("os.environ", {"SERPER_API_KEY": "test-key"}), \
             patch("cloud_job_search.requests.post", side_effect=fake_post):
            cjs.fetch_serper_jobs(notes, set())

        linkedin_queries = [q for q in captured_queries if "site:in.linkedin.com/jobs" in q]
        self.assertEqual(len(linkedin_queries), 1)
        self.assertNotIn("site:naukri.com", linkedin_queries[0])
        self.assertTrue(all("Pune" in q or "India" in q for q in captured_queries))


if __name__ == "__main__":
    unittest.main()
