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

    async def test_static_source_registry_is_cached_at_the_edge(self):
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/sources")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("cache-control"),
            "public, s-maxage=3600, stale-while-revalidate=86400",
        )

    async def test_successful_profile_matching_post_is_never_publicly_cached(self):
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
        }
        with patch.object(main, "_live_results", new=AsyncMock(return_value=[])):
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
        with patch.object(main, "_live_results", new=AsyncMock(return_value=[])):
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
