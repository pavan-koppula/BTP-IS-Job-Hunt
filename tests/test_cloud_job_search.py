"""Unit and integration tests for scripts/cloud_job_search.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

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
        kept = cjs.validate_classified_item(
            {
                "relevant": True,
                "min_years": 4,
                "required_experience": "4+ years",
                "role_title": "SAP CPI Developer",
                "location": "Bengaluru",
                "match_level": "Strong Match",
            }
        )
        self.assertIsNotNone(kept)
        self.assertEqual(kept["match_level"], "Stretch Match")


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


if __name__ == "__main__":
    unittest.main()
