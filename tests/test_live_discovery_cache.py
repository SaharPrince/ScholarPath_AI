"""Tests for discovery cache and prebuilt snapshot behaviour."""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from unittest.mock import AsyncMock, patch
from time import monotonic

from app import main
from app.discovery_snapshot import (
    clear_prebuilt_snapshot_cache,
    load_prebuilt_discovery_snapshot,
    write_snapshot,
)


MISSING_SNAPSHOT_PATH = Path(__file__).resolve().parent / "_missing_discovery_snapshot.json"


class LiveDiscoveryCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._original_snapshot_path = main.DISCOVERY_SNAPSHOT_PATH
        main.DISCOVERY_SNAPSHOT_PATH = MISSING_SNAPSHOT_PATH
        clear_prebuilt_snapshot_cache()
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    async def asyncTearDown(self):
        main.DISCOVERY_SNAPSHOT_PATH = self._original_snapshot_path
        clear_prebuilt_snapshot_cache()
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


class PartialSnapshotConsistencyRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._original_snapshot_path = main.DISCOVERY_SNAPSHOT_PATH
        main.DISCOVERY_SNAPSHOT_PATH = MISSING_SNAPSHOT_PATH
        clear_prebuilt_snapshot_cache()
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    async def asyncTearDown(self):
        main.DISCOVERY_SNAPSHOT_PATH = self._original_snapshot_path
        clear_prebuilt_snapshot_cache()
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    async def test_partial_non_empty_scan_preserves_last_good_snapshot_as_stale(self):
        main._discovery_cache_rows = [
            {"id": 1, "title": "Last-good one", "application_status": "open", "criteria": []},
            {"id": 2, "title": "Last-good two", "application_status": "closed", "criteria": []},
        ]
        main._discovery_cache_report = {"status": "complete", "partial": False}
        main._discovery_cache_success_at = monotonic()
        main._discovery_cache_expires_at = 0.0
        partial_report = {
            "status": "partial",
            "partial": True,
            "total_sources": 43,
            "completed_sources": 20,
            "failed_sources": [],
            "timed_out_sources": ["Slow provider"],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 20,
            "pages_succeeded": 20,
            "pages_unavailable": 0,
            "pages_cancelled": 0,
        }
        partial_rows = [{"id": 3, "title": "Partial subset", "criteria": []}]
        with (
            patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=partial_rows)),
            patch.object(main, "get_last_discovery_report", return_value=partial_report),
        ):
            rows = await main._live_results()

        self.assertEqual([row["title"] for row in rows], ["Last-good one", "Last-good two"])
        self.assertTrue(all(row["is_stale"] for row in rows))
        self.assertEqual(rows[0]["application_status"], "unknown")
        self.assertEqual(main._discovery_cache_report["status"], "stale")

    async def test_scholarships_and_match_reuse_one_cached_snapshot(self):
        rows = [{
            "id": 51,
            "title": "Shared Snapshot Scholarship",
            "provider_name": "Example Provider",
            "country": "Germany",
            "study_destination": "Germany",
            "application_status": "open",
            "status": "unverified",
            "source_name": "Example Provider",
            "source_url": "https://example.org/scholarship",
            "criteria": [{
                "id": "51-0",
                "criterion_type": "nationality",
                "criterion_label": "Nationality",
                "requirement_text": "Pakistani nationals may apply.",
                "is_mandatory": True,
                "evidence_url": "https://example.org/scholarship",
            }],
            "evidence": [],
        }]
        complete_report = {
            "status": "complete",
            "partial": False,
            "total_sources": 1,
            "completed_sources": 1,
            "failed_sources": [],
            "timed_out_sources": [],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 1,
            "pages_succeeded": 1,
            "pages_unavailable": 0,
            "pages_cancelled": 0,
        }
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
        }
        with (
            patch.object(main, "discover_live_scholarships", new=AsyncMock(return_value=rows)) as discover,
            patch.object(main, "get_last_discovery_report", return_value=complete_report),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                list_response = await client.get("/api/scholarships?status=all")
                match_response = await client.post("/api/match", json=profile)

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(match_response.status_code, 200)
        self.assertEqual(discover.await_count, 1)
        list_id = list_response.json()[0]["id"]
        self.assertEqual(match_response.json()["results"][0]["id"], list_id)

    async def test_list_and_detail_read_the_fresh_snapshot_without_scanning(self):
        main._discovery_cache_rows = [{
            "id": 77,
            "title": "Snapshot Scholarship",
            "provider_name": "Example Provider",
            "country": "Germany",
            "study_destination": "Germany",
            "application_status": "open",
            "status": "unverified",
            "source_name": "Example Provider",
            "source_url": "https://example.org/scholarship",
            "criteria": [],
            "evidence": [],
        }]
        main._discovery_cache_report = {"status": "complete", "partial": False}
        main._discovery_cache_success_at = monotonic()
        main._discovery_cache_expires_at = monotonic() + 60
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(
            main, "discover_live_scholarships",
            new=AsyncMock(side_effect=AssertionError("fresh snapshot must not rescan")),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                list_response = await client.get("/api/scholarships?status=all")
                detail_response = await client.get("/api/scholarships/77")

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(list_response.json()[0]["id"], 77)
        self.assertEqual(detail_response.json()["title"], "Snapshot Scholarship")

    async def test_match_without_a_snapshot_does_not_start_a_source_scan(self):
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
        }
        with patch.object(
            main, "discover_live_scholarships",
            new=AsyncMock(side_effect=AssertionError("/api/match must not scrape")),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post("/api/match", json=profile)

        self.assertEqual(response.status_code, 503)
        self.assertIn("scholarship list", response.json()["detail"])
        self.assertEqual(response.headers.get("cache-control"), "no-store")


class PrebuiltDiscoverySnapshotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tempdir = tempfile.TemporaryDirectory()
        self.snapshot_path = Path(self._tempdir.name) / "discovery_snapshot.json"
        self._original_snapshot_path = main.DISCOVERY_SNAPSHOT_PATH
        main.DISCOVERY_SNAPSHOT_PATH = self.snapshot_path
        clear_prebuilt_snapshot_cache()
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0

    def tearDown(self):
        main.DISCOVERY_SNAPSHOT_PATH = self._original_snapshot_path
        clear_prebuilt_snapshot_cache()
        main._discovery_cache_rows = None
        main._discovery_cache_report = {"status": "unknown", "partial": True}
        main._discovery_cache_expires_at = 0.0
        main._discovery_cache_success_at = 0.0
        main._discovery_cache_empty_retry_until = 0.0
        self._tempdir.cleanup()

    def snapshot_row(self):
        return {
            "id": 991,
            "title": "Prebuilt Snapshot Scholarship",
            "provider_name": "Example Provider",
            "country": "Germany",
            "study_destination": "Germany",
            "application_status": "open",
            "status": "unverified",
            "source_name": "Example Provider",
            "source_url": "https://example.org/scholarship",
            "criteria": [{
                "id": "991-0",
                "criterion_type": "nationality",
                "criterion_label": "Nationality",
                "requirement_text": "Pakistani nationals may apply.",
                "is_mandatory": True,
                "evidence_url": "https://example.org/scholarship",
            }],
            "evidence": [],
        }

    def write_test_snapshot(self, partial=True):
        report = {
            "status": "partial" if partial else "complete",
            "partial": partial,
            "total_sources": 34,
            "completed_sources": 34,
            "failed_sources": [],
            "timed_out_sources": ["Slow provider"] if partial else [],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 101,
            "pages_succeeded": 101,
            "pages_unavailable": 0,
            "pages_cancelled": 0,
            "scan_completed_at": datetime.now(timezone.utc).isoformat(),
        }
        write_snapshot(self.snapshot_path, [self.snapshot_row()], report)

    async def test_loader_reads_valid_prebuilt_snapshot(self):
        self.write_test_snapshot(partial=True)
        loaded = load_prebuilt_discovery_snapshot(self.snapshot_path)
        self.assertIsNotNone(loaded)
        records, report = loaded
        self.assertEqual(records[0]["title"], "Prebuilt Snapshot Scholarship")
        self.assertTrue(report["partial"])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["pages_succeeded"], 101)

    async def test_loader_returns_none_for_missing_or_invalid_snapshot(self):
        self.assertIsNone(load_prebuilt_discovery_snapshot(self.snapshot_path))
        self.snapshot_path.write_text('{"scholarships": "not-a-list", "report": {}}', encoding="utf-8")
        clear_prebuilt_snapshot_cache()
        self.assertIsNone(load_prebuilt_discovery_snapshot(self.snapshot_path))

    async def test_loader_rejects_unknown_schema_versions(self):
        self.write_test_snapshot(partial=False)
        payload = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        for version in (None, True, 0, 2, "1"):
            with self.subTest(schema_version=version):
                candidate = dict(payload)
                if version is None:
                    candidate.pop("schema_version", None)
                else:
                    candidate["schema_version"] = version
                self.snapshot_path.write_text(
                    json.dumps(candidate), encoding="utf-8"
                )
                clear_prebuilt_snapshot_cache()
                self.assertIsNone(load_prebuilt_discovery_snapshot(self.snapshot_path))

    async def test_loader_rejects_malformed_records_before_api_use(self):
        self.write_test_snapshot(partial=False)
        payload = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        invalid_records = []
        missing_id = dict(payload["scholarships"][0])
        missing_id.pop("id")
        invalid_records.append([missing_id])
        invalid_criteria = dict(payload["scholarships"][0])
        invalid_criteria["criteria"] = {"not": "a list"}
        invalid_records.append([invalid_criteria])
        invalid_requirement = dict(payload["scholarships"][0])
        invalid_requirement["criteria"] = [{"requirement_text": ""}]
        invalid_records.append([invalid_requirement])
        invalid_evidence = dict(payload["scholarships"][0])
        invalid_evidence["evidence"] = [None]
        invalid_records.append([invalid_evidence])

        for records in invalid_records:
            with self.subTest(records=records):
                candidate = dict(payload)
                candidate["scholarships"] = records
                self.snapshot_path.write_text(
                    json.dumps(candidate), encoding="utf-8"
                )
                clear_prebuilt_snapshot_cache()
                self.assertIsNone(load_prebuilt_discovery_snapshot(self.snapshot_path))


    async def test_list_detail_status_and_match_use_prebuilt_snapshot_without_live_scan(self):
        self.write_test_snapshot(partial=True)
        transport = httpx.ASGITransport(app=main.app)
        profile = {
            "nationality": "Pakistani",
            "current_education_level": "intermediate",
            "target_study_level": "bachelors",
        }
        with patch.object(
            main,
            "discover_live_scholarships",
            new=AsyncMock(side_effect=AssertionError("prebuilt snapshot must not trigger a live scan")),
        ) as discover:
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                list_response = await client.get("/api/scholarships?status=all&limit=100")
                listed_id = list_response.json()[0]["id"]
                detail_response = await client.get(f"/api/scholarships/{listed_id}")
                status_response = await client.get("/api/discovery-status")
                match_response = await client.post("/api/match", json=profile)

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(match_response.status_code, 200)
        self.assertEqual(detail_response.json()["id"], listed_id)
        self.assertEqual(detail_response.json()["title"], "Prebuilt Snapshot Scholarship")
        self.assertTrue(status_response.json()["partial"])
        self.assertEqual(status_response.json()["snapshot_source"], "prebuilt")
        self.assertEqual(match_response.json()["total"], 1)
        self.assertEqual(discover.await_count, 0)

    async def test_overdue_snapshot_api_downgrades_time_sensitive_statuses(self):
        now = datetime.now(timezone.utc)
        open_row = self.snapshot_row()
        open_row.update({"id": 1001, "title": "Open Snapshot Scholarship", "source_url": "https://example.org/open", "application_status": "open"})
        upcoming_row = self.snapshot_row()
        upcoming_row.update({"id": 1002, "title": "Upcoming Snapshot Scholarship", "source_url": "https://example.org/upcoming", "application_status": "upcoming"})
        closed_row = self.snapshot_row()
        closed_row.update({"id": 1003, "title": "Closed Snapshot Scholarship", "source_url": "https://example.org/closed", "application_status": "closed"})
        report = {
            "status": "complete",
            "partial": False,
            "total_sources": 34,
            "completed_sources": 34,
            "failed_sources": [],
            "timed_out_sources": [],
            "sources_with_unavailable_pages": [],
            "pages_attempted": 63,
            "pages_succeeded": 63,
            "pages_unavailable": 0,
            "pages_cancelled": 0,
            "scan_completed_at": (now - timedelta(hours=25)).isoformat(),
        }
        write_snapshot(self.snapshot_path, [open_row, upcoming_row, closed_row], report)
        transport = httpx.ASGITransport(app=main.app)

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/scholarships?status=all&limit=100")
            status_response = await client.get("/api/discovery-status")

        self.assertEqual(response.status_code, 200)
        status_by_title = {
            row["title"]: row["application_status"]
            for row in response.json()
        }
        self.assertEqual(
            status_by_title,
            {
                "Open Snapshot Scholarship": "unknown",
                "Upcoming Snapshot Scholarship": "unknown",
                "Closed Snapshot Scholarship": "closed",
            },
        )
        self.assertTrue(all(row["status"] == "unverified" for row in response.json()))
        self.assertTrue(all(row["is_stale"] for row in response.json()))
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(status_response.json()["status"], "stale")
        self.assertTrue(status_response.json()["snapshot_stale"])
        self.assertEqual(status_response.json()["snapshot_age_seconds"], 25 * 60 * 60)

    async def test_prebuilt_cache_ttl_does_not_make_a_fresh_snapshot_stale(self):
        self.write_test_snapshot(partial=False)
        loaded = main._load_prebuilt_snapshot_into_cache()
        self.assertIsNotNone(loaded)
        main._discovery_cache_expires_at = 0.0

        rows = main._snapshot_for_match()

        self.assertEqual(rows[0]["application_status"], "open")
        self.assertNotIn("is_stale", rows[0])
        self.assertFalse(main._discovery_cache_report["snapshot_stale"])
        self.assertEqual(main._discovery_cache_report["snapshot_source"], "prebuilt")

    async def test_prebuilt_snapshot_is_not_reloaded_while_process_cache_is_fresh(self):
        self.write_test_snapshot(partial=False)
        transport = httpx.ASGITransport(app=main.app)
        with patch.object(
            main,
            "discover_live_scholarships",
            new=AsyncMock(side_effect=AssertionError("prebuilt snapshot must not trigger a live scan")),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                first = await client.get("/api/scholarships?status=all")
                second = await client.get("/api/scholarships?status=all")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())


    async def test_fresh_snapshot_keeps_open_and_upcoming_status(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        rows = [
            {"id": 1, "application_status": "open", "status": "unverified"},
            {"id": 2, "application_status": "upcoming", "status": "unverified"},
        ]
        report = {
            "partial": True,
            "scan_completed_at": (now - timedelta(hours=12)).isoformat(),
        }

        fresh_rows, fresh_report = main._apply_snapshot_freshness(rows, report, now=now)

        self.assertEqual([row["application_status"] for row in fresh_rows], ["open", "upcoming"])
        self.assertTrue(all(row["status"] == "unverified" for row in fresh_rows))
        self.assertFalse(fresh_report["snapshot_stale"])
        self.assertEqual(fresh_report["status"], "partial")
        self.assertEqual(fresh_report["snapshot_age_seconds"], 12 * 60 * 60)

    async def test_overdue_snapshot_downgrades_open_and_upcoming_but_not_closed(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        rows = [
            {"id": 1, "application_status": "open", "status": "unverified"},
            {"id": 2, "application_status": "upcoming", "status": "unverified"},
            {"id": 3, "application_status": "closed", "status": "unverified"},
            {"id": 4, "application_status": "unknown", "status": "unverified"},
        ]
        report = {
            "partial": False,
            "scan_completed_at": (now - timedelta(hours=25)).isoformat(),
        }

        stale_rows, stale_report = main._apply_snapshot_freshness(rows, report, now=now)

        self.assertEqual(
            [row["application_status"] for row in stale_rows],
            ["unknown", "unknown", "closed", "unknown"],
        )
        self.assertTrue(all(row["is_stale"] for row in stale_rows))
        self.assertTrue(all(row["source_scan_stale"] for row in stale_rows))
        self.assertTrue(all(row["status"] == "unverified" for row in stale_rows))
        self.assertTrue(stale_report["partial"])
        self.assertTrue(stale_report["snapshot_stale"])
        self.assertEqual(stale_report["status"], "stale")
        self.assertEqual(stale_report["snapshot_stale_reason"], "snapshot_overdue")
        self.assertEqual(stale_report["snapshot_age_seconds"], 25 * 60 * 60)

    async def test_missing_or_future_snapshot_timestamp_is_stale(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        invalid_reports = (
            {"partial": False},
            {"partial": False, "scan_completed_at": (now + timedelta(minutes=5)).isoformat()},
        )
        for report in invalid_reports:
            with self.subTest(report=report):
                rows, freshness_report = main._apply_snapshot_freshness(
                    [{"id": 1, "application_status": "open", "status": "unverified"}],
                    report,
                    now=now,
                )
                self.assertEqual(rows[0]["application_status"], "unknown")
                self.assertTrue(rows[0]["is_stale"])
                self.assertTrue(freshness_report["snapshot_stale"])
                self.assertIsNone(freshness_report["snapshot_age_seconds"])

    async def test_stale_cache_preserves_absolute_snapshot_age(self):
        main._discovery_cache_rows = [
            {"id": 1, "application_status": "unknown", "is_stale": True}
        ]
        main._discovery_cache_report = {
            "partial": True,
            "status": "stale",
            "snapshot_stale": True,
            "snapshot_age_seconds": 90_000,
        }
        main._discovery_cache_success_at = monotonic()

        rows = main._stale_discovery_snapshot()

        self.assertEqual(rows[0]["application_status"], "unknown")
        self.assertEqual(main._discovery_cache_report["stale_age_seconds"], 90_000)


if __name__ == "__main__":
    unittest.main()
