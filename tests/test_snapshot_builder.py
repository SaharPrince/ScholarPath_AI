"""Regression tests for safe publication of discovery snapshots."""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.build_discovery_snapshot import _rejection_reason


class SnapshotPublicationGuardTests(unittest.TestCase):
    def test_low_coverage_partial_scan_cannot_replace_complete_snapshot(self):
        previous_records = [{} for _ in range(32)]
        current_records = [{} for _ in range(31)]
        previous_report = {
            "status": "complete",
            "partial": False,
            "pages_attempted": 110,
            "pages_succeeded": 110,
        }
        current_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 110,
            "pages_succeeded": 90,
        }

        with patch(
            "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
            return_value=(previous_records, previous_report),
        ):
            reason = _rejection_reason(
                current_records, current_report, Path("snapshot.json")
            )

        self.assertIsNotNone(reason)
        self.assertIn("complete snapshot", reason)
        self.assertIn("81.8%", reason)

    def test_high_coverage_partial_with_more_records_can_replace_complete_snapshot(self):
        previous_records = [{} for _ in range(32)]
        current_records = [{} for _ in range(34)]
        previous_report = {
            "status": "complete",
            "partial": False,
            "pages_attempted": 110,
            "pages_succeeded": 110,
        }
        current_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 109,
            "pages_succeeded": 106,
        }

        with patch(
            "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
            return_value=(previous_records, previous_report),
        ):
            reason = _rejection_reason(
                current_records, current_report, Path("snapshot.json")
            )

        self.assertIsNone(reason)

    def test_weaker_partial_scan_cannot_replace_better_partial_snapshot(self):
        previous_records = [{} for _ in range(34)]
        current_records = [{} for _ in range(31)]
        previous_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 109,
            "pages_succeeded": 106,
        }
        current_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 110,
            "pages_succeeded": 90,
        }

        with patch(
            "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
            return_value=(previous_records, previous_report),
        ):
            reason = _rejection_reason(
                current_records, current_report, Path("snapshot.json")
            )

        self.assertIsNotNone(reason)
        self.assertIn("weaker partial scan", reason)

    def test_high_coverage_partial_scan_can_remove_records_from_removed_sources(self):
        previous_records = (
            [{"source_name": "Retired Würzburg source"}]
            + [{"source_name": "Current source"} for _ in range(32)]
        )
        current_records = [{"source_name": "Current source"} for _ in range(32)]
        previous_report = {
            "status": "complete",
            "partial": False,
            "pages_attempted": 100,
            "pages_succeeded": 100,
        }
        current_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 100,
            "pages_succeeded": 98,
        }

        with (
            patch(
                "scripts.build_discovery_snapshot.GERMANY_SOURCES",
                [{"name": "Current source"}],
            ),
            patch(
                "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
                return_value=(previous_records, previous_report),
            ),
        ):
            reason = _rejection_reason(
                current_records, current_report, Path("snapshot.json")
            )

        self.assertIsNone(reason)

    def test_partial_scan_still_rejects_unexplained_record_loss(self):
        previous_records = [{"source_name": "Current source"} for _ in range(34)]
        current_records = [{"source_name": "Current source"} for _ in range(32)]
        previous_report = {
            "status": "complete",
            "partial": False,
            "pages_attempted": 100,
            "pages_succeeded": 100,
        }
        current_report = {
            "status": "partial",
            "partial": True,
            "pages_attempted": 100,
            "pages_succeeded": 98,
        }

        with (
            patch(
                "scripts.build_discovery_snapshot.GERMANY_SOURCES",
                [{"name": "Current source"}],
            ),
            patch(
                "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
                return_value=(previous_records, previous_report),
            ),
        ):
            reason = _rejection_reason(
                current_records, current_report, Path("snapshot.json")
            )

        self.assertIsNotNone(reason)
        self.assertIn("complete snapshot", reason)

    def test_complete_scan_can_replace_existing_complete_snapshot(self):
        with patch(
            "scripts.build_discovery_snapshot.load_prebuilt_discovery_snapshot",
            return_value=([{} for _ in range(32)], {
                "status": "complete",
                "partial": False,
                "pages_attempted": 100,
                "pages_succeeded": 100,
            }),
        ):
            reason = _rejection_reason(
                [{} for _ in range(33)],
                {
                    "status": "complete",
                    "partial": False,
                    "pages_attempted": 100,
                    "pages_succeeded": 100,
                },
                Path("snapshot.json"),
            )

        self.assertIsNone(reason)


if __name__ == "__main__":
    unittest.main()
