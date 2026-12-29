import asyncio
import unittest

import httpx
from unittest.mock import AsyncMock, patch
from time import monotonic

from app import main


class LiveDiscoveryCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    async def asyncTearDown(self):
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    async def test_recent_scan_is_reused_and_returned_as_a_copy(self):
        rows = [{"id": 1, "title": "Example scholarship", "criteria": []}]
        with patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=rows)) as discover:
            first = await main._live_results()
            first[0]["title"] = "Changed by caller"
            second = await main._live_results()

        self.assertEqual(discover.await_count, 1)
        self.assertEqual(second[0]["title"], "Example scholarship")
        self.assertIsNot(first, second)

    async def test_concurrent_requests_share_one_provider_scan(self):
        rows = [{"id": 2, "title": "Concurrent scholarship"}]

        async def slow_scan():
            await asyncio.sleep(0.01)
            return rows

        with patch.object(main, "discover_live_scholarships", new=AsyncMock(side_effect=slow_scan)) as discover:
            first, second, third = await asyncio.gather(
                main._live_results(),
                main._live_results(),
                main._live_results(),
            )

        self.assertEqual(discover.await_count, 1)
        self.assertEqual(first, second)
        self.assertEqual(second, third)

    async def test_expired_cache_triggers_a_fresh_scan(self):
        rows = [{"id": 3, "title": "Fresh scholarship"}]
        with patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=rows)) as discover:
            await main._live_results()
            main._discovery_cache_expires_at = 0.0
            await main._live_results()

        self.assertEqual(discover.await_count, 2)


    async def test_partial_empty_refresh_preserves_last_good_cache_as_stale(self):
        main._discovery_cache_rows = [{
            "id": 9,
            "title": "Last-good scholarship",
            "application_status": "open",
            "criteria": [],
        }]
        main._discovery_cache_report = {"status": "complete", "partial": False}
        main._discovery_cache_success_at = monotonic()
        main._discovery_cache_expires_at = 0.0

        partial_report = {
            "status": "partial",
            "partial": True,
            "total_sources": 10,
            "completed_sources": 2,
            "failed_sources": ["Provider A"],
            "timed_out_sources": ["Provider B"],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 4,
            "pages_succeeded": 2,
            "pages_unavailable": 2,
            "pages_cancelled": 0,
        }
        with (
            patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=[])),
            patch.object(main, "get_last_discovery_report", return_value=partial_report),
        ):
            rows = await main._live_results()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Last-good scholarship")
        self.assertEqual(rows[0]["application_status"], "unknown")
        self.assertTrue(rows[0]["is_stale"])
        self.assertEqual(main._discovery_cache_rows[0]["title"], "Last-good scholarship")
        self.assertEqual(main._discovery_cache_report["status"], "stale")
        self.assertTrue(main._discovery_cache_report["partial"])

    async def test_partial_empty_scan_without_last_good_data_is_not_cached_as_success(self):
        partial_report = {
            "status": "partial",
            "partial": True,
            "total_sources": 10,
            "completed_sources": 0,
            "failed_sources": ["All providers"],
            "timed_out_sources": [],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 3,
            "pages_succeeded": 0,
            "pages_unavailable": 3,
            "pages_cancelled": 0,
        }
        with (
            patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=[])) as discover,
            patch.object(main, "get_last_discovery_report", return_value=partial_report),
        ):
            self.assertEqual(await main._live_results(), [])
            self.assertEqual(await main._live_results(), [])

        self.assertEqual(discover.await_count, 1)
        self.assertIsNone(main._discovery_cache_rows)
        self.assertEqual(main._discovery_cache_success_at, 0.0)
        self.assertGreater(main._discovery_cache_empty_retry_until, 0.0)
        self.assertEqual(main._discovery_cache_report["status"], "partial_empty")

    async def test_complete_empty_scan_is_a_valid_cacheable_result(self):
        complete_report = {
            "status": "complete",
            "partial": False,
            "total_sources": 10,
            "completed_sources": 10,
            "failed_sources": [],
            "timed_out_sources": [],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 10,
            "pages_succeeded": 10,
            "pages_unavailable": 0,
            "pages_cancelled": 0,
        }
        with (
            patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=[])) as discover,
            patch.object(main, "get_last_discovery_report", return_value=complete_report),
        ):
            self.assertEqual(await main._live_results(), [])
            self.assertEqual(await main._live_results(), [])

        self.assertEqual(discover.await_count, 1)
        self.assertEqual(main._discovery_cache_rows, [])
        self.assertGreater(main._discovery_cache_success_at, 0.0)
        self.assertEqual(main._discovery_cache_report["status"], "complete")

    async def test_discovery_status_exposes_partial_coverage_metadata(self):
        main._discovery_cache_report = {
            "status": "partial",
            "partial": True,
            "total_sources": 10,
            "completed_sources": 7,
            "timed_out_sources": ["Slow provider"],
            "failed_sources": [],
            "sources_with_unavailable_pages": ["Blocked provider"],
            "pages_attempted": 12,
            "pages_succeeded": 9,
            "pages_unavailable": 2,
            "pages_cancelled": 1,
        }
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(main, "_live_results", new=AsyncMock(return_value=[])):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.get("/api/discovery-status")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["partial"])
        self.assertEqual(response.json()["timed_out_sources"], ["Slow provider"])


if __name__ == "__main__":
    unittest.main()
