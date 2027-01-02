import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from app import main as api


class VerificationWorkbenchRouteTests(unittest.TestCase):
    def test_workbench_is_served_as_a_read_only_page(self):
        response = TestClient(api.app).get("/verification-workbench")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Verification Workbench", response.text)
        self.assertIn("Download review JSON", response.text)
        self.assertFalse(hasattr(api, "submit_verification_review"))


class DiscoveryStatusQualityTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_status_includes_data_quality_metrics(self):
        rows = [{
            "title": "Example", "funding_summary": "EUR 500",
            "deadline_text": "31 March 2027", "applicant_category": "student",
            "criteria": [{"evidence_url": "https://provider.example.org/criteria"}],
            "status": "unverified",
        }]
        with patch("app.main._live_results", new=AsyncMock(return_value=rows)):
            with patch.object(api, "_discovery_cache_report", {"pages_attempted": 1, "pages_succeeded": 1}):
                result = await api.discovery_status()
        self.assertEqual(result["data_quality"]["record_count"], 1)
        self.assertEqual(result["data_quality"]["funding"]["count"], 1)


if __name__ == "__main__":
    unittest.main()
