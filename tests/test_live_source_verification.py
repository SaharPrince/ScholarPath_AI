import httpx
import unittest
from unittest.mock import patch

from scripts.live_source_verification import (
    _classify_source_failure,
    _is_transient_failure,
    _programme_candidate_title,
    _parse_curated_page,
    _unaccounted_core_sources,
)


class LiveSourceVerificationTests(unittest.TestCase):

    def test_curated_page_verification_uses_the_live_discovery_augmenter(self):
        url = "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students"
        source = {
            "name": "University of Regensburg – Deutschlandstipendium",
            "provider_name": "University of Regensburg",
            "official_url": url,
            "source_type": "official_programme",
        }
        parsed = object()
        with (
            patch("scripts.live_source_verification.parse_scholarship_page", return_value=None),
            patch("scripts.live_source_verification.augment_curated_programme", return_value=parsed) as augment,
        ):
            result = _parse_curated_page("<html></html>", url, source)
        self.assertIs(result, parsed)
        augment.assert_called_once_with(
            None,
            "<html></html>",
            url,
            source["name"],
            source["provider_name"],
        )

    def test_timeout_is_treated_as_transient(self):
        self.assertTrue(_is_transient_failure(httpx.ReadTimeout("provider timed out")))

    def test_server_error_is_treated_as_transient(self):
        request = httpx.Request("GET", "https://example.org/programme")
        response = httpx.Response(502, request=request)
        error = httpx.HTTPStatusError("bad gateway", request=request, response=response)
        self.assertTrue(_is_transient_failure(error))

    def test_not_found_is_not_treated_as_transient(self):
        request = httpx.Request("GET", "https://example.org/programme")
        response = httpx.Response(404, request=request)
        error = httpx.HTTPStatusError("not found", request=request, response=response)
        self.assertFalse(_is_transient_failure(error))

    def test_curated_detail_page_uses_its_official_programme_name(self):
        source = {
            "name": "University of Würzburg – Amend Medical Scholarship",
            "official_url": "https://www.med.uni-wuerzburg.de/en/service/stipendien/",
            "source_type": "official_programme",
        }
        self.assertEqual(
            _programme_candidate_title(source, source["official_url"]),
            source["name"],
        )

    def test_broad_index_does_not_get_promoted_to_a_programme_title(self):
        source = {
            "name": "University of Würzburg – Scholarships by Target Group",
            "official_url": "https://www.uni-wuerzburg.de/en/scholarships/by-target-group/",
            "source_type": "official_index",
        }
        self.assertIsNone(_programme_candidate_title(source, source["official_url"]))

    def test_explicit_programme_title_takes_precedence(self):
        url = "https://example.org/programme"
        source = {
            "name": "Official Provider Index",
            "programme_urls": (url,),
            "programme_titles": {url: "Named Individual Scholarship"},
            "source_type": "official_index",
        }
        self.assertEqual(_programme_candidate_title(source, url), "Named Individual Scholarship")

    def test_failure_classification_separates_access_controls(self):
        for status_code in (403, 429):
            with self.subTest(status_code=status_code):
                self.assertEqual(
                    _classify_source_failure(self._http_error(status_code)),
                    "access_restricted",
                )

    def test_temporary_http_failures_are_transient(self):
        for status_code in (408, 425, 500, 502, 503, 504):
            with self.subTest(status_code=status_code):
                self.assertEqual(
                    _classify_source_failure(self._http_error(status_code)),
                    "transient",
                )

    def test_network_timeout_is_classified_as_transient(self):
        self.assertEqual(
            _classify_source_failure(httpx.ConnectTimeout("connection timed out")),
            "transient",
        )

    def test_permanent_http_failures_remain_permanent(self):
        for status_code in (400, 401, 404, 410):
            with self.subTest(status_code=status_code):
                self.assertEqual(
                    _classify_source_failure(self._http_error(status_code)),
                    "permanent",
                )

    def test_transient_or_restricted_core_sources_do_not_count_as_broken_urls(self):
        missing = {
            "DAAD Pakistan – Scholarship Programmes for Pakistan",
            "DAAD Pakistan – Scholarship Database",
        }
        restricted = {"DAAD Pakistan – Scholarship Programmes for Pakistan"}
        transient = {"DAAD Pakistan – Scholarship Database"}
        self.assertEqual(
            _unaccounted_core_sources(missing, restricted, transient),
            set(),
        )
        self.assertEqual(
            _unaccounted_core_sources(missing, restricted, set()),
            {"DAAD Pakistan – Scholarship Database"},
        )

    @staticmethod
    def _http_error(status_code):
        request = httpx.Request("GET", "https://provider.example/scholarships")
        response = httpx.Response(status_code, request=request)
        return httpx.HTTPStatusError(
            f"HTTP {status_code}",
            request=request,
            response=response,
        )


if __name__ == "__main__":
    unittest.main()
