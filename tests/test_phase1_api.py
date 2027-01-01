import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app import main as api


class MatchingApiVisibilityTests(unittest.IsolatedAsyncioTestCase):
    def profile(self, **extra):
        return {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
            **extra,
        }

    def scholarship(self, criteria):
        return {
            "id": 701,
            "title": "Regression Test Scholarship",
            "provider_name": "Official Provider",
            "status": "unverified",
            "application_status": "open",
            "source_url": "https://official.example/scholarship",
            "criteria": criteria,
        }

    def criterion(self, kind, label, text):
        return {
            "id": 1,
            "criterion_type": kind,
            "criterion_label": label,
            "requirement_text": text,
            "is_mandatory": True,
            "evidence_url": "https://official.example/eligibility",
        }

    async def test_confirmed_marks_failure_is_not_exposed_as_a_match_or_review_candidate(self):
        row = self.scholarship([
            self.criterion("academic_requirements", "Minimum aggregate", "At least 60% aggregate marks are required."),
            self.criterion("age_limit", "Age limit", "Applicants must be 35 years old or younger."),
        ])
        with patch("app.main._snapshot_for_match", return_value=[row]):
            result = await api.match_profile(self.profile(academic_percentage=57.9))

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["not_eligible"], 1)
        self.assertEqual(result["needs_more_information"], 0)
        self.assertEqual(result["results"], [])
        self.assertNotIn("review_results", result)

    async def test_unknown_only_candidate_remains_visible_for_one_adaptive_follow_up(self):
        row = self.scholarship([
            self.criterion("age_limit", "Age limit", "Applicants must be 35 years old or younger."),
        ])
        with patch("app.main._snapshot_for_match", return_value=[row]):
            result = await api.match_profile(self.profile())

        self.assertEqual(result["needs_more_information"], 1)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["match_status"], "needs_more_information")
        self.assertIn("Add your age", result["results"][0]["checks"][0]["explanation"])

    async def test_test_score_type_is_accepted_for_adaptive_gre_or_hat_follow_up(self):
        row = self.scholarship([
            self.criterion(
                "academic_requirements",
                "GRE / HEC-HAT",
                "Applicants need a GRE score of at least 300 or a HEC-HAT score of at least 60.",
            ),
        ])
        with patch("app.main._snapshot_for_match", return_value=[row]):
            result = await api.match_profile(self.profile(test_score_type="hat"))
        self.assertEqual(result["needs_more_information"], 1)

    async def test_test_score_type_rejects_unsupported_choices(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(self.profile(test_score_type="sat"))
        self.assertEqual(raised.exception.status_code, 422)

    async def test_required_profile_fields_must_be_nonempty_text(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(self.profile(nationality={"value": "Pakistani"}))
        self.assertEqual(raised.exception.status_code, 422)

    async def test_oversized_profile_text_is_rejected(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(self.profile(education_field="A" * 121))
        self.assertEqual(raised.exception.status_code, 422)

    async def test_unsupported_study_level_is_rejected(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(self.profile(target_study_level="space tourism"))
        self.assertEqual(raised.exception.status_code, 422)

    async def test_boolean_profile_fields_reject_string_values(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(self.profile(admission_confirmed="true"))
        self.assertEqual(raised.exception.status_code, 422)

    async def test_apprenticeship_second_year_stage_remains_a_text_choice(self):
        with patch("app.main._snapshot_for_match", return_value=[]):
            result = await api.match_profile(
                self.profile(apprenticeship_second_year_stage="beginning")
            )
        self.assertEqual(result["total"], 0)

    async def test_apprenticeship_second_year_stage_rejects_unsupported_values(self):
        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(
                self.profile(apprenticeship_second_year_stage={"stage": "beginning"})
            )
        self.assertEqual(raised.exception.status_code, 422)

        with self.assertRaises(api.HTTPException) as raised:
            await api.match_profile(
                self.profile(apprenticeship_second_year_stage="finished")
            )
        self.assertEqual(raised.exception.status_code, 422)

    async def test_numeric_profile_fields_reject_objects_and_non_finite_values(self):
        for invalid in ({"value": 10}, float("inf"), float("nan"), True):
            with self.subTest(invalid=invalid):
                with self.assertRaises(api.HTTPException) as raised:
                    await api.match_profile(self.profile(age=invalid))
                self.assertEqual(raised.exception.status_code, 422)


    async def test_all_select_profile_fields_accept_supported_choices(self):
        profile = self.profile(
            hat_category="HAT-IV",
            latest_degree_division="second",
            german_language_level="C1",
            residence_duration_exception="prior_study",
            german_residence_permit="study",
            first_semester_timing="at_beginning",
            domicile_region="Punjab",
        )
        with patch("app.main._snapshot_for_match", return_value=[]):
            result = await api.match_profile(profile)
        self.assertEqual(result["total"], 0)

    async def test_select_profile_fields_reject_unsupported_choices(self):
        invalid_choices = {
            "hat_category": "HAT-V",
            "latest_degree_division": "excellent",
            "german_language_level": "D1",
            "residence_duration_exception": "financial_need",
            "german_residence_permit": "tourism",
            "first_semester_timing": "semester_two",
            "domicile_region": "Atlantis",
            "test_score_type": "sat",
        }
        for field, value in invalid_choices.items():
            with self.subTest(field=field):
                with self.assertRaises(api.HTTPException) as raised:
                    await api.match_profile(self.profile(**{field: value}))
                self.assertEqual(raised.exception.status_code, 422)

    async def test_count_and_whole_number_score_fields_reject_fractional_values(self):
        for field, value in (
            ("age", 19.5),
            ("hat_score", 59.5),
            ("gre_score", 300.5),
            ("university_qs_rank", 100.5),
            ("years_of_education", 16.5),
            ("months_in_germany", 2.5),
            ("remaining_semesters_in_program", 2.5),
            ("current_semester_in_program", 1.5),
            ("standard_programme_semesters", 6.5),
            ("apprenticeship_year", 1.5),
        ):
            with self.subTest(field=field):
                with self.assertRaises(api.HTTPException) as raised:
                    await api.match_profile(self.profile(**{field: value}))
                self.assertEqual(raised.exception.status_code, 422)

    async def test_apprenticeship_year_must_match_supported_year_range(self):
        for value in (0, 5):
            with self.subTest(value=value):
                with self.assertRaises(api.HTTPException) as raised:
                    await api.match_profile(self.profile(apprenticeship_year=value))
                self.assertEqual(raised.exception.status_code, 422)

    async def test_numeric_profile_values_must_match_the_form_ranges(self):
        invalid_values = (
            ("age", 12),
            ("age", 101),
            ("academic_percentage", -0.01),
            ("academic_percentage", 100.01),
            ("cgpa", -0.01),
            ("cgpa", 4.01),
            ("hat_score", 100.1),
            ("gre_score", 341),
            ("university_qs_rank", 0),
            ("university_qs_rank", 2001),
            ("professional_experience_years", -0.1),
            ("professional_experience_years", 60.1),
            ("professional_experience_after_degree_years", -0.1),
            ("professional_experience_after_degree_years", 60.1),
            ("months_in_germany", -1),
            ("months_in_germany", 1201),
            ("months_remaining_in_program", 121),
            ("remaining_semesters_in_program", 31),
            ("current_semester_in_program", 0),
            ("standard_programme_semesters", 31),
        )
        for field, value in invalid_values:
            with self.subTest(field=field, value=value):
                with self.assertRaises(api.HTTPException) as raised:
                    await api.match_profile(self.profile(**{field: value}))
                self.assertEqual(raised.exception.status_code, 422)

    async def test_numeric_profile_values_accept_documented_boundaries(self):
        profile = self.profile(
            age=13,
            academic_percentage=0,
            cgpa=4,
            hat_score=0,
            gre_score=340,
            university_qs_rank=2000,
            professional_experience_years=60,
            professional_experience_after_degree_years=60,
            months_in_germany=1200,
            months_remaining_in_program=120,
            remaining_semesters_in_program=30,
            current_semester_in_program=1,
            standard_programme_semesters=30,
            years_of_education=30,
        )
        with patch("app.main._snapshot_for_match", return_value=[]):
            result = await api.match_profile(profile)
        self.assertEqual(result["total"], 0)

    async def test_fractional_cgpa_and_professional_experience_remain_supported(self):
        with patch("app.main._snapshot_for_match", return_value=[]):
            result = await api.match_profile(
                self.profile(cgpa=3.45, professional_experience_years=2.5, professional_experience_after_degree_years=2.5)
            )
        self.assertEqual(result["total"], 0)


    async def test_application_availability_counts_are_separate_from_eligibility(self):
        open_row = self.scholarship([])
        open_row["application_status"] = "open"
        closed_row = self.scholarship([])
        closed_row["id"] = 702
        closed_row["application_status"] = "closed"
        upcoming_row = self.scholarship([])
        upcoming_row["id"] = 703
        upcoming_row["application_status"] = "upcoming"
        unknown_row = self.scholarship([])
        unknown_row["id"] = 704
        unknown_row.pop("application_status")
        shortlisted_row = self.scholarship([])
        shortlisted_row["id"] = 705
        shortlisted_row["application_status"] = "shortlisted_only"
        discontinued_row = self.scholarship([])
        discontinued_row["id"] = 706
        discontinued_row["application_status"] = "discontinued"
        with patch(
            "app.main._snapshot_for_match",
            return_value=[
                open_row, closed_row, upcoming_row, unknown_row, shortlisted_row, discontinued_row
            ],
        ):
            result = await api.match_profile(self.profile())

        self.assertEqual(result["needs_more_information"], 6)
        self.assertEqual(result["open_opportunities"], 1)
        self.assertEqual(result["closed_opportunities"], 1)
        self.assertEqual(result["upcoming_opportunities"], 1)
        self.assertEqual(result["unknown_application_status"], 1)
        self.assertEqual(result["shortlisted_only_opportunities"], 1)
        self.assertEqual(result["discontinued_opportunities"], 1)
        self.assertEqual(
            [item["application_status"] for item in result["results"]],
            ["open", "upcoming", "unknown", "closed", "shortlisted_only", "discontinued"],
        )



    async def test_matching_response_discloses_stale_source_scan(self):
        row = self.scholarship([])
        row["is_stale"] = True
        row["application_status"] = "unknown"
        with patch("app.main._snapshot_for_match", return_value=[row]):
            result = await api.match_profile(self.profile())

        self.assertTrue(result["source_scan_stale"])
        self.assertIn("last successful scan", result["notice"])
        self.assertIn("downgraded to unknown", result["notice"])


class BrowserSecurityHeaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._original_snapshot_path = api.DISCOVERY_SNAPSHOT_PATH
        api.DISCOVERY_SNAPSHOT_PATH = Path(__file__).resolve().parent / "_missing_discovery_snapshot.json"

    def tearDown(self):
        api.DISCOVERY_SNAPSHOT_PATH = self._original_snapshot_path

    async def test_security_headers_apply_without_caching_applicant_post_responses(self):
        from starlette.requests import Request
        from starlette.responses import Response

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": "/api/match",
            "raw_path": b"/api/match",
            "query_string": b"",
            "headers": [],
            "client": ("testclient", 12345),
            "server": ("testserver", 443),
        }

        async def call_next(_request):
            response = Response("ok")
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            return response

        response = await api.cache_public_scholarship_reads(Request(scope), call_next)

        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(
            response.headers["Permissions-Policy"],
            "camera=(), microphone=(), geolocation=()",
        )
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertIn("connect-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")


    async def test_recent_stale_discovery_cache_downgrades_open_and_upcoming_statuses(self):
        previous = (
            api._discovery_cache_rows,
            api._discovery_cache_report,
            api._discovery_cache_expires_at,
            api._discovery_cache_success_at,
        )
        api._discovery_cache_rows = [
            {"id": 1, "application_status": "open"},
            {"id": 2, "application_status": "upcoming"},
            {"id": 3, "application_status": "closed"},
            {"id": 4, "application_status": "unknown"},
        ]
        api._discovery_cache_report = {"status": "complete", "partial": False}
        api._discovery_cache_expires_at = 0
        api._discovery_cache_success_at = 100
        try:
            with patch("app.main.monotonic", return_value=130), patch(
                "app.main.discover_live_scholarships",
                new=AsyncMock(side_effect=TimeoutError("source timeout")),
            ):
                rows = await api._live_results()

            self.assertEqual(
                [row["application_status"] for row in rows],
                ["unknown", "unknown", "closed", "unknown"],
            )
            self.assertTrue(all(row["is_stale"] for row in rows))
            self.assertEqual(api._discovery_cache_report["status"], "stale")
            self.assertEqual(api._discovery_cache_report["stale_age_seconds"], 30)

            # The stale snapshot must replace the served cache. A second request
            # inside the retry window must not resurrect the original open state.
            self.assertEqual(
                [row["application_status"] for row in api._discovery_cache_rows],
                ["unknown", "unknown", "closed", "unknown"],
            )
            with patch("app.main.monotonic", return_value=135), patch(
                "app.main.discover_live_scholarships",
                new=AsyncMock(side_effect=AssertionError("retry window should use cache")),
            ):
                cached_rows = await api._live_results()
            self.assertEqual(
                [row["application_status"] for row in cached_rows],
                ["unknown", "unknown", "closed", "unknown"],
            )
            self.assertTrue(all(row["is_stale"] for row in cached_rows))
        finally:
            (
                api._discovery_cache_rows,
                api._discovery_cache_report,
                api._discovery_cache_expires_at,
                api._discovery_cache_success_at,
            ) = previous

    async def test_stale_discovery_cache_is_not_used_after_maximum_age(self):
        previous = (
            api._discovery_cache_rows,
            api._discovery_cache_report,
            api._discovery_cache_expires_at,
            api._discovery_cache_success_at,
        )
        api._discovery_cache_rows = [{"id": 1, "application_status": "open"}]
        api._discovery_cache_report = {"status": "complete", "partial": False}
        api._discovery_cache_expires_at = 0
        api._discovery_cache_success_at = 100
        try:
            with patch("app.main.monotonic", return_value=100 + api._DISCOVERY_STALE_MAX_AGE_SECONDS + 1), patch(
                "app.main.discover_live_scholarships",
                new=AsyncMock(side_effect=TimeoutError("source timeout")),
            ):
                with self.assertRaises(api.HTTPException) as raised:
                    await api._live_results()
            self.assertEqual(raised.exception.status_code, 504)
        finally:
            (
                api._discovery_cache_rows,
                api._discovery_cache_report,
                api._discovery_cache_expires_at,
                api._discovery_cache_success_at,
            ) = previous




class MatchingRequestSizeLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_oversized_matching_body_is_rejected_before_profile_parsing(self):
        payload = (
            b'{"nationality":"Pakistani","current_education_level":"intermediate",'
            b'"target_study_level":"bachelors","padding":"'
            + b"x" * (api.MAX_MATCH_REQUEST_BYTES + 1)
            + b'"}'
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api.app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/match",
                content=payload,
                headers={"content-type": "application/json"},
            )

        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["detail"], "Matching request is too large.")
        self.assertEqual(response.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
