import httpx
import unittest
from unittest.mock import patch

<<<<<<< HEAD
from app.extraction import (
    DAAD_REDIRECT_HOSTS as SHARED_DAAD_REDIRECT_HOSTS,
    _is_permitted_official_origin,
)
from scripts.live_source_verification import (
    DAAD_INTERIM_MAINTENANCE_HOST,
    DAAD_REDIRECT_HOSTS,
    DAADTemporaryOutageError,
    _classify_source_failure,
    _is_permitted_evidence_host,
    _is_transient_failure,
    _programme_candidate_title,
    _parse_curated_page,
    _safe_redirect_target,
    _unaccounted_core_sources,
=======
from scripts.live_source_verification import (
    _assert_same_official_host,
    _is_transient_failure,
    _programme_candidate_title,
    _parse_curated_page,
>>>>>>> origin/feature/germany-scholarship-catalogue
)


class LiveSourceVerificationTests(unittest.TestCase):

    def test_live_and_verification_fetchers_share_the_same_daad_redirect_allowlist(self):
        # This prevents the live scanner and manual verifier from drifting to
        # different trust boundaries for cross-host redirects.
        self.assertEqual(DAAD_REDIRECT_HOSTS, SHARED_DAAD_REDIRECT_HOSTS)
        self.assertTrue(_is_permitted_official_origin(
            ("www.daad.de", 443), ("www2.daad.de", 443)
        ))
        self.assertFalse(_is_permitted_official_origin(
            ("www.daad.de", 443), ("attacker.example", 443)
        ))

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
            result = _parse_curated_page("<html></html>", url, url, source)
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

    def test_cross_domain_redirect_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "cross-domain redirect"):
            _assert_same_official_host(
                "https://uni-goettingen.de/en/516678.html",
                "https://uni-goettingen.info",
            )

    def test_www_alias_is_still_the_same_official_host(self):
        _assert_same_official_host(
            "https://uni-goettingen.de/en/516678.html",
            "https://www.uni-goettingen.de/en/516678.html",
        )

    def test_candidate_title_uses_requested_url_not_redirect_target(self):
        requested = "https://www.evstudienwerk.de/english/scholarship-for-students/"
        final = "https://www.evstudienwerk.de/english/scholarship-for-students"
        source = {
            "name": "Evangelisches Studienwerk – Scholarships",
            "programme_urls": (requested,),
            "programme_titles": {requested: "Evangelisches Studienwerk Scholarship for Students"},
            "source_type": "official_index",
        }
        self.assertEqual(
            _programme_candidate_title(source, requested),
            "Evangelisches Studienwerk Scholarship for Students",
        )
        self.assertEqual(
            _programme_candidate_title(source, final),
            "Evangelisches Studienwerk Scholarship for Students",
        )

    def test_redirected_page_uses_requested_url_for_provider_augmenter(self):
        requested = "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students"
        final = "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students/"
        source = {
            "name": "University of Regensburg – Deutschlandstipendium",
            "provider_name": "University of Regensburg",
            "official_url": requested,
            "source_type": "official_programme",
        }
        parsed = object()
        with (
            patch("scripts.live_source_verification.parse_scholarship_page", return_value=None),
            patch("scripts.live_source_verification.augment_curated_programme", return_value=parsed) as augment,
        ):
            result = _parse_curated_page("<html></html>", requested, final, source)
        self.assertIs(result, parsed)
        augment.assert_called_once_with(
            None,
            "<html></html>",
            requested,
            source["name"],
            source["provider_name"],
        )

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



class LiveSourceVerificationRedirectTests(unittest.TestCase):

    def test_documented_daad_interim_redirect_is_a_transient_outage(self):
        self.assertEqual(DAAD_INTERIM_MAINTENANCE_HOST, "www.daad-interim.de")
        self.assertNotIn(DAAD_INTERIM_MAINTENANCE_HOST, DAAD_REDIRECT_HOSTS)
        with self.assertRaises(DAADTemporaryOutageError) as caught:
            _safe_redirect_target(
                "https://www.daad.de/en/studying-in-germany/scholarships/",
                "https://www.daad-interim.de/",
                "www.daad.de",
                302,
            )
        self.assertIn("documented temporary maintenance site", str(caught.exception))
        self.assertEqual(_classify_source_failure(caught.exception), "transient")

    def test_unrelated_external_redirect_hosts_are_still_rejected(self):
        with self.assertRaisesRegex(
            ValueError, "outside the original host and DAAD allowlist"
        ):
            _safe_redirect_target(
                "https://www.daad.de/",
                "https://external.example/",
                "www.daad.de",
                302,
            )

    def test_non_daad_source_cannot_use_the_interim_redirect_exception(self):
        with self.assertRaisesRegex(
            ValueError, "outside the original host and DAAD allowlist"
        ):
            _safe_redirect_target(
                "https://provider.example/",
                "https://www.daad-interim.de/",
                "provider.example",
                302,
            )


class LiveSourceVerificationEvidenceHostTests(unittest.TestCase):

    def test_accepts_the_goettingen_www_alias_in_both_directions(self):
        self.assertTrue(_is_permitted_evidence_host(
            "https://uni-goettingen.de/en/218535.html",
            "https://www.uni-goettingen.de/de/document/guidelines.pdf",
        ))
        self.assertTrue(_is_permitted_evidence_host(
            "https://www.uni-goettingen.de/en/218535.html",
            "https://uni-goettingen.de/de/document/guidelines.pdf",
        ))

    def test_rejects_unrelated_cross_host_evidence_urls(self):
        source_url = "https://uni-goettingen.de/en/218535.html"
        for evidence_url in (
            "https://external.example/evidence.pdf",
            "https://www.uni-goettingen.de.attacker.example/evidence.pdf",
            "https://uni-goettingen.org/evidence.pdf",
        ):
            with self.subTest(evidence_url=evidence_url):
                self.assertFalse(
                    _is_permitted_evidence_host(source_url, evidence_url)
                )

    def test_still_accepts_the_exact_same_host(self):
        self.assertTrue(_is_permitted_evidence_host(
            "https://provider.example/scholarship",
            "https://provider.example/eligibility",
        ))
        self.assertFalse(_is_permitted_evidence_host("", "https://provider.example/evidence"))


if __name__ == "__main__":
    unittest.main()
