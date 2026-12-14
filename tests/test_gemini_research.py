"""Offline tests for Gemini's optional research-only integration."""
from __future__ import annotations

import json
import unittest

from app.gemini_research import (
    GeminiResearchError,
    render_research_report_html,
    research_with_gemini,
)


OFFICIAL_URL = "https://www.example-university.de/scholarships/international"
PAYLOAD = {
    "research_summary": "A named programme was found; its current intake needs checking.",
    "candidates": [
        {
            "programme_name": "International Student Support Scholarship",
            "provider_name": "Example University",
            "official_programme_url": OFFICIAL_URL,
            "application_url": "",
            "study_levels": ["Master's"],
            "applicant_scope": "International students enrolled at the university.",
            "facts": [
                {
                    "fact_type": "eligibility",
                    "statement": "Applicants must be enrolled at Example University.",
                    "source_url": OFFICIAL_URL,
                    "supporting_excerpt": "Applicants must be enrolled at Example University.",
                }
            ],
            "unresolved_questions": ["The next application deadline is not confirmed."],
        }
    ],
    "research_gaps": ["The current application cycle could not be confirmed."],
}


class FakeInteractions:
    def __init__(self, grounded=None, structured=None):
        self.grounded = grounded or {
            "output_text": "An individual programme exists. See its official page.",
            "steps": [
                {
                    "type": "google_search_call",
                    "arguments": {"queries": ["Example University scholarship international students"]},
                },
                {
                    "type": "google_search_result",
                    "result": [{"search_suggestions": "<div>Google Search Suggestions</div>"}],
                },
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "text",
                            "text": "An individual programme exists.",
                            "annotations": [
                                {
                                    "type": "url_citation",
                                    "url": OFFICIAL_URL,
                                    "title": "Example University",
                                    "start_index": 0,
                                    "end_index": 31,
                                }
                            ],
                        }
                    ],
                },
            ],
        }
        self.structured = structured or {"output_text": json.dumps(PAYLOAD)}
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.grounded if len(self.calls) == 1 else self.structured


class FakeClient:
    def __init__(self, grounded=None, structured=None):
        self.interactions = FakeInteractions(grounded, structured)
        self.closed = False

    def close(self):
        self.closed = True


class GeminiResearchTests(unittest.TestCase):
    def test_uses_search_then_separate_json_structuring_and_marks_leads_unverified(self):
        client = FakeClient()
        report = research_with_gemini(
            "Research official university scholarships for Pakistani applicants.",
            model="gemini-test-model",
            client=client,
        )

        self.assertEqual(len(client.interactions.calls), 2)
        self.assertEqual(
            client.interactions.calls[0]["tools"],
            [{"type": "google_search"}],
        )
        self.assertNotIn("tools", client.interactions.calls[1])
        self.assertEqual(
            client.interactions.calls[1]["response_format"]["mime_type"],
            "application/json",
        )
        self.assertEqual(report["research_status"], "candidate_research_only")
        self.assertFalse(report["automatic_catalogue_import"])
        self.assertTrue(report["candidates"][0]["manual_review_required"])
        self.assertTrue(report["candidates"][0]["programme_url_matches_grounding"])
        self.assertTrue(report["candidates"][0]["facts"][0]["source_url_matches_grounding"])
        self.assertIn(
            "<div>Google Search Suggestions</div>",
            report["google_search_suggestions_html"],
        )
        self.assertEqual(
            report["google_search_queries"],
            ["Example University scholarship international students"],
        )
        self.assertFalse(client.closed, "Injected clients remain owned by the caller.")

    def test_rejects_research_without_google_url_citations(self):
        client = FakeClient(grounded={
            "output_text": "A possible scholarship was mentioned.",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "No citations"}]}],
        })
        with self.assertRaisesRegex(GeminiResearchError, "no URL citations"):
            research_with_gemini("Research scholarships.", client=client)
        self.assertEqual(len(client.interactions.calls), 1)

    def test_fact_url_not_returned_by_search_is_explicitly_flagged(self):
        payload = json.loads(json.dumps(PAYLOAD))
        payload["candidates"][0]["facts"][0]["source_url"] = (
            "https://unrelated.example/fabricated-fact"
        )
        client = FakeClient(structured={"output_text": json.dumps(payload)})
        report = research_with_gemini("Research scholarships.", client=client)
        self.assertFalse(
            report["candidates"][0]["facts"][0]["source_url_matches_grounding"]
        )

    def test_rejects_malformed_json_output(self):
        client = FakeClient(structured={"output_text": "not json"})
        with self.assertRaisesRegex(GeminiResearchError, "schema validation"):
            research_with_gemini("Research scholarships.", client=client)

    def test_rejects_empty_query(self):
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            research_with_gemini("   ", client=FakeClient())

    def test_source_excerpt_and_paraphrase_are_bounded_per_url(self):
        payload = json.loads(json.dumps(PAYLOAD))
        first = payload["candidates"][0]["facts"][0]
        first["supporting_excerpt"] = " ".join(f"quote{i}" for i in range(20))
        second = json.loads(json.dumps(first))
        second["supporting_excerpt"] = " ".join(f"next{i}" for i in range(20))
        second["statement"] = " ".join(f"claim{i}" for i in range(205))
        payload["candidates"][0]["facts"].append(second)

        client = FakeClient(structured={"output_text": json.dumps(payload)})
        report = research_with_gemini("Research scholarships.", client=client)
        facts = report["candidates"][0]["facts"]
        self.assertEqual(
            sum(len(fact["supporting_excerpt"].split()) for fact in facts),
            25,
        )
        self.assertEqual(
            sum(len(fact["statement"].split()) for fact in facts),
            200,
        )
        self.assertTrue(facts[1]["excerpt_truncated_for_source_limit"])
        self.assertTrue(facts[1]["statement_truncated_for_source_limit"])


    def test_html_report_renders_search_suggestions_and_citations(self):
        report = research_with_gemini("Research scholarships.", client=FakeClient())
        page = render_research_report_html(report)
        self.assertIn("<div>Google Search Suggestions</div>", page)
        self.assertIn('href="https://www.example-university.de/scholarships/international"', page)
        self.assertIn("[1]</a>", page)
        self.assertIn("Research leads only", page)


if __name__ == "__main__":
    unittest.main()
