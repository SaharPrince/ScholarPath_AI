import unittest
from urllib.parse import urlparse

from app.source_catalog import GERMANY_SOURCES, OFFICIAL_DISCOVERY_TARGETS


class OfficialDiscoveryTargetTests(unittest.TestCase):
    def test_every_configured_source_is_an_official_germany_source(self) -> None:
        self.assertGreaterEqual(len(GERMANY_SOURCES), 15)
        for source in GERMANY_SOURCES:
            with self.subTest(source=source["name"]):
                self.assertEqual(source["country"], "Germany")
                self.assertEqual(urlparse(source["official_url"]).scheme, "https")
                self.assertTrue(source["name"].strip())
                programme_urls = source.get("programme_urls", ())
                programme_titles = source.get("programme_titles", {})
                self.assertTrue(set(programme_titles).issubset(set(programme_urls)))
                for programme_title in programme_titles.values():
                    self.assertTrue(programme_title.strip())
                for programme_url in programme_urls:
                    self.assertEqual(urlparse(programme_url).scheme, "https")
                    self.assertEqual(
                        urlparse(programme_url).hostname,
                        urlparse(source["official_url"]).hostname,
                    )

    def test_multi_programme_hss_and_naumann_indexes_are_not_single_awards(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        self.assertEqual(
            sources["Hanns Seidel Foundation – Scholarships"]["source_type"],
            "official_index",
        )
        self.assertEqual(
            sources["Friedrich Naumann Foundation – Scholarships"]["source_type"],
            "official_index",
        )
        self.assertNotIn("eligibility_urls", sources["Hanns Seidel Foundation – Scholarships"])

    def test_hss_declares_specific_programmes_without_merging_broad_eligibility(self) -> None:
        hss = next(source for source in GERMANY_SOURCES if source["name"].startswith("Hanns Seidel"))
        self.assertNotIn("eligibility_urls", hss)
        self.assertEqual(
            hss["programme_urls"],
            (
                "https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/",
                "https://www.hss.de/stipendium/foerderung/journalistisches-foerderprogramm/",
            ),
        )
        self.assertEqual(
            hss["programme_titles"]["https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/"],
            "Hanns Seidel Scholarship for Apprentices",
        )
        self.assertEqual(hss["source_type"], "official_index")

    def test_evangelisches_student_and_doctoral_programmes_are_separate(self) -> None:
        source = next(
            source for source in GERMANY_SOURCES
            if source["name"].startswith("Evangelisches Studienwerk")
        )
        self.assertEqual(source["source_type"], "official_index")
        self.assertEqual(
            source["official_url"],
            "https://www.evstudienwerk.de/english/our-mission-statement/",
        )
        self.assertEqual(
            source["programme_urls"],
            (
                "https://www.evstudienwerk.de/english/scholarship-for-students/",
                "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/",
            ),
        )
        self.assertEqual(
            source["programme_titles"]["https://www.evstudienwerk.de/english/scholarship-for-students/"],
            "Evangelisches Studienwerk Scholarship for Students",
        )
        self.assertEqual(
            source["programme_titles"]["https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/"],
            "Evangelisches Studienwerk Doctoral Scholarship",
        )

    def test_avicenna_national_and_international_programmes_are_separate(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        self.assertEqual(
            sources["Avicenna Studienwerk – Scholarships and Funding Overview"]["official_url"],
            "https://www.avicenna-studienwerk.de/stipendium/",
        )
        self.assertEqual(
            sources["Avicenna Studienwerk – International Scholarship Programme"]["official_url"],
            "https://www.avicenna-studienwerk.de/internationales-stipendienprogramm/",
        )
        self.assertEqual(
            sources["Avicenna Studienwerk – Scholarships and Funding Overview"]["source_type"],
            "official_index",
        )
        self.assertEqual(
            sources["Avicenna Studienwerk – International Scholarship Programme"]["source_type"],
            "official_programme",
        )

    def test_university_funding_directories_are_not_individual_awards(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        self.assertEqual(
            sources["University of Würzburg – Scholarships by Target Group"]["source_type"],
            "official_index",
        )
        self.assertEqual(
            sources["University of Würzburg – Oskar Karl Forster Scholarship"]["official_url"],
            "https://www.uni-wuerzburg.de/en/stipendien/nach-zielgruppen/oskar-karl-forster-scholarship/",
        )
        self.assertEqual(
            sources["University of Würzburg – Romana Schott Scholarship"]["official_url"],
            "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/romana-schott-scholarships/",
        )
        self.assertEqual(
            sources["University of Würzburg – Oskar Karl Forster Scholarship"]["source_type"],
            "official_programme",
        )
        self.assertEqual(
            sources["University of Würzburg – Romana Schott Scholarship"]["source_type"],
            "official_programme",
        )



    def test_wuerzburg_stibet_i_awards_are_separate_section_targets(self) -> None:
        source = next(
            source for source in GERMANY_SOURCES
            if source["name"] == "University of Würzburg – International Student Scholarships (STIBET I)"
        )
        base = "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/"
        study_url = base + "#c765762"
        equal_url = base + "#c1264789"
        self.assertEqual(source["source_type"], "official_index")
        self.assertEqual(source["official_url"], base)
        self.assertEqual(source["provider_name"], "University of Würzburg")
        self.assertEqual(source["programme_urls"], (study_url, equal_url))
        self.assertEqual(
            source["programme_titles"],
            {
                study_url: "University of Würzburg – DAAD STIBET I Study Completion Grant",
                equal_url: "University of Würzburg – DAAD STIBET I Equal Opportunities Scholarship",
            },
        )
        self.assertNotEqual(study_url, equal_url)

    def test_wuerzburg_faculty_of_medicine_scholarship_page_remains_an_index(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        directory = sources["University of Würzburg – Faculty of Medicine Scholarships"]
        self.assertEqual(directory["source_type"], "official_index")
        self.assertEqual(
            directory["official_url"],
            "https://www.med.uni-wuerzburg.de/en/service/stipendien/",
        )
        self.assertIn(
            "https://www.med.uni-wuerzburg.de/en/international/studienaufenthalt-im-ausland/sprachliche-voraussetzungen-und-sprachliche-vorbereitung/",
            directory["exclude_candidate_urls"],
        )

    def test_broad_provider_and_research_funding_pages_are_indexes(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        expected_indexes = (
            "German Federal Foreign Office – Scholarship Providers",
            "Friedrich Ebert Foundation – Study Funding",
            "Rosa Luxemburg Foundation – Scholarship Department",
            "Catholic Academic Exchange Service (KAAD)",
            "Alexander von Humboldt Foundation – Funding",
            "German Research Foundation (DFG) – Research Funding Programmes",
            "University of Kiel – Scholarships",
        )
        self.assertEqual(
            sources["University of Kiel – Deutschlandstipendium"]["official_url"],
            "https://deutschlandstipendium-cau-kiel.de/en/",
        )
        self.assertEqual(
            sources["University of Kiel – Deutschlandstipendium"]["source_type"],
            "official_programme",
        )
        self.assertEqual(
            sources["University of Kiel – Deutschlandstipendium"]["provider_name"],
            "Kiel University",
        )
        self.assertEqual(
            sources["University of Kiel – Deutschlandstipendium"]["eligibility_urls"],
            ("https://deutschlandstipendium-cau-kiel.de/en/infos-fuer-stipendiatinnen/",),
        )
        for name in expected_indexes:
            with self.subTest(source=name):
                self.assertEqual(sources[name]["source_type"], "official_index")

    def test_discovery_targets_belong_to_configured_sources(self) -> None:
        source_urls = {source["official_url"] for source in GERMANY_SOURCES}
        for source_url, candidate_url, title in OFFICIAL_DISCOVERY_TARGETS:
            with self.subTest(candidate_url=candidate_url):
                self.assertIn(source_url, source_urls)
                self.assertTrue(title.strip())
                self.assertEqual(urlparse(source_url).scheme, "https")
                self.assertEqual(urlparse(candidate_url).scheme, "https")
                self.assertEqual(urlparse(source_url).hostname, urlparse(candidate_url).hostname)

    def test_target_urls_are_unique_per_source(self) -> None:
        keys = [(source_url, candidate_url) for source_url, candidate_url, _ in OFFICIAL_DISCOVERY_TARGETS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_humboldt_index_keeps_its_curated_foundation_identity(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        humboldt = sources["Alexander von Humboldt Foundation – Funding"]
        self.assertEqual(humboldt["provider_name"], "Alexander von Humboldt Foundation")
        self.assertEqual(humboldt["source_type"], "official_index")

    def test_research_funding_indexes_are_not_awards(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        humboldt = sources["Alexander von Humboldt Foundation – Funding"]
        dfg = sources["German Research Foundation (DFG) – Research Funding Programmes"]
        self.assertEqual(humboldt["source_type"], "official_index")
        self.assertEqual(dfg["source_type"], "official_index")
        self.assertEqual(
            humboldt["programme_urls"],
            ("https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship",),
        )
        self.assertNotIn("programme_urls", dfg)

    def test_haw_kiel_and_fu_berlin_are_separate_official_programmes(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        haw = sources["HAW Kiel – Deutschlandstipendium"]
        fu = sources["Freie Universität Berlin – Deutschlandstipendium"]
        self.assertEqual(haw["source_type"], "official_programme")
        self.assertEqual(fu["source_type"], "official_programme")
        self.assertEqual(haw["official_url"], "https://www.haw-kiel.de/en/studium/studieninteressierte/studienfinanzierung-stipendien/deutschlandstipendium/stipendiatin-werden/")
        self.assertEqual(fu["official_url"], "https://www.fu-berlin.de/en/sites/deutschlandstipendium/index.html")

    def test_tuebingen_short_urls_exclude_legacy_duplicate_paths(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        deutschland = sources["University of Tübingen – Deutschlandstipendium"]
        stibet = sources["University of Tübingen – DAAD STIBET Grants"]

        self.assertIn(
            "https://uni-tuebingen.de/en/study/student-life/student-finances/deutschlandstipendium-scholarships",
            deutschland["exclude_candidate_urls"],
        )
        self.assertIn(
            "https://uni-tuebingen.de/en/international/study-in-tuebingen/degree-seeking-students/getting-started-and-orientation-for-international-students/stibet-grants/",
            stibet["exclude_candidate_urls"],
        )
        self.assertEqual(deutschland["official_url"], "https://uni-tuebingen.de/en/21268")
        self.assertEqual(stibet["official_url"], "https://uni-tuebingen.de/en/273324")

    def test_regensburg_and_tuebingen_deutschlandstipendium_are_individual_programmes(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        regensburg = sources["University of Regensburg – Deutschlandstipendium"]
        tuebingen = sources["University of Tübingen – Deutschlandstipendium"]
        self.assertEqual(regensburg["source_type"], "official_programme")
        self.assertEqual(
            regensburg["official_url"],
            "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students",
        )
        self.assertEqual(tuebingen["source_type"], "official_programme")
        self.assertEqual(
            tuebingen["official_url"],
            "https://uni-tuebingen.de/en/21268",
        )

    def test_goettingen_deutschlandstipendium_is_a_separate_official_programme(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        source = sources["University of Göttingen – Deutschlandstipendium"]
        self.assertEqual(source["source_type"], "official_programme")
        self.assertEqual(
            source["official_url"],
            "https://uni-goettingen.de/en/218535.html",
        )

    def test_new_german_university_funding_pages_are_classified_without_merging_awards(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        expected = {
            "University of Regensburg – International Office Study Grant and Funding": (
                "official_index",
                "https://www.uni-regensburg.de/en/international/coming-to-regensburg/pursuing-a-degree-program/funding",
            ),
            "University of Tübingen – DAAD STIBET Grants": (
                "official_index",
                "https://uni-tuebingen.de/en/273324",
            ),
            "University of Göttingen – Scholarships and Funding for International Students": (
                "official_index",
                "https://uni-goettingen.de/en/575849.html",
            ),
            "University of Göttingen – Niedersachsenstipendium": (
                "official_programme",
                "https://uni-goettingen.de/en/306042.html",
            ),
            "University of Göttingen – DAAD Award and Scholarship for Exceptional Commitment": (
                "official_index",
                "https://uni-goettingen.de/en/689526.html",
            ),
        }
        for name, (source_type, url) in expected.items():
            with self.subTest(source=name):
                self.assertEqual(sources[name]["source_type"], source_type)
                self.assertEqual(sources[name]["official_url"], url)

    def test_goettingen_individual_funding_programmes_are_separate_sources(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        expected = {
            "University of Göttingen – Academic Degree Bursaries for International Students": (
                "https://www.uni-goettingen.de/en/516679.html",
            ),
            "University of Göttingen – Emergency Grants for Students in Financial Difficulty": (
                "https://www.uni-goettingen.de/en/516678.html",
            ),
        }
        for name, (url,) in expected.items():
            with self.subTest(source=name):
                self.assertEqual(sources[name]["source_type"], "official_programme")
                self.assertEqual(sources[name]["official_url"], url)

        # The university's old Santander detail URL now serves a privacy notice,
        # while its funding index lists only the expired summer 2026 call.
        self.assertNotIn(
            "University of Göttingen – Santander Sorgenfrei Scholarship 2026/2027",
            sources,
        )
        goettingen_index = sources[
            "University of Göttingen – Scholarships and Funding for International Students"
        ]
        self.assertIn(
            "https://uni-goettingen.de/en/707360.html",
            goettingen_index.get("exclude_candidate_urls", ()),
        )

    def test_goettingen_outgoing_promos_and_dead_funding_page_are_not_added(self) -> None:
        urls = {source["official_url"] for source in GERMANY_SOURCES}
        self.assertNotIn("https://www.uni-goettingen.de/en/164293.html", urls)
        self.assertNotIn("https://www.uni-goettingen.de/en/408359.html", urls)

    def test_klu_scholarships_and_financial_aid_page_is_an_index(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        klu = sources["Kühne Logistics University – Scholarships and Financial Aid"]
        self.assertEqual(klu["source_type"], "official_index")
        self.assertEqual(
            klu["official_url"],
            "https://www.klu.org/student-life/student-services/scholarships-financial-aid",
        )

    def test_klu_deutschlandstipendium_is_a_separate_official_programme(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        klu = sources["Kühne Logistics University – Deutschlandstipendium"]
        self.assertEqual(klu["source_type"], "official_programme")
        self.assertEqual(
            klu["official_url"],
            "https://www.klu.org/about-klu/student-services/scholarships/deutschlandstipendium",
        )

    def test_thws_stibet_i_is_a_separate_official_programme(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        source = sources["Technical University of Applied Sciences Würzburg-Schweinfurt"]
        self.assertEqual(source["source_type"], "official_programme")
        self.assertEqual(
            source["official_url"],
            "https://international.thws.de/en/thws-international/ways-to-thws/formalities-and-finances/scholarships/",
        )
        self.assertEqual(source["title"], "DAAD STIBET I Scholarship for International Students")
        self.assertEqual(
            source["provider_name"],
            "Technical University of Applied Sciences Würzburg-Schweinfurt",
        )
        self.assertEqual(source["country"], "Germany")

    def test_blocked_and_interim_redirect_sources_are_pruned(self) -> None:
        urls = [source["official_url"] for source in GERMANY_SOURCES]
        names = {source["name"] for source in GERMANY_SOURCES}
        for host in ("tu.berlin", "deutschlandstipendium.de", "kas.de", "daad.de", "daad.pk"):
            with self.subTest(host=host):
                self.assertFalse(any(host in url for url in urls))
        self.assertNotIn("Deutschlandstipendium – Federal Scholarship Programme", names)
        self.assertNotIn("Konrad Adenauer Foundation – International Scholarships", names)

    def test_kaad_programmes_remain_separate_sources(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        kaad = sources["Catholic Academic Exchange Service (KAAD)"]
        self.assertEqual(kaad["source_type"], "official_index")
        self.assertEqual(
            kaad["programme_urls"],
            (
                "https://www.kaad.de/en/stipendien/stipendienprogramm-1",
                "https://www.kaad.de/en/stipendien/stipendienprogramm-2",
            ),
        )
        self.assertNotEqual(
            kaad["programme_titles"][kaad["programme_urls"][0]],
            kaad["programme_titles"][kaad["programme_urls"][1]],
        )


    def test_tuebingen_stibet_grants_are_separate_section_targets(self) -> None:
        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "University of Tübingen – DAAD STIBET Grants"
        )
        base = "https://uni-tuebingen.de/en/273324"
        expected = {
            base + "#c2171631": "DAAD STIBET Study Completion Grant",
            base + "#c2171637": "DAAD STIBET Engagement Grant",
            base + "#c2171646": "DAAD STIBET Equal Opportunity Grant",
        }
        self.assertEqual(source["source_type"], "official_index")
        self.assertEqual(source["provider_name"], "University of Tübingen")
        self.assertEqual(source["programme_urls"], tuple(expected))
        self.assertEqual(source["programme_titles"], expected)
        self.assertEqual(set(source["programme_provider_names"].values()), {"University of Tübingen"})
        self.assertEqual(
            set(source["programme_source_names"].values()),
            {
                "University of Tübingen – DAAD STIBET Study Completion Grant",
                "University of Tübingen – DAAD STIBET Engagement Grant",
                "University of Tübingen – DAAD STIBET Equal Opportunity Grant",
            },
        )



    def test_curated_funding_overrides_have_official_evidence_and_no_translation_duplicate(self) -> None:
        sources = {source["name"]: source for source in GERMANY_SOURCES}

        boell = sources["Heinrich Böll Foundation – Scholarships"]
        self.assertIn("€992", boell["funding_summary_override"])
        self.assertIn("€1,500", boell["funding_summary_override"])
        self.assertEqual(
            boell["funding_summary_evidence_url"],
            "https://www.boell.de/en/2025/05/14/financial-support",
        )

        fes = sources["Friedrich Ebert Foundation – Study Funding"]
        apprentice_url = "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende"
        self.assertIn("€300", fes["programme_funding_summary_overrides"][apprentice_url])

        naumann = sources["Friedrich Naumann Foundation – Scholarships"]
        self.assertEqual(
            set(naumann["programme_funding_summary_overrides"]),
            set(naumann["programme_urls"]),
        )

        rosa = sources["Rosa Luxemburg Foundation – Scholarship Department"]
        self.assertIn(
            "https://www.rosalux.de/en/foundation/studienwerk/scholarships/study-scholarship",
            rosa["exclude_candidate_urls"],
        )
        self.assertIn(
            "https://www.rosalux.de/en/foundation/studienwerk/scholarships/doctoral-scholarship",
            rosa["exclude_candidate_urls"],
        )
        self.assertIn("€992", rosa["programme_funding_summary_overrides"][rosa["programme_urls"][0]])
        self.assertIn("€1,500", rosa["programme_funding_summary_overrides"][rosa["programme_urls"][1]])
        self.assertIn(
            "€300",
            rosa["programme_funding_summary_overrides"]["https://www.rosalux.de/berufliche-bildung"],
        )
        self.assertEqual(
            rosa["programme_funding_summary_evidence_urls"]["https://www.rosalux.de/berufliche-bildung"],
            "https://www.rosalux.de/berufliche-bildung/faq-berufliche-bildung",
        )

        fu = sources["Freie Universität Berlin – Deutschlandstipendium"]
        self.assertIn("€300", fu["funding_summary_override"])

        tuebingen = sources["University of Tübingen – DAAD STIBET Grants"]
        self.assertIn("15 February", tuebingen["application_schedule_text"])
        self.assertEqual(
            tuebingen["application_schedule_url"],
            "https://uni-tuebingen.de/en/273324",
        )



if __name__ == "__main__":
    unittest.main()
