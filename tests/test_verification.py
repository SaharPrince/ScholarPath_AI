import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import manage_verification_reviews as review_cli
from app.verification import (
    REQUIRED_REVIEW_CHECKS,
    apply_verification_reviews,
    build_review_queue,
    build_review_template,
    empty_review_ledger,
    load_review_ledger,
    scholarship_fingerprint,
    validate_review_entry,
)


class VerificationReviewTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        self.record = {
            "id": 101,
            "title": "Example Research Scholarship",
            "provider_name": "Example Foundation",
            "country": "Germany",
            "study_destination": "Germany",
            "funding_summary": "EUR 900 per month for 12 months.",
            "application_url": "https://apply.example.org/scholarship",
            "deadline_text": "Applications close on 31 March 2027.",
            "deadline_date": "2027-03-31",
            "application_status": "upcoming",
            "applicant_category": "student",
            "source_name": "Example Foundation",
            "source_url": "https://foundation.example.org/scholarship",
            "description": "A research scholarship at a German university.",
            "criteria": [{
                "id": 1,
                "criterion_type": "eligibility",
                "criterion_label": "Study level",
                "requirement_text": "Master's applicants are eligible.",
                "is_mandatory": True,
                "evidence_url": "https://foundation.example.org/eligibility",
            }],
            "evidence": [{
                "field_name": "funding_summary",
                "evidence_text": "EUR 900 per month for 12 months.",
                "evidence_url": "https://foundation.example.org/scholarship",
            }],
            "last_checked_at": "2027-01-01T10:00:00+00:00",
            "status": "unverified",
        }

    def valid_review(self):
        review = build_review_template(
            self.record,
            reviewer="ScholarPath Reviewer",
            now=self.now,
        )
        review["decision"] = "verified"
        for check_id, _label in REQUIRED_REVIEW_CHECKS:
            review["checks"][check_id] = {
                "outcome": "confirmed",
                "notes": "",
                "evidence": [{
                    "source_url": "https://foundation.example.org/scholarship",
                    "excerpt": (
                        "The official provider confirms the "
                        + check_id.replace("_", " ")
                        + " for this specific scholarship."
                    ),
                    "checked_at": "2027-01-01T11:30:00+00:00",
                }],
            }
        return review

    def test_cli_template_writes_an_unapproved_blank_review_file(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "review.json"
            ledger = Path(directory) / "ledger.json"
            with patch.object(
                sys,
                "argv",
                [
                    "manage_verification_reviews.py",
                    "--ledger", str(ledger),
                    "template", str(self.record["id"]),
                    "--reviewer", "ScholarPath Reviewer",
                    "--output", str(output),
                ],
            ), patch.object(review_cli, "_load_record", return_value=self.record):
                self.assertEqual(review_cli.main(), 0)
            template = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(template["decision"], "")
            self.assertEqual(template["reviewer"], "ScholarPath Reviewer")
            self.assertEqual(len(template["checks"]), len(REQUIRED_REVIEW_CHECKS))

    def test_no_ledger_keeps_records_unverified_and_pending(self):
        rows = apply_verification_reviews([self.record], empty_review_ledger(), now=self.now)
        self.assertEqual(rows[0]["status"], "unverified")
        self.assertEqual(rows[0]["review_status"], "pending")

    def test_complete_current_human_review_is_the_only_promotion_path(self):
        review = self.valid_review()
        self.assertEqual(validate_review_entry(self.record, review, now=self.now), [])
        rows = apply_verification_reviews(
            [self.record],
            {"schema_version": 1, "reviews": [review]},
            now=self.now,
        )
        self.assertEqual(rows[0]["status"], "verified")
        self.assertEqual(rows[0]["review_status"], "verified")
        self.assertEqual(rows[0]["reviewed_at"], review["reviewed_at"])

    def test_extracted_verified_flag_without_ledger_is_downgraded(self):
        record = {**self.record, "status": "verified"}
        rows = apply_verification_reviews([record], empty_review_ledger(), now=self.now)
        self.assertEqual(rows[0]["status"], "unverified")
        self.assertEqual(rows[0]["review_status"], "pending")

    def test_changed_deadline_or_eligibility_invalidates_previous_review(self):
        review = self.valid_review()
        changed = {**self.record, "deadline_date": "2027-04-30"}
        rows = apply_verification_reviews(
            [changed],
            {"schema_version": 1, "reviews": [review]},
            now=self.now,
        )
        self.assertEqual(rows[0]["status"], "unverified")
        self.assertEqual(rows[0]["review_status"], "needs_recheck")
        self.assertIn("source_record_changed", rows[0]["review_issues"])

    def test_application_schedule_changes_invalidate_a_previous_review(self):
        review = self.valid_review()
        changed = {
            **self.record,
            "application_schedule_text": "Next call opens on 15 March 2027.",
        }
        rows = apply_verification_reviews(
            [changed],
            {"schema_version": 1, "reviews": [review]},
            now=self.now,
        )
        self.assertEqual(rows[0]["review_status"], "needs_recheck")
        self.assertIn("source_record_changed", rows[0]["review_issues"])

    def test_expired_review_is_downgraded(self):
    def test_expired_review_is_downgraded(self):
        review = self.valid_review()
        review["reviewed_at"] = (self.now - timedelta(days=31)).isoformat()
        for check in review["checks"].values():
            check["evidence"][0]["checked_at"] = (
                self.now - timedelta(days=31)
            ).isoformat()
        rows = apply_verification_reviews(
            [self.record],
            {"schema_version": 1, "reviews": [review]},
            now=self.now,
        )
        self.assertEqual(rows[0]["status"], "unverified")
        self.assertEqual(rows[0]["review_status"], "needs_recheck")
        self.assertIn("review_expired", rows[0]["review_issues"])

    def test_evidence_url_not_attached_to_record_is_rejected(self):
        review = self.valid_review()
        review["checks"]["funding"]["evidence"][0]["source_url"] = (
            "https://unrelated.example.com/funding"
        )
        errors = validate_review_entry(self.record, review, now=self.now)
        self.assertIn("unapproved_evidence_url:funding", errors)

    def test_verified_review_requires_core_identity_and_eligibility_confirmation(self):
        review = self.valid_review()
        review["checks"]["eligibility"]["outcome"] = "not_published"
        review["checks"]["eligibility"]["notes"] = (
            "The official page does not publish the current eligibility details."
        )
        errors = validate_review_entry(self.record, review, now=self.now)
        self.assertIn("confirmation_required:eligibility", errors)

    def test_not_published_requires_explanation(self):
        review = self.valid_review()
        review["checks"]["funding"]["outcome"] = "not_published"
        review["checks"]["funding"]["notes"] = ""
        errors = validate_review_entry(self.record, review, now=self.now)
        self.assertIn("explanation_required:funding", errors)

    def test_rejected_decision_requires_reason_and_evidence(self):
        review = self.valid_review()
        review["decision"] = "rejected"
        review["decision_reason"] = ""
        errors = validate_review_entry(self.record, review, now=self.now)
        self.assertIn("decision_reason_required", errors)

    def test_malformed_ledger_disables_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "verification_reviews.json"
            path.write_text('{"schema_version": 99, "reviews": []}', encoding="utf-8")
            ledger, error = load_review_ledger(path)
        self.assertEqual(ledger, empty_review_ledger())
        self.assertEqual(error, "review_ledger_invalid_schema")
        rows = apply_verification_reviews([self.record], ledger, now=self.now)
        self.assertEqual(rows[0]["status"], "unverified")

    def test_review_queue_exposes_actionable_checks_and_fingerprint(self):
        payload = build_review_queue([self.record], empty_review_ledger(), now=self.now)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["counts"]["pending"], 1)
        self.assertEqual(payload["items"][0]["review_status"], "pending")
        self.assertEqual(
            len(payload["items"][0]["checks"]),
            len(REQUIRED_REVIEW_CHECKS),
        )
        self.assertEqual(
            payload["items"][0]["snapshot_fingerprint"],
            scholarship_fingerprint(self.record),
        )

    def test_not_published_can_be_verified_when_core_facts_are_confirmed(self):
        review = self.valid_review()
        review["checks"]["funding"]["outcome"] = "not_published"
        review["checks"]["funding"]["notes"] = (
            "The provider page does not publish a monetary amount for this award."
        )
        self.assertEqual(validate_review_entry(self.record, review, now=self.now), [])


if __name__ == "__main__":
    unittest.main()
