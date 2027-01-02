import unittest
from datetime import datetime, timezone

from app.data_quality import audit_discovery_snapshot, summarize_catalogue_quality


class DiscoverySnapshotQualityTests(unittest.TestCase):
    def fixture(self):
        records = []
        for index in range(20):
            source = f"https://provider{index}.example.org/scholarship"
            records.append({
                "id": index + 1, "title": f"Scholarship {index + 1}",
                "provider_name": f"Provider {index + 1}", "source_name": f"Provider {index + 1}",
                "source_url": source, "last_checked_at": "2027-01-02T06:00:00+00:00",
                "criteria": [{"requirement_text": "Applicants must meet the published academic requirements.", "evidence_url": source}],
                "evidence": [{"field_name": "eligibility", "evidence_text": "Applicants must meet the published academic requirements.", "evidence_url": source}],
                "funding_summary": "EUR 500 per month" if index < 12 else None,
                "deadline_text": "Applications close on 30 June 2027." if index < 9 else None,
                "application_schedule_text": None,
                "application_url": "https://apply.example.org/form" if index == 0 else None,
                "applicant_category": "student" if index < 5 else "unknown",
                "status": "unverified",
            })
        return {
            "schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
            "report": {
                "partial": False, "status": "complete", "total_sources": 20, "completed_sources": 20,
                "pages_attempted": 100, "pages_succeeded": 100,
                "pages_cancelled": 0, "failed_sources": [], "timed_out_sources": [],
                "sources_with_unavailable_pages": [], "blocked_sources": [],
                "rate_limited_sources": [], "source_issues": [],
            },
            "scholarships": records,
        }

    def test_complete_snapshot_passes_with_transparent_coverage_metrics(self):
        errors, quality = audit_discovery_snapshot(self.fixture())
        self.assertEqual(errors, [])
        self.assertEqual(quality["record_count"], 20)
        self.assertEqual(quality["funding"]["percentage"], 60.0)
        self.assertEqual(quality["deadline_or_schedule"]["percentage"], 45.0)
        self.assertEqual(quality["identified_applicant_group"]["percentage"], 25.0)

    def test_partial_or_incomplete_source_scan_is_rejected(self):
        payload = self.fixture()
        payload["report"]["partial"] = True
        payload["report"]["status"] = "partial"
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("snapshot_scan_must_be_complete", errors)

    def test_missing_criterion_evidence_is_rejected(self):
        payload = self.fixture()
        payload["scholarships"][0]["criteria"][0]["evidence_url"] = None
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("scholarships[0]_criteria_0_missing_official_evidence", errors)

    def test_private_or_non_https_source_is_rejected(self):
        payload = self.fixture()
        payload["scholarships"][0]["source_url"] = "http://127.0.0.1/admin"
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("scholarships[0]_invalid_official_source_url", errors)

    def test_https_ip_literal_source_is_rejected(self):
        payload = self.fixture()
        payload["scholarships"][0]["source_url"] = "https://127.0.0.1/admin"
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("scholarships[0]_invalid_official_source_url", errors)

    def test_duplicate_opportunity_source_is_rejected(self):
        payload = self.fixture()
        payload["scholarships"][1]["source_url"] = payload["scholarships"][0]["source_url"]
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("duplicate_scholarship_source_url", errors)

    def test_distinct_programme_anchors_on_one_provider_page_are_not_duplicates(self):
        payload = self.fixture()
        base = payload["scholarships"][0]["source_url"]
        payload["scholarships"][0]["source_url"] = base + "#programme-a"
        payload["scholarships"][1]["source_url"] = base + "#programme-b"
        errors, _ = audit_discovery_snapshot(payload)
        self.assertNotIn("duplicate_scholarship_source_url", errors)

    def test_exact_same_provider_page_and_anchor_is_still_a_duplicate(self):
        payload = self.fixture()
        base = payload["scholarships"][0]["source_url"] + "#programme-a"
        payload["scholarships"][0]["source_url"] = base
        payload["scholarships"][1]["source_url"] = base
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("duplicate_scholarship_source_url", errors)

    def test_optional_field_coverage_floors_prevent_severe_quality_regressions(self):
        payload = self.fixture()
        for row in payload["scholarships"]:
            row["funding_summary"] = None
        errors, _ = audit_discovery_snapshot(payload)
        self.assertIn("funding_coverage_below_55_percent", errors)

    def test_summary_does_not_count_placeholder_as_published_information(self):
        quality = summarize_catalogue_quality([{
            "funding_summary": "Not stated by the provider", "deadline_text": "Not stated",
            "deadline_date": None, "application_schedule_text": None, "applicant_category": "unknown",
            "criteria": [], "status": "unverified",
        }])
        self.assertEqual(quality["funding"]["count"], 0)
        self.assertEqual(quality["deadline_or_schedule"]["count"], 0)
        self.assertEqual(quality["identified_applicant_group"]["count"], 0)


if __name__ == "__main__":
    unittest.main()
