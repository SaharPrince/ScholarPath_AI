import unittest
from datetime import datetime
from dataclasses import replace

from app.extraction import ExtractedPage
from app.live_discovery import _as_record, _opportunity_id, _is_generic_source_title
from app.source_catalog import GERMANY_SOURCES


class LiveDiscoveryRecordTests(unittest.TestCase):
    def test_live_record_contains_extracted_facts_and_source_evidence(self):
        page = ExtractedPage(
            title="International Student Scholarship",
            description="Support for eligible international students.",
            provider_name="Example German Foundation",
            fields={
                "funding_summary": "Monthly stipend",
                "deadline_text": "December 15, 2027",
                "study_destination": "Germany",
                "application_url": "https://provider.example/apply",
            },
            criteria=[
                ("nationality", "Nationality", "International applicants may apply."),
            ],
            evidence=[("funding_summary", "Monthly stipend")],
            application_status="open",
            applicant_category="student",
            evidence_sources={("funding_summary", "Monthly stipend"): "https://provider.example/funding"},
            criteria_sources={
                ("nationality", "Nationality", "International applicants may apply."):
                    "https://provider.example/eligibility"
            },
        )
        source = {
            "name": "Example German Foundation",
            "country": "Germany",
            "official_url": "https://provider.example/scholarships",
            "source_type": "official_programme",
        }

        record = _as_record(page, source, "https://provider.example/scholarship")

        self.assertEqual(record["title"], "International Student Scholarship")
        self.assertEqual(record["provider_name"], "Example German Foundation")
        self.assertEqual(record["deadline_date"], "2027-12-15")
        self.assertEqual(record["application_status"], "open")
        self.assertEqual(record["criteria"][0]["evidence_url"], "https://provider.example/eligibility")
        self.assertEqual(record["evidence"][0]["evidence_url"], "https://provider.example/funding")
        self.assertEqual(record["status"], "unverified")
        self.assertIsNotNone(datetime.fromisoformat(record["last_checked_at"]))

        # When a page does not expose a provider name, retain the curated
        # official source name rather than returning an empty provider field.
        fallback_record = _as_record(replace(page, provider_name=None), source, "https://provider.example/scholarship")
        self.assertEqual(fallback_record["provider_name"], source["name"])

    def test_curated_funding_summary_replaces_conflicted_scraped_evidence(self):
        page = ExtractedPage(
            title="University of Kiel – Deutschlandstipendium",
            description="Germany Scholarship at Kiel University.",
            provider_name="University of Kiel",
            fields={"funding_summary": "€300 monthly, half from an incorrectly named foreign ministry."},
            evidence=[("funding_summary", "€300 monthly, half from an incorrectly named foreign ministry.")],
            evidence_sources={
                ("funding_summary", "€300 monthly, half from an incorrectly named foreign ministry."):
                    "https://deutschlandstipendium-cau-kiel.de/en/"
            },
        )
        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "University of Kiel – Deutschlandstipendium"
        )

        record = _as_record(
            page,
            source,
            "https://deutschlandstipendium-cau-kiel.de/en/infos-fuer-stipendiatinnen/",
        )

        self.assertEqual(
            record["funding_summary"],
            "€300 per month for 12 months, funded equally by the German Federal "
            "Ministry for Research, Technology and Space (BMFTR) and by "
            "foundations, companies, and private donors.",
        )
        funding_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "funding_summary"
        ]
        self.assertEqual(len(funding_evidence), 1)
        self.assertEqual(funding_evidence[0]["evidence_text"], record["funding_summary"])
        self.assertEqual(
            funding_evidence[0]["evidence_url"],
            "https://deutschlandstipendium-cau-kiel.de/en/",
        )

    def test_full_thws_schedule_selects_earliest_upcoming_semester_deadline(self):
        from datetime import date

        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "Technical University of Applied Sciences Würzburg-Schweinfurt"
        )
        page = ExtractedPage(
            title="DAAD STIBET I Scholarship for International Students",
            description="Scholarship funding for international students.",
            provider_name=source["provider_name"],
            fields={
                "deadline_text": (
                    "Application period in a winter semester is from 1st October "
                    "till 5th of November."
                ),
            },
            evidence=[],
            application_status="upcoming",
            applicant_category="student",
        )

        record = _as_record(
            page,
            source,
            source["official_url"],
            today=date(2027, 1, 2),
        )

        self.assertEqual(record["deadline_date"], "2027-05-30")
        deadline_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "deadline_date"
        ]
        self.assertEqual(len(deadline_evidence), 1)
        self.assertEqual(deadline_evidence[0]["evidence_text"], "2027-05-30")
        self.assertEqual(
            deadline_evidence[0]["evidence_url"],
            source["application_schedule_url"],
        )
        self.assertEqual(record["status"], "unverified")

    def test_current_kiel_application_schedule_overrides_stale_round_details(self):
        from datetime import date

        page = ExtractedPage(
            title="Germany Scholarship at Kiel University",
            description="The Germany Scholarship at CAU Kiel.",
            provider_name="Kiel University",
            fields={},
            criteria=[],
            evidence=[],
            application_status="unknown",
            applicant_category="student",
        )
        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "University of Kiel – Deutschlandstipendium"
        )

        record = _as_record(
            page,
            source,
            source["official_url"],
            today=date(2027, 1, 1),
        )

        self.assertEqual(record["application_status"], "upcoming")
        self.assertEqual(record["deadline_date"], "2027-08-01")
        deadline_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "deadline_date"
        ]
        self.assertEqual(len(deadline_evidence), 1)
        self.assertEqual(deadline_evidence[0]["evidence_text"], "2027-08-01")
        self.assertEqual(
            deadline_evidence[0]["evidence_url"],
            source["application_schedule_url"],
        )
        self.assertEqual(
            record["application_schedule_text"],
            source["application_schedule_text"],
        )
        schedule_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "application_schedule_text"
        ]
        self.assertEqual(len(schedule_evidence), 1)
        self.assertEqual(
            schedule_evidence[0]["evidence_url"],
            "https://deutschlandstipendium-cau-kiel.de/en/",
        )

    def test_curated_provider_identity_overrides_polluted_index_page_text(self):
        page = ExtractedPage(
            title="Humboldt Research Fellowship",
            description="Research fellowship for qualified researchers.",
            provider_name="important collaborative partners and/or researchers at your own institute",
            application_status="upcoming",
            applicant_category="professional",
        )
        source = {
            "name": "Alexander von Humboldt Foundation – Funding",
            "provider_name": "Alexander von Humboldt Foundation",
            "country": "Germany",
            "official_url": "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes",
            "source_type": "official_index",
        }
        record = _as_record(
            page,
            source,
            "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship",
        )
        self.assertEqual(record["provider_name"], "Alexander von Humboldt Foundation")
        self.assertEqual(record["application_status"], "upcoming")
        self.assertEqual(record["status"], "unverified")

    def test_generic_regensburg_research_funding_page_is_not_a_scholarship_title(self):
        self.assertTrue(
            _is_generic_source_title({
                "title": "Funding programs for science and research",
            })
        )

    def test_recurring_source_schedule_upgrades_unknown_status_with_evidence_only(self):
        page = ExtractedPage(
            title="Student scholarships",
            description="Scholarship support for qualified applicants.",
            provider_name="Friedrich Naumann Foundation",
            application_status="unknown",
            applicant_category="student",
        )
        schedule_text = (
            "The official application portal is open from 1 - 30 April and "
            "from 1 - 31 October each year."
        )
        source = {
            "name": "Friedrich Naumann Foundation – Scholarships",
            "country": "Germany",
            "official_url": "https://www.freiheit.org/scholarships",
            "source_type": "official_index",
            "application_schedule_text": schedule_text,
            "application_schedule_url": "https://www.freiheit.org/selection-process-0",
        }

        record = _as_record(
            page,
            source,
            "https://www.freiheit.org/student-scholarships",
            today=datetime(2027, 1, 1).date(),
        )

        self.assertEqual(record["application_status"], "upcoming")
        self.assertEqual(record["deadline_date"], "2027-04-30")
        self.assertEqual(record["status"], "unverified")
        deadline_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "deadline_date"
        ]
        self.assertEqual(len(deadline_evidence), 1)
        self.assertEqual(deadline_evidence[0]["evidence_text"], "2027-04-30")
        self.assertEqual(
            deadline_evidence[0]["evidence_url"],
            "https://www.freiheit.org/selection-process-0",
        )
        schedule_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "application_status"
        ]
        self.assertEqual(len(schedule_evidence), 1)
        self.assertEqual(schedule_evidence[0]["evidence_text"], schedule_text)
        self.assertEqual(
            schedule_evidence[0]["evidence_url"],
            "https://www.freiheit.org/selection-process-0",
        )

    def test_curated_schedule_does_not_override_explicit_terminal_status(self):
        page = ExtractedPage(
            title="Student scholarships",
            description="Scholarship support for qualified applicants.",
            provider_name="Friedrich Naumann Foundation",
            application_status="closed",
            applicant_category="student",
        )
        source = {
            "name": "Friedrich Naumann Foundation – Scholarships",
            "country": "Germany",
            "official_url": "https://www.freiheit.org/scholarships",
            "source_type": "official_index",
            "application_schedule_text": (
                "The official application portal is open from 1 to 30 April and "
                "from 1 to 31 October each year."
            ),
            "application_schedule_url": "https://www.freiheit.org/selection-process-0",
        }
        record = _as_record(
            page,
            source,
            "https://www.freiheit.org/student-scholarships",
            today=datetime(2027, 1, 1).date(),
        )
        self.assertEqual(record["application_status"], "closed")
        self.assertEqual(record["status"], "unverified")

    def test_scientia_record_keeps_its_own_title_provider_source_and_schedule(self):
        from app.extraction import SCIENTIA_SCHOLARSHIP_URL

        source = next(
            source for source in GERMANY_SOURCES
            if source["name"] == "University of Würzburg – Romana Schott Scholarship"
        )
        page = ExtractedPage(
            title="SCIENTIA Scholarship Programme",
            description="SCIENTIA supports junior female scientists.",
            provider_name="University of Würzburg",
            fields={"application_schedule_text": "Spring call by 31 March 2027."},
            application_status="upcoming",
            applicant_category="professional",
        )
        record_source = {
            **source,
            "name": source["programme_source_names"][SCIENTIA_SCHOLARSHIP_URL],
            "provider_name": source["programme_provider_names"][SCIENTIA_SCHOLARSHIP_URL],
        }
        record = _as_record(page, record_source, SCIENTIA_SCHOLARSHIP_URL)
        self.assertEqual(record["title"], "SCIENTIA Scholarship Programme")
        self.assertEqual(record["provider_name"], "University of Würzburg")
        self.assertEqual(record["source_name"], "University of Würzburg – SCIENTIA Scholarship Programme")
        self.assertEqual(record["application_schedule_text"], "Spring call by 31 March 2027.")

    def test_detail_query_url_is_not_expanded_into_index_pages(self):
        from app.live_discovery import _source_candidate_title, _source_page_urls

        source = {
            "name": "Example programme database entry",
            "title": "Example Named Scholarship",
            "official_url": "https://www2.example.de/database?detail=50076777",
            "source_type": "official_programme",
        }
        url = source["official_url"]
        self.assertEqual(_source_page_urls(source), [url])
        self.assertEqual(
            _source_candidate_title(source, url),
            "Example Named Scholarship",
        )

    def test_pruned_sources_are_not_in_the_priority_scan(self):
        from app.live_discovery import _priority_sources
        from app.source_catalog import GERMANY_SOURCES

        names = {item["name"] for item in _priority_sources(GERMANY_SOURCES)}
        self.assertNotIn(
            "Konrad Adenauer Foundation – International Scholarships", names
        )
        self.assertNotIn(
            "DAAD – Development-Related Postgraduate Courses (EPOS)", names
        )

    def test_wuerzburg_stibet_sections_keep_distinct_titles_and_live_ids(self):
        from app.live_discovery import _opportunity_id, _source_candidate_title, _source_page_urls
        from app.source_catalog import GERMANY_SOURCES

        source = next(
            source for source in GERMANY_SOURCES
            if source["name"] == "University of Würzburg – International Student Scholarships (STIBET I)"
        )
        study_url, equal_url = source["programme_urls"]
        self.assertEqual(
            _source_candidate_title(source, study_url),
            "University of Würzburg – DAAD STIBET I Study Completion Grant",
        )
        self.assertEqual(
            _source_candidate_title(source, equal_url),
            "University of Würzburg – DAAD STIBET I Equal Opportunities Scholarship",
        )
        self.assertIn(study_url, _source_page_urls(source))
        self.assertIn(equal_url, _source_page_urls(source))
        self.assertNotEqual(_opportunity_id(study_url), _opportunity_id(equal_url))

    def test_live_ids_are_stable_and_do_not_require_database_ids(self):
        url = "https://provider.example/scholarship"
        self.assertEqual(_opportunity_id(url), _opportunity_id(url))
        self.assertIsInstance(_opportunity_id(url), int)


    def test_identical_live_records_from_different_pages_are_deduplicated(self):
        from app.live_discovery import _deduplicate_live_records

        record = {
            "id": 101,
            "title": "Deutschlandstipendium Scholarships",
            "provider_name": "University of Tübingen",
            "country": "Germany",
            "study_destination": "Germany",
            "funding_summary": "Monthly scholarship funding.",
            "application_url": "https://uni-tuebingen.example/apply",
            "deadline_text": "30 June",
            "deadline_date": None,
            "status": "unverified",
            "application_status": "unknown",
            "applicant_category": "student",
            "source_name": "University of Tübingen",
            "source_url": "https://uni-tuebingen.example/scholarships",
            "last_checked_at": "2026-12-29T10:00:00+00:00",
            "criteria": [{
                "id": "101-0",
                "criterion_type": "eligibility",
                "criterion_label": "Study status",
                "requirement_text": "Applicants must be enrolled at the university.",
                "is_mandatory": True,
                "evidence_url": "https://uni-tuebingen.example/scholarships",
            }],
            "evidence": [{
                "field_name": "funding_summary",
                "evidence_text": "Monthly scholarship funding.",
                "evidence_url": "https://uni-tuebingen.example/scholarships",
            }],
        }
        duplicate = {
            **record,
            "id": 202,
            "title": "  deutschlandstipendium   scholarships ",
            "provider_name": "university of tübingen",
            "source_name": "University of Tübingen mirror index",
            "source_url": "https://uni-tuebingen.example/deutschlandstipendium",
            "last_checked_at": "2026-12-29T10:01:00+00:00",
            "funding_summary": "Different mirrored funding wording",
            "application_url": "https://mirror.uni-tuebingen.example/apply",
            "deadline_text": "Rolling application window",
            "application_status": "open",
            "criteria": [{
                **record["criteria"][0],
                "id": "202-0",
                "evidence_url": "https://uni-tuebingen.example/deutschlandstipendium",
            }],
            "evidence": [{
                "field_name": "description",
                "evidence_text": "Text copied from the mirror page.",
                "evidence_url": "https://uni-tuebingen.example/deutschlandstipendium",
            }],
        }

        unique = _deduplicate_live_records([duplicate, record])
        reverse_unique = _deduplicate_live_records([record, duplicate])

        self.assertEqual(len(unique), 1)
        self.assertEqual(unique[0]["source_url"], duplicate["source_url"])
        self.assertEqual(unique[0]["id"], reverse_unique[0]["id"])
        self.assertNotIn(unique[0]["id"], {record["id"], duplicate["id"]})
        self.assertTrue(unique[0]["criteria"][0]["id"].startswith(str(unique[0]["id"])))

    def test_source_country_and_curated_agency_integrity_quarantines_conflicts(self):
        from app.live_discovery import _sanitize_and_deduplicate_live_records

        source = {
            "name": "German Federal Foreign Office – Scholarship Providers",
            "provider_name": "German Federal Foreign Office",
            "official_url": "https://www.auswaertiges-amt.de/en/scholarship-providers",
            "source_type": "government",
            "country": "Germany",
        }
        record = {
            "id": 1,
            "title": "International Scholarship",
            "provider_name": "German Federal Foreign Office",
            "country": "Germany",
            "study_destination": "Germany",
            "applicant_category": "student",
            "source_name": source["name"],
            "source_url": "https://www.auswaertiges-amt.de/en/scholarship-providers/programme",
            "criteria": [{
                "criterion_type": "nationality",
                "criterion_label": "Eligible nationality",
                "requirement_text": "Pakistani nationals may apply.",
                "is_mandatory": True,
                "evidence_url": "https://www.auswaertiges-amt.de/en/scholarship-providers/programme",
            }],
            "evidence": [{
                "field_name": "provider_name",
                "evidence_text": "German Federal Foreign Office",
                "evidence_url": "https://www.auswaertiges-amt.de/en/scholarship-providers/programme",
            }],
        }

        accepted, quarantined = _sanitize_and_deduplicate_live_records([record], [source])
        self.assertEqual(len(accepted), 1)
        self.assertEqual(quarantined, [])
        self.assertIn("Pakistani nationals may apply.", accepted[0]["criteria"][0]["requirement_text"])

        mismatched_country = {**record, "country": "Pakistan"}
        mismatched_agency = {**record, "provider_name": "Federal Ministry of Education and Research"}
        accepted, quarantined = _sanitize_and_deduplicate_live_records(
            [mismatched_country, mismatched_agency], [source]
        )
        self.assertEqual(accepted, [])
        self.assertEqual(len(quarantined), 2)
        self.assertIn("source_country_mismatch", quarantined[0]["issues"])
        self.assertIn("provider_attribution_mismatch", quarantined[1]["issues"])

    def test_conflicting_scraped_provider_evidence_is_removed_and_flagged(self):
        from app.live_discovery import _sanitize_and_deduplicate_live_records

        source = {
            "name": "German Federal Foreign Office – Scholarship Providers",
            "provider_name": "German Federal Foreign Office",
            "official_url": "https://www.auswaertiges-amt.de/en/scholarship-providers",
            "source_type": "government",
            "country": "Germany",
        }
        record = {
            "title": "International Scholarship",
            "provider_name": "German Federal Foreign Office",
            "country": "Germany",
            "study_destination": "Germany",
            "applicant_category": "student",
            "source_name": source["name"],
            "source_url": "https://www.auswaertiges-amt.de/en/scholarship-providers/programme",
            "criteria": [],
            "evidence": [{
                "field_name": "provider_name",
                "evidence_text": "Federal Ministry of Education and Research",
                "evidence_url": "https://www.auswaertiges-amt.de/en/scholarship-providers/programme",
            }],
        }
        accepted, quarantined = _sanitize_and_deduplicate_live_records([record], [source])
        self.assertEqual(len(accepted), 1)
        self.assertEqual(quarantined, [])
        self.assertEqual(accepted[0]["evidence"], [])
        self.assertIn("data_quality_warnings", accepted[0])
        self.assertIn("conflicted", accepted[0]["data_quality_warnings"][0])

    def test_evidence_from_an_unconfigured_mirror_origin_is_quarantined(self):
        from app.live_discovery import _sanitize_and_deduplicate_live_records

        source = {
            "name": "Example German Foundation",
            "provider_name": "Example German Foundation",
            "official_url": "https://foundation.example/scholarships",
            "source_type": "official_programme",
            "country": "Germany",
        }
        record = {
            "title": "Example Scholarship",
            "provider_name": "Example German Foundation",
            "country": "Germany",
            "study_destination": "Germany",
            "applicant_category": "student",
            "source_name": source["name"],
            "source_url": "https://foundation.example/scholarships/example",
            "criteria": [{
                "criterion_type": "eligibility",
                "criterion_label": "Study status",
                "requirement_text": "Applicants must be enrolled.",
                "is_mandatory": True,
                "evidence_url": "https://mirror-attacker.example/eligibility",
            }],
            "evidence": [],
        }
        accepted, quarantined = _sanitize_and_deduplicate_live_records([record], [source])
        self.assertEqual(accepted, [])
        self.assertEqual(len(quarantined), 1)
        self.assertIn("evidence_outside_configured_origin", quarantined[0]["issues"])

    def test_curated_programme_source_alias_is_recognized_with_its_provider(self):
        from app.live_discovery import _sanitize_and_deduplicate_live_records

        programme_url = (
            "https://www.uni-wuerzburg.de/en/equity/wro/"
            "scholarships-and-funding-opportunities/scientia-scholarship-programme/"
        )
        source = {
            "name": "University of Würzburg – Romana Schott Scholarship",
            "official_url": (
                "https://www.uni-wuerzburg.de/en/equity/wro/"
                "scholarships-and-funding-opportunities/romana-schott-scholarships/"
            ),
            "programme_source_names": {
                programme_url: "University of Würzburg – SCIENTIA Scholarship Programme",
            },
            "programme_provider_names": {programme_url: "University of Würzburg"},
            "source_type": "official_programme",
            "country": "Germany",
        }
        record = {
            "title": "SCIENTIA Scholarship Programme",
            "provider_name": "University of Würzburg",
            "country": "Germany",
            "study_destination": "Germany",
            "applicant_category": "professional",
            "source_name": "University of Würzburg – SCIENTIA Scholarship Programme",
            "source_url": programme_url,
            "criteria": [{
                "criterion_type": "eligibility",
                "criterion_label": "Research status",
                "requirement_text": "The programme supports junior female scientists.",
                "is_mandatory": True,
                "evidence_url": programme_url,
            }],
            "evidence": [],
        }

        accepted, quarantined = _sanitize_and_deduplicate_live_records([record], [source])

        self.assertEqual(len(accepted), 1)
        self.assertEqual(quarantined, [])
        self.assertEqual(accepted[0]["provider_name"], "University of Würzburg")

    def test_goettingen_www_and_non_www_origins_are_explicitly_equivalent(self):
        from app.extraction import _is_permitted_official_origin, _safe_official_origin

        allowed = _safe_official_origin("https://uni-goettingen.de/en/218535.html")
        www_alias = _safe_official_origin(
            "https://www.uni-goettingen.de/de/document/guidelines.pdf"
        )
        unrelated = _safe_official_origin("https://goettingen-mirror.example/document.pdf")

        self.assertTrue(_is_permitted_official_origin(allowed, www_alias))
        self.assertFalse(_is_permitted_official_origin(allowed, unrelated))

    def test_applicant_category_refinement_preserves_existing_programme_ids(self):
        from app.live_discovery import (
            _canonical_record_id,
            _deduplicate_live_records,
            _preserve_existing_record_ids,
            _record_deduplication_key,
        )

        unknown = {
            "title": "Example University Scholarship",
            "provider_name": "Example University",
            "country": "Germany",
            "study_destination": "Germany",
            "funding_summary": "Monthly funding.",
            "application_url": "https://example.edu/apply",
            "deadline_text": None,
            "deadline_date": None,
            "application_schedule_text": None,
            "status": "unverified",
            "application_status": "unknown",
            "applicant_category": "unknown",
            "source_name": "Example University",
            "source_url": "https://example.edu/a",
            "criteria": [{
                "id": "987654321-0",
                "criterion_type": "eligibility",
                "criterion_label": "Study status",
                "requirement_text": "Applicants must be enrolled at Example University.",
                "is_mandatory": True,
            }],
            "evidence": [],
            "id": 987654321,
        }
        classified = {
            **unknown,
            "applicant_category": "student",
            "source_url": "https://example.edu/b",
        }

        self.assertEqual(_record_deduplication_key(unknown), _record_deduplication_key(classified))
        self.assertEqual(_canonical_record_id(unknown), _canonical_record_id(classified))

        # A duplicate with better classification must not be split or discarded,
        # even when deterministic URL ordering visits the unknown record first.
        deduplicated = _deduplicate_live_records([classified, unknown])
        self.assertEqual(len(deduplicated), 1)
        self.assertEqual(deduplicated[0]["applicant_category"], "student")

        # Existing published IDs are carried through the identity-key migration.
        preserved = _preserve_existing_record_ids(deduplicated, [unknown])
        self.assertEqual(preserved[0]["id"], 987654321)
        self.assertEqual(preserved[0]["criteria"][0]["id"], "987654321-0")
        self.assertEqual(preserved[0]["applicant_category"], "student")


    def test_live_deduplication_preserves_distinct_programmes_and_requirements(self):
        from app.live_discovery import _deduplicate_live_records

        base = {
            "title": "Deutschlandstipendium Scholarships",
            "provider_name": "University of Tübingen",
            "country": "Germany",
            "study_destination": "Germany",
            "funding_summary": "Monthly scholarship funding.",
            "application_url": "https://uni-tuebingen.example/apply",
            "deadline_text": "30 June",
            "deadline_date": None,
            "status": "unverified",
            "application_status": "unknown",
            "applicant_category": "student",
            "source_name": "University of Tübingen",
            "source_url": "https://uni-tuebingen.example/scholarships",
            "criteria": [{
                "criterion_type": "eligibility",
                "criterion_label": "Study status",
                "requirement_text": "Applicants must be enrolled at the university.",
                "is_mandatory": True,
            }],
            "evidence": [],
        }
        separate_title = {
            **base,
            "title": "Deutschlandstipendium for Doctoral Candidates",
            "source_url": "https://uni-tuebingen.example/doctoral-award",
        }
        separate_requirements = {
            **base,
            "source_url": "https://uni-tuebingen.example/second-round",
            "criteria": [{
                **base["criteria"][0],
                "requirement_text": "Applicants must be enrolled in a Master's programme.",
            }],
        }

        unique = _deduplicate_live_records([base, separate_title, separate_requirements])

        self.assertEqual(len(unique), 3)


    def test_kaad_programme_1_and_2_remain_separate_records_and_collapse_exact_duplicates(self) -> None:
        from app.live_discovery import _deduplicate_live_records, _record_deduplication_key
        base_criteria = [
            {
                "criterion_type": "eligibility",
                "criterion_label": "Study stage",
                "requirement_text": "Applicants must hold a university degree.",
                "is_mandatory": True,
            }
        ]
        prog1 = {
            "title": "KAAD Scholarship Programme 1",
            "provider_name": "Catholic Academic Exchange Service (KAAD)",
            "country": "Germany",
            "study_destination": "Germany",
            "applicant_category": "international_student",
            "source_url": "https://www.kaad.de/en/stipendien/stipendienprogramm-1",
            "status": "unverified",
            "criteria": base_criteria,
        }
        prog1_dup = {
            **prog1,
            "title": "KAAD\u00ad Scholarship  Programme 1",
            "source_url": "https://www.kaad.de/en/stipendien/stipendienprogramm-1?mirror=1",
        }
        prog2 = {
            **prog1,
            "title": "KAAD Scholarship Programme 2",
            "source_url": "https://www.kaad.de/en/stipendien/stipendienprogramm-2",
        }
        deduped = _deduplicate_live_records([prog1, prog1_dup, prog2])
        self.assertEqual(len(deduped), 2)
        self.assertNotEqual(
            _record_deduplication_key(prog1),
            _record_deduplication_key(prog2),
        )
        self.assertTrue(all(r.get("status") == "unverified" for r in deduped))

class SourcePagePromotionTests(unittest.TestCase):
    def test_goettingen_programmes_are_first_in_the_bounded_priority_scan(self):
        from app.live_discovery import _priority_sources
        from app.source_catalog import GERMANY_SOURCES

        names = [source["name"] for source in _priority_sources(GERMANY_SOURCES)]
        expected = {
            "University of Göttingen – Academic Degree Bursaries for International Students",
            "University of Göttingen – Emergency Grants for Students in Financial Difficulty",
        }
        self.assertEqual(set(names[:2]), expected)
    def test_thws_stibet_i_is_in_the_curated_priority_source_scan(self):
        from app.live_discovery import _priority_sources
        from app.source_catalog import GERMANY_SOURCES

        names = [source["name"] for source in _priority_sources(GERMANY_SOURCES)]
        self.assertIn("Technical University of Applied Sciences Würzburg-Schweinfurt", names)

    def test_directory_sources_are_never_promoted_as_individual_scholarships(self):
        from app.live_discovery import _is_promotable_source_page

        record = {"title": "Funding Opportunities from other Organisations"}
        for source_type in ("official_index", "official_database"):
            with self.subTest(source_type=source_type):
                self.assertFalse(
                    _is_promotable_source_page(record, {"source_type": source_type})
                )
        for source_type in ("government", "university"):
            with self.subTest(source_type=source_type):
                self.assertFalse(
                    _is_promotable_source_page(record, {"source_type": source_type})
                )

    def test_records_are_promoted_after_linked_eligibility_is_attached(self):
        from app.live_discovery import (
            _merge_linked_criteria,
            _promote_actionable_records,
        )

        record = {
            "id": 123,
            "source_url": "https://provider.example/programme",
            "criteria": [],
            "evidence": [],
        }
        results = {}
        _merge_linked_criteria(
            record,
            [("nationality", "Nationality", "International applicants may apply.")],
            "https://provider.example/eligibility",
        )
        _promote_actionable_records(results, [(record, "<main></main>")])
        self.assertIn(record["source_url"], results)
        self.assertEqual(
            results[record["source_url"]]["criteria"][0]["evidence_url"],
            "https://provider.example/eligibility",
        )

    def test_record_requires_actionable_eligibility_criteria(self):
        from app.live_discovery import _has_actionable_eligibility

        self.assertFalse(_has_actionable_eligibility({"criteria": []}))
        self.assertFalse(_has_actionable_eligibility({
            "criteria": [{"criterion_type": "selection_process", "requirement_text": "Selection by donor."}]
        }))
        self.assertTrue(_has_actionable_eligibility({
            "criteria": [{"criterion_type": "eligibility", "requirement_text": "Applicants must hold a degree."}]
        }))

    def test_index_root_is_not_a_scholarship_but_curated_programme_is(self):
        from app.live_discovery import _is_promotable_source_page

        source = {
            "source_type": "official_index",
            "official_url": "https://provider.example/scholarships",
        }
        self.assertFalse(_is_promotable_source_page({
            "title": "Scholarship Opportunities",
            "source_url": "https://provider.example/scholarships",
        }, source))
        self.assertTrue(_is_promotable_source_page({
            "title": "International Student Scholarship",
            "source_url": "https://provider.example/scholarships/international-students",
        }, source))


    def test_stale_index_candidate_is_excluded_when_dedicated_page_is_curated(self):
        from app.live_discovery import _is_excluded_candidate_url

        source = {
            "source_type": "official_index",
            "exclude_candidate_urls": ("https://uni-goettingen.de/en/707360.html",),
        }
        self.assertTrue(_is_excluded_candidate_url(
            source, "https://www.uni-goettingen.de/en/707360.html"
        ))
        self.assertFalse(_is_excluded_candidate_url(
            source, "https://www.uni-goettingen.de/en/516679.html"
        ))
        self.assertFalse(_is_excluded_candidate_url(
            {"source_type": "official_index"},
            "https://www.uni-goettingen.de/en/707360.html",
        ))

    def test_known_stale_goettingen_links_and_pdf_endpoints_are_excluded(self):
        from app.live_discovery import _is_excluded_candidate_url
        from app.source_catalog import GERMANY_SOURCES

        cases = {
            "University of Göttingen – Deutschlandstipendium": (
                "https://uni-goettingen.de/en/faq+for+applicants+and+scholarship+holders+%28pdf%29/491479.html",
                "https://uni-goettingen.de/en/guideline+for+awarding+scholarships+at+g%c3%b6ttingen+university/305186.html",
            ),
            "University of Göttingen – Niedersachsenstipendium": (
                "https://uni-goettingen.de/en/guideline+for+awarding+scholarships+at+g%c3%b6ttingen+university+/410786.html",
            ),
            "University of Göttingen – DAAD Award and Scholarship for Exceptional Commitment": (
                "https://uni-goettingen.de/en/697997.html",
                "https://uni-goettingen.de/en/697998.html",
            ),
        }
        for source_name, urls in cases.items():
            source = next(item for item in GERMANY_SOURCES if item["name"] == source_name)
            for url in urls:
                with self.subTest(source=source_name, url=url):
                    self.assertTrue(_is_excluded_candidate_url(source, url))
                    # The canonical www alias must be excluded too.
                    self.assertTrue(_is_excluded_candidate_url(source, url.replace(
                        "https://uni-goettingen.de/", "https://www.uni-goettingen.de/"
                    )))

    def test_application_guides_are_not_promoted_as_scholarships(self):
        from app.live_discovery import _is_promotable_source_page

        for title in ("Applying for a scholarship", "How to apply", "Application procedure"):
            with self.subTest(title=title):
                self.assertFalse(_is_promotable_source_page(
                    {"title": title},
                    {"source_type": "official_programme"},
                ))

    def test_generic_provider_landing_titles_are_rejected(self):
        from app.live_discovery import _is_promotable_source_page

        for title in (
            "Welcome",
            "Scholarship Providers",
            "Scholarships by Target Group and Stage of University Education",
            "Scholarship Programmes for Pakistan",
            "Studienwerk",
            "Stipendium",
            "Stipendien",
            "Scholarship Department",
            "Scholarships & Funding",
            "The Most Important Domestic Scholarship Programmes:",
            "DAAD Scholarships - An Overview",
        ):
            with self.subTest(title=title):
                self.assertFalse(
                    _is_promotable_source_page(
                        {"title": title}, {"source_type": "official_programme"}
                    )
                )

    def test_named_programme_page_can_be_promoted(self):
        from app.live_discovery import _is_promotable_source_page

        self.assertTrue(
            _is_promotable_source_page(
                {"title": "Tailwind for Talents: Scholarships for Graduates and PhD students"},
                {"source_type": "official_programme"},
            )
        )

    def test_named_government_and_university_programmes_can_be_promoted(self):
        from app.live_discovery import _is_promotable_source_page

        for source_type in ("government", "university"):
            with self.subTest(source_type=source_type):
                self.assertTrue(
                    _is_promotable_source_page(
                        {"title": "Deutschlandstipendium – Federal Scholarship Programme"},
                        {"source_type": source_type},
                    )
                )


    def test_source_level_eligibility_is_not_inherited_by_child_programmes(self):
        from app.live_discovery import _should_merge_source_eligibility

        source_url = "https://www.hss.de/stipendium/"
        self.assertTrue(_should_merge_source_eligibility({"source_url": source_url}, source_url))
        self.assertFalse(_should_merge_source_eligibility({
            "source_url": "https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/"
        }, source_url))

    def test_source_candidate_title_uses_curated_programme_title(self):
        from app.live_discovery import _source_candidate_title

        url = "https://provider.example/student-scholarship"
        source = {
            "name": "Provider Scholarship Directory",
            "programme_titles": {url: "Provider International Student Scholarship"},
        }
        self.assertEqual(
            _source_candidate_title(source, url),
            "Provider International Student Scholarship",
        )
        self.assertEqual(
            _source_candidate_title(source, "https://provider.example/other"),
            "Provider Scholarship Directory",
        )

    def test_source_page_urls_include_curated_same_host_programmes_only(self):
        from app.live_discovery import _source_page_urls

        source = {
            "official_url": "https://provider.example/scholarships",
            "programme_urls": (
                "https://provider.example/student-scholarship",
                "https://provider.example/doctoral-scholarship",
                "http://provider.example/insecure",
                "https://untrusted.example/foreign",
            ),
        }
        self.assertEqual(
            _source_page_urls(source),
            [
                "https://provider.example/student-scholarship",
                "https://provider.example/doctoral-scholarship",
                "https://provider.example/scholarships",
            ],
        )

    def test_eligibility_links_include_german_provider_requirements_pages(self):
        from app.live_discovery import _eligibility_links

        html = """
        <html><body><main>
          <a href="/stipendium/wen-suchen-wir/">Weitere Informationen</a>
          <a href="/contact/">Contact</a>
        </main></body></html>
        """
        self.assertEqual(
            _eligibility_links(html, "https://www.hss.de/stipendium/"),
            ["https://www.hss.de/stipendium/wen-suchen-wir/"],
        )


    def test_fetch_retries_a_transient_timeout_once(self):
        import asyncio
        import httpx
        from unittest.mock import patch
        from app.live_discovery import _fetch_discovery_page

        attempts = 0

        async def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ReadTimeout("temporary timeout", request=request)
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=b"<html><body>Recovered provider page</body></html>",
                request=request,
            )

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                with patch("app.live_discovery.RETRY_DELAY_SECONDS", 0):
                    return await _fetch_discovery_page(
                        client, "https://provider.example/scholarships"
                    )

        html, failure = asyncio.run(run())
        self.assertIsNone(failure)
        self.assertIn("Recovered provider page", html)
        self.assertEqual(attempts, 2)

    def test_fetch_stops_after_the_bounded_timeout_retry_budget(self):
        import asyncio
        import httpx
        from unittest.mock import patch
        from app.live_discovery import _fetch_discovery_page, MAX_FETCH_ATTEMPTS

        attempts = 0

        async def handler(request):
            nonlocal attempts
            attempts += 1
            raise httpx.ReadTimeout("persistent timeout", request=request)

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                with patch("app.live_discovery.RETRY_DELAY_SECONDS", 0):
                    return await _fetch_discovery_page(
                        client, "https://provider.example/scholarships"
                    )

        html, failure = asyncio.run(run())
        self.assertIsNone(html)
        self.assertIsNotNone(failure)
        self.assertEqual(attempts, MAX_FETCH_ATTEMPTS)

    def test_live_scan_limits_global_and_per_provider_concurrency(self):
        from unittest.mock import AsyncMock, patch
        import asyncio
        from urllib.parse import urlparse
        from app import live_discovery

        sources = tuple(
            {
                "name": f"Shared provider programme {index}",
                "official_url": f"https://shared.example/scholarships/{index}",
                "source_type": "official_programme",
                "country": "Germany",
            }
            for index in range(3)
        ) + ({
            "name": "Independent provider",
            "official_url": "https://provider.example/scholarships",
            "source_type": "official_programme",
            "country": "Germany",
        },)
        active_total = 0
        maximum_total = 0
        active_by_host = {}
        maximum_by_host = {}

        async def fake_fetch(_client, url, allowed_source_url=None):
            nonlocal active_total, maximum_total
            host = urlparse(url).hostname
            active_total += 1
            active_by_host[host] = active_by_host.get(host, 0) + 1
            maximum_total = max(maximum_total, active_total)
            maximum_by_host[host] = max(
                maximum_by_host.get(host, 0), active_by_host[host]
            )
            await asyncio.sleep(0.03)
            active_total -= 1
            active_by_host[host] -= 1
            return "<html><body><main>No individual awards listed.</main></body></html>", None

        async def run():
            with (
                patch.object(live_discovery, "GERMANY_SOURCES", sources),
                patch.object(live_discovery, "MAX_CONCURRENT_REQUESTS", 4),
                patch.object(live_discovery, "MAX_CONCURRENT_REQUESTS_PER_HOST", 2),
                patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 1.0),
                patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=fake_fetch)),
                patch.object(live_discovery, "parse_scholarship_page", return_value=None),
            ):
                await live_discovery.discover_live_scholarships()

        asyncio.run(run())
        self.assertLessEqual(maximum_total, 4)
        self.assertLessEqual(maximum_by_host["shared.example"], 2)
        self.assertGreaterEqual(maximum_total, 3)

    def test_live_scan_report_marks_a_timed_out_source_as_partial(self):
        from unittest.mock import AsyncMock, patch
        import asyncio
        from app import live_discovery

        sources = (
            {
                "name": "Fast official source",
                "official_url": "https://fast.example/scholarships",
                "source_type": "official_index",
                "country": "Germany",
            },
            {
                "name": "Slow official source",
                "official_url": "https://slow.example/scholarships",
                "source_type": "official_index",
                "country": "Germany",
            },
        )

        slow_source_gate = asyncio.Event()

        async def fake_fetch(_client, url, allowed_source_url=None):
            if "slow.example" in url:
                await slow_source_gate.wait()
            return "<html><body><main>No individual awards listed.</main></body></html>", None

        async def run():
            with (
                patch.object(live_discovery, "GERMANY_SOURCES", sources),
                patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 0.25),
                patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=fake_fetch)),
                patch.object(live_discovery, "parse_scholarship_page", return_value=None),
            ):
                rows = await live_discovery.discover_live_scholarships()
            return rows, live_discovery.get_last_discovery_report()

        rows, report = asyncio.run(run())
        self.assertEqual(rows, [])
        self.assertTrue(report["partial"])
        self.assertEqual(report["total_sources"], 2)
        self.assertEqual(report["completed_sources"], 1)
        self.assertEqual(report["timed_out_sources"], ["Slow official source"])
        self.assertNotIn("Slow official source", report["sources_with_unavailable_pages"])
        self.assertGreaterEqual(report["pages_attempted"], 1)
        self.assertGreaterEqual(report["pages_succeeded"], 1)

    def test_timed_out_source_is_not_also_listed_as_pages_unavailable(self):
        from unittest.mock import AsyncMock, patch
        import asyncio
        from app import live_discovery

        sources = (
            {
                "name": "Partly failing slow source",
                "official_url": "https://slow.example/scholarships",
                "programme_urls": (
                    "https://slow.example/one",
                    "https://slow.example/two",
                ),
                "source_type": "official_index",
                "country": "Germany",
            },
        )
        slow_gate = asyncio.Event()

        async def fake_fetch(_client, url, allowed_source_url=None):
            if url.endswith("/one"):
                return None, {
                    "error_category": "request_timeout",
                    "http_status": None,
                    "redirect_target": None,
                    "message": "Request timed out.",
                }
            await slow_gate.wait()
            return "<html><body><main>No awards.</main></body></html>", None

        async def run():
            with (
                patch.object(live_discovery, "GERMANY_SOURCES", sources),
                patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 0.2),
                patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=fake_fetch)),
                patch.object(live_discovery, "parse_scholarship_page", return_value=None),
            ):
                await live_discovery.discover_live_scholarships()
            return live_discovery.get_last_discovery_report()

        report = asyncio.run(run())
        self.assertEqual(report["timed_out_sources"], ["Partly failing slow source"])
        self.assertEqual(report["sources_with_unavailable_pages"], [])
        self.assertEqual(report["pages_unavailable"], 1)


class LiveDiscoveryEligibilityOriginTests(unittest.TestCase):
    def test_linked_eligibility_pages_must_use_the_same_safe_https_origin(self):
        from app.live_discovery import _eligibility_links

        html = """
        <html><body>
          <a href="/requirements/">Eligibility requirements</a>
          <a href="https://provider.example:8443/requirements/">Alternate port</a>
          <a href="https://user:pass@provider.example/requirements/">Credential URL</a>
          <a href="http://provider.example/requirements/">Insecure scheme</a>
          <a href="https://attacker.example/requirements/">External host</a>
          <a href="//attacker.example/requirements/">Protocol-relative external host</a>
        </body></html>
        """
        self.assertEqual(
            _eligibility_links(html, "https://provider.example/scholarship/"),
            ["https://provider.example/requirements/"],
        )

    def test_same_hostname_with_nonstandard_port_is_not_a_trusted_origin(self):
        from app.discovery import _normalized_host

        self.assertEqual(_normalized_host("https://provider.example/path"), "provider.example")
        self.assertIsNone(_normalized_host("https://provider.example:8443/path"))
        self.assertIsNone(_normalized_host("https://user:pass@provider.example/path"))

class LiveDiscoveryPhase2Tests(unittest.IsolatedAsyncioTestCase):
    async def _fetch_with_handler(self, handler, url="https://provider.example/0"):
        import httpx
        from app import live_discovery

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(
            transport=transport,
            timeout=live_discovery.REQUEST_TIMEOUT,
            follow_redirects=False,
        ) as client:
            return await live_discovery._fetch_discovery_page(client, url, url)

    def test_scanner_budget_is_25_seconds_and_individual_requests_remain_bounded(self):
        from app import live_discovery

        self.assertEqual(live_discovery.DISCOVERY_BUDGET_SECONDS, 25.0)
        self.assertEqual(live_discovery.REQUEST_TIMEOUT.connect, 2.5)
        self.assertEqual(live_discovery.REQUEST_TIMEOUT.read, 8.0)
        self.assertEqual(live_discovery.MAX_FETCH_ATTEMPTS, 2)
        self.assertIn("Accept-Language", live_discovery.DISCOVERY_HEADERS)

    async def test_retries_one_transient_transport_failure_with_a_bounded_attempt_limit(self):
        import httpx

        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ConnectError("temporary network failure", request=request)
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content=b"<html><body>Recovered page</body></html>",
            )

        html, failure = await self._fetch_with_handler(handler)
        self.assertIsNone(failure)
        self.assertIn("Recovered page", html)
        self.assertEqual(attempts, 2)

    async def test_retryable_http_status_is_retried_once_then_reported(self):
        import httpx

        attempts = 0

        def handler(_request):
            nonlocal attempts
            attempts += 1
            return httpx.Response(503, headers={"Content-Type": "text/html"})

        html, failure = await self._fetch_with_handler(handler)
        self.assertIsNone(html)
        self.assertEqual(failure["error_category"], "http_error")
        self.assertEqual(failure["http_status"], 503)
        self.assertEqual(attempts, 2)

    async def test_follows_three_same_host_https_redirects(self):
        import httpx

        requested_paths = []

        def handler(request):
            requested_paths.append(request.url.path)
            hop = int(request.url.path.strip("/") or "0")
            if hop < 3:
                return httpx.Response(302, headers={"Location": f"/{hop + 1}"})
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content=b"<html><body>Scholarship</body></html>",
            )

        html, failure = await self._fetch_with_handler(handler)
        self.assertIsNone(failure)
        self.assertIn("Scholarship", html)
        self.assertEqual(requested_paths, ["/0", "/1", "/2", "/3"])

    async def test_blocks_downgrade_cross_host_ip_literal_and_nonstandard_port_redirects(self):
        import httpx

        cases = (
            ("http://provider.example/insecure", "https_downgrade"),
            ("https://other.example/away", "cross_origin_redirect"),
            ("https://127.0.0.1/private", "unsafe_redirect_target"),
            ("https://provider.example:8443/alternate", "unsafe_redirect_target"),
        )
        for target, expected_category in cases:
            with self.subTest(target=target):
                html, failure = await self._fetch_with_handler(
                    lambda _request, target=target: httpx.Response(302, headers={"Location": target})
                )
                self.assertIsNone(html)
                self.assertEqual(failure["error_category"], expected_category)
                self.assertEqual(failure["http_status"], 302)
                self.assertEqual(failure["redirect_target"], target)

    async def test_rejects_a_fourth_redirect_hop(self):
        import httpx

        requested_paths = []

        def handler(request):
            requested_paths.append(request.url.path)
            hop = int(request.url.path.strip("/") or "0")
            return httpx.Response(301, headers={"Location": f"/{hop + 1}"})

        html, failure = await self._fetch_with_handler(handler)
        self.assertIsNone(html)
        self.assertEqual(failure["error_category"], "too_many_redirects")
        self.assertEqual(failure["http_status"], 301)
        self.assertEqual(failure["redirect_target"], "https://provider.example/4")
        self.assertEqual(requested_paths, ["/0", "/1", "/2", "/3"])

    async def test_discovery_report_contains_bounded_per_url_failure_diagnostics(self):
        from unittest.mock import AsyncMock, patch
        from app import live_discovery

        sources = tuple(
            {
                "name": f"Unavailable source {index}",
                "official_url": f"https://provider{index}.example/scholarships",
                "programme_urls": (f"https://provider{index}.example/scholarships",),
                "source_type": "official_programme",
                "country": "Germany",
            }
            for index in range(5)
        )

        async def failed_fetch(_client, url, allowed_source_url=None):
            return None, {
                "error_category": "http_error",
                "http_status": 503,
                "redirect_target": None,
                "message": "HTTP 503",
            }

        with (
            patch.object(live_discovery, "GERMANY_SOURCES", sources),
            patch.object(live_discovery, "MAX_FAILURE_DIAGNOSTICS", 2),
            patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 1.0),
            patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=failed_fetch)),
        ):
            await live_discovery.discover_live_scholarships()

        report = live_discovery.get_last_discovery_report()
        self.assertEqual(report["pages_unavailable"], 5)
        self.assertEqual(len(report["failure_diagnostics"]), 2)
        for entry in report["failure_diagnostics"]:
            self.assertEqual(set(entry), {
                "url", "error_category", "http_status", "redirect_target",
            })
            self.assertEqual(entry["error_category"], "http_error")
            self.assertEqual(entry["http_status"], 503)
            self.assertIsNone(entry["redirect_target"])


    def test_daad_cross_host_allowlist_is_exact_and_excludes_other_origins(self):
        from app import live_discovery

        source_origin = live_discovery._safe_official_origin("https://daad.de/start")
        for host in live_discovery.DAAD_REDIRECT_HOSTS:
            with self.subTest(host=host):
                target_origin = live_discovery._safe_official_origin(f"https://{host}/next")
                self.assertTrue(live_discovery._is_permitted_official_origin(source_origin, target_origin))

        self.assertFalse(live_discovery._is_permitted_official_origin(
            source_origin,
            live_discovery._safe_official_origin("https://daad.de.attacker.example/"),
        ))
        self.assertFalse(live_discovery._is_permitted_official_origin(
            live_discovery._safe_official_origin("https://provider.example/"),
            live_discovery._safe_official_origin("https://www.daad.de/"),
        ))
        self.assertFalse(live_discovery._is_permitted_official_origin(
            source_origin,
            live_discovery._safe_official_origin("https://www.daad.de:8443/"),
        ))

    async def test_follows_redirect_between_official_daad_hosts(self):
        import httpx

        requested_hosts = []

        def handler(request):
            requested_hosts.append(request.url.host)
            if request.url.host == "www2.daad.de":
                return httpx.Response(302, headers={"Location": "https://www.daad.de/official-programme"})
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content=b"<html><body>DAAD official source</body></html>",
            )

        html, failure = await self._fetch_with_handler(handler, url="https://www2.daad.de/start")
        self.assertIsNone(failure)
        self.assertIn("DAAD official source", html)
        self.assertEqual(requested_hosts, ["www2.daad.de", "www.daad.de"])

    def test_source_verifier_redirect_allowlist_reports_status_and_target(self):
        from scripts.live_source_verification import _safe_redirect_target

        for host in ("daad.de", "www.daad.de", "www2.daad.de", "daad.pk", "www.daad.pk"):
            with self.subTest(host=host):
                target = _safe_redirect_target(
                    "https://www2.daad.de/start", f"https://{host}/programme", "www2.daad.de", 302,
                )
                self.assertEqual(target, f"https://{host}/programme")

        blocked_targets = (
            "https://attacker.example/away",
            "http://www.daad.de/insecure",
            "https://www.daad.de:8443/alternate",
            "https://127.0.0.1/private",
        )
        for target in blocked_targets:
            with self.subTest(target=target):
                with self.assertRaisesRegex(ValueError, r"http_status=302.*redirect_target=") as context:
                    _safe_redirect_target("https://www2.daad.de/start", target, "www2.daad.de", 302)
                self.assertIn(target, str(context.exception))

        with self.assertRaisesRegex(ValueError, r"http_status=302.*redirect_target="):
            _safe_redirect_target("https://provider.example/start", "https://www.daad.de/away", "provider.example", 302)


class LiveDiscoveryFairnessRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_many_slow_sources_do_not_starve_a_fast_source(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        from app import live_discovery

        slow_sources = tuple(
            {
                "name": f"Slow official source {index}",
                "official_url": f"https://slow{index}.example/scholarships",
                "source_type": "official_index",
                "country": "Germany",
            }
            for index in range(60)
        )
        fast_source = {
            "name": "HAW Kiel – Deutschlandstipendium",
            "official_url": "https://fast.example/scholarships",
            "source_type": "official_programme",
            "country": "Germany",
        }
        gate = asyncio.Event()

        async def fake_fetch(_client, url, allowed_source_url=None):
            if "fast.example" in url:
                return (
                    "<html><body><main><h1>Fast Scholarship</h1>"
                    "<p>Eligibility: Students must be enrolled in a degree programme.</p>"
                    "<p>Funding: Monthly stipend.</p></main></body></html>",
                    None,
                )
            await gate.wait()
            return None, None

        with (
            patch.object(live_discovery, "GERMANY_SOURCES", slow_sources + (fast_source,)),
            patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 2.0),
            patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=fake_fetch)),
        ):
            rows = await live_discovery.discover_live_scholarships()
            report = live_discovery.get_last_discovery_report()

        self.assertEqual([row["title"] for row in rows], ["Fast Scholarship"])
        self.assertNotIn("HAW Kiel – Deutschlandstipendium", report["timed_out_sources"])

    def test_home_and_doctoral_generic_titles_are_rejected(self):
        from app.live_discovery import _is_promotable_source_page

        for title in ("Home - Scholarship and Culture", "Doctoral scholarship"):
            with self.subTest(title=title):
                self.assertFalse(
                    _is_promotable_source_page({"title": title}, {"source_type": "official_programme"})
                )

    async def test_report_labels_blocked_and_unavailable_sources_explicitly(self):
        from unittest.mock import AsyncMock, patch
        from app import live_discovery

        sources = (
            {
                "name": "Blocked provider",
                "official_url": "https://blocked.example/scholarships",
                "source_type": "official_index",
                "country": "Germany",
            },
            {
                "name": "Unavailable provider",
                "official_url": "https://unavailable.example/scholarships",
                "source_type": "official_index",
                "country": "Germany",
            },
        )

        async def fake_fetch(_client, url, allowed_source_url=None):
            if "blocked.example" in url:
                return None, {
                    "error_category": "http_error",
                    "http_status": 403,
                    "redirect_target": None,
                    "message": "HTTP 403",
                }
            return None, {
                "error_category": "http_error",
                "http_status": 503,
                "redirect_target": None,
                "message": "HTTP 503",
            }

        with (
            patch.object(live_discovery, "GERMANY_SOURCES", sources),
            patch.object(live_discovery, "DISCOVERY_BUDGET_SECONDS", 2.0),
            patch.object(live_discovery, "_fetch_discovery_page", new=AsyncMock(side_effect=fake_fetch)),
        ):
            await live_discovery.discover_live_scholarships()
            report = live_discovery.get_last_discovery_report()

        self.assertEqual(report["blocked_sources"], ["Blocked provider"])
        self.assertEqual(
            set(report["sources_with_unavailable_pages"]),
            {"Blocked provider", "Unavailable provider"},
        )
        issues = {entry["source_name"]: entry for entry in report["source_issues"]}
        self.assertEqual(issues["Blocked provider"]["reason"], "blocked")
        self.assertEqual(issues["Blocked provider"]["http_status"], 403)
        self.assertEqual(issues["Unavailable provider"]["reason"], "temporarily_unavailable")
        self.assertEqual(issues["Unavailable provider"]["http_status"], 503)


    def test_tuebingen_stibet_awards_use_distinct_official_section_fragments(self):
        from app.live_discovery import _source_candidate_title, _source_page_urls

        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "University of Tübingen – DAAD STIBET Grants"
        )
        urls = source["programme_urls"]
        self.assertEqual(
            _source_page_urls(source),
            [*urls, source["official_url"]],
        )
        self.assertEqual(
            [_source_candidate_title(source, url) for url in urls],
            [
                "DAAD STIBET Study Completion Grant",
                "DAAD STIBET Engagement Grant",
                "DAAD STIBET Equal Opportunity Grant",
            ],
        )
        self.assertEqual(len({_opportunity_id(url) for url in urls}), 3)



    def test_programme_specific_funding_override_is_scoped_and_evidenced(self):
        page = ExtractedPage(
            title="Example Scholarship",
            description="Scholarship support for eligible students.",
            provider_name="Example Foundation",
            fields={"funding_summary": "Scraped but incomplete amount."},
            evidence=[("funding_summary", "Scraped but incomplete amount.")],
            evidence_sources={
                ("funding_summary", "Scraped but incomplete amount."):
                    "https://example.org/programme",
            },
            application_status="unknown",
            applicant_category="student",
        )
        source = {
            "name": "Example Foundation",
            "official_url": "https://example.org",
            "source_type": "official_index",
            "programme_funding_summary_overrides": {
                "https://example.org/programme-a": "€300 per month.",
            },
            "programme_funding_summary_evidence_urls": {
                "https://example.org/programme-a": "https://example.org/funding",
            },
        }

        overridden = _as_record(page, source, "https://example.org/programme-a")
        unchanged = _as_record(page, source, "https://example.org/programme-b")

        self.assertEqual(overridden["funding_summary"], "€300 per month.")
        override_evidence = [
            item for item in overridden["evidence"]
            if item["field_name"] == "funding_summary"
        ]
        self.assertEqual(len(override_evidence), 1)
        self.assertEqual(override_evidence[0]["evidence_url"], "https://example.org/funding")
        self.assertEqual(unchanged["funding_summary"], "Scraped but incomplete amount.")
        self.assertEqual(
            unchanged["evidence"][0]["evidence_url"],
            "https://example.org/programme",
        )

    def test_tuebingen_recurring_deadline_schedule_is_attached_to_each_award(self):
        from datetime import date

        page = ExtractedPage(
            title="DAAD STIBET Study Completion Grant",
            description="Funding for international students near completion.",
            provider_name="University of Tübingen",
            fields={},
            criteria=[("ineligibility", "Ineligibility", "German citizens are excluded.")],
            application_status="unknown",
            applicant_category="student",
        )
        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "University of Tübingen – DAAD STIBET Grants"
        )
        record = _as_record(
            page,
            source,
            source["programme_urls"][0],
            today=date(2027, 1, 1),
        )

        self.assertEqual(
            record["application_schedule_text"],
            source["application_schedule_text"],
        )
        schedule_evidence = [
            item for item in record["evidence"]
            if item["field_name"] == "application_schedule_text"
        ]
        self.assertEqual(len(schedule_evidence), 1)
        self.assertEqual(
            schedule_evidence[0]["evidence_url"],
            "https://uni-tuebingen.de/en/273324",
        )



if __name__ == "__main__":
    unittest.main()
