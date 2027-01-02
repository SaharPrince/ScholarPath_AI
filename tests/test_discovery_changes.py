"""Regression tests for source-backed scholarship change intelligence."""
import json
import tempfile
import unittest
from pathlib import Path

from app.discovery_changes import build_change_history, load_change_history, write_change_history


def record(**overrides):
    value = {
        "id": 1,
        "title": "Merit Scholarship",
        "provider_name": "Official University",
        "source_name": "Official University",
        "source_url": "https://university.example/scholarships/merit",
        "application_url": "https://university.example/apply",
        "deadline_date": "2027-03-31",
        "deadline_text": "Apply by 31 March 2027",
        "application_schedule_text": "",
        "funding_summary": "EUR 500 per month",
        "criteria": [{
            "criterion_type": "study_level", "criterion_label": "Study level",
            "requirement_text": "Applicants must be enrolled in a Master's programme.",
            "is_mandatory": True, "evidence_url": "https://university.example/scholarships/merit",
        }],
    }
    value.update(overrides)
    return value


class ScholarshipChangeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.report = {"partial": False, "scan_completed_at": "2027-01-02T08:00:00Z"}
        self.empty_history = {"schema_version": 1, "updated_at": None, "events": []}

    def build(self, previous, current, *, partial=False, history=None):
        return build_change_history(
            previous, current, dict(self.report, partial=partial),
            history or self.empty_history, previous_snapshot_available=True,
        )

    def test_new_listing_is_only_called_newly_detected(self):
        events = self.build([], [record()])["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["field"], "listing")
        self.assertEqual(events[0]["change_type"], "newly_detected")
        self.assertNotIn("discontinued", json.dumps(events).casefold())

    def test_initial_snapshot_does_not_emit_every_record_as_new(self):
        result = build_change_history([], [record()], self.report, self.empty_history,
                                     previous_snapshot_available=False)
        self.assertEqual(result["events"], [])

    def test_matches_temporary_ids_by_canonical_official_url(self):
        old = record(id=11, source_url="https://www.university.example/scholarships/merit/?utm_source=old")
        new = record(id=999, source_url="https://university.example/scholarships/merit",
                     deadline_text="Apply by 30 April 2027")
        events = self.build([old], [new])["events"]
        self.assertEqual([event["field"] for event in events], ["deadline"])

    def test_unique_provider_title_fallback_matches_changed_url(self):
        old = record(source_url="https://university.example/old-path")
        new = record(source_url="https://university.example/new-path", funding_summary="EUR 600 per month")
        events = self.build([old], [new])["events"]
        self.assertEqual([event["field"] for event in events], ["funding"])

    def test_detects_deadline_funding_and_application_link_changes(self):
        old = record()
        new = record(deadline_date="2027-04-30", deadline_text="Apply by 30 April 2027",
                     funding_summary="EUR 600 per month", application_url="https://university.example/new-apply")
        fields = {event["field"] for event in self.build([old], [new])["events"]}
        self.assertEqual(fields, {"deadline", "funding", "application_url"})

    def test_added_eligibility_requirement_is_explained(self):
        old = record()
        new = record(criteria=old["criteria"] + [{
            "criterion_type": "nationality", "criterion_label": "Nationality",
            "requirement_text": "Applicants must hold Pakistani nationality.",
            "is_mandatory": True, "evidence_url": "https://university.example/eligibility",
        }])
        event = next(item for item in self.build([old], [new])["events"] if item["field"] == "eligibility")
        self.assertIn("Pakistani nationality", " ".join(event["current_value"]))
        self.assertEqual(event["priority"], "high")

    def test_mandatory_flag_change_is_detected(self):
        old = record()
        new = record(criteria=[dict(old["criteria"][0], is_mandatory=False)])
        event = next(item for item in self.build([old], [new])["events"] if item["field"] == "eligibility")
        self.assertIn("Mandatory", event["previous_value"][0])
        self.assertIn("Not marked mandatory", event["current_value"][0])

    def test_partial_scan_does_not_call_unseen_items_new_or_discontinued(self):
        old = [record(), record(id=2, title="Other", source_url="https://university.example/other")]
        new = [record(id=77, deadline_text="New deadline")]
        events = self.build(old, new, partial=True)["events"]
        self.assertEqual([event["field"] for event in events], ["deadline"])
        self.assertNotIn("discontinued", json.dumps(events).casefold())

    def test_missing_record_never_creates_cancellation(self):
        self.assertEqual(self.build([record()], [])["events"], [])

    def test_retry_does_not_duplicate_transition_within_48_hours(self):
        old, new = record(), record(deadline_text="Apply by 30 April 2027")
        first = self.build([old], [new])
        second = build_change_history(
            [old], [new], {"partial": False, "scan_completed_at": "2027-01-02T10:00:00Z"},
            first, previous_snapshot_available=True,
        )
        self.assertEqual(len(first["events"]), 1)
        self.assertEqual(len(second["events"]), 1)

    def test_transition_can_reappear_after_48_hours(self):
        old, new = record(), record(deadline_text="Apply by 30 April 2027")
        first = self.build([old], [new])
        later = build_change_history(
            [old], [new], {"partial": False, "scan_completed_at": "2027-01-06T10:00:00Z"},
            first, previous_snapshot_available=True,
        )
        self.assertEqual(len(later["events"]), 2)

    def test_round_trip_and_invalid_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changes.json"
            history = self.build([record()], [record(deadline_text="Apply by 30 April 2027")])
            write_change_history(path, history)
            self.assertEqual(load_change_history(path)["events"], history["events"])
            path.write_text('{"schema_version": true, "events": []}', encoding="utf-8")
            self.assertEqual(load_change_history(path)["events"], [])


if __name__ == "__main__":
    unittest.main()
