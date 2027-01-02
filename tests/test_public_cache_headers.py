import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app import main


class PublicScholarshipCacheHeaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_scholarship_get_is_briefly_edge_cacheable(self):
        rows = [{"id": 1, "title": "Example", "status": "unverified"}]
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "_live_results", new=AsyncMock(return_value=rows)):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get("/api/scholarships?status=all")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("cache-control"),
            "public, s-maxage=60, stale-while-revalidate=300",
        )

    async def test_discovery_change_feed_is_briefly_edge_cacheable(self):
        history = {
            "schema_version": 1,
            "updated_at": "2027-01-02T08:00:00Z",
            "events": [{
                "event_id": "deadline-change", "field": "deadline",
                "summary": "Deadline information changed", "title": "Example Scholarship",
                "provider": "Official Provider", "detected_at": "2027-01-02T08:00:00Z",
                "evidence_url": "https://provider.example/scholarship",
                "previous_value": "31 March 2027", "current_value": "30 April 2027",
                "priority": "high", "change_type": "updated",
            }],
        }
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "load_change_history", return_value=history):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get("/api/discovery-changes?limit=5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["events"][0]["field"], "deadline")
        self.assertEqual(
            response.headers.get("cache-control"),
            "public, s-maxage=60, stale-while-revalidate=300",
        )

    async def test_static_source_registry_is_cached_at_the_edge(self):
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/sources")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("cache-control"),
            "public, s-maxage=3600, stale-while-revalidate=86400",
        )

    async def test_review_queue_is_read_only_and_never_edge_cached(self):
        record = {
            "id": 801,
            "title": "Review Queue Regression Scholarship",
            "provider_name": "Official Provider",
            "source_name": "Official Provider",
            "source_url": "https://provider.example.org/scholarship",
            "application_status": "unknown",
            "status": "unverified",
            "review_status": "pending",
            "criteria": [],
            "evidence": [],
        }
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "_live_results", new=AsyncMock(return_value=[record])):
            with patch.object(
                main,
                "load_review_ledger",
                return_value=({"schema_version": 1, "reviews": []}, None),
            ):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    response = await client.get("/api/verification/review-queue")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(response.json()["counts"]["pending"], 1)
        self.assertEqual(response.json()["items"][0]["scholarship_id"], 801)

    async def test_rejected_review_records_are_hidden_from_public_list_and_detail(self):
        rows = [
            {
                "id": 802,
                "title": "Rejected Duplicate Scholarship",
                "status": "rejected",
                "review_status": "rejected",
                "application_status": "unknown",
                "source_url": "https://provider.example.org/rejected",
            },
            {
                "id": 803,
                "title": "Pending Scholarship",
                "status": "unverified",
                "review_status": "pending",
                "application_status": "unknown",
                "source_url": "https://provider.example.org/pending",
            },
        ]
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "_live_results", new=AsyncMock(return_value=rows)):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                listing = await client.get("/api/scholarships")
                rejected_detail = await client.get("/api/scholarships/802")

        self.assertEqual(listing.status_code, 200)
        self.assertEqual([item["id"] for item in listing.json()], [803])
        self.assertEqual(rejected_detail.status_code, 404)

    async def test_successful_profile_matching_post_is_never_publicly_cached(self):
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
        }
        with patch.object(main, "_snapshot_for_match", return_value=[]):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post("/api/match", json=profile)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("cache-control"), "no-store")

    async def test_matching_accepts_optional_current_university_details(self):
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "bachelors",
            "target_study_level": "master",
            "current_university_name": "Technical University of Berlin",
            "currently_enrolled_at_current_university": True,
        }
        with patch.object(main, "_snapshot_for_match", return_value=[]):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post("/api/match", json=profile)

        self.assertEqual(response.status_code, 200)

    async def test_matching_rejects_sensitive_personal_profile_fields(self):
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "bachelors",
            "target_study_level": "master",
            "religion": "private",
        }
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/match", json=profile)

        self.assertEqual(response.status_code, 422)
        self.assertIn("Unsupported profile fields", response.json()["detail"])

    async def test_failed_scholarship_response_is_not_cached(self):
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "_live_results", new=AsyncMock(return_value=[])):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get("/api/scholarships/999")

        self.assertEqual(response.status_code, 404)
        self.assertIsNone(response.headers.get("cache-control"))


if __name__ == "__main__":
    unittest.main()
