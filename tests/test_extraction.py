from datetime import date
from app.extraction import (
    ExtractedPage,
    VILLIGST_DOCTORAL_FAQ_URL,
    FES_APPRENTICESHIP_FAQ_URL,
    HEINRICH_BOLL_FAQ_URL,
    HEINRICH_BOLL_APPLICATION_URL,
    _augment_heinrich_boll_faq,
    OSKAR_KARL_FORSTER_URL,
    ROMANA_SCHOTT_URL,
    _augment_oskar_karl_forster,
    _augment_romana_schott,
    AMEND_SCHOLARSHIP_URL,
    AMEND_FUNDING_GUIDELINES_URL,
    _augment_amend_medical_scholarship,
    _augment_villigst_doctoral_faq,
    _augment_fes_apprenticeship_faq,
    KIEL_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_kiel_deutschlandstipendium,
    HAW_KIEL_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_haw_kiel_deutschlandstipendium,
    FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_fu_berlin_deutschlandstipendium,
    KLU_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_klu_deutschlandstipendium,
    REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_regensburg_deutschlandstipendium,
    TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL,
    _augment_tuebingen_deutschlandstipendium,
    GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL,
    _augment_goettingen_niedersachsenstipendium,

    GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL,
    GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GUIDELINES_URL,
    GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GERMAN_URL,
    _augment_goettingen_deutschlandstipendium,
    augment_curated_programme,
)
import sqlite3
import unittest
from bs4 import BeautifulSoup

from app.extraction import (
    _clean, _classify_application_status, _classify_applicant_category, _classify_eligibility_statement,
    _find_labeled_text, _find_provider_statement,
    _safe_official_origin, _fetch_page, MAX_RESPONSE_BYTES,
    _is_hec_knowledge_corridor_overview_url,
    _is_generic_title, _parse_deadline_date, _find_application_url, _is_mandatory_criterion, _extract_description_criteria, _split_criteria_statements, extract_criteria_from_html, parse_scholarship_page, _save_evidence, _parse_hec_knowledge_corridor, _remove_site_chrome,
)


class RecurringDeadlineParsingTests(unittest.TestCase):
    def test_annual_yearless_deadlines_resolve_to_the_next_published_occurrence(self):
        text = "The application deadline is March 31 and September 30 of each year."

        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 1, 2)),
            "2027-03-31",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 4, 1)),
            "2027-09-30",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 10, 1)),
            "2028-03-31",
        )
        self.assertEqual(
            _parse_deadline_date(
                "The application deadline is 29 February of each year.",
                today=date(2027, 1, 2),
            ),
            "2028-02-29",
        )

    def test_yearless_deadlines_are_not_rolled_forward_without_recurrence_evidence(self):
        self.assertIsNone(
            _parse_deadline_date(
                "The application deadline is March 31 and September 30.",
                today=date(2027, 1, 2),
            )
        )

    def test_annual_application_window_returns_its_next_closing_date(self):
        text = (
            "The official application portal is open from 1 - 30 April and "
            "from 1 - 31 October each year."
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 1, 2)),
            "2027-04-30",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 9, 15)),
            "2027-10-31",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 11, 1)),
            "2028-04-30",
        )

    def test_semester_application_window_returns_its_next_closing_date(self):
        text = (
            "Application period in a summer semester is from 1st of April "
            "till 30th of May. Application period in a winter semester is "
            "from 1st October till 5th of November."
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 1, 2)),
            "2027-05-30",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 6, 1)),
            "2027-11-05",
        )
        self.assertEqual(
            _parse_deadline_date(text, today=date(2027, 4, 15)),
            "2027-05-30",
        )

    def test_one_off_yearless_window_does_not_create_a_deadline(self):
        self.assertIsNone(
            _parse_deadline_date(
                "Applications are open from 1 April to 30 May.",
                today=date(2027, 1, 2),
            )
        )


class LabeledFieldExtractionBoundaryTests(unittest.TestCase):
    def test_field_label_must_begin_the_content_node(self):
        soup = BeautifulSoup(
            """
            <main>
              <p>For more details, application deadline: 15 June 2027.</p>
              <p>Application deadline: 30 June 2027.</p>
            </main>
            """,
            "html.parser",
        )
        self.assertEqual(
            _find_labeled_text(soup, ("application deadline",), "deadline_text"),
            "30 June 2027.",
        )

    def test_label_does_not_take_a_value_from_a_later_section(self):
        soup = BeautifulSoup(
            """
            <main>
              <p>Application deadline</p>
              <h2>Other information</h2>
              <p>Applications close on 30 June 2027.</p>
            </main>
            """,
            "html.parser",
        )
        self.assertIsNone(
            _find_labeled_text(soup, ("application deadline",), "deadline_text")
        )

    def test_embedded_label_without_a_standalone_field_is_not_extracted(self):
        soup = BeautifulSoup(
            "<main><p>For more details, application deadline: 15 June 2027.</p></main>",
            "html.parser",
        )
        self.assertIsNone(
            _find_labeled_text(soup, ("application deadline",), "deadline_text")
        )


class OfficialExtractionOriginTests(unittest.TestCase):
    def test_accepts_public_standard_https_dns_origins(self):
        self.assertEqual(
            _safe_official_origin("https://www.daad.de/en/"),
            ("www.daad.de", 443),
        )
        self.assertEqual(
            _safe_official_origin("https://WWW.DAAD.DE:443/path"),
            ("www.daad.de", 443),
        )

    def test_rejects_insecure_or_nonstandard_origins(self):
        for url in (
            "http://www.daad.de/",
            "https://user:pass@www.daad.de/",
            "https://www.daad.de:8443/",
            "https://localhost/",
            "https://router.localhost/",
            "https://service.local/",
            "https://db.internal/",
            "https://127.0.0.1/",
            "https://[::1]/",
            "https://internal/",
        ):
            with self.subTest(url=url):
                self.assertIsNone(_safe_official_origin(url))

    def test_hec_corridor_special_case_requires_exact_official_host_and_path(self):
        self.assertTrue(_is_hec_knowledge_corridor_overview_url(
            "https://www.hec.gov.pk/english/US-PakCorridor/Pages/Default.aspx"
        ))
        self.assertTrue(_is_hec_knowledge_corridor_overview_url(
            "https://hec.gov.pk/english/US-PakCorridor/Pages/Default.aspx"
        ))
        for url in (
            "https://hec.gov.pk.attacker.example/english/US-PakCorridor/Pages/Default.aspx",
            "https://attacker-hec.gov.pk/english/US-PakCorridor/Pages/Default.aspx",
            "https://www.hec.gov.pk.attacker.example/english/US-PakCorridor/Pages/Default.aspx",
            "https://www.hec.gov.pk/other/Default.aspx",
            "not a url",
        ):
            with self.subTest(url=url):
                self.assertFalse(_is_hec_knowledge_corridor_overview_url(url))

    def test_candidate_must_match_configured_source_origin(self):
        source = "https://www.daad.de/en/"
        self.assertEqual(
            _safe_official_origin("https://www.daad.de/scholarships/"),
            _safe_official_origin(source),
        )
        self.assertNotEqual(
            _safe_official_origin("https://evil.example/"),
            _safe_official_origin(source),
        )


class _FakePageResponse:
    def __init__(self, *, status_code=200, url="https://www.daad.de/page", content_type="text/html; charset=utf-8", chunks=None, encoding="utf-8"):
        self.status_code = status_code
        self.url = url
        self.headers = {"content-type": content_type}
        self.encoding = encoding
        self._chunks = list(chunks if chunks is not None else [b"<html>ok</html>"])

    async def aiter_bytes(self):
        for chunk in self._chunks:
            yield chunk


class _FakePageStream:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _FakePageClient:
    def __init__(self, response):
        self.response = response
        self.requested_url = None

    def stream(self, method, url):
        self.requested_url = url
        return _FakePageStream(self.response)


class OfficialExtractionFetchTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_candidate_outside_configured_source_before_network_request(self):
        client = _FakePageClient(_FakePageResponse())
        html, error = await _fetch_page(
            client,
            "https://attacker.example/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(html)
        self.assertIn("outside its configured official HTTPS origin", error)
        self.assertIsNone(client.requested_url)

    async def test_rejects_response_whose_final_url_changes_origin(self):
        client = _FakePageClient(
            _FakePageResponse(url="https://attacker.example/landing")
        )
        html, error = await _fetch_page(
            client,
            "https://www.daad.de/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(html)
        self.assertIn("Cross-origin redirect", error)

    async def test_rejects_non_html_response(self):
        client = _FakePageClient(
            _FakePageResponse(content_type="application/pdf")
        )
        html, error = await _fetch_page(
            client,
            "https://www.daad.de/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(html)
        self.assertIn("did not return HTML", error)

    async def test_rejects_body_over_limit_even_without_content_length(self):
        client = _FakePageClient(
            _FakePageResponse(chunks=[b"x" * (MAX_RESPONSE_BYTES + 1)])
        )
        html, error = await _fetch_page(
            client,
            "https://www.daad.de/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(html)
        self.assertIn("exceeded the response size limit", error)

    async def test_unsupported_charset_falls_back_to_utf8_with_replacement(self):
        client = _FakePageClient(
            _FakePageResponse(
                chunks=[b"<html>caf\xc3\xa9</html>"],
                encoding="not-a-real-codec",
            )
        )
        html, error = await _fetch_page(
            client,
            "https://www.daad.de/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(error)
        self.assertEqual(html, "<html>café</html>")

    async def test_accepts_bounded_html_from_configured_origin(self):
        client = _FakePageClient(
            _FakePageResponse(chunks=[b"<html>", b"<body>official</body></html>"])
        )
        html, error = await _fetch_page(
            client,
            "https://www.daad.de/page",
            allowed_source_url="https://www.daad.de/",
        )
        self.assertIsNone(error)
        self.assertEqual(html, "<html><body>official</body></html>")


class ScholarshipPageExtractionTests(unittest.TestCase):
    def test_avicenna_international_programme_extracts_requirements_and_closed_status(self):
        html = """
        <html><body><main>
          <h1>International Scholarship Programme (ISP)</h1>
          <p>The ISP supports international students and doctoral candidates studying in Germany.</p>
          <p>Eine Bewerbung ist aktuell nicht möglich.</p>
          <h2>Bewerbungsvoraussetzungen</h2>
          <ul>
            <li>Überdurchschnittliches Leistungspotential für das Studium und die Forschung.</li>
            <li>Masterstudium oder Promotion an einer staatlich anerkannten Hochschule in Deutschland.</li>
            <li>Praktische Ausbildung beim Islamkolleg Deutschland, sofern ein Theologiestudium angestrebt wird.</li>
          </ul>
          <p>Nicht förderfähig:</p>
          <ul><li>Bachelorstudium</li><li>Studium in Teilzeit</li></ul>
        </main></body></html>
        """
        parsed = parse_scholarship_page(
            html,
            "https://www.avicenna-studienwerk.de/internationales-stipendienprogramm/",
            "Avicenna Studienwerk – International Scholarship Programme",
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.application_status, "closed")
        self.assertTrue(any("Masterstudium oder Promotion" in item[2] for item in parsed.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "Bachelorstudium" in item[2] for item in parsed.criteria))

    def test_evangelisches_student_programme_extracts_english_requirements_heading(self):
        html = """
        <html><body><main>
          <h1>Scholarship for students</h1>
          <p>Evangelisches Studienwerk awards scholarships for students at universities in Germany.</p>
          <h2>Requirements for the application for a scholarship</h2>
          <ul>
            <li>Proven social commitment and suitability for the course of studies.</li>
            <li>Good German language skills for applicants without German citizenship.</li>
            <li>Valid qualification for university studies.</li>
            <li>Applicants must not have advanced beyond the third subject-related semester.</li>
          </ul>
        </main></body></html>
        """
        parsed = parse_scholarship_page(
            html,
            "https://www.evstudienwerk.de/english/scholarship-for-students/",
            "Evangelisches Studienwerk Scholarship for Students",
        )
        self.assertIsNotNone(parsed)
        self.assertGreaterEqual(len(parsed.criteria), 3)
        self.assertTrue(any("third subject-related semester" in item[2] for item in parsed.criteria))

    def test_evangelisches_doctoral_programme_extracts_its_separate_requirements(self):
        html = """
        <html><body><main>
          <h1>Scholarship for doctoral students</h1>
          <p>Evangelisches Studienwerk supports doctoral students from all disciplines.</p>
          <h2>Requirements for the application for doctoral scholarship support</h2>
          <ul>
            <li>Above-average study and examination performance.</li>
            <li>Degree giving entitlement to a doctorate.</li>
            <li>Admission to the doctorate by the university.</li>
            <li>Students with a foreign degree must be admitted to a university in Germany for a doctorate.</li>
          </ul>
        </main></body></html>
        """
        parsed = parse_scholarship_page(
            html,
            "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/",
            "Evangelisches Studienwerk Doctoral Scholarship",
        )
        self.assertIsNotNone(parsed)
        self.assertGreaterEqual(len(parsed.criteria), 3)
        self.assertTrue(any("Admission to the doctorate" in item[2] for item in parsed.criteria))

    def test_heinrich_boll_faq_adds_shared_and_route_specific_requirements_with_provenance(self):
        parsed = ExtractedPage(
            title="Heinrich Böll Scholarship for International Graduates and PhD Students",
            description=None,
            provider_name="Heinrich Böll Foundation",
        )
        faq = """
        <html><body><main>
          <p>International students or Bildungsausländer from EU and non-EU countries can apply if they already have a first professional degree such as a Bachelor's degree.</p>
          <p>International PhD candidates may apply after completing their graduate degree abroad, with a research topic, exposé, supervisor and initial preparatory work.</p>
          <p>Good German language skills (DSH II or B2) are required, even for English-taught programmes.</p>
          <p>We do not set any age limits for applicants.</p>
          <p>Priority will be given to international students and PhD candidates from DAC countries.</p>
          <p>We expect very good academic performance and civic engagement.</p>
          <p>Part-time degree programs are not eligible for funding.</p>
          <p>Any BAföG payments or funding from another institution must be discontinued prior to the start of the scholarship.</p>
          <p>We expect application documents in German. PhD candidates must write the abstract of their exposé in German.</p>
          <p>Only applications submitted via our online portal are accepted.</p>
        </main></body></html>
        """
        application = """
        <html><body><main>
          <p>Students of all disciplines may apply to study full-time at a state-recognized university.</p>
          <p>We only fund Master's programmes with a standard duration of four semesters or more.</p>
        </main></body></html>
        """
        result = _augment_heinrich_boll_faq(parsed, faq, application)
        self.assertIs(result, parsed)
        self.assertTrue(any(item[0] == "language_requirements" and "B2 or DSH II" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "age_limit" and "no age limit" in item[2].lower() for item in result.criteria))
        self.assertTrue(any(item[0] == "study_level" and "part-time" in item[2] for item in result.criteria))
        self.assertTrue(any("first degree" in item[2] for item in result.criteria))
        self.assertTrue(any("PhD applicants" in item[2] for item in result.criteria))
        self.assertTrue(any("at least four semesters" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" and "DAC countries" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" and "no fixed minimum" in item[2] for item in result.criteria))
        self.assertTrue(any("online application portal" in item[2] for item in result.criteria))
        self.assertTrue(any("discontinued before this scholarship begins" in item[2] for item in result.criteria))
        self.assertTrue(any("exposé abstract in German" in item[2] for item in result.criteria))
        for item in result.criteria:
            self.assertIn(result.criteria_sources[item], {HEINRICH_BOLL_FAQ_URL, HEINRICH_BOLL_APPLICATION_URL})
        self.assertTrue(all(not _is_mandatory_criterion(kind, text) for kind, _label, text in result.criteria if kind == "selection_criteria"))

    def test_oskar_karl_forster_augmentation_preserves_master_semester_exception_and_other_information(self):
        parsed = ExtractedPage("Oskar Karl Forster Scholarship", None, "University of Würzburg")
        html = """
        <html><body><main>
          <p>Enrolled gifted and needy students from the second semester onwards.</p>
          <p>The restrictive requirement of 2nd semester does not apply to students in Master's degree programmes.</p>
          <p>Enrolment at the University of Würzburg must be proven by presenting a current certificate of enrolment.</p>
          <p>Particularly outstanding academic achievements are NOT a prerequisite here.</p>
          <p>In principle, approximately 20 ECTS points per semester indicate continued successful study progress.</p>
          <p>The grant can only be claimed once.</p>
          <p>Foreign documents can only be utilised in officially certified translations or in English-language copies.</p>
          <p>As a rule, a one-time grant for the purchase of books or other learning materials in the amount of at least €100 to a maximum of €500 is awarded.</p>
          <p>In the case of an application for a grant for the purchase of books or other learning materials, the approval of a university lecturer regarding the appropriateness of the planned purchase is required.</p>
          <p>In exceptional cases, a grant for the printing costs of dissertations can be applied for.</p>
        </main></body></html>
        """
        result = _augment_oskar_karl_forster(parsed, html)
        self.assertTrue(any("second semester onwards" in item[2] and "Master's students" in item[2] for item in result.criteria))
        self.assertTrue(any("University of Würzburg" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "eligibility" and "financial need" in item[2].lower() for item in result.criteria))
        academic = next(item for item in result.criteria if item[1] == "Academic performance clarification")
        self.assertEqual(academic[0], "selection_criteria")
        self.assertFalse(_is_mandatory_criterion(academic[0], academic[2]))
        self.assertTrue(any("only once" in item[2] for item in result.criteria))
        self.assertTrue(any("certified translations" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "other_information" and "€100–€500" in item[2] and "not general living-cost funding" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Lecturer confirmation" for item in result.criteria))
        self.assertIn("One-time grant of €100–€500", result.fields["funding_summary"])
        self.assertTrue(all(result.evidence_sources[item] == OSKAR_KARL_FORSTER_URL for item in result.evidence))
        for item in result.criteria:
            self.assertEqual(result.criteria_sources[item], OSKAR_KARL_FORSTER_URL)


    def test_pruned_tu_berlin_page_is_not_augmented_as_a_curated_programme(self):
        html = """
        <html><body><main>
          <p>Regularly enrolled bachelor's and master's students who are already enrolled at TU Berlin at the beginning of the funding period and who are still studying within the standard period of study with at least two semesters remaining.</p>
          <p>New students who have applied and will commence their studies at TU Berlin in the winter semester.</p>
        </main></body></html>
        """
        result = augment_curated_programme(
            None,
            html,
            "https://www.tu.berlin/en/careerservice/d-stipendium/application/basic-principles",
            "TU Berlin Deutschlandstipendium",
            "TU Berlin",
        )
        self.assertTrue(result is None or result.criteria == [])

    def test_romana_schott_augmentation_records_nomination_process_without_personal_data(self):
        parsed = ExtractedPage("Romana Schott Scholarships", None, "University of Würzburg")
        html = """
        <html><body><main>
          <p>Scholarships are awarded to needy female students of all faculties.</p>
          <p>It is not possible to apply for a scholarship on one's own.</p>
          <p>Consultation between the student and a UFB staff member is obligatory.</p>
          <p>The application deadline is March 31 and September 30 of each year.</p>
          <p>The justification for the proposal must comment on suitability.</p>
          <p>The proposal form must be completed by the student.</p>
          <p>No benefits will be granted if you are not in need. No benefits will be paid for semesters of leave either.</p>
          <p>The duration of the sponsorship is generally three years. An application for an extension can be made.</p>
          <p>Female students without children receive 150.00 € per month.</p>
          <p>The funding is aimed at female students who, despite obstacles, have not been dissuaded from taking up a course of studies.</p>
        </main></body></html>
        """
        result = _augment_romana_schott(parsed, html)
        self.assertTrue(any("female students" in item[2] and "financial-need" in item[2] for item in result.criteria))
        self.assertTrue(any("cannot apply independently" in item[2] for item in result.criteria))
        self.assertTrue(any("31 March and 30 September" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "required_documents" and "expert justification" in item[2] for item in result.criteria))
        self.assertTrue(any("semesters of leave" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "other_information" and item[1] == "Programme focus" for item in result.criteria))
        self.assertTrue(any(item[0] == "other_information" and "three years" in item[2] for item in result.criteria))
        self.assertIn("€150 per month", result.fields["funding_summary"])
        self.assertTrue(all(result.criteria_sources[item] == ROMANA_SCHOTT_URL for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] == ROMANA_SCHOTT_URL for item in result.evidence))


    def test_amend_medical_scholarship_extracts_current_deadline_and_linked_foundation_rules(self):
        parsed = ExtractedPage("Amend Medical Scholarship", None, "University of Würzburg")
        html = """
        <html><body><main>
          <p>Förderung durch Amend-Stipendium ab dem SoSe 2027.</p>
          <p>Stipendien in Höhe von monatilich € 300,00 werden vergeben.</p>
          <p>Abiturdurchschnitt von mindestens 2,5.</p>
          <p>Das Physikum mit der Note "sehr gut" abgeschlossen.</p>
          <p>Während der Förderung regelmäßige Leistungsnachweise am Ende eines Semesters vorlegen.</p>
          <p>Förderung innerhalb der Regelstudiendauer ab Physikum.</p>
          <p>Bewerbungsschluss: 30.11.2026.</p>
          <p>Lebenslauf, Motivationsschreiben, Abiturzeugnis, Bescheinigung über das abgeschlossene Physikum und BAföG-Bescheid wenn Sie BAföG erhalten.</p>
          <p>The recipient must ensure that the university sets up an account for payments.</p>
          <a href="https://www.med.uni-wuerzburg.de/fileadmin/03000000/user_upload/dateien_studiendekanat/Stipendien/Foerdergrundsaetze_Studienstiftung_Amend_30.03.2015.pdf">Further information on funding principles</a>
        </main></body></html>
        """
        result = _augment_amend_medical_scholarship(parsed, html)
        self.assertIn("€300 per month", result.fields["funding_summary"])
        self.assertIn("30 November 2026", result.fields["deadline_text"])
        self.assertTrue(any(item[1] == "Abitur grade" for item in result.criteria))
        self.assertTrue(any(item[1] == "Physikum result" for item in result.criteria))
        self.assertTrue(any(item[1] == "Medical studies and dissertation project" for item in result.criteria))
        self.assertTrue(any(item[1] == "Ongoing academic progress" for item in result.criteria))
        self.assertTrue(any(item[0] == "required_documents" for item in result.criteria))
        dissertation = next(item for item in result.criteria if item[1] == "Medical studies and dissertation project")
        evidence = ("eligibility", dissertation[2])
        self.assertEqual(result.evidence_sources[evidence], AMEND_FUNDING_GUIDELINES_URL)
        self.assertTrue(all(result.criteria_sources[item] == AMEND_SCHOLARSHIP_URL for item in result.criteria))

    def test_regensburg_deutschlandstipendium_extracts_expired_call_and_study_rules(self):
        parsed = ExtractedPage("Regensburg Deutschlandstipendium", None, "University of Regensburg")
        html = """
        <html><body><main>
          <p>The selection process for the Deutschlandstipendium at the University of Regensburg for the funding period covering the summer semester 2027 and the winter semester 2027–28 will take place during the winter semester 2026–27.</p>
          <p>Start of the application period | 2 November 2026</p>
          <p>Application deadline | 15 November 2026</p>
          <p>You are enrolled on a degree programme at the University of Regensburg.</p>
          <p>Students on doctoral programmes are not eligible for funding.</p>
          <p>You are studying within the standard period of study.</p>
          <p>If you are about to start a degree programme at the University of Regensburg, you can take part in the selection procedure. However, you can only be funded if you actually take up this degree programme.</p>
          <p>The amount of the scholarship is 300.00 Eur per month.</p>
          <p>Scholarships are initially awarded for one year.</p>
          <p>Selection considers society commitment and willingness to take on responsibility.</p>
          <p>Required file attachments: valid Studiennachweis, certificate of higher education entrance qualification, proof of previous academic achievements.</p>
        </main></body></html>
        """
        result = _augment_regensburg_deutschlandstipendium(parsed, html)
        self.assertEqual(result.fields["deadline_date"], "2026-11-15")
        # The fixture deadline has passed by the current audit date (19 November 2026).
        self.assertEqual(result.fields["application_status"], "closed")
        self.assertEqual(result.application_status, "closed")
        self.assertIn("€300 per month", result.fields["funding_summary"])
        self.assertTrue(any(item[1] == "Study at the University of Regensburg" for item in result.criteria))
        self.assertTrue(any(item[1] == "Study duration" for item in result.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "doctoral" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" for item in result.criteria))
        self.assertTrue(any(item[0] == "required_documents" for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] == REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL for item in result.evidence))

    def test_tuebingen_deutschlandstipendium_keeps_grade_routes_and_exclusions_separate(self):
        parsed = ExtractedPage("Tübingen Deutschlandstipendium", None, "University of Tübingen")
        html = """
        <html><body><main>
          <p>Students in their first semester (Start WiSe 2026/27) with an outstanding average in their final year of school and university entrance qualification (not poorer than 1.40 in the German Abitur).</p>
          <p>Students in their second semester (Start SoSe 2026 or earlier) who have obtained outstanding results during their studies (average grade of studies to date 1.40 or better, in Law: at least 9 points).</p>
          <p>Students doing higher degrees (Master): You must show an average grade of 1.40 or better in your first degree.</p>
          <p>The Germany Scholarship does not support doctoral students, part-time students, Come-to-Prepare students, students at the Leibniz Kolleg or guest students.</p>
          <p>The scholarship amounts to 300 euros per month. The scholarships are awarded for one year at a time.</p>
          <p>The application period for the upcoming procedure (summer semester 2027 and winter semester 2027/28) runs from 1.11. to 30.11.2026.</p>
          <p>Applicants with a foreign high school diploma must submit their certificate for conversion to the German grading system.</p>
          <p>Long-term extracurricular or non-subject-related activities, voluntary work, and social engagement may be included in the overall assessment.</p>
          <p>Special case 1: Students of the medicine program submit the following proofs.</p>
          <p>Special case 2: Students of the dentistry program submit the following proofs.</p>
          <p>Requesting a Transcript of Records: the transcript must not be older than October 15 of the current year.</p>
          <p>When applying, you must provide your tax identification number.</p>
        </main></body></html>
        """
        result = _augment_tuebingen_deutschlandstipendium(parsed, html)
        self.assertEqual(result.fields["deadline_date"], "2026-11-30")
        # The final application date was 30 November 2026; this round is closed on 1 December.
        self.assertEqual(result.fields["application_status"], "closed")
        self.assertEqual(result.application_status, "closed")
        self.assertIn("€300 per month", result.fields["funding_summary"])
        self.assertTrue(any(item[1] == "First-semester applicants" for item in result.criteria))
        self.assertTrue(any(item[1] == "Continuing students" for item in result.criteria))
        self.assertTrue(any(item[1] == "Master's applicants" for item in result.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "doctoral" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Foreign qualifications" for item in result.criteria))
        self.assertTrue(any(item[1] == "Medicine and dentistry evidence routes" for item in result.criteria))
        self.assertTrue(any(item[1] == "Transcript validity" for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" for item in result.criteria))
        self.assertTrue(any("not collected" in item[2] for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] == TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL for item in result.evidence))

    def test_goettingen_deutschlandstipendium_extracts_full_rules_and_2027_deadline(self):
        from datetime import datetime, timezone

        parsed = ExtractedPage("Information for Students", None, "University of Göttingen")
        html = """
        <html><body><main>
          <h1>The Germany Scholarship: Recognition and support for outstanding achievements and special commitment</h1>
          <p>The Germany Scholarships at University of Göttingen support gifted students and applicants from all nations irrespective of income.</p>
          <p>All students regularly enrolled at the University of Göttingen can apply. Doctoral students and exchange students are excluded.</p>
          <p>Applicants who are not yet enrolled must be enrolled and have a student account before applying.</p>
          <p>The funding period is from 1 October of the year of grant to 30 September of the following year.</p>
          <p>The next application period will be held from 1st September 2027 to 30th September 2027.</p>
          <p>The scholarship amount is usually 300 euros per month as a non-repayable grant. Scholarships are awarded for one year.</p>
          <p>Applicants must fulfil the admission requirements for their degree programme and be about to start studying at the University of Göttingen or already enrolled there.</p>
          <p>Students of any subject who have not exceeded the standard period of study may apply.</p>
          <p>Applicants must not be on leave of absence at the beginning of the grant period.</p>
          <p>Selection combines talent and performance with special activities, social engagement and special circumstances.</p>
          <p>Evidence may include the university entrance qualification, passed coursework or examinations, degrees, awards, previous professional activity, internships and extracurricular involvement.</p>
          <p>Documents in a language other than German or English must be submitted in a certified German translation.</p>
          <p>The application must be submitted through the online portal with a signed cover sheet and complete supporting documents.</p>
          <p>No CV, motivation letter or recommendation letter is required.</p>
          <p>BAföG recipients can also be supported by the Deutschlandstipendium.</p>
        </main></body></html>
        """
        result = _augment_goettingen_deutschlandstipendium(parsed, html)
        self.assertEqual(result.title, "Deutschlandstipendium – University of Göttingen")
        self.assertEqual(result.provider_name, "University of Göttingen")
        self.assertEqual(result.fields["funding_summary"], "€300 per month as a non-repayable grant for one year.")
        self.assertEqual(result.fields["deadline_date"], "2027-09-30")
        self.assertEqual(result.fields["deadline_text"], "1–30 September 2027 for the winter semester 2027/28; the 2026–27 application round has ended.")
        self.assertEqual(result.fields["application_url"], "https://ecampus.uni-goettingen.de/")
        today = datetime.now(timezone.utc).date()
        expected_status = "upcoming" if today < datetime(2027, 9, 1).date() else ("open" if today <= datetime(2027, 9, 30).date() else "closed")
        self.assertEqual(result.application_status, expected_status)
        self.assertEqual(result.fields["application_status"], expected_status)
        self.assertTrue(any(item[1] == "University of Göttingen study and admission" for item in result.criteria))
        self.assertTrue(any(item[1] == "Eligible subject areas" for item in result.criteria))
        self.assertTrue(any(item[1] == "Study duration" for item in result.criteria))
        self.assertTrue(any(item[1] == "Enrolment at the start of funding" for item in result.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "doctoral" in item[2].lower() and "exchange" in item[2].lower() for item in result.criteria))
        self.assertTrue(any(item[1] == "Nationality and income" and "all nationalities" in item[2] for item in result.criteria))
        academic = next(item for item in result.criteria if item[1] == "Academic performance")
        self.assertEqual(academic[0], "selection_criteria")
        self.assertIn("no single universal GPA cutoff", academic[2])
        self.assertFalse(_is_mandatory_criterion(academic[0], academic[2]))
        sensitive = next(item for item in result.criteria if item[1] == "Special personal circumstances")
        self.assertIn("does not request or infer them", sensitive[2])
        self.assertFalse(_is_mandatory_criterion(sensitive[0], sensitive[2]))
        self.assertTrue(any(item[1] == "Academic records" for item in result.criteria))
        self.assertTrue(any(item[1] == "Document language" for item in result.criteria))
        self.assertTrue(any(item[1] == "Online application and signed cover sheet" for item in result.criteria))
        self.assertTrue(any(item[1] == "Motivation and recommendation letters" for item in result.criteria))
        self.assertTrue(any(item[1] == "Other funding" and "BAföG" in item[2] for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] in {GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL, GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GUIDELINES_URL, GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GERMAN_URL} for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] in {GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL, GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GUIDELINES_URL, GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GERMAN_URL} for item in result.evidence))

    def test_live_curated_fallback_uses_gottingen_rules_when_generic_parser_returns_none(self):
        html = """
        <html><body><main>
          <h1>Landesstipendium Niedersachsen</h1>
          <p>The application portal was open from 1 September 2026 to 30 September 2026!</p>
          <p>The Niedersachsen scholarships are awarded on the grounds of special achievements or outstanding ability as a one-off grant of 500 euros.</p>
          <p>Anyone is eligible to apply who is already enrolled at Göttingen University.</p>
          <p>An enrolled student is not on leave of absence at the beginning of the funding period.</p>
          <p>Doctoral/phd students are not eligible.</p>
        </main></body></html>
        """
        result = augment_curated_programme(
            None,
            html,
            GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL,
            "University of Göttingen – Niedersachsenstipendium",
            "University of Göttingen",
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.title, "Lower Saxony Scholarship (Niedersachsenstipendium)")
        self.assertEqual(result.provider_name, "University of Göttingen")
        self.assertEqual(result.fields["deadline_date"], "2026-09-30")
        self.assertEqual(result.application_status, "closed")
        self.assertTrue(any(label == "University of Göttingen enrolment" for _, label, _ in result.criteria))
        self.assertTrue(any(kind == "ineligibility" and "doctoral" in text.lower() for kind, _, text in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL for item in result.criteria))

    def test_live_curated_fallback_does_not_create_record_without_extracted_criteria(self):
        result = augment_curated_programme(
            None,
            "<html><body><p>General university information.</p></body></html>",
            GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL,
            "University of Göttingen – Niedersachsenstipendium",
            "University of Göttingen",
        )
        self.assertIsNone(result)

    def test_goettingen_niedersachsenstipendium_extracts_current_call_and_keeps_sensitive_factors_manual(self):
        parsed = ExtractedPage("Landesstipendium Niedersachsen", None, "University of Göttingen")
        html = """
        <html><body><main>
          <h1>Landesstipendium Niedersachsen</h1>
          <p>The application portal was open from 1 September 2026 to 30 September 2026!</p>
          <p>The next award round for the Lower Saxony State Scholarship will take place for the winter semester 2026/27.</p>
          <p>The Niedersachsen scholarships are awarded on the grounds of special achievements or outstanding ability as a one-off grant of 500 euros.</p>
          <p>Anyone is eligible to apply who is already enrolled at Göttingen University.</p>
          <p>An enrolled student is not on leave of absence at the beginning of the funding period.</p>
          <p>Applicants who have the university entrance qualifications required for studying and will start a course of studies at Göttingen University in the near future may apply. Enrolment and setting up of the student account is an absolute prerequisite.</p>
          <p>The funds are designed for exceptionally gifted students from educationally disadvantaged backgrounds and for first-generation students, as well as students who had to overcome migration caused difficulties.</p>
          <p>Special personal circumstances and outstanding voluntary work can also be considered.</p>
          <p>Doctoral/phd students are not eligible.</p>
          <p>There is no need for letters of motivation or recommendation, nor are these considered positively if submitted.</p>
          <p>The application portal is accessed through the university's eCampus student portal. Complete uploaded application documents are required.</p>
          <p>The next application period will probably be possible from 1 September to 30 September 2025.</p>
        </main></body></html>
        """
        result = _augment_goettingen_niedersachsenstipendium(parsed, html)
        self.assertEqual(result.title, "Lower Saxony Scholarship (Niedersachsenstipendium)")
        self.assertEqual(result.provider_name, "University of Göttingen")
        self.assertEqual(result.fields["funding_summary"], "One-time grant of €500.")
        self.assertEqual(result.fields["deadline_date"], "2026-09-30")
        self.assertEqual(result.fields["application_status"], "closed")
        self.assertTrue(any(item[1] == "University of Göttingen enrolment" for item in result.criteria))
        self.assertTrue(any(item[1] == "Prospective students" for item in result.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "doctoral" in item[2].lower() for item in result.criteria))
        priority = next(item for item in result.criteria if item[1] == "Priority and selection considerations")
        self.assertEqual(priority[0], "selection_criteria")
        self.assertFalse(_is_mandatory_criterion(priority[0], priority[2]))
        self.assertIn("does not infer or request sensitive personal circumstances", priority[2])
        self.assertTrue(any(item[1] == "Application submission" for item in result.criteria))
        self.assertTrue(any(item[1] == "Motivation and recommendation letters" for item in result.criteria))
        self.assertNotIn("2025", result.fields["deadline_text"])
        self.assertTrue(all(result.criteria_sources[item] == GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] == GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL for item in result.evidence))

    def test_klu_deutschlandstipendium_keeps_admitted_route_and_selection_factors_distinct(self):
        parsed = ExtractedPage("KLU Deutschlandstipendium", None, "Kühne Logistics University")
        html = """
        <html><body><main>
          <p>Fulfill the admission criteria for studies at KLU.</p>
          <p>Are already enrolled in a degree program at KLU or have been admitted to KLU and are going to start soon.</p>
          <p>The scholarship program provides 300 euros monthly for 12 months.</p>
          <p>The application period will start on March 27 - May 31, 2026.</p>
          <p>The scholarship period will be Sept. 2026 - Aug. 2027 (12 months).</p>
          <p>Study starters and current KLU students will be evaluated separately.</p>
          <p>Only students with very good grades have a chance to receive this scholarship.</p>
          <p>Furthermore, special achievements, awards, and prizes, previous work experience and internships, voluntary work or societal, social, and political engagement, and special personal or familial circumstances will also be recognized.</p>
          <p>Following the call for application sent out by the Dean of Programs, the application portal will be open for the mentioned application period.</p>
        </main></body></html>
        """
        result = _augment_klu_deutschlandstipendium(parsed, html)
        eligibility = next(item for item in result.criteria if item[1] == "KLU admission and study status")
        self.assertEqual(eligibility[0], "eligibility")
        self.assertIn("admitted and plan to start soon", eligibility[2])
        academic = next(item for item in result.criteria if item[1] == "Academic performance")
        self.assertEqual(academic[0], "selection_criteria")
        self.assertIn("fixed minimum eligibility threshold", academic[2])
        additional = next(item for item in result.criteria if item[1] == "Additional selection factors")
        self.assertEqual(additional[0], "selection_criteria")
        self.assertFalse(_is_mandatory_criterion(academic[0], academic[2]))
        self.assertFalse(_is_mandatory_criterion(additional[0], additional[2]))
        self.assertEqual(result.fields["funding_summary"], "€300 per month for 12 months.")
        self.assertIn("has closed", result.fields["deadline_text"])
        self.assertEqual(result.fields["deadline_date"], "2026-05-31")
        self.assertEqual(result.fields["application_status"], "closed")
        self.assertEqual(result.application_status, "closed")
        self.assertTrue(any(item[1] == "2026–2027 funding period" for item in result.criteria))
        self.assertTrue(any(item[1] == "Application process" for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == KLU_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))
        self.assertTrue(all(result.evidence_sources[item] == KLU_DEUTSCHLANDSTIPENDIUM_URL for item in result.evidence))

    def test_fes_social_democratic_values_are_other_information(self):
        statement = "Wir suchen Auszubildende, die die Werte der Sozialen Demokratie teilen."
        kind, label = _classify_eligibility_statement(statement)
        self.assertEqual(kind, "selection_criteria")
        self.assertEqual(label, "Programme fit and selection expectations")
        self.assertFalse(_is_mandatory_criterion(kind, statement))

    def test_fes_apprenticeship_faq_augments_same_award_with_evidence(self):
        parsed = ExtractedPage(
            title="FES Scholarship for Apprentices",
            description=None,
            provider_name="Friedrich Ebert Foundation",
        )
        html = """
        <html><body><main>
          <p>Der Ausbildungsgang muss mit einer staatlich anerkannten Prüfung abschließen.</p>
          <p>Zu Beginn der Ausbildung darf die Bewerberin oder der Bewerber das 45. Lebensjahr noch nicht vollendet haben.</p>
          <p>§8 BAföG lists eligible person groups.</p>
          <p>Die Stipendien für Auszubildende sind nicht auf die Erstausbildung beschränkt.</p>
          <p>Teilzeitberufsausbildungen sind möglich, wenn sie den Vorgaben des BBiG entsprechen.</p>
          <p>Nein, Sie müssen sich nicht in der SPD engagieren oder Mitglied sein.</p>
          <p>Derzeit ist keine Bewerbung möglich. Für die Auswahlrunde 2026 wird das Bewerbungsportal voraussichtlich vom 16. März bis 17. Mai geöffnet.</p>
        </main></body></html>
        """
        result = _augment_fes_apprenticeship_faq(parsed, html)
        self.assertIs(result, parsed)
        self.assertEqual(result.fields["deadline_date"], "2026-05-17")
        self.assertEqual(result.application_status, "closed")
        self.assertTrue(any("state-recognized examination" in item[2] for item in result.criteria))
        self.assertTrue(any("under 45" in item[2] or "45 years" in item[2] for item in result.criteria))
        self.assertTrue(any("not limited to a first vocational qualification" in item[2] for item in result.criteria))
        self.assertTrue(any("Part-time vocational training" in item[2] for item in result.criteria))
        self.assertTrue(any("Membership in the Social Democratic Party" in item[2] for item in result.criteria))
        for item in result.criteria:
            self.assertEqual(result.criteria_sources[item], FES_APPRENTICESHIP_FAQ_URL)

    def test_bachelor_qualification_statements_get_study_level_type(self):
        self.assertEqual(
            _classify_eligibility_statement("Proof of a completed Bachelor's degree is required."),
            ("study_level", "Study level"),
        )
        self.assertEqual(
            _classify_eligibility_statement("Nachweis eines abgeschlossenen Bachelorstudiums."),
            ("study_level", "Study level"),
        )

    def test_rosa_residence_exception_stays_attached_to_15_month_rule(self):
        statements = _split_criteria_statements(
            "You must not have been in Germany for more than 15 months. "
            "This applies unless you have already studied in Germany or are preparing for university studies."
        )
        self.assertEqual(len(statements), 1)
        self.assertIn("15 months", statements[0])
        self.assertIn("unless", statements[0])

        german_statements = _split_criteria_statements(
            "Sie dürfen sich nicht länger als 15 Monate in Deutschland aufhalten. "
            "Ausnahme: Sie haben bereits in Deutschland studiert oder bereiten sich auf das Studium vor."
        )
        self.assertEqual(len(german_statements), 1)
        self.assertIn("Ausnahme", german_statements[0])

    def test_villigst_faq_process_exceptions_are_not_mandatory_but_admission_is(self):
        self.assertTrue(_is_mandatory_criterion(
            "doctoral_admission",
            "Applicants must provide evidence of admission to do a doctorate.",
        ))
        self.assertTrue(_is_mandatory_criterion(
            "doctoral_project_stage",
            "Applicants whose doctoral project is already in its final phase cannot be considered.",
        ))
        self.assertFalse(_is_mandatory_criterion(
            "application_requirements",
            "If you have worked on your doctoral project for longer than one year, you may still apply; explain separately why you are applying now.",
        ))
        self.assertFalse(_is_mandatory_criterion(
            "application_requirements",
            "Applicants do not have to be enrolled at the university during the doctorate.",
        ))

    def test_villigst_doctoral_faq_adds_admission_exceptions_and_final_phase(self):
        parsed = ExtractedPage(
            title="Evangelisches Studienwerk Doctoral Scholarship",
            description=None,
            provider_name="Evangelisches Studienwerk",
        )
        faq = """
        <html><body><main>
          <p>Do I have to be admitted to the doctorate at the time of application?</p>
          <p>Yes. You must provide evidence of admission (authorisation) to do a doctorate.</p>
          <p>Do I have to be enrolled during the doctorate?</p>
          <p>No, you do not have to be enrolled during the doctorate.</p>
          <p>If you are working longer than one year at your project, please inform us with a separate document, why you want to apply now.</p>
          <p>I am older than 35. Can I apply for a scholarship for the doctorate? Yes. Please explain your reasons in your CV.</p>
          <p>Applications from doctoral students whose work is already in the final phase cannot be considered for a doctoral scholarship.</p>
        </main></body></html>
        """
        result = _augment_villigst_doctoral_faq(parsed, faq, VILLIGST_DOCTORAL_FAQ_URL)
        criteria = {item[0]: item[2] for item in result.criteria}
        self.assertIn("doctoral_admission", criteria)
        self.assertIn("application_requirements", criteria)
        self.assertTrue(any("longer than one year" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "age_limit" for item in result.criteria))
        self.assertIn("doctoral_project_stage", criteria)
        self.assertTrue(all(url == VILLIGST_DOCTORAL_FAQ_URL for url in result.criteria_sources.values()))

    def test_line_preserving_cleanup_repairs_live_hec_theme_joins(self) -> None:
        from app.extraction import _clean_preserving_lines

        raw = (
            "Strengthening health systems andcapacity\n"
            "Access,inclusionand opportunity\n"
            "Water Managementand Sustainability\n"
            "CSC'ssix themes"
        )
        expected = (
            "Strengthening health systems and capacity\n"
            "Access, inclusion and opportunity\n"
            "Water Management and Sustainability\n"
            "CSC's six themes"
        )
        cleaned = _clean_preserving_lines(raw)
        self.assertEqual(cleaned, expected)
        self.assertEqual(_clean_preserving_lines(cleaned), cleaned)
        self.assertEqual(cleaned.count("\n"), 3)

    def test_repairs_known_joined_words_from_official_source_copy(self) -> None:
        cleaned = _clean(
            "permanentresident eligiblefields onbehalf of residents of Pakistan "
            "14–15 years ofeducation four-yearbachelor Afterselection "
            "InstitutionalTOEFL Applicantsmust apply "
            "one of thelisted eligiblefields subject tothe rule "
            "at least 5 yearsofexperience in the UnitedStates OR(2) route "
            "three-year degree holders mayapply; permanentresidency; Department of Stateemployees; "
            "academic,training, or research programs "
            "be afull-time education administrator; permanent residency inthe past three years; "
            "U.S. Departmentof State; i.e.spouses"
        )
        self.assertEqual(
            cleaned,
            "permanent resident eligible fields on behalf of residents of Pakistan "
            "14–15 years of education four-year bachelor After selection "
            "Institutional TOEFL Applicants must apply "
            "one of the listed eligible fields subject to the rule "
            "at least 5 years of experience in the United States OR (2) route "
            "three-year degree holders may apply; permanent residency; Department of State employees; "
            "academic, training, or research programs "
            "be a full-time education administrator; permanent residency in the past three years; "
            "U.S. Department of State; i.e. spouses",
        )

    def test_filters_provider_directory_descriptions_from_applicant_criteria(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship Directory</h1>
          <h2>Eligibility</h2>
          <p>International students can apply to various funding options listed here.</p>
          <p>Denominational organisations: Students wishing to study theology may apply for support.</p>
          <p>Applicants must hold a bachelor's degree from a recognised university.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        texts = [text for _kind, _label, text in criteria]
        self.assertEqual(
            texts,
            ["Applicants must hold a bachelor's degree from a recognised university."],
        )

    def test_extracts_visible_facts_and_keeps_evidence(self) -> None:
        html = """
        <html><head>
          <meta name="description" content="Funding for postgraduate study.">
          <meta property="og:site_name" content="Example Foundation">
        </head><body>
          <h1>Example Global Scholarship</h1>
          <p>Scholarship provider: Example Foundation</p>
          <p>Application deadline: 30 September 2027</p>
          <p>Funding: Full tuition and monthly stipend</p>
          <p>Eligibility: Applicants must be citizens of Pakistan.</p>
        </body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.title, "Example Global Scholarship")
        self.assertEqual(page.provider_name, "Example Foundation")
        self.assertEqual(page.fields["deadline_text"], "30 September 2027")
        self.assertEqual(page.fields["funding_summary"], "Full tuition and monthly stipend")
        self.assertEqual(page.fields["eligibility"], "Applicants must be citizens of Pakistan.")
        self.assertTrue(all(snippet for _, snippet in page.evidence))

    def test_insufficient_page_returns_none(self) -> None:
        self.assertIsNone(
            parse_scholarship_page(
                "<html><body><h1>Welcome</h1><p>Contact our office.</p></body></html>",
                "https://example.org/",
            )
        )

    def test_normalizes_explicit_deadline_date(self) -> None:
        self.assertEqual(_parse_deadline_date("August 1, 2020"), "2020-08-01")
        self.assertEqual(_parse_deadline_date("30 September 2027"), "2027-09-30")

    def test_application_opening_date_is_not_misclassified_as_a_deadline(self) -> None:
        self.assertIsNone(
            _parse_deadline_date(
                "Ab dem 1. April 2026 kannst du dich bewerben und ab August oder September beginnt die Förderung.",
                today=date(2027, 1, 2),
            )
        )
        self.assertIsNone(
            _parse_deadline_date(
                "The application portal opens on January 15, 2027.",
                today=date(2027, 1, 2),
            )
        )


    def test_normalizes_standalone_german_numeric_and_iso_deadlines(self) -> None:
        self.assertEqual(_parse_deadline_date("Bewerbungsschluss: 15.06.2027"), "2027-06-15")
        self.assertEqual(_parse_deadline_date("Deadline: 2027-06-15"), "2027-06-15")

    def test_german_bewerbungsfrist_numeric_date_with_fixed_today(self) -> None:
        self.assertEqual(
            _parse_deadline_date(
                "Bewerbungsfrist: 15.06.2027",
                today=date(2027, 1, 1),
            ),
            "2027-06-15",
        )

    def test_german_bewerbung_bis_zum_closing_date_with_fixed_today(self) -> None:
        self.assertEqual(
            _parse_deadline_date(
                "Bewerbung bis zum 30. Juni 2027",
                today=date(2027, 1, 1),
            ),
            "2027-06-30",
        )

    def test_german_bewerbungsschluss_month_name_with_fixed_today(self) -> None:
        self.assertEqual(
            _parse_deadline_date(
                "Bewerbungsschluss: 15. März 2027",
                today=date(2027, 1, 1),
            ),
            "2027-03-15",
        )

    def test_english_applications_close_with_fixed_today(self) -> None:
        self.assertEqual(
            _parse_deadline_date(
                "Applications close on 30 June 2027",
                today=date(2027, 1, 1),
            ),
            "2027-06-30",
        )

    def test_yearless_german_bewerbungsfrist_does_not_infer_year(self) -> None:
        self.assertIsNone(
            _parse_deadline_date(
                "Bewerbungsfrist: 15. Juni",
                today=date(2027, 1, 1),
            )
        )

    def test_german_numeric_date_range_extracts_closing_date(self) -> None:
        self.assertEqual(
            _parse_deadline_date(
                "15.06.–30.06.2027",
                today=date(2027, 1, 1),
            ),
            "2027-06-30",
        )

    def test_clean_strips_soft_hyphen_zero_width_and_bidi_marks(self) -> None:
        self.assertEqual(
            _clean("Bewer\u00adbungsfrist\u200b:\u202e 15.06.2027\ufeff"),
            "Bewerbungsfrist: 15.06.2027",
        )

    def test_find_labeled_text_accepts_german_numeric_deadline(self) -> None:
        soup = BeautifulSoup(
            "<main><p>Bewerbungsfrist: 15.06.2027</p></main>",
            "html.parser",
        )
        self.assertEqual(
            _find_labeled_text(
                soup,
                ("bewerbungsfrist",),
                "deadline_text",
            ),
            "15.06.2027",
        )

    def test_labeled_deadline_rejects_long_unrelated_prose_with_an_academic_date(self) -> None:
        unrelated = (
            "This award is intended for international students with strong academic "
            "performance and outstanding engagement. Applicants must remain enrolled "
            "at the university by 31 December 2026 and may be recent graduates or "
            "prospective doctoral candidates. The award recognizes their contribution "
            "to the university and local community."
        )
        soup = BeautifulSoup(
            f"<main><p>Application deadline</p><p>{unrelated}</p></main>",
            "html.parser",
        )
        self.assertIsNone(
            _find_labeled_text(soup, ("application deadline",), "deadline_text")
        )

    def test_application_section_supplies_its_explicit_closing_date(self) -> None:
        html = """
        <html><body><main>
          <h1>DAAD Award for International Students</h1>
          <p>Eligibility: Applicants must be enrolled at the university.</p>
          <p>Funding: The award provides a one-time prize of 1,000 euros.</p>
          <h2>Application</h2>
          <p>The application form will be available until July 15, 2026.
             Please submit the complete application by July 15, 2026.</p>
          <h2>Selection</h2>
          <p>The selection committee reviews the submitted applications.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://uni-goettingen.de/en/689526.html")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("July 15, 2026", page.fields["deadline_text"])
        self.assertEqual(
            _parse_deadline_date(page.fields["deadline_text"], today=date(2027, 1, 2)),
            "2026-07-15",
        )

    def test_does_not_guess_ambiguous_slash_separated_deadline(self) -> None:
        self.assertIsNone(_parse_deadline_date("Deadline: 06/07/2027"))

    def test_application_windows_extract_closing_date_not_opening_date(self) -> None:
        value = "Spring 2027: 15 January 2027 until 1 March 2027 Fall 2027: 15 July 2027 until 1 September 2027"
        self.assertEqual(_parse_deadline_date(value), "2027-03-01")

    def test_english_from_to_window_extracts_final_closing_date(self) -> None:
        self.assertEqual(
            _parse_deadline_date("Applications run from 2027-06-01 to 2027-07-15"),
            "2027-07-15",
        )

    def test_date_range_with_dash_extracts_final_closing_date(self) -> None:
        self.assertEqual(
            _parse_deadline_date("Application period: 1 June 2027 – 15 July 2027"),
            "2027-07-15",
        )

    def test_application_windows_skip_past_round_when_a_later_round_is_upcoming(self) -> None:
        from datetime import date

        value = "Spring 2027: 15 January 2027 until 1 March 2027 Fall 2027: 15 July 2027 until 1 September 2027"
        self.assertEqual(
            _parse_deadline_date(value, today=date(2027, 4, 1)),
            "2027-09-01",
        )

    def test_normalizes_german_application_window_closing_date(self) -> None:
        value = "15. November 2026 bis einschließlich 15. Januar 2027"
        self.assertEqual(_parse_deadline_date(value), "2027-01-15")

    def test_normalizes_german_application_window_with_time_before_year(self) -> None:
        value = "Bewerbungszeitraum: 01.04. – 15.05. (23:59) 2026"
        deadline = _parse_deadline_date(value, today=date(2027, 1, 2))
        self.assertEqual(deadline, "2026-05-15")
        self.assertEqual(
            _classify_application_status(
                value, deadline, today=date(2027, 1, 2),
            ),
            "closed",
        )

    def test_lux_like_ausbildung_extracts_actual_application_window_closing_date(self) -> None:
        html = """
        <html><body>
          <div class="ms-rtestate-field">
            <h1>Stipendium für Auszubildende – Lux Like Ausbildung</h1>
            <p>Ab dem 1. April 2026 kannst du dich bewerben.</p>
            <p>Eligibility: Applicants must be enrolled in a recognized apprenticeship.</p>
            <p>Funding: The scholarship provides a monthly training-cost allowance.</p>
          </div>
          <div class="ms-rtestate-field">
            <h2>Wichtige Termine für das Stipendium 2026</h2>
            <p>Bewerbungszeitraum: 01.04. – 15.05. (23:59) 2026</p>
          </div>
        </body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.rosalux.de/berufliche-bildung",
            "Lux Like Ausbildung – Apprenticeship Scholarship",
        )
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(
            _parse_deadline_date(page.fields["deadline_text"], today=date(2027, 1, 2)),
            "2026-05-15",
        )
        self.assertEqual(
            _classify_application_status(
                page.fields["deadline_text"],
                _parse_deadline_date(page.fields["deadline_text"], today=date(2027, 1, 2)),
                today=date(2027, 1, 2),
            ),
            "closed",
        )

    def test_normalizes_german_numeric_application_window_closing_date(self) -> None:
        self.assertEqual(
            _parse_deadline_date("Der Zugang zum Bewerbungsportal ist vom 15.04.-15.06.2026 geöffnet."),
            "2026-06-15",
        )

    def test_extracts_foundation_supported_student_group_and_exclusions(self) -> None:
        html = """
        <html><body><main>
          <h1>Student scholarships</h1>
          <p>Do you have good to very good grades or academic achievements, are you interested in politics, are you committed and have a liberal, cosmopolitan attitude? Then apply for a scholarship.</p>
          <p>We support German and foreign students who study full-time at state or state-recognized universities and technical colleges.</p>
          <h2>Unfortunately, we cannot support the following:</h2>
          <ul>
            <li>Second degrees</li>
            <li>Part-time degrees</li>
            <li>Bachelor programmes for foreign, non-EU students</li>
          </ul>
        </main></body></html>
        """
        from bs4 import BeautifulSoup
        from app.extraction import _find_heading_section, _has_explicit_not_supported_heading
        root = BeautifulSoup(html, "html.parser")
        exclusion_section = _find_heading_section(
            root, ("Unfortunately, we cannot support the following",)
        )
        self.assertTrue(_has_explicit_not_supported_heading(root))
        self.assertIn("Second degrees", exclusion_section or "")
        page = parse_scholarship_page(html, "https://example.org/student-scholarships")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertTrue(any("German and foreign students" in item[2] for item in page.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" for item in page.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "Second degrees" in item[2] for item in page.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "non-EU students" in item[2] for item in page.criteria))

    def test_extracts_implied_applicant_conditions_from_kaad_style_lists(self) -> None:
        html = """
        <html><body><main>
          <h1>KAAD Scholarship Programme 2</h1>
          <p>KAAD Scholarship Programme 2 supports international students already studying in Germany.</p>
          <ul>
            <li>come from a country in Africa, Asia, the Near and Middle East, or Latin America</li>
            <li>have not been in Germany for more than 15 months</li>
            <li>hold a residence permit for study purposes</li>
            <li>are already studying in Germany and have at least six months remaining in your program</li>
            <li>wish to pursue a master’s degree or a doctoral degree at a German university</li>
            <li>belong to the Catholic Church or another Christian denomination</li>
            <li>belong to another religion and are nominated by Catholic partners</li>
            <li>have sufficient knowledge of the German language</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/kaad-programme-2")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertGreaterEqual(len(page.criteria), 7)
        self.assertTrue(any("15 months" in item[2] for item in page.criteria))
        self.assertTrue(any("residence permit" in item[2] for item in page.criteria))
        self.assertTrue(any("Christian denomination" in item[2] for item in page.criteria))

    def test_filters_promotional_cta_copy_from_german_eligibility(self) -> None:
        html = """
        <html><body><main>
          <h1>Stipendium für Auszubildende – Lux Like Ausbildung</h1>
          <p>Das Stipendium unterstützt Auszubildende mit finanzieller Förderung während ihrer beruflichen Ausbildung und begleitet sie bei gesellschaftlichem Engagement.</p>
          <h2>Wer kann sich bewerben?</h2>
          <ul>
            <li>Personen unter 45 Jahre, die kein berufsqualifizierendes Studium abgeschlossen haben.</li>
            <li>Jetzt über Stipendien für die berufliche Ausbildung informieren und online bewerben!</li>
            <li>Du suchst ein Stipendium für deine Ausbildung?</li>
            <li>Dann kannst du bei der Seite des BMFTR mehr erfahren!</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.rosalux.de/berufliche-bildung",
            "Lux Like Ausbildung – Apprenticeship Scholarship",
        )
        self.assertIsNotNone(page)
        assert page is not None
        texts = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("unter 45 jahre" in value for value in texts))
        self.assertFalse(any("jetzt über stipendien" in value for value in texts))
        self.assertFalse(any("du suchst ein stipendium" in value for value in texts))
        self.assertFalse(any("bmftr mehr erfahren" in value for value in texts))

    def test_extracts_german_fes_international_student_requirements(self) -> None:
        html = """
        <html><body><main>
          <h1>Grundförderung</h1>
          <p>Die Grundförderung für Ausländer:innen richtet sich an internationale Studierende, die an einer deutschen Hochschule eingeschrieben sind und gute Leistungen erbringen möchten.</p>
          <p>Voraussetzung für eine Bewerbung sind erste benotete Leistungsnachweise und gute deutsche Sprachkenntnisse.</p>
          <p>Selbst wenn Sie ein Studium in englischer Sprache absolvieren, müssen Sie mit Ihrer Bewerbung ausreichende deutsche Sprachkenntnisse nachweisen.</p>
          <p>Wir akzeptieren ein Sprachniveau von B2, auch ohne Zertifikat.</p>
          <ul>
            <li>bereits an einer deutschen, staatlichen oder staatlich anerkannten Hochschule oder Fachhochschule studieren</li>
            <li>sehr gute deutsche Sprachkenntnisse haben</li>
            <li>überdurchschnittliche Noten im Studium haben</li>
            <li>gesellschaftspolitisch engagiert sind</li>
            <li>sich mit den Werten der Sozialen Demokratie identifizieren</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.fes.de/studienfoerderung/stipendium/grundfoerderung-fuer-auslaender-innen",
            "FES Scholarship for International Students",
        )
        self.assertIsNotNone(page)
        assert page is not None
        texts = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("deutsche sprachkenntnisse" in value for value in texts))
        self.assertTrue(any("hochschule" in value for value in texts))
        self.assertTrue(any("noten im studium" in value for value in texts), repr(texts))
        self.assertTrue(any("gesellschaftspolitisch engagiert" in value for value in texts))
        self.assertTrue(any("sozialen demokratie" in value for value in texts), repr(texts))
        self.assertTrue(any("ausreichende deutsche sprachkenntnisse" in value for value in texts), repr(texts))
        b2_statement = next(item for item in page.criteria if "Sprachniveau von B2" in item[2])
        self.assertEqual(b2_statement[0], "language_requirements")
        self.assertEqual(b2_statement[1], "German language level clarification")
        self.assertFalse(_is_mandatory_criterion(b2_statement[0], b2_statement[2]))

    def test_extracts_german_fes_apprentice_requirements(self) -> None:
        html = """
        <html><body><main>
          <h1>Förderung für Auszubildende</h1>
          <p>Mit dem Stipendium für Auszubildende unterstützen wir engagierte Nachwuchskräfte während ihrer anerkannten beruflichen Ausbildung und stärken ihre gesellschaftliche Teilhabe.</p>
          <p>Wir suchen Auszubildende, die die Werte der Sozialen Demokratie teilen.</p>
          <ul>
            <li>am Anfang des ersten und spätestens am Anfang des zweiten Ausbildungsjahres stehen</li>
            <li>einen staatlich anerkannten Ausbildungsberuf erlernen</li>
            <li>einen Ausbildungsvertrag oder die schriftliche Zusage für einen Ausbildungsplatz haben</li>
            <li>deutsche Staatsangehörige oder Bürger:innen eines EU- oder EWR-Staates oder Geflüchtete oder geduldete Ausländer:innen sind</li>
            <li>keine anderen Stipendienleistungen aus öffentlichen Mitteln erhalten</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende",
            "FES Scholarship for Apprentices",
        )
        self.assertIsNotNone(page)
        assert page is not None
        texts = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("ausbildungsjahr" in value for value in texts), repr(texts))
        self.assertTrue(any("ausbildungsberuf" in value for value in texts))
        self.assertTrue(any("ausbildungsvertrag" in value for value in texts))
        self.assertTrue(any("staatsangehörige" in value for value in texts))

    def test_fes_related_programme_teasers_do_not_leak_into_apprentice_criteria(self) -> None:
        html = """
        <html><body><main>
          <h1>Förderung für Auszubildende</h1>
          <p>Das Stipendium für Auszubildende unterstützt Auszubildende während ihrer anerkannten beruflichen Ausbildung und stärkt ihre gesellschaftliche Teilhabe durch zusätzliche fachliche und persönliche Begleitung.</p>
          <ul>
            <li>am Anfang des ersten und spätestens am Anfang des zweiten Ausbildungsjahres stehen</li>
            <li>einen staatlich anerkannten Ausbildungsberuf erlernen</li>
          </ul>
          <h2>Finden Sie jetzt Ihr passendes Stipendienprogramm</h2>
          <div class="ce-defaults ce-teaser">
            <h3>Grundförderung für Ausländer:innen</h3>
            <p>Die Förderung richtet sich an Studierende, die bereits an einer deutschen Hochschule studieren.</p>
          </div>
          <div class="ce-defaults ce-teaser">
            <h3>Promotionsförderung für Ausländer:innen</h3>
            <p>Die Förderung richtet sich an ausländische Doktorand:innen, die zur Promotion zugelassen sind.</p>
          </div>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende",
            "FES Scholarship for Apprentices",
        )
        self.assertIsNotNone(page)
        assert page is not None
        texts = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("ausbildungsjahr" in value for value in texts), repr(texts))
        self.assertTrue(any("ausbildungsberuf" in value for value in texts), repr(texts))
        self.assertFalse(any("doktorand" in value for value in texts), repr(texts))
        self.assertFalse(any("hochschule studieren" in value for value in texts), repr(texts))


    def test_classifies_german_rosa_luxemburg_apprentice_age_and_residence_rules(self) -> None:
        html = """
        <html><body><main>
          <h1>Stipendium für Auszubildende – Lux Like Ausbildung</h1>
          <p>Das Stipendium unterstützt Auszubildende mit finanzieller Förderung während ihrer beruflichen Ausbildung und begleitet sie bei gesellschaftlichem Engagement.</p>
          <h2>Wer kann sich für ein Azubi-Stipendium bewerben?</h2>
          <ul>
            <li>Azubis in einer anerkannten Ausbildung nach BBiG/HwO oder in Gesundheitsberufen</li>
            <li>Engagierte junge Menschen in Schule, Verein, Initiative oder Ähnlichem</li>
            <li>Personen unter 45 Jahre, die kein berufsqualifizierendes Studium abgeschlossen haben</li>
            <li>Bewerber:innen mit ständigem Wohnsitz in Deutschland oder Aufenthaltstitel oder deutscher Staatsangehörigkeit</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.rosalux.de/berufliche-bildung",
            "Lux Like Ausbildung – Apprenticeship Scholarship",
        )
        self.assertIsNotNone(page)
        assert page is not None
        texts = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("anerkannten ausbildung" in value for value in texts))
        self.assertTrue(any("unter 45 jahre" in value for value in texts))
        self.assertTrue(any("wohnsitz in deutschland" in value for value in texts))
        self.assertIn("age_limit", [item[0] for item in page.criteria])
        self.assertIn("nationality", [item[0] for item in page.criteria])

    def test_extracts_german_apprentice_scholarship_funding_deadline_and_criteria(self) -> None:
        html = """
        <html><body><main>
          <h1>Stipendien für Auszubildende</h1>
          <p>Der Zugang zu unserem Bewerbungsportal ist zwischen dem 15.04.-15.06.2026 geöffnet.</p>
          <p>Mit unserem Stipendium für Auszubildende erhalten Auszubildende 300 Euro im Monat.</p>
          <h2>Wer kann sich bewerben?</h2>
          <ol>
            <li>eine Ausbildung in einem anerkannten Ausbildungsberuf absolvieren.</li>
            <li>zu dem in § 8 des Berufsausbildungsgesetzes genannten Personenkreis gehören.</li>
            <li>die Voraussetzungen nach § 10 BAföG entsprechend erfüllen.</li>
            <li>Für die Entscheidung über den Zugang zur Förderung ist das Verzeichnis der anerkannten Ausbildungsberufe des Bundesinstituts für Berufsbildung (BIBB) in der jeweils geltenden Fassung zugrunde zu legen.</li>
            <li>Im Bereich der bundesrechtlich geregelten Ausbildungsberufe ist dieses Verzeichnis abschließend.</li>
          </ol>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/apprentice-scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("15.04.-15.06.2026", page.fields["deadline_text"])
        self.assertEqual(_parse_deadline_date(page.fields["deadline_text"]), "2026-06-15")
        self.assertIn("300 Euro im Monat", page.fields["funding_summary"])
        self.assertTrue(any("anerkannten Ausbildungsberuf" in item[2] for item in page.criteria))
        self.assertTrue(any("§ 10 BAföG" in item[2] for item in page.criteria))
        self.assertFalse(any("Für die Entscheidung über den Zugang" in item[2] for item in page.criteria))
        self.assertFalse(any("dieses Verzeichnis abschließend" in item[2] for item in page.criteria))

    def test_extracts_german_application_windows_from_list_items(self) -> None:
        html = """
        <html><body><main>
          <h1>Hanns Seidel Scholarship Programme</h1>
          <p>Unser Bewerbungsportal ist geöffnet:</p>
          <ul>
            <li>15. November 2026 bis einschließlich 15. Januar 2027: Promotionsstipendien.</li>
            <li>15. Mai 2027 bis einschließlich 15. Juli 2027: Journalistisches Förderprogramm.</li>
          </ul>
          <h2>Who can apply?</h2>
          <p>Applicants must hold a recognised degree and study full-time in Germany.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/hss-scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("15. November 2026", page.fields["deadline_text"])
        self.assertIn("15. Mai 2027", page.fields["deadline_text"])
        self.assertEqual(_parse_deadline_date(page.fields["deadline_text"]), "2027-01-15")

    def test_deadline_heading_section_is_extracted(self) -> None:
        html = """
        <html><body><main>
          <h1>Tailwind for Talents Scholarship Programme</h1>
          <h2>Our next application deadlines:</h2>
          <p>Spring 2027: 15 January 2027 until 1 March 2027 Fall 2027: 15 July 2027 until 1 September 2027</p>
          <h2>Who can apply?</h2>
          <p>International students who completed their first degree abroad may apply before starting a Master's degree in Germany.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarships")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("1 March 2027", page.fields["deadline_text"])
        self.assertEqual(_parse_deadline_date(page.fields["deadline_text"]), "2027-03-01")


    def test_ignores_navigation_and_footer_text(self) -> None:
        html = """
        <html><body>
          <nav><p>Eligibility</p><p>University Partnerships</p></nav>
          <main>
            <h1>Example Fellowship Programme</h1>
            <p>Application deadline: 15 March 2027</p>
            <p>Eligibility: Applicants must be Pakistani citizens with a completed bachelor's degree.</p>
            <p>Funding: Full tuition and a monthly stipend.</p>
          </main>
          <footer><p>Eligibility: University Partnerships</p></footer>
        </body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/fellowship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(
            page.fields["eligibility"],
            "Applicants must be Pakistani citizens with a completed bachelor's degree.",
        )

    def test_nested_site_chrome_is_removed_without_mutating_during_traversal(self) -> None:
        html = """
        <html><body>
          <div role="navigation">
            <div id="nested-navigation" class="menu-item">
              <a href="/scholarships">Scholarships</a>
            </div>
          </div>
          <main>
            <h1>Example Fellowship Programme</h1>
            <p>Application deadline: 15 March 2027</p>
            <p>Eligibility: Applicants must be Pakistani citizens with a completed bachelor's degree.</p>
            <p>Funding: Full tuition and a monthly stipend.</p>
          </main>
        </body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/fellowship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.title, "Example Fellowship Programme")
        self.assertEqual(
            page.fields["eligibility"],
            "Applicants must be Pakistani citizens with a completed bachelor's degree.",
        )

    def test_rejects_title_like_eligibility_value(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility</p>
          <p>University Partnerships</p>
          <p>Application deadline: 15 March 2027</p>
          <p>Funding: Full tuition award.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertNotIn("eligibility", page.fields)

    def test_does_not_invent_date_for_rolling_deadline(self) -> None:
        self.assertIsNone(_parse_deadline_date("Applications accepted throughout the year"))
        self.assertIsNone(_parse_deadline_date("All year around"))

    def test_past_deadline_marks_that_cycle_closed(self) -> None:
        self.assertEqual(_classify_application_status("Application deadline: 1 January 2020", "2020-01-01"), "closed")

    def test_deadline_day_is_not_marked_closed_before_the_day_ends(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "Applications are open until March 1, 2027.",
                "2027-03-01",
                "open",
                today=date(2027, 3, 1),
            ),
            "open",
        )

    def test_deadline_becomes_closed_on_the_following_day(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "Applications are open until March 1, 2027.",
                "2027-03-01",
                "open",
                today=date(2027, 3, 2),
            ),
            "closed",
        )

    def test_unparseable_deadline_does_not_change_explicit_status(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "Applications are currently open.",
                "not-a-date",
                "open",
                today=date(2027, 3, 2),
            ),
            "open",
        )

    def test_expired_deadline_is_not_overridden_by_rolling_language(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "Applications accepted throughout the year. Application deadline: 1 January 2020",
                "2020-01-01",
            ),
            "closed",
        )

    def test_stale_explicit_open_or_upcoming_status_cannot_override_past_deadline(self) -> None:
        self.assertEqual(
            _classify_application_status("Applications are open", "2020-01-01", "open"),
            "closed",
        )
        self.assertEqual(
            _classify_application_status("Applications will open soon", "2020-01-01", "upcoming"),
            "closed",
        )

    def test_explicit_open_status_is_preserved_when_deadline_is_future(self) -> None:
        self.assertEqual(
            _classify_application_status("Programme details", "2099-01-01", "open"),
            "open",
        )

    def test_future_deadline_alone_does_not_mean_open(self) -> None:
        self.assertEqual(_classify_application_status("Application deadline: 1 January 2099", "2099-01-01"), "unknown")

    def test_explicit_open_and_upcoming_language(self) -> None:
        self.assertEqual(_classify_application_status("Applications are now open", None), "open")
        self.assertEqual(_classify_application_status("Applications will open in October", None), "upcoming")
        self.assertEqual(
            _classify_application_status(
                "The online application portal opens on January 15, 2027, and closes on March 1, 2027.",
                "2027-03-01",
            ),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status("Applications are open until March 1, 2027.", "2027-03-01"),
            "open",
        )

    def test_next_call_opening_date_is_not_a_closing_deadline(self) -> None:
        self.assertIsNone(
            _parse_deadline_date(
                "The next call will open on March 15, 2027. The deadline will be published later."
            )
        )

    def test_dated_next_call_opening_is_upcoming_before_and_unknown_after_opening(self) -> None:
        body = (
            "The current call is full. The next call will open on March 15, 2027. "
            "Please wait until the next call for applications."
        )
        self.assertEqual(
            _classify_application_status(
                body,
                "2027-03-15",
                today=date(2027, 1, 1),
            ),
            "upcoming",
        )
        # An opening date is not a closing deadline.
        self.assertEqual(
            _classify_application_status(
                body,
                "2027-03-15",
                today=date(2027, 3, 16),
            ),
            "unknown",
        )

    def test_next_call_window_keeps_opening_and_closing_dates_separate(self) -> None:
        from app.extraction import _next_application_call_open_date

        body = (
            "The application portal is closed for the previous round. "
            "The next application window opens on July 1, 2027 and closes on August 1, 2027."
        )
        self.assertEqual(_next_application_call_open_date(body, today=date(2027, 6, 15)), "2027-07-01")
        self.assertEqual(_parse_deadline_date(body, today=date(2027, 6, 15)), "2027-08-01")

        self.assertEqual(
            _classify_application_status(body, "2027-08-01", "closed", today=date(2027, 6, 15)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(body, "2027-08-01", "closed", today=date(2027, 7, 15)),
            "open",
        )
        self.assertEqual(
            _classify_application_status(body, "2027-08-01", "closed", today=date(2027, 8, 2)),
            "closed",
        )

    def test_yearless_next_call_opening_does_not_infer_a_year(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "The next call will open in March.",
                None,
                today=date(2027, 1, 1),
            ),
            "unknown",
        )

    def test_provider_extractor_rejects_collaborators_as_the_provider(self) -> None:
        soup = BeautifulSoup(
            """
            <main>
              <p>The fellowship is supported by important collaborative partners
                 and/or researchers at your own institute as well as other institutes.</p>
            </main>
            """,
            "html.parser",
        )
        self.assertIsNone(_find_provider_statement(soup))

    def test_explicit_recurring_semester_windows_are_open_or_upcoming_without_inventing_year(self) -> None:
        thws = (
            "Application period in a summer semester is from 1st of April till 30th of May. "
            "Application period in a winter semester is from 1st October till 5th of November."
        )
        self.assertEqual(
            _classify_application_status(thws, None, today=date(2027, 1, 1)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(thws, None, today=date(2027, 4, 15)),
            "open",
        )
        self.assertEqual(
            _classify_application_status(thws, None, today=date(2027, 6, 1)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(thws, None, today=date(2027, 11, 6)),
            "upcoming",
        )

    def test_explicit_recurring_portal_windows_support_multiple_periods(self) -> None:
        fnf = (
            "The online application portal is open from 1 - 30 April and "
            "from 1 - 31 October each year."
        )
        self.assertEqual(
            _classify_application_status(fnf, None, today=date(2027, 1, 1)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(fnf, None, today=date(2027, 4, 15)),
            "open",
        )
        self.assertEqual(
            _classify_application_status(fnf, None, today=date(2027, 5, 1)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(fnf, None, today=date(2027, 10, 15)),
            "open",
        )
        self.assertEqual(
            _classify_application_status(fnf, None, today=date(2027, 11, 1)),
            "upcoming",
        )

    def test_recurring_window_requires_explicit_recurrence_language(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "Application period is from 1 April till 30 May.",
                None,
                today=date(2027, 1, 1),
            ),
            "unknown",
        )

    def test_rolling_and_discontinued_statuses(self) -> None:
        self.assertEqual(_classify_application_status("Applications accepted throughout the year", None), "open")
        self.assertEqual(_classify_application_status("This programme has been discontinued", None), "discontinued")

    def test_applicant_category_requires_clear_language(self) -> None:
        self.assertEqual(_classify_applicant_category("Designed for mid-career professionals"), "professional")
        self.assertEqual(_classify_applicant_category("For currently enrolled undergraduate students"), "student")
        self.assertEqual(_classify_applicant_category("A programme for interested people"), "unknown")

    def test_classifies_senior_us_scholars_and_professionals(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "The program allows senior U.S. scholars and professionals."
            ),
            "professional",
        )

    def test_classifies_officials_and_administrators_as_professionals(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "For Pakistani officials with higher education planning responsibilities "
                "and administrators from post-secondary institutions."
            ),
            "professional",
        )

    def test_faculty_training_precedes_degree_title_classification(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "HEC UESTP Faculty Training Programme - Master Leading to PhD"
            ),
            "faculty",
        )

    def test_faculty_reference_letter_mention_does_not_reclassify_students(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "For currently enrolled undergraduate students. "
                "Applicants should request recommendation letters from faculty members."
            ),
            "student",
        )

    def test_faculty_applicant_audience_is_recognized(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "Faculty members may apply for this professional development award."
            ),
            "faculty",
        )
        self.assertEqual(
            _classify_applicant_category(
                "This programme is for university professors."
            ),
            "faculty",
        )

    def test_faculty_partner_mention_alone_does_not_set_applicant_category(self) -> None:
        self.assertEqual(
            _classify_applicant_category(
                "Students may apply. Faculty members at partner universities "
                "will review the applications."
            ),
            "student",
        )

    def test_extracts_heading_based_eligibility_and_prose_funding(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Master's Scholarship</h1>
          <h2>Eligibility Criteria</h2>
          <ul>
            <li>Applicants must be citizens of Pakistan.</li>
            <li>Applicants must hold a bachelor's degree.</li>
            <li>Applicants must apply for a master's programme.</li>
          </ul>
          <h2>Financial Support</h2>
          <p>The scholarship covers tuition fees and provides a stipend for living costs.</p>
          <p>Applications are now open.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/masters-scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("citizens of Pakistan", page.fields["eligibility"])
        self.assertIn("bachelor's degree", page.fields["eligibility"])
        self.assertIn("scholarship covers tuition fees", page.fields["funding_summary"])
        self.assertTrue(any(name == "eligibility" for name, _ in page.evidence))
        self.assertEqual(page.applicant_category, "student")

    def test_applicant_category_ignores_unrelated_page_references(self) -> None:
        self.assertEqual(
            _classify_applicant_category("Example Degree Scholarship for master's applicants"),
            "student",
        )
        self.assertEqual(
            _classify_applicant_category("Example scholarship for master's applicants"),
            "student",
        )

    def test_extracts_explicit_provider_and_study_destination(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Graduate Scholarship</h1>
          <p>The scholarship is managed by Example Foundation under its international programme.</p>
          <p>The scholarship funds graduate study at universities all over the United States for a Master's degree.</p>
          <p>Eligibility: Pakistani citizens with a bachelor's degree may apply.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarships/example")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.provider_name, "Example Foundation")
        self.assertEqual(page.fields["study_destination"], "United States")
        self.assertIn(("provider_name", "Example Foundation"), page.evidence)
        self.assertIn(("study_destination", "United States"), page.evidence)

    def test_extracts_explicit_application_link(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: Pakistani citizens with a bachelor's degree may apply.</p>
          <h2>How to Apply</h2>
          <p>Complete the online application.</p>
          <a href="https://apply.example.edu/start">Apply Now</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.fields["application_url"], "https://apply.example.edu/start")
        self.assertIn(("application_url", "https://apply.example.edu/start"), page.evidence)

    def test_does_not_treat_source_page_or_document_as_application_url(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: Pakistani citizens with a bachelor's degree may apply.</p>
          <h2>How to Apply</h2>
          <a href="#instructions">Apply</a>
          <a href="/scholarship">Apply Now</a>
          <a href="/application-guide.pdf">Application Form</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertNotIn("application_url", page.fields)

    def test_ambiguous_application_links_are_not_guessed(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: Pakistani citizens with a bachelor's degree may apply.</p>
          <a href="https://apply-one.example.edu">Apply Now</a>
          <a href="https://apply-two.example.edu">Apply Now</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertNotIn("application_url", page.fields)

    def test_extracts_additional_heading_based_eligibility_categories(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Master's Scholarship</h1>
          <h2>Eligibility</h2>
          <p>Eligibility: Applicants must be enrolled in a recognized university.</p>
          <ul><li>Applicants must be Pakistani citizens.</li></ul>
          <h2>Academic Requirements</h2>
          <ul><li>Applicants must have a minimum GPA of 3.0.</li></ul>
          <h2>Age Limit</h2>
          <p>Applicants must be under 35 years old.</p>
          <h2>Required Documents</h2>
          <ul><li>Applicants must submit academic transcripts.</li></ul>
          <h2>Language Requirements</h2>
          <p>Applicants must provide proof of English proficiency.</p>
          <h2>Degree Level</h2>
          <p>Applicants must apply for a master's degree.</p>
          <p>The scholarship provides financial support for postgraduate study.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/masters-scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        for field in (
            "eligibility", "academic_requirements", "age_limit",
            "required_documents", "language_requirements", "study_level",
        ):
            self.assertIn(field, page.fields)
            self.assertTrue(page.fields[field])
        self.assertIn("recognized university", page.fields["eligibility"])
        self.assertIn("Pakistani citizens", page.fields["eligibility"])
        criterion_types = {criterion[0] for criterion in page.criteria}
        self.assertTrue({
            "eligibility", "academic_requirements", "age_limit",
            "required_documents", "language_requirements", "study_level",
        }.issubset(criterion_types))

    def test_extracts_explicit_eligibility_from_description_prose(self) -> None:
        description = (
            "The Community College Initiative Program supports Pakistani professionals. "
            "The applicants must be resident in Pakistan, currently employed in a listed field, "
            "have 14-15 years of education, English language proficiency and demonstrated leadership. "
            "Participants return home after the programme."
        )
        criteria = _extract_description_criteria(description)
        self.assertEqual(len(criteria), 1)
        self.assertEqual(criteria[0][0], "eligibility")
        self.assertIn("must be resident in Pakistan", criteria[0][2])

    def test_distinguishes_host_institution_eligibility_from_applicant_eligibility(self) -> None:
        description = (
            "Non-U.S. post-secondary academic institutions are eligible to host a U.S. scholar. "
            "Projects must be approved by the programme administrator."
        )
        criteria = _extract_description_criteria(description)
        self.assertEqual(len(criteria), 1)
        self.assertEqual(criteria[0][0], "institution_eligibility")

    def test_rejects_malformed_host_eligibility_sentence_but_keeps_clean_host_rule(self) -> None:
        description = (
            "Non-U.S. post-secondary academic institutions are eligible to host a U.S. "
            "scholar or profession although the Fulbright Specialists Program."
        )
        self.assertEqual(_extract_description_criteria(description), [])

        clean_description = (
            "Non-U.S. post-secondary academic institutions are eligible to host a U.S. scholar."
        )
        criteria = _extract_description_criteria(clean_description)
        self.assertEqual(len(criteria), 1)
        self.assertEqual(criteria[0][0], "institution_eligibility")

    def test_recognizes_shortlisted_only_restriction(self) -> None:
        self.assertEqual(
            _classify_application_status(
                "This information is only for candidates who have been shortlisted by HEC.",
                None,
            ),
            "shortlisted_only",
        )

    def test_sentence_splitter_preserves_academic_abbreviations_and_initials(self) -> None:
        statements = _split_criteria_statements(
            "Employees of the Fulbright organization or the U.S. Department of State are ineligible. "
            "The programme honours the memory of Hubert H. Humphrey. Applicants must hold a Ph.D."
        )
        self.assertEqual(len(statements), 3)
        self.assertIn("U.S. Department of State", statements[0])
        self.assertIn("Hubert H. Humphrey", statements[1])
        self.assertIn("Ph.D.", statements[2])

    def test_heading_eligibility_keeps_list_items_as_separate_criteria(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <h2>Eligibility Criteria</h2>
          <ul>
            <li>Applicants must be citizens of Pakistan.</li>
            <li>Applicants must hold a bachelor's degree.</li>
            <li>Applicants with science backgrounds are particularly encouraged.</li>
          </ul>
          <p>Funding: The scholarship provides tuition support and a stipend.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        criteria = page.criteria
        self.assertEqual(len(criteria), 3)
        self.assertEqual(
            [item[0] for item in criteria],
            ["eligibility", "study_level", "eligibility"],
        )
        self.assertTrue(_is_mandatory_criterion(criteria[0][0], criteria[0][2]))
        self.assertTrue(_is_mandatory_criterion(criteria[1][0], criteria[1][2]))
        self.assertFalse(_is_mandatory_criterion(criteria[2][0], criteria[2][2]))

    def test_explicit_eligibility_heading_marks_conditions_mandatory_but_priority_informational(self) -> None:
        from app.extraction import _is_mandatory_criterion

        self.assertTrue(_is_mandatory_criterion("eligibility", "am actively involved in voluntary work"))
        self.assertTrue(_is_mandatory_criterion("language_requirements", "German language skills of at least B2"))
        self.assertTrue(_is_mandatory_criterion(
            "nationality",
            "deutsche Staatsangehörige oder Bürger:innen eines EU- oder EWR-Staates oder Geflüchtete oder geduldete Ausländer:innen sind",
        ))
        self.assertTrue(_is_mandatory_criterion(
            "work_experience",
            "einen Ausbildungsvertrag oder die schriftliche Zusage für einen Ausbildungsplatz haben",
        ))
        self.assertFalse(_is_mandatory_criterion("nationality", "Priority is given to applicants from DAC countries"))
        self.assertFalse(_is_mandatory_criterion("work_experience", "Relevant experience is preferred"))
        self.assertFalse(_is_mandatory_criterion("eligibility", "Priority is given to applicants from DAC countries"))

    def test_absence_of_doctoral_completion_awards_is_informational(self):
        self.assertFalse(_is_mandatory_criterion(
            "study_level",
            "No doctoral completion scholarships are awarded.",
        ))
        self.assertFalse(_is_mandatory_criterion(
            "study_level",
            "Keine Promotionsabschlussstipendien werden vergeben.",
        ))

    def test_mandatory_criteria_classification_is_conservative(self) -> None:
        self.assertTrue(_is_mandatory_criterion("eligibility", "Applicants must hold a bachelor's degree."))
        self.assertTrue(_is_mandatory_criterion("ineligibility", "Applicants with dual nationality are not eligible."))
        self.assertFalse(_is_mandatory_criterion("required_documents", "Academic transcripts and reference letters."))
        self.assertFalse(_is_mandatory_criterion("application_requirements", "Submit the application form before the deadline."))
        self.assertTrue(_is_mandatory_criterion("eligibility", "Applicants must hold a bachelor's degree."))
        self.assertFalse(_is_mandatory_criterion("eligibility", "Applicants with science backgrounds are particularly encouraged."))
        self.assertFalse(_is_mandatory_criterion("eligibility", "Relevant experience is preferred."))

    def test_explicitly_optional_eligibility_details_are_not_mandatory(self) -> None:
        optional_statements = (
            "A second language is optional.",
            "Prior research experience is not required.",
            "A portfolio is not a prerequisite.",
            "Additional certificates are not compulsory.",
            "Knowledge of German is nice to have.",
            "Applicants with publications may be considered favourably.",
            "Volunteer experience can strengthen the application.",
            "Deutschkenntnisse sind wünschenswert.",
            "Ein Praktikum ist keine Voraussetzung.",
            "Zusätzliche Sprachkenntnisse sind von Vorteil.",
        )
        for statement in optional_statements:
            with self.subTest(statement=statement):
                self.assertFalse(_is_mandatory_criterion("eligibility", statement))

    def test_optional_wording_does_not_override_explicit_age_boundary(self) -> None:
        self.assertTrue(
            _is_mandatory_criterion(
                "age_limit",
                "Applicants should be between 18 and 30 years old; no upper age limit applies to the second category.",
            )
        )

    def test_klu_scholarship_overview_is_not_misclassified_as_one_award(self) -> None:
        self.assertTrue(_is_generic_title("Scholarships & Financial Aid"))
        self.assertTrue(_is_generic_title("KLU Scholarships & Financial Aid"))

    def test_generic_scholarship_recipient_headings_fall_back_to_curated_title(self) -> None:
        self.assertTrue(_is_generic_title("Information for scholarship recipients:"))
        self.assertTrue(_is_generic_title("Become a scholarship holder!"))
        cases = (
            (
                "Information for scholarship recipients:",
                "University of Kiel – Deutschlandstipendium",
                "https://deutschlandstipendium-cau-kiel.de/en/infos-fuer-stipendiatinnen/",
            ),
            (
                "Become a scholarship holder!",
                "HAW Kiel – Deutschlandstipendium",
                "https://www.haw-kiel.de/en/studium/stipendiatin-werden/",
            ),
        )
        for heading, candidate_title, url in cases:
            with self.subTest(heading=heading):
                html = f"""
                <html><body><main>
                  <h1>{heading}</h1>
                  <p>All prospective students who are enrolled at the university in all subjects are eligible to apply.</p>
                  <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
                </main></body></html>
                """
                page = parse_scholarship_page(html, url, candidate_title)
                self.assertIsNotNone(page)
                assert page is not None
                self.assertEqual(page.title, candidate_title)

    def test_deadline_only_page_is_not_promoted(self) -> None:
        html = """<html><body><main>
          <h1>Example Scholarship</h1>
          <p>Application deadline: 1 January 2020</p>
        </main></body></html>"""
        self.assertIsNone(parse_scholarship_page(html, "https://example.org/scholarship"))


    def test_expired_deadline_beats_stale_open_flag_but_explicit_current_status_is_used(self) -> None:
        self.assertEqual(
            _classify_application_status("Deadline: 1 January 2099", "2099-01-01", "Closed"),
            "closed",
        )
        self.assertEqual(
            _classify_application_status("Deadline: 1 January 2020", "2020-01-01", "Open"),
            "closed",
        )
        self.assertEqual(
            _classify_application_status("Current application window", "2099-01-01", "Open"),
            "open",
        )
        self.assertEqual(
            _classify_application_status("Some programme information", None, "Upcoming"),
            "upcoming",
        )

    def test_extracts_current_status_from_official_table(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Fellowship Programme</h1>
          <table>
            <tr><td>Current Status</td><td>Closed</td></tr>
            <tr><td>Deadline</td><td>April 1, 2099</td></tr>
          </table>
          <p>Eligibility: Applicants must be citizens of Pakistan.</p>
          <p>Funding: The programme provides a full tuition scholarship.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarships/fellowship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.fields["application_status"], "Closed")
        self.assertEqual(page.fields["deadline_text"], "April 1, 2099")
        self.assertEqual(page.application_status, "closed")
        self.assertIn(("application_status", "Closed"), page.evidence)


    def test_evidence_is_append_only_and_exact_duplicates_are_skipped(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.execute("""
            CREATE TABLE scholarship_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scholarship_id INTEGER NOT NULL,
                field_name TEXT NOT NULL,
                evidence_text TEXT NOT NULL,
                evidence_url TEXT NOT NULL,
                captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        _save_evidence(
            connection, 1,
            [("deadline_text", "April 1, 2026")],
            "https://example.org/scholarship",
        )
        _save_evidence(
            connection, 1,
            [("deadline_text", "April 1, 2026")],
            "https://example.org/scholarship",
        )
        _save_evidence(
            connection, 1,
            [("deadline_text", "April 1, 2027")],
            "https://example.org/scholarship",
        )

        rows = connection.execute(
            "SELECT field_name, evidence_text FROM scholarship_evidence ORDER BY id"
        ).fetchall()
        self.assertEqual(rows, [
            ("deadline_text", "April 1, 2026"),
            ("deadline_text", "April 1, 2027"),
        ])
        connection.close()


    def test_technical_eligibility_requirements_heading_is_extracted(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Community College Initiative Program</h1>
          <h2>Technical Eligibility Requirements</h2>
          <ul>
            <li>Applicants must be Pakistani citizens residing in Pakistan.</li>
            <li>Applicants must have English language proficiency.</li>
          </ul>
          <p>The programme was created to promote mutual understanding.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarships/ccip")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("Pakistani citizens", page.fields["eligibility"])
        self.assertEqual(len([x for x in page.criteria if x[0] == "eligibility"]), 2)

    def test_ineligibility_section_excludes_programme_history_and_selection_copy(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Fellowship Programme</h1>
          <h2>Ineligibility</h2>
          <ul>
            <li>Persons with dual U.S./Pakistan nationality.</li>
            <li>Employees of the sponsoring organization are also ineligible.</li>
            <li>The programme honours the memory of its founder.</li>
            <li>Fellows are selected through a competitive process.</li>
          </ul>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarships/fellowship")
        self.assertIsNotNone(page)
        assert page is not None
        exclusions = [x[2] for x in page.criteria if x[0] == "ineligibility"]
        self.assertEqual(len(exclusions), 2)
        self.assertTrue(any("dual U.S./Pakistan nationality" in x for x in exclusions))
        self.assertTrue(any("Employees of the sponsoring organization" in x for x in exclusions))
        self.assertFalse(any("honours the memory" in x for x in exclusions))
        self.assertFalse(any("selected through a competitive process" in x for x in exclusions))

    def test_mandatory_classifier_recognizes_plain_eligibility_requirements(self) -> None:
        self.assertTrue(_is_mandatory_criterion("eligibility", "Currently working as a journalist."))
        self.assertTrue(_is_mandatory_criterion("eligibility", "Three to ten years of active experience in journalism."))
        self.assertTrue(_is_mandatory_criterion("eligibility", "Proficient in written and spoken English."))
        self.assertFalse(_is_mandatory_criterion("eligibility", "Prior teaching experience is preferred."))


    def test_splits_ccap_exclusions_introduced_between_separate_lists(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Community College Administrator Program</h1>
          <h3>Technical Eligibility Requirements</h3>
          <p>Nominees must meet the following criteria:</p>
          <ul>
            <li>Has fluent or professional-level English language ability.</li>
            <li>Is a citizen, national, or permanent resident qualified to hold a valid Pakistan passport.</li>
            <li>Is currently residing in Pakistan.</li>
            <li>Is a full-time education administrator with at least five years of relevant experience.</li>
            <li>Be a Pakistani citizen (dual citizens are eligible EXCEPT for dual U.S.-Pakistan citizens).</li>
          </ul>
          <p>Individuals in the following circumstances are not eligible to be nominated:</p>
          <ul>
            <li>U.S. citizens and permanent residents of the United States;</li>
            <li>Individuals currently participating in academic, training, or research programs in the United States;</li>
            <li>Individuals who are married to a U.S. citizen;</li>
            <li>Individuals currently residing or working outside Pakistan;</li>
            <li>Employees of the Fulbright organization are ineligible;</li>
          </ul>
          <p>The Department reserves the right to verify application information.</p>
          <h3>Financial Provisions of the Grant</h3>
          <p>The programme provides funding for travel and living costs.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://example.org/scholarships/ccap"
        )
        self.assertIsNotNone(page)
        assert page is not None
        eligibility = [x[2] for x in page.criteria if x[0] == "eligibility"]
        exclusions = [x[2] for x in page.criteria if x[0] == "ineligibility"]
        self.assertTrue(any("fluent or professional-level English" in x for x in eligibility))
        self.assertTrue(any("currently residing in Pakistan" in x for x in eligibility))
        self.assertTrue(any("dual U.S.-Pakistan citizens" in x for x in exclusions))
        self.assertTrue(any("U.S. citizens and permanent residents" in x for x in exclusions))
        self.assertTrue(any("married to a U.S. citizen" in x for x in exclusions))
        self.assertTrue(any("residing or working outside Pakistan" in x for x in exclusions))
        self.assertTrue(any("Employees of the Fulbright organization" in x for x in exclusions))
        self.assertFalse(any("currently participating in academic" in x for x in eligibility))
        self.assertFalse(any("right to verify" in x for x in eligibility + exclusions))

    def test_splits_embedded_ccap_exclusions_from_technical_eligibility(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Community College Administrator Program</h1>
          <h2>Technical Eligibility Requirements</h2>
          <ul>
            <li>Applicants must be Pakistani citizens residing in Pakistan.</li>
            <li>Applicants must have fluent English language ability.</li>
            <li>Individuals in the following circumstances are not eligible to be nominated:</li>
            <li>U.S. citizens and permanent residents of the United States;</li>
            <li>Individuals who are married to a U.S. citizen;</li>
            <li>Employees of the sponsoring organization are ineligible;</li>
          </ul>
          <h3>Financial Provisions of the Grant</h3>
          <p>The programme provides funding for travel and living costs.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://example.org/scholarships/ccap"
        )
        self.assertIsNotNone(page)
        assert page is not None
        eligibility = [x[2] for x in page.criteria if x[0] == "eligibility"]
        exclusions = [x[2] for x in page.criteria if x[0] == "ineligibility"]
        self.assertTrue(any("Pakistani citizens residing in Pakistan" in x for x in eligibility))
        self.assertTrue(any("fluent English" in x for x in eligibility))
        self.assertEqual(len(exclusions), 3)
        self.assertTrue(any("U.S. citizens" in x for x in exclusions))
        self.assertTrue(any("married to a U.S. citizen" in x for x in exclusions))
        self.assertTrue(any("Employees of the sponsoring organization" in x for x in exclusions))

    def test_age_range_worded_with_should_is_mandatory(self) -> None:
        self.assertTrue(
            _is_mandatory_criterion(
                "eligibility",
                "Applicants should be between 18-24 years old by the deadline",
            )
        )


    def test_splits_explicit_exceptions_into_ineligibility(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Fulbright Scholar Programme</h1>
          <h2>Eligibility</h2>
          <p>Scholars and professionals from all disciplines are welcome to apply,
             with the exception of clinical medicine.</p>
          <p>Applicants must hold a Ph.D. or terminal degree.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://example.org/scholarships/fulbright-scholar"
        )
        self.assertIsNotNone(page)
        assert page is not None
        self.assertTrue(any(
            kind == "eligibility" and "all disciplines" in text
            for kind, _, text in page.criteria
        ))
        self.assertTrue(any(
            kind == "ineligibility" and "clinical medicine" in text
            for kind, _, text in page.criteria
        ))

    def test_ccip_faq_creates_separate_degree_and_post_selection_rules(self) -> None:
        html = """
        <html><body><main>
          <h1>Community College Initiative Program</h1>
          <p>The applicants must be resident in Pakistan, currently employed in one
          of the fields listed above, have 14-15 years of education (2-year Bachelors),
          English language proficiency, potential to have a positive impact on
          Pakistan's future development and demonstrated leadership.</p>
          <h2>Important Questions</h2>
          <p>For whom is this program intended?</p>
          <p>The program is designed for young professionals from Pakistan with
          2 year Bachelor's degree and less than 3 years of work experience.</p>
          <p>I have completed a three year Bachelors degree and I am working in
          one of the eligible fields, can I apply?</p>
          <p>Yes, you can apply if you are working in one of the specified fields.</p>
          <p>I have completed a four years Bachelors degree, can I apply?</p>
          <p>No, persons with a four years Bachelors degree are ineligible.</p>
          <p>I have completed my Masters degree, can I apply?</p>
          <p>No, persons with a Master's degree are ineligible.</p>
          <p>I am enrolled into a Master's program, can I apply?</p>
          <p>No, current students are ineligible.</p>
          <p>After selection, applicants must take the Institutional TOEFL (ITP).
          A minimum of 400 score (out of 677) is required to qualify.</p>
          <p>The programme provides tuition and living support.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://usefp.org/scholarships/ccip.cfm"
        )
        self.assertIsNotNone(page)
        assert page is not None
        eligibility = [x[2].casefold() for x in page.criteria if x[0] == "eligibility"]
        exclusions = [x[2].casefold() for x in page.criteria if x[0] == "ineligibility"]
        audience = [x for x in page.criteria if x[0] == "target_audience"]
        post_selection = [x for x in page.criteria if x[0] == "post_selection_requirement"]
        self.assertTrue(any("resident in pakistan" in x for x in eligibility))
        self.assertTrue(any("three-year bachelor's degree" in x for x in eligibility))
        self.assertEqual(len(audience), 1)
        self.assertIn("less than three years", audience[0][2].casefold())
        self.assertFalse(_is_mandatory_criterion(audience[0][0], audience[0][2]))
        self.assertEqual(len(post_selection), 1)
        self.assertIn("after selection", post_selection[0][2].casefold())
        self.assertFalse(_is_mandatory_criterion(post_selection[0][0], post_selection[0][2]))
        self.assertTrue(any("four-year bachelor's degree" in x for x in exclusions))
        self.assertTrue(any("master's degree" in x for x in exclusions))
        self.assertTrue(any("currently enrolled" in x for x in exclusions))
        self.assertFalse(any("less than 3 years" in x for x in exclusions))

    def test_ccap_filters_delivery_notes_and_completes_dual_citizenship_rule(self) -> None:
        html = """
        <html><body><main>
          <h1>Community College Administrator Program</h1>
          <h2>Technical Eligibility Requirements</h2>
          <ul>
            <li>Is a citizen, national, or permanent resident qualified to hold a valid passport issued by the government of Pakistan;</li>
            <li>Be a Pakistani citizen (dual citizens are eligible EXCEPT for dual U.S. - Pakistan citizens or those having a spouse, parent, fiance or child over 18 years of age who is a U.S. citizen or permanent resident)</li>
            <li>All program activities will be in English.</li>
            <li>No translation services will be provided on the program.</li>
          </ul>
          <p>Individuals in the following circumstances are not eligible:</p>
          <ul>
            <li>U.S. citizens and permanent residents of the United States;</li>
            <li>Individuals who are married to a U.S. citizen;</li>
          </ul>
          <p>The programme provides funding for travel and living costs.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://usefp.org/scholarships/ccap.cfm"
        )
        self.assertIsNotNone(page)
        assert page is not None
        criteria = [x[2].casefold() for x in page.criteria]
        self.assertTrue(any("dual citizenship is generally permitted" in x for x in criteria))
        self.assertTrue(any("dual u.s." in x and "spouse" in x for x in criteria))
        self.assertTrue(any("citizen, national, or permanent resident" in x for x in criteria))
        self.assertEqual(
            sum("be a pakistani citizen" in x for x in criteria),
            0,
            "The duplicate Pakistani-citizenship sentence should be consolidated.",
        )
        self.assertFalse(any("married to a u.s. citizen" in x for x in criteria))
        self.assertTrue(any("u.s. citizens and permanent residents" in x for x in criteria))
        self.assertFalse(any("all program activities" in x for x in criteria))
        self.assertFalse(any("no translation services" in x for x in criteria))


    def test_ccap_alternative_routes_are_combined_and_spacing_is_repaired(self) -> None:
        html = """
        <html><body><main>
          <h1>Community College Administrator Program</h1>
          <h2>Technical Eligibility Requirements</h2>
          <ul>
            <li>Is a citizen, national, or permanent residentsof Pakistan qualified to hold a valid passport.</li>
            <li>Is a full-time government official with at least 10 yearsof experience overseeing technical institutions.</li>
            <li>Is a full-time education administrator with at least 5 years of experience withintechnical institutions.</li>
          </ul>
          <p>Funding: The programme provides travel and living support.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html, "https://usefp.org/scholarships/ccap.cfm"
        )
        self.assertIsNotNone(page)
        assert page is not None
        eligibility = [x[2] for x in page.criteria if x[0] == "eligibility"]
        self.assertEqual(len(eligibility), 2)
        combined = next(x for x in eligibility if "qualify through either" in x)
        self.assertIn("10 years of experience", combined)
        self.assertIn("OR", combined)
        self.assertIn("5 years of experience", combined)
        self.assertFalse(any("10 yearsof" in x for x in eligibility))
        self.assertFalse(any("withintechnical" in x for x in eligibility))
        self.assertTrue(any("permanent residents of Pakistan" in x for x in eligibility))


    def test_age_limits_are_mandatory_even_when_source_uses_case_of_wording(self) -> None:
        self.assertTrue(
            _is_mandatory_criterion(
                "age_limit",
                "40 Years in case of regular Government Employees.",
            )
        )
        self.assertTrue(
            _is_mandatory_criterion(
                "age_limit",
                "35 Years in case of all other applicants.",
            )
        )

    def test_provider_extraction_stops_before_descriptive_clause(self) -> None:
        from bs4 import BeautifulSoup
        from app.extraction import _find_provider_statement

        html = """
        <html><body><main>
          <p>The scholarships are offered by the Commonwealth Scholarship
          Commission (CSC) in the UK and are intended to support talented
          candidates from eligible Commonwealth countries.</p>
        </main></body></html>
        """
        provider = _find_provider_statement(
            _remove_site_chrome(BeautifulSoup(html, "html.parser"))
        )
        self.assertEqual(provider, "Commonwealth Scholarship Commission (CSC)")


class HecKnowledgeCorridorExtractionTests(unittest.TestCase):
    def test_sharepoint_rich_content_is_selected_over_site_chrome(self) -> None:
        html = """
        <html><body>
          <div class="page-body">
            <nav>Scholarships navigation must not be extracted</nav>
            <div class="ms-rtestate-field">
              <p>Official programme eligibility content</p>
            </div>
          </div>
        </body></html>
        """
        root = _remove_site_chrome(__import__("bs4").BeautifulSoup(html, "html.parser"))
        self.assertEqual(root.get_text(" ", strip=True), "Official programme eligibility content")

    def test_aggregates_hec_pages_with_exact_source_provenance(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        pages = {
            "overview": ("""
                <html><body><div class="ms-rtestate-field">
                  <h1>US-Pakistan Knowledge Corridor PhD Scholarship</h1>
                  <p>The US-Pakistan Knowledge Corridor provides PhD scholarships
                     for Pakistani students to study in the United States.</p>
                </div></body></html>
            """, base + "default.aspx"),
            "eligibility": ("""
                <html><body><div class="ms-rtestate-field">
                  <p>Applicants must be Pakistani/AJK nationals.</p>
                  <p>Minimum four-year bachelor's degree or 16 years of formal education.</p>
                  <p>Maximum one second division throughout academic career.</p>
                  <p>Maximum age is 40 years for regular government employees and
                     eligible public-sector faculty/researchers, and 35 years for all other applicants.</p>
                  <p>Applicants must not be availing another scholarship.</p>
                  <p>Existing PhD degree holders are not eligible.</p>
                  <p>Category I: admission to a top 50 QS-ranked US university.</p>
                  <p>GRE General score of at least 300 OR HAT score of at least 60%.</p>
                  <p>Category II: admission to a QS-ranked US university ranked 51-100.</p>
                </div></body></html>
            """, base + "Eligibility-Criteria.aspx"),
            "how_to_apply": ("""
                <html><body><div class="ms-rtestate-field">
                  <p>Apply through the official online application portal.</p>
                  <a href="https://scholarship.hec.gov.pk/">Scholarship portal</a>
                </div></body></html>
            """, base + "How-to-Apply.aspx"),
            "faq": ("""
                <html><body><div class="ms-rtestate-field">
                  <p>IELTS and TOEFL are not required by this project.</p>
                  <p>Only a J-1 visa is acceptable.</p>
                  <p>Tuition Cost Fully Funded</p>
                  <p>Annual Tuition Cost Up to USD 12,000/-</p>
                  <p>Annual stipend: USD 19,200.</p>
                  <p>Annual health insurance: USD 2,000 or actual, whichever is lower.</p>
                  <p>Return airfare: PKR 250,000.</p>
                </div></body></html>
            """, base + "FAQ.aspx"),
            "priority_subjects": ("""
                <html><body><div class="ms-rtestate-field">
                  <p>Priority subject areas include life sciences, natural sciences,
                     engineering and technology, social sciences and management,
                     and creative art and design.</p>
                </div></body></html>
            """, base + "Priority-Subject-Areas.aspx"),
        }

        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None

        self.assertEqual(page.title, "US-Pakistan Knowledge Corridor PhD Scholarship")
        self.assertEqual(page.application_status, "unknown")
        self.assertEqual(page.fields["application_url"], "https://scholarship.hec.gov.pk/")
        funding = page.fields["funding_summary"]
        self.assertIn("Category I (QS 1–50)", funding)
        self.assertIn("Category II (QS 51–100)", funding)
        self.assertIn("fully funded", funding.casefold())
        self.assertIn("up to usd 12,000", funding.casefold())
        self.assertIn("Benefits stated without a category restriction", funding)
        category_i_section = funding.split("Category I (QS 1–50):", 1)[1].split(
            "Category II (QS 51–100):", 1
        )[0]
        category_ii_section = funding.split("Category II (QS 51–100):", 1)[1].split(
            "Benefits stated without a category restriction:", 1
        )[0]
        self.assertIn("fully funded", category_i_section.casefold())
        self.assertNotIn("up to usd 12,000", category_i_section.casefold())
        self.assertIn("up to usd 12,000", category_ii_section.casefold())
        self.assertNotIn("fully funded", category_ii_section.casefold())
        self.assertIn("USD 19,200", page.fields["funding_summary"])
        self.assertIn("PKR 250,000", page.fields["funding_summary"])

        criteria = [item[2].casefold() for item in page.criteria]
        self.assertTrue(any("pakistani/ajk nationals" in item for item in criteria))
        self.assertTrue(any("four-year bachelor's" in item for item in criteria))
        self.assertTrue(any("one second division" in item for item in criteria))
        self.assertTrue(any("40 years" in item for item in criteria))
        self.assertTrue(any("35 years" in item for item in criteria))
        age_criteria = [item for item in page.criteria if item[0] == "age_limit"]
        self.assertTrue(any("specified public-sector" in label for _kind, label, _text in age_criteria))
        self.assertTrue(any("all other applicants" in label for _kind, label, _text in age_criteria))
        self.assertTrue(all(_is_mandatory_criterion(kind, text) for kind, _label, text in age_criteria))
        self.assertTrue(any("top 50" in item for item in criteria))
        self.assertTrue(any("51-100" in item for item in criteria))
        self.assertTrue(any(
            kind == "category_i_eligibility" and "top 50" in requirement.casefold()
            for kind, _label, requirement in page.criteria
        ))
        self.assertTrue(any(
            kind == "category_ii_eligibility" and "51-100" in requirement.casefold()
            for kind, _label, requirement in page.criteria
        ))
        self.assertTrue(_is_mandatory_criterion("category_i_eligibility", "Category I admission requirement"))
        self.assertTrue(_is_mandatory_criterion("category_ii_eligibility", "Category II admission requirement"))
        self.assertTrue(any("not be availing another scholarship" in item for item in criteria))
        self.assertTrue(any("phd degree holders" in item for item in criteria))
        self.assertTrue(any("not required" in item and "ielts" in item for item in criteria))
        self.assertTrue(any("j-1" in item for item in criteria))

        eligibility_url = base + "Eligibility-Criteria.aspx"
        faq_url = base + "FAQ.aspx"
        how_to_url = base + "How-to-Apply.aspx"
        self.assertEqual(
            page.criteria_sources[(
                "age_limit", "Maximum age – specified public-sector applicants",
                next(item[2] for item in page.criteria if item[0] == "age_limit" and "40 years" in item[2])
            )],
            eligibility_url,
        )
        funding_evidence_urls = {
            source_url
            for (field_name, _evidence_text), source_url in page.evidence_sources.items()
            if field_name == "funding_summary"
        }
        self.assertEqual(funding_evidence_urls, {faq_url})
        self.assertEqual(
            page.evidence_sources[("application_url", "https://scholarship.hec.gov.pk/")],
            how_to_url,
        )

    def test_nationality_plural_and_duplicate_criteria_are_normalized(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        pages = {
            "overview": ("""
                <html><body><div class="ms-rtestate-field">
                  <h1>US-Pakistan Knowledge Corridor PhD Scholarship</h1>
                  <p>The US-Pakistan Knowledge Corridor provides PhD scholarships.</p>
                </div></body></html>
            """, base + "default.aspx"),
            "eligibility": ("""
                <html><body><div class="ms-rtestate-field">
                  <p>Applicants must be Pakistani/AJK nationals.</p>
                  <p>Valid GRE – General Score (Minimum 300 in total) OR HAT Score (Minimum 60% Score)</p>
                  <p>b. Valid GRE – General Score (Minimum 300 in total) OR HAT Score (Minimum 60% Score). ​</p>
                  <p>Category I – Scholarship (Top 50 QS World Ranked US Universities):</p>
                  <p>Secured admission in top 50 QS World Ranked US University.</p>
                </div></body></html>
            """, base + "Eligibility-Criteria.aspx"),
        }
        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None
        nationality = [item for item in page.criteria if item[0] == "nationality"]
        gre_hat = [item for item in page.criteria if item[1] == "GRE or HAT score"]
        category_i = [item for item in page.criteria if item[0] == "category_i_eligibility"]
        self.assertEqual(len(nationality), 1)
        self.assertEqual(len(gre_hat), 1)
        self.assertEqual(len(category_i), 1)
        self.assertIn("Secured admission", category_i[0][2])

    def test_corridor_repairs_spacing_and_deduplicates_priority_list_items(self) -> None:
        from bs4 import BeautifulSoup
        from app.extraction import _clean, _hec_priority_subject_items

        self.assertEqual(
            _clean("AnnualStipend USD19,200 FullyFunded 1000Ph.D. DairyScience"),
            "Annual Stipend USD 19,200 Fully Funded 1000 Ph.D. Dairy Science",
        )
        self.assertEqual(_clean("United Statesunder the programme commencing October2027"),
                         "United States under the programme commencing October 2027")
        root = BeautifulSoup("""
            <div>
              <ul>
                <li>Crop Production and Soil Sciences</li>
                <li>Computational Biology and Bioinformatics</li>
                <li>Crop Production and Soil Sciences</li>
              </ul>
              <p>Crop Production and Soil Sciences</p>
            </div>
        """, "html.parser")
        self.assertEqual(
            _hec_priority_subject_items(root),
            ["Crop Production and Soil Sciences", "Computational Biology and Bioinformatics"],
        )

    def test_corridor_captures_numbered_division_faq_clarification(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        pages = {
            "overview": ("""
                <div class="ms-rtestate-field">
                  <h1>US-Pakistan Knowledge Corridor PhD Scholarship</h1>
                  <p>The US-Pakistan Knowledge Corridor provides PhD scholarships
                     for Pakistani students to study in the United States.</p>
                </div>
            """, base + "default.aspx"),
            "eligibility": ("""
                <div class="ms-rtestate-field">
                  <p>Pakistani/AJK nationals</p>
                  <p>Maximum one second division throughout academic career.</p>
                </div>
            """, base + "Eligibility-Criteria.aspx"),
            "faq": ("""
                <div class="ms-rtestate-field">
                  <p>Applicants must have no 2nd and 3rd division throughout their entire academic career.</p>
                </div>
            """, base + "FAQ.aspx"),
        }
        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None
        faq_rules = [
            item for item in page.criteria
            if item[1] == "Academic record – FAQ clarification"
        ]
        self.assertEqual(len(faq_rules), 1)
        self.assertIn("2nd and 3rd division", faq_rules[0][2])
        self.assertEqual(
            page.criteria_sources[faq_rules[0]],
            base + "FAQ.aspx",
        )

    def test_corridor_summary_uses_source_evidence_and_faq_score_applies_to_all(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        overview_statement = (
            "Phase – 1 envisions to award 1000 Ph.D. scholarships to outstanding "
            "Pakistani students in US Universities under the project."
        )
        pages = {
            "overview": (f"""
                <div class="ms-rtestate-field">
                  <h1>US-Pakistan Knowledge Corridor PhD Scholarship</h1>
                  <p>{overview_statement}</p>
                </div>
            """, base + "default.aspx"),
            "eligibility": ("""
                <div class="ms-rtestate-field">
                  <p>Pakistani/AJK nationals</p>
                  <p>GRE General score of at least 300 OR HAT score of at least 60%.</p>
                </div>
            """, base + "Eligibility-Criteria.aspx"),
            "faq": ("""
                <div class="ms-rtestate-field">
                  <p>GRE score 300 and above/HEC-HAT score 60% and above.
                     All candidates arerequired to fulfill this scholarship eligibility criterion
                     regardless of admission in a U.S. university.</p>
                </div>
            """, base + "FAQ.aspx"),
        }
        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("PhD scholarships for outstanding Pakistani students", page.description or "")
        self.assertEqual(
            page.evidence_sources[("description", overview_statement)],
            base + "default.aspx",
        )
        shared_score_rules = [
            (kind, label, value) for kind, label, value in page.criteria
            if kind == "academic_requirements" and "GRE or HAT score" in label
        ]
        self.assertEqual(len(shared_score_rules), 1)
        self.assertEqual(shared_score_rules[0][1], "GRE or HAT score – all applicants")
        self.assertIn("All candidates are required", shared_score_rules[0][2])
        self.assertNotIn("arerequired", shared_score_rules[0][2])
        self.assertFalse(any(
            kind == "required_documents" and "GRE" in value
            for kind, _label, value in page.criteria
        ))

    def test_hec_aggregation_requires_overview_and_eligibility_pages(self) -> None:
        self.assertIsNone(_parse_hec_knowledge_corridor({
            "overview": ("<html><body><p>Programme</p></body></html>", "https://example.org/")
        }))


    def test_corridor_classifies_existing_phd_holders_as_ineligible(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        pages = {
            "overview": ("""
                <div class="ms-rtestate-field">
                  <h1>US-Pakistan Knowledge Corridor PhD Scholarship</h1>
                  <p>The programme provides PhD scholarships for Pakistani students.</p>
                </div>
            """, base + "default.aspx"),
            "eligibility": ("""
                <div class="ms-rtestate-field">
                  <p>Pakistani/AJK nationals</p>
                  <p>Those having PhD Degree are not eligible.</p>
                </div>
            """, base + "Eligibility-Criteria.aspx"),
        }
        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None
        exclusions = [item for item in page.criteria if item[0] == "ineligibility"]
        self.assertEqual(len(exclusions), 1)
        self.assertEqual(exclusions[0][1], "Existing PhD holders")


    def test_corridor_priority_subject_evidence_preserves_line_breaks(self) -> None:
        base = "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
        pages = {
            "overview": ("""
                <div class="ms-rtestate-field">
                  <p>PhD scholarships for Pakistani students to study in the United States.</p>
                </div>
            """, base + "default.aspx"),
            "eligibility": ("""
                <div class="ms-rtestate-field">
                  <p>Pakistani/AJK nationals</p>
                </div>
            """, base + "Eligibility-Criteria.aspx"),
            "priority_subjects": ("""
                <div class="ms-rtestate-field">
                  <p>Crop Production<br>Soil and Environmental Sciences<br>Climate Change andEnvironmental Engineering<br>Water Managementand Sustainability<br>Computational Biology</p>
                </div>
            """, base + "Priority-Subject-Areas.aspx"),
        }
        page = _parse_hec_knowledge_corridor(pages)
        self.assertIsNotNone(page)
        assert page is not None
        evidence_text = next(
            value for name, value in page.evidence
            if name == "priority_subject_areas"
        )
        expected_subjects = (
            "Crop Production\nSoil and Environmental Sciences\n"
            "Climate Change and Environmental Engineering\n"
            "Water Management and Sustainability\nComputational Biology"
        )
        self.assertEqual(evidence_text, expected_subjects)
        self.assertEqual(page.fields["priority_subject_areas"], expected_subjects)
        self.assertNotIn("andEnvironmental", evidence_text)
        self.assertNotIn("Managementand", evidence_text)
        self.assertEqual(
            page.evidence_sources[("priority_subject_areas", evidence_text)],
            base + "Priority-Subject-Areas.aspx",
        )



class HecCommonwealthAnnouncementTests(unittest.TestCase):
    def test_extracts_commonwealth_2027_28_requirements_deadline_and_both_portals(self) -> None:
        from app.extraction import _parse_hec_commonwealth_announcement, _is_mandatory_criterion

        url = "https://www.hec.gov.pk/english/HECAnnouncements/Pages/CW-Scholarship.aspx"
        html = """
        <html><body><div class="ms-rtestate-field">
          <h1>Commonwealth Scholarship Programme (Master's &amp; PhD) for Academic Year 2027-28</h1>
          <p>The Higher Education Commission (HEC) Pakistan, as the national nominating agency
          for Pakistan, invites applications from eligible Pakistani/AJ&amp;K nationals.
          The scholarships are offered by the Commonwealth Scholarship Commission (CSC).</p>
          <p>The scholarships are for full-time taught Master's and PhD study at a UK university.</p>
          <p>Strengthening health systems andcapacity</p>
          <p>Access, inclusionand opportunity</p>
          <h2>Key Dates</h2>
          <ul>
            <li>Closing date for CSC applications: Tuesday, 20 October 2026 at 16:00 BST</li>
            <li>HEC application deadline: 20 October 2026 at 4:00 PM (PST)</li>
          </ul>
          <h2>HEC Eligibility Criteria</h2>
          <ul>
            <li>Be a Pakistani/AJ&amp;K national and permanent resident of Pakistan/AJ&amp;K. Dual nationals are not eligible.</li>
            <li>There is no upper age limit for this scholarship.</li>
            <li>For Master scholarship, an applicant must hold a first division in 16 years Bachelors degree in the relevant field of study.</li>
            <li>For PhD scholarship, an applicant must hold a first division in 17/18 years Masters/MS/MPhil degree in the relevant field of study.</li>
            <li>Not have a Second/Third Division in the terminal (latest) degree.</li>
            <li>Result-awaiting candidates may apply, provided they obtain and submit their final degree and transcript before commencement.</li>
            <li>All applicants are required to provide HAT test score. Applicant must have obtained a minimum score of 60 out of 100 in HAT test.</li>
            <li>Only HAT categories (HAT-I, II, III and IV) are acceptable for the scholarship nomination.</li>
            <li>Merit shall be determined strictly on the basis of HAT score.</li>
            <li>In case two or more applicants have the same test score, merit will be determined based on the percentage obtained in the applicant's last completed degree program.</li>
          </ul>
          <p>HEC will undertake the nomination process in Pakistan, while the final selection will be made by the Commonwealth Scholarship Commission.</p>
          <p>Applicants are required to submit online applications at the Commonwealth and HEC portals.</p>
          <a href="https://cscuk.fcdo.gov.uk/scholarships/commonwealth-masters-scholarships/">Master's application</a>
          <a href="https://cscuk.fcdo.gov.uk/scholarships/commonwealth-phd-scholarships-for-least-developed-countries-and-vulnerable-states/">PhD application</a>
          <a href="https://scholarship.hec.gov.pk/">HEC application portal</a>
        </div></body></html>
        """
        page = _parse_hec_commonwealth_announcement(html, url)
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.provider_name, "Commonwealth Scholarship Commission (CSC)")
        self.assertEqual(page.fields["study_destination"], "United Kingdom")
        self.assertEqual(page.fields["study_level"], "Master's and PhD")
        self.assertEqual(page.fields["deadline_text"], "Closing date for CSC applications: Tuesday, 20 October 2026 at 16:00 BST")
        self.assertEqual(page.fields["deadline_date"], "2026-10-20")
        self.assertEqual(page.fields["application_status"], "closed")
        self.assertEqual(page.application_status, "closed")
        self.assertEqual(page.fields["application_url"], "https://scholarship.hec.gov.pk/")
        criteria = [text.casefold() for _kind, _label, text in page.criteria]
        self.assertTrue(any("pakistani/aj&k" in text and "dual nationals" in text for text in criteria))
        self.assertFalse(any("national nominating agency" in text for text in criteria))
        self.assertFalse(any("development themes" in text for text in criteria))
        self.assertTrue(any("no upper age limit" in text for text in criteria))
        self.assertTrue(any("16 years" in text and "first division" in text for text in criteria))
        self.assertTrue(any("17/18 years" in text and "first division" in text for text in criteria))
        self.assertTrue(any("second/third division" in text for text in criteria))
        self.assertTrue(any("result-awaiting" in text for text in criteria))
        self.assertTrue(any("60 out of 100" in text for text in criteria))
        self.assertTrue(any("hat-i" in text for text in criteria))
        self.assertTrue(any("nomination process" in text for text in criteria))
        dual_portal = [
            (kind, label, value) for kind, label, value in page.criteria
            if label == "Dual-portal application"
        ]
        self.assertEqual(len(dual_portal), 1)
        self.assertTrue(_is_mandatory_criterion(dual_portal[0][0], dual_portal[0][2]))
        final_authority = [
            item for item in page.criteria if item[1] == "Final selection authority"
        ]
        self.assertEqual(len(final_authority), 1)
        self.assertIn("nomination process", final_authority[0][2].casefold())
        self.assertIn("final selection", final_authority[0][2].casefold())
        self.assertFalse(any(item[1] == "National nomination authority" for item in page.criteria))
        self.assertFalse(any(
            _is_mandatory_criterion(kind, value)
            for kind, _label, value in page.criteria
            if kind in {"selection_process", "selection_criteria"}
        ))
        self.assertFalse(any(
            "national nominating agency" in value.casefold()
            for _kind, _label, value in page.criteria
        ))
        self.assertEqual(
            page.description,
            "The scholarships are for full-time taught Master's and PhD study at a UK university.",
        )
        portal_evidence = [value for name, value in page.evidence if name == "application_portal"]
        self.assertEqual(len(portal_evidence), 3)
        self.assertTrue(any("commonwealth-masters-scholarships" in value for value in portal_evidence))
        self.assertTrue(any("commonwealth-phd-scholarships" in value for value in portal_evidence))
        self.assertTrue(any("scholarship.hec.gov.pk" in value for value in portal_evidence))
        self.assertTrue(all(source == url for source in page.evidence_sources.values()))
        self.assertTrue(all(source == url for source in page.criteria_sources.values()))

    def test_hec_sharepoint_repairs_joined_words_found_in_saved_eligibility(self) -> None:
        self.assertEqual(
            _clean(
                "throughoutthe academic career; Researchersof approved R&D "
                "Organizations; first divisionin 17/18 years; "
                "Pakistannational; attheCommonwealth portal"
            ),
            "throughout the academic career; Researchers of approved R&D "
            "Organizations; first division in 17/18 years; "
            "Pakistan national; at the Commonwealth portal",
        )

    def test_hec_output_boundary_repairs_fields_and_commonwealth_criteria(self) -> None:
        from app.extraction import _clean

        self.assertEqual(
            _clean("Benefits stated withouta category restriction; "
                   "applicationto cancer research; Thefemale nomination"),
            "Benefits stated without a category restriction; "
            "application to cancer research; The female nomination",
        )
        self.assertEqual(_clean("Closing date: 20 October 2026 at 16:00BST"),
                         "Closing date: 20 October 2026 at 16:00 BST")
        self.assertEqual(_clean("University(overall ranking)"),
                         "University (overall ranking)")

    def test_hec_repairs_exact_joined_tokens_from_live_programme_pages(self) -> None:
        from app.extraction import _clean

        self.assertEqual(
            _clean(
                "doctoralstudy at aUK university under the CSC'ssix themes; "
                "HEC nominationprocess; submit onlineapplication forms; "
                "Access,inclusion and opportunity; HATtests; "
                "onlineapplications"
            ),
            "doctoral study at a UK university under the CSC's six themes; "
            "HEC nomination process; submit online application forms; "
            "Access, inclusion and opportunity; HAT tests; online applications",
        )

    def test_hec_sharepoint_repairs_observed_joined_words_without_rewriting_other_spelling(self) -> None:
        self.assertEqual(
            _clean("Benefits stated withouta category restriction; applicationto cancer research"),
            "Benefits stated without a category restriction; application to cancer research",
        )
        self.assertEqual(
            _clean("doctoralstudy; benefits without acategory restriction; must not beavailing"),
            "doctoral study; benefits without a category restriction; must not be availing",
        )
        self.assertEqual(
            _clean("CSC'ssix themes; Allapplicants; guaranteefinal selection"),
            "CSC's six themes; All applicants; guarantee final selection",
        )
        self.assertEqual(
            _clean("All candidates arerequired to fulfill the scholarship criteria."),
            "All candidates are required to fulfill the scholarship criteria.",
        )
        self.assertEqual(
            _clean("Climate Change andEnvironmental Engineering"),
            "Climate Change and Environmental Engineering",
        )
        self.assertEqual(_clean("Strengthening globalpeace, security and governance"),
                         "Strengthening global peace, security and governance")
        # Preserve source spelling rather than silently correcting factual evidence.
        self.assertIn("Pharmacetuical", _clean("Pharmacetuical Sciences"))

    def test_hec_repairs_saved_commonwealth_text_joins(self) -> None:
        from app.extraction import _clean

        self.assertEqual(
            _clean(
                "Academic Year2027-28; 16years Bachelors degree; "
                "17/18years Masters degree; submittheir final degree; "
                "Pakistan nationaluniversity; USD 2,000/- oractual, whichever is lower"
            ),
            "Academic Year 2027-28; 16 years Bachelors degree; "
            "17/18 years Masters degree; submit their final degree; "
            "Pakistan national university; USD 2,000/- or actual, whichever is lower",
        )

    def test_scrapes_eligibility_from_unlabelled_official_page_paragraphs_and_lists(self) -> None:
        from bs4 import BeautifulSoup
        from app.extraction import _extract_unlabelled_criteria

        html = """
        <main>
          <h1>International Scholarship Programme</h1>
          <p>Applicants must hold a bachelor's degree in a relevant subject.</p>
          <ul>
            <li>Applicants must be citizens of an eligible country.</li>
            <li>Applicants should have English language proficiency at B2 level.</li>
            <li>Relevant professional experience is preferred.</li>
          </ul>
          <p>Applications close on 30 September 2027.</p>
        </main>
        """
        criteria = _extract_unlabelled_criteria(BeautifulSoup(html, "html.parser"))
        texts = [item[2] for item in criteria]

        self.assertTrue(any("bachelor's degree" in text for text in texts))
        self.assertTrue(any("citizens of an eligible country" in text for text in texts))
        self.assertTrue(any("English language proficiency" in text for text in texts))
        preference = next(item for item in criteria if "professional experience" in item[2])
        self.assertEqual(preference[0], "selection_criteria")
        self.assertFalse(any("30 September 2027" in text for text in texts))

    def test_scrapes_requirements_from_linked_official_eligibility_page(self) -> None:
        from app.extraction import extract_criteria_from_html

        html = """
        <main>
          <h1>Eligibility</h1>
          <h2>Who can apply</h2>
          <ul>
            <li>Applicants must hold a recognised bachelor's degree.</li>
            <li>Applicants must be citizens of an eligible country.</li>
          </ul>
          <h2>Language requirements</h2>
          <p>Applicants must demonstrate English language proficiency.</p>
        </main>
        """
        criteria = extract_criteria_from_html(html)
        texts = [item[2] for item in criteria]

        self.assertTrue(any("recognised bachelor's degree" in text for text in texts))
        self.assertTrue(any("eligible country" in text for text in texts))
        self.assertTrue(any("English language proficiency" in text for text in texts))

    def test_no_upper_age_limit_is_informational_not_mandatory(self) -> None:
        from app.extraction import _is_mandatory_criterion

        self.assertFalse(
            _is_mandatory_criterion(
                "age_limit",
                "There is no upper age limit for this scholarship.",
            )
        )
        self.assertTrue(
            _is_mandatory_criterion(
                "age_limit",
                "Maximum age is 35 years.",
            )
        )

    def test_hec_repairs_additional_exact_joins_from_live_announcement(self) -> None:
        from app.extraction import _clean

        self.assertEqual(
            _clean(
                "topursue; Master'sand PHD; forthe Commonwealth; bythe CSC; "
                "femalenomination; permanentresident; fieldof study; "
                "candidatesmay apply; beforethe session; inHAT test; "
                "mayupload results; prescribedby HEC; tosubmit forms; fromthe portal"
            ),
            "to pursue; Master's and PHD; for the Commonwealth; by the CSC; "
            "female nomination; permanent resident; field of study; "
            "candidates may apply; before the session; in HAT test; "
            "may upload results; prescribed by HEC; to submit forms; from the portal",
        )

    def test_commonwealth_authority_keeps_one_nomination_and_final_selection_statement(self) -> None:
        from app.extraction import _parse_hec_commonwealth_announcement

        url = "https://www.hec.gov.pk/english/HECAnnouncements/Pages/CW-Scholarship.aspx"
        html = """
        <div class="ms-rtestate-field">
          <h1>Commonwealth Scholarship Programme 2027-28</h1>
          <p>The scholarships are for full-time taught Master's and PhD study at a UK university.</p>
          <p>HEC will undertake the nomination process in Pakistan in accordance with its prescribed
             eligibility and merit criteria, while the final selection of scholars will be made by
             the Commonwealth Scholarship Commission. Nomination by HEC does not guarantee final
             selection, as the final selection is made by the Commonwealth Scholarship Commission.
             Please note that HEC has only a facilitation role in the nomination process, as the
             final selection will be made by the donor country.</p>
        </div>
        """
        page = _parse_hec_commonwealth_announcement(html, url)
        self.assertIsNotNone(page)
        assert page is not None
        authority = [
            value for kind, label, value in page.criteria
            if kind == "selection_process" and label == "Final selection authority"
        ]
        self.assertEqual(len(authority), 1)
        self.assertIn("HEC will undertake the nomination process", authority[0])
        self.assertIn("final selection of scholars will be made", authority[0])
        self.assertNotIn("does not guarantee", authority[0])
        self.assertNotIn("facilitation role", authority[0])

    def test_rejects_unrelated_or_wrong_cycle_hec_page(self) -> None:
        from app.extraction import _parse_hec_commonwealth_announcement

        self.assertIsNone(_parse_hec_commonwealth_announcement(
            "<html><body><p>General HEC scholarship information.</p></body></html>"
        ))


    def test_line_preserving_cleaner_repairs_live_hec_joined_words(self) -> None:
        from app.extraction import _clean_preserving_lines

        source = (
            "Water Managementand Sustainability\n"
            "Strengthening health systems andcapacity\n"
            "Access, inclusionand opportunity\n"
            "Keep this\n\nseparate"
        )
        self.assertEqual(
            _clean_preserving_lines(source),
            "Water Management and Sustainability\n"
            "Strengthening health systems and capacity\n"
            "Access, inclusion and opportunity\n"
            "Keep this\n\nseparate",
        )

    def test_commonwealth_output_normalizes_description_and_preserves_theme_lines(self) -> None:
        from app.extraction import _parse_hec_commonwealth_announcement

        url = "https://www.hec.gov.pk/english/HECAnnouncements/Pages/CW-Scholarship.aspx"
        html = """
        <div class="ms-rtestate-field">
          <h1>Commonwealth Scholarship Programme 2027-28</h1>
          <p>The scholarships are for full-time taught Master'sand PhD study at aUK university,
             commencing in September/October 2027, and are offered under the CSC'ssix themes.</p>
          <p>HEC will undertake the nominationprocess in Pakistan.</p>
          <p>Applicants are required to submit onlineapplication forms at the HEC portal.</p>
          <p>Science and technology for development</p>
          <p>Strengthening health systems andcapacity</p>
          <p>Access, inclusionand opportunity</p>
          <a href="https://scholarship.hec.gov.pk/">HEC application portal</a>
        </div>
        """
        page = _parse_hec_commonwealth_announcement(html, url)
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("Master's and PhD study at a UK university", page.description or "")
        self.assertIn("CSC's six themes", page.description or "")
        self.assertNotIn("Master'sand", page.description or "")
        self.assertIn("Strengthening health systems and capacity", page.fields["development_themes"])
        self.assertIn("Access, inclusion and opportunity", page.fields["development_themes"])
        self.assertIn("\n", page.fields["development_themes"])
        theme_evidence = next(
            value for name, value in page.evidence if name == "development_themes"
        )
        self.assertEqual(theme_evidence, page.fields["development_themes"])
        self.assertEqual(page.evidence_sources[("development_themes", theme_evidence)], url)
        self.assertTrue(all(source == url for source in page.criteria_sources.values()))
        self.assertTrue(any("nomination process" in value for _kind, _label, value in page.criteria))


    def test_extracts_eligibility_under_question_mark_heading(self) -> None:
        html = """
        <html><body><main>
          <h1>Tailwind for Talents: Scholarships for Graduates and PhD students</h1>
          <h2>Who can apply?</h2>
          <p>International students who have completed their first degree abroad can apply prior to starting a Master's degree program in Germany.</p>
          <p>Priority is given to applicants from DAC countries who have not yet taken up residence in Germany at the time of their application.</p>
          <p>International PhD students who have completed their graduate degree abroad may apply for a PhD program in Germany.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://www.boell.de/en/scholarships")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertTrue(any("completed their first degree abroad" in item[2] for item in page.criteria))
        self.assertTrue(any("DAC countries" in item[2] for item in page.criteria))
        self.assertTrue(any(item[0] == "study_level" and "Master" in item[2] for item in page.criteria))
        self.assertTrue(any(item[0] == "study_level" and "PhD" in item[2] for item in page.criteria))

    def test_extracts_language_requirement_split_across_paragraphs_in_requirements_section(self) -> None:
        html = """
        <html><body><main>
          <h1>Research Fellowship</h1>
          <h2>Requirements</h2>
          <p>Applicants are required to have a very good command</p>
          <p>of the English language.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        self.assertTrue(any(
            item[0] == "language_requirements"
            and "very good command" in item[2].lower()
            and "english language" in item[2].lower()
            for item in criteria
        ))

    def test_extracts_tabular_requirements_under_scholarship_for_studies(self) -> None:
        html = """
        <html><body><main>
          <h1>Hanns Seidel Foundation Requirements</h1>
          <h4>Scholarship for Studies</h4>
          <table><tr><td>am less than 45 years old</td></tr>
          <tr><td>have proof of German language skills of at least B2 or comparable level</td></tr>
          <tr><td>show above-average performance at school or in my studies</td></tr>
          <tr><td>am actively involved in voluntary work</td></tr>
          <tr><td>am politically interested</td></tr>
          <tr><td>support democracy, rule of law, and human rights</td></tr>
          <tr><td>complete a full-time course of study at a state or state-recognized university in Germany.</td></tr></table>
          <ul><li>Richtlinien Studienförderung</li></ul>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        texts = [item[2] for item in criteria]
        self.assertTrue(any("less than 45 years old" in text for text in texts))
        self.assertTrue(any("German language skills" in text for text in texts))
        self.assertTrue(any("full-time course of study" in text for text in texts))
        self.assertIn("age_limit", [item[0] for item in criteria])
        self.assertIn("language_requirements", [item[0] for item in criteria])
        self.assertFalse(any("please contact" in text.lower() for text in texts))
        self.assertFalse(any("submit your application directly" in text.lower() for text in texts))


    def test_filters_rosa_lux_apprentice_promotion_and_repairs_age_rule(self) -> None:
        html = """
        <html><body><main>
          <h1>Lux Like Ausbildung</h1>
          <p>Das neue Förderprogramm „Lux Like Ausbildung“ unterstützt Azubis finanziell und mit einem umfangreichen Begleitprogramm.</p>
          <p>Stipendium für die berufliche Ausbildung – das bietet dir „Lux Like Ausbildung“:</p>
          <p>Individuelle Betreuung durch Mentor*innen – egal ob in der Ausbildung oder deinem Aktivismus.</p>
          <h2>Wer kann sich bewerben?</h2>
          <ul>
            <li>Azubis in einer anerkannten Ausbildung (BBiG/HwO, Gesundheitsberufe oder landesrechtlich geregelt).</li>
            <li>Personen unter 45 Jahre (mit Ausnahmen, z.</li>
            <li>B. für Zweitausbildung oder mit Kindern), die kein berufsqualifizierendes Studium abgeschlossen haben.</li>
            <li>Bewerber*innen mit ständigem Wohnsitz in Deutschland oder Aufenthaltstitel (§ 8 BAföG-Gesetz) oder deutscher Staatsangehörigkeit.</li>
            <li>Ausbildungsvertrag / Schulbescheinigung oder Zusage des Betriebes / der Schule.</li>
          </ul>
          <p>Hier kannst du prüfen, ob deine Ausbildung anerkannt ist: https://www.bibb.de/de/65925.php</p>
          <p>Die restlichen, unpersönlicheren Felder füllst du mit deinen Personaldaten.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        texts = [item[2] for item in criteria]
        age = next(item for item in texts if "unter 45 Jahre" in item)
        self.assertIn("z. B. für Zweitausbildung", age)
        self.assertIn("kein berufsqualifizierendes Studium abgeschlossen", age)
        self.assertTrue(any("anerkannten Ausbildung" in item for item in texts))
        self.assertTrue(any("ständigem Wohnsitz" in item for item in texts))
        self.assertFalse(any("umfangreichen Begleitprogramm" in item for item in texts))
        self.assertFalse(any("Mentor*innen" in item for item in texts))
        self.assertFalse(any("Hier kannst du prüfen" in item for item in texts))
        self.assertFalse(any("unpersönlicheren Felder" in item for item in texts))


    def test_funding_amount_is_not_misclassified_as_eligibility(self) -> None:
        html = """
        <html><body><main>
          <h1>Stipendien für Auszubildende</h1>
          <p>Mit unserem Stipendium für Auszubildende erhalten Auszubildende 300 Euro im Monat.</p>
          <h2>Wer kann sich bewerben?</h2>
          <ol>
            <li>eine Ausbildung in einem anerkannten Ausbildungsberuf absolvieren.</li>
            <li>zu dem in § 8 des Berufsausbildungsgesetzes genannten Personenkreis gehören.</li>
            <li>die Voraussetzungen nach § 10 BAföG entsprechend erfüllen.</li>
          </ol>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/apprentice-scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertIn("300 Euro im Monat", page.fields["funding_summary"])
        self.assertEqual(len(page.criteria), 3)
        self.assertFalse(any("300 Euro" in item[2] for item in page.criteria))


    def test_hss_apprentice_criteria_exclude_administrative_and_informational_notes(self) -> None:
        html = """
        <html><body><main>
          <h1>Stipendien für Auszubildende</h1>
          <h2>Wer kann sich bewerben?</h2>
          <ol>
            <li>eine Ausbildung in einem anerkannten Ausbildungsberuf auf der Grundlage des Berufsbildungsgesetzes (BBiG) absolvieren.</li>
            <li>zu dem in § 8 des Berufsausbildungsgesetzes (BAföG) genannten Personenkreis gehören.</li>
            <li>die Voraussetzungen nach § 10 BAföG entsprechend erfüllen.</li>
            <li>Für die Entscheidung über den Zugang zur Förderung ist das Verzeichnis der anerkannten Ausbildungsberufe des Bundesinstituts für Berufsbildung (BIBB) in der jeweils geltenden Fassung zugrunde zu legen.</li>
            <li>Im Bereich der bundesrechtlich geregelten Ausbildungsberufe ist dieses Verzeichnis abschließend.</li>
            <li>Zur Auslegung der Fördervoraussetzungen nach Ziffer 1 bis 3 gilt Folgendes: Die Förderfähigkeit beschränkt sich nicht auf das Absolvieren einer Erstausbildung.</li>
            <li>Ein vor der Aufnahme in die Förderung erfolgter Studien- oder Ausbildungsabbruch steht einer Aufnahme in die Förderung nicht entgegen.</li>
          </ol>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        texts = [item[2] for item in criteria]
        self.assertEqual(len(texts), 5)
        self.assertTrue(any("anerkannten Ausbildungsberuf" in item for item in texts))
        self.assertTrue(any("§ 8 des Berufsausbildungsgesetzes" in item for item in texts))
        self.assertTrue(any("§ 10 BAföG" in item for item in texts))
        self.assertFalse(any("BIBB" in item for item in texts))
        self.assertFalse(any("abschließend" in item for item in texts))
        clarifications = [item for item in criteria if item[0] == "application_requirements"]
        self.assertEqual(len(clarifications), 2)
        self.assertTrue(any("Erstausbildung" in item[2] for item in clarifications))
        self.assertTrue(any("Ausbildungsabbruch" in item[2] for item in clarifications))
        self.assertTrue(all(not _is_mandatory_criterion(item[0], item[2]) for item in clarifications))


    def test_accepts_german_hss_scholarship_landing_page(self) -> None:
        html = """
        <html><body><main>
          <h1>Studieren – Horizonte erweitern – Zukunft gestalten</h1>
          <p>Ein Stipendium ist weit mehr als nur eine finanzielle Hilfe: Es bietet auch viele interessante Veranstaltungen, eine Gemeinschaft Gleichgesinnter und wertvolle Kontakte. Das Beste daran? Die Chancen stehen gut, dass auch Sie alle nötigen Voraussetzungen für die Bewerbung erfüllen.</p>
          <p>Sie erfüllen die Voraussetzungen und finden sich in unserem Programm wieder?
             Dann bewerben Sie sich! Unser Bewerbungsportal ist geöffnet.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://www.hss.de/stipendium/",
            "Hanns Seidel Foundation – Scholarships",
        )
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.title, "Studieren – Horizonte erweitern – Zukunft gestalten")


    def test_thousands_separator_is_not_misread_as_a_calendar_date(self) -> None:
        from app.extraction import DATE_PATTERN

        for value in (
            "The monthly scholarship is worth 1.500 Euro.",
            "Applicants receive 3.500 Euro per semester.",
            "Funding amounts range from 1.000 to 2.500 Euro.",
        ):
            with self.subTest(value=value):
                self.assertIsNone(DATE_PATTERN.search(value))

        self.assertIsNotNone(DATE_PATTERN.search("Applications close on 15.04.2027."))
        self.assertIsNotNone(DATE_PATTERN.search("Deadline: 15/04/2027."))


    def test_funding_amount_under_deadline_heading_does_not_create_deadline(self) -> None:
        html = """
        <html><body><main>
          <h1>International Student Scholarship</h1>
          <p>The programme supports eligible students studying in Germany.</p>
          <h2>Our Next Application Deadlines</h2>
          <p>Monthly funding is 1.500 Euro for up to 3.5 years.</p>
          <h2>Funding</h2>
          <p>Recipients receive 1.500 Euro per month.</p>
          <h2>Eligibility</h2>
          <ul><li>Applicants must be enrolled at a German university.</li></ul>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://provider.example/international-student-scholarship",
        )
        self.assertIsNotNone(page)
        assert page is not None
        self.assertNotIn("deadline_text", page.fields)
        self.assertIn("1.500 Euro", page.fields.get("funding_summary", ""))


    def test_selection_and_target_audience_are_informational_not_mandatory(self) -> None:
        from app.extraction import _is_mandatory_criterion

        for kind, wording in (
            ("target_audience", "The programme is aimed at early-career researchers."),
            ("selection_process", "Candidates are shortlisted by an independent panel."),
            ("selection_criteria", "Preference is given to applicants with community involvement."),
        ):
            with self.subTest(kind=kind):
                self.assertFalse(_is_mandatory_criterion(kind, wording))



    def test_provider_priority_and_welcome_language_is_informational(self) -> None:
        html = """
        <html><body><main>
          <h1>International Student Scholarship</h1>
          <p>Priority will be given to international students from DAC countries.</p>
          <p>We particularly welcome applications from students who completed their degree abroad.</p>
          <p>Applicants must be enrolled at a state-recognized university in Germany.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        preferences = [item for item in criteria if item[0] == "selection_criteria"]
        mandatory = [item for item in criteria if _is_mandatory_criterion(item[0], item[2])]
        self.assertTrue(any("Priority will be given" in item[2] for item in preferences))
        self.assertTrue(any("particularly welcome" in item[2] for item in preferences))
        self.assertFalse(any("Priority will be given" in item[2] for item in mandatory))
        self.assertFalse(any("particularly welcome" in item[2] for item in mandatory))
        self.assertTrue(any("must be enrolled" in item[2] for item in mandatory))


    def test_encouragement_to_apply_despite_formal_criteria_is_not_a_gate(self) -> None:
        html = """
        <html><body><main>
          <h1>International Scholarship</h1>
          <p>We encourage applicants to apply even if they do not meet the formal requirements.
             We decide on these applications on a case-by-case basis.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        preference = next(
            (item for item in criteria if "encourage applicants" in item[2].lower()),
            None,
        )
        self.assertIsNotNone(preference)
        assert preference is not None
        self.assertEqual(preference[0], "selection_criteria")
        self.assertFalse(_is_mandatory_criterion(preference[0], preference[2]))


    def test_kiel_deutschlandstipendium_separates_eligibility_from_selection_and_documents(self):
        parsed = ExtractedPage(
            title="University of Kiel – Deutschlandstipendium",
            description=None,
            provider_name="Kiel University",
        )
        html = """
        <html><body><main>
          <h1>Information for scholarship recipients</h1>
          <p>All prospective students of Kiel University as well as students of all subjects
             who are already enrolled at Kiel University are eligible to apply.</p>
          <p>Any university entrance qualification that is recognized for university studies
             at the University of Kiel also entitles the holder to apply.</p>
          <p>In addition to a first degree, second or supplementary degree programs as well as
             Master's degree programs are generally eligible for funding.</p>
          <p>Those who already receive merit-based financial support exceeding €30 per month
             will not receive a Germany Scholarship during the funding period.</p>
          <p>The application deadline for the Germany Scholarship 2026/2027 has passed.
             The application deadline for the 2027/2028 scholarship will be published here
             at the beginning of 2027.</p>
          <ul><li>Curriculum vitae</li><li>Letter of motivation</li></ul>
          <p>Applicants who have successfully participated in a Software Challenge and who
             are applying to CAU for Computer Science must submit the scholarship certificate
             and a recommendation letter.</p>
          <p>The following criteria are viewed favorably: special achievements, awards and prizes from the last two years, prior vocational training, internships or voluntary service lasting at least two months.</p>
        </main></body></html>
        """
        result = _augment_kiel_deutschlandstipendium(parsed, html)
        self.assertTrue(any(item[0] == "eligibility" and "preparing to start" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "application_requirements" and "foreign university entrance qualification" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "target_audience" and "second degrees" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "ineligibility" and "exceeding €30" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "application_requirements" and "beginning of 2027" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "required_documents" and "curriculum vitae" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "application_requirements" and "Software Challenge" in item[2] for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == KIEL_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" for item in result.criteria))
        self.assertFalse(any(item[0] == "eligibility" and "social involvement" in item[2].lower() for item in result.criteria))

    def test_kiel_deutschlandstipendium_does_not_invent_a_future_deadline(self):
        parsed = ExtractedPage(
            title="University of Kiel – Deutschlandstipendium",
            description=None,
            provider_name="Kiel University",
        )
        html = """
        <html><body><main>
          <p>The application deadline for 2026/2027 has passed.
             The 2027/2028 deadline will be published at the beginning of 2027.</p>
        </main></body></html>
        """
        result = _augment_kiel_deutschlandstipendium(parsed, html)
        period = next(item[2] for item in result.criteria if item[1] == "Application period")
        self.assertIn("no exact future deadline is confirmed", period)


    def test_haw_kiel_deutschlandstipendium_keeps_entry_and_continuing_student_rules_distinct(self):
        parsed = ExtractedPage(
            title="HAW Kiel Deutschlandstipendium",
            description=None,
            provider_name="HAW Kiel",
        )
        html = """
        <html><body><main>
          <p>Anyone who is studying or intends to study at HAW Kiel within the standard period of study at the beginning of the funding period can apply.</p>
          <p>If you are about to start studying at HAW Kiel or have not yet completed a semester at HAW Kiel, you must have a grade of better than 2.0 in your university entrance qualification.</p>
          <p>All other students must have completed at least half of the ECTS per semester as stipulated in the respective curriculum of the degree program.</p>
          <p>Applicants must not have exceeded the standard period of study for their degree program at the start of the funding period.</p>
          <p>For Bachelor's graduates transferring to a Master's degree course, the grade of the degree qualifying for the Master's degree is decisive. Students must also prove that they are among the top 20% of the respective cohort.</p>
          <p>Applicants with certificates from foreign universities or schools: only the grade converted by uniassist for the German grading system is decisive.</p>
          <p>Applications can only be submitted via the online portal. The applicable application deadline is also stated there.</p>
          <p>Special achievements, awards and prizes from the last two years, previous professional activity, internships or voluntary services of a duration of at least six months.</p>
          <p>Current extracurricular commitment of at least one year.</p>
        </main></body></html>
        """
        result = _augment_haw_kiel_deutschlandstipendium(parsed, html)
        self.assertTrue(any(item[1] == "Study at HAW Kiel" for item in result.criteria))
        self.assertTrue(any(item[1] == "Entry qualification grade" and "better than 2.0" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Study progress" and "half of the ECTS" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Academic ranking evidence" and "top 20%" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Foreign qualification grade conversion" for item in result.criteria))
        self.assertTrue(any(item[1] == "Application deadline" and "stated in that portal" in item[2] for item in result.criteria))
        self.assertTrue(any(item[0] == "selection_criteria" and "six months" in item[2] for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == HAW_KIEL_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))

    def test_fu_berlin_deutschlandstipendium_captures_winter_only_and_acceptance_route(self):
        parsed = ExtractedPage(
            title="Freie Universität Berlin Deutschlandstipendium",
            description=None,
            provider_name="Freie Universität Berlin",
        )
        html = """
        <html><body><main>
          <p>The Deutschlandstipendium scholarship allows students at Freie Universität Berlin of all nations and all parts of society to apply.</p>
          <p>Requirements: enrollment at Freie Universität Berlin within the standard time to degree during the funding period or a letter of acceptance to start a degree program at Freie Universität Berlin.</p>
          <p>300 euros per month for a minimum of two semesters starting in October, extensions are possible.</p>
          <p>Scholarships are always awarded for the winter semester. It is not possible to start the scholarship program in the summer semester.</p>
          <p>Application period for the funding year 2026/2027: The application period ended.</p>
        </main></body></html>
        """
        result = _augment_fu_berlin_deutschlandstipendium(parsed, html)
        self.assertTrue(any(item[1] == "Study at Freie Universität Berlin" for item in result.criteria))
        self.assertTrue(any(item[1] == "International applicants" for item in result.criteria))
        self.assertTrue(any(item[1] == "Funding start" for item in result.criteria))
        self.assertTrue(any(item[1] == "Application period" and "next application deadline" in item[2] for item in result.criteria))
        self.assertTrue(any(item[1] == "Funding amount" and "€300 per month" in item[2] for item in result.criteria))
        self.assertTrue(all(result.criteria_sources[item] == FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL for item in result.criteria))


    def test_fu_berlin_recognizes_first_person_enrolment_and_acceptance_wording(self):
        parsed = ExtractedPage(
            title="Freie Universität Berlin Deutschlandstipendium",
            description=None,
            provider_name="Freie Universität Berlin",
        )
        html = """
        <html><body><main>
          <h1>Am I eligible to apply?</h1>
          <p>I am enrolled as a student at Freie Universität during the funding period for which I wish to apply.</p>
          <p>Or I have received a letter of acceptance from Freie Universität Berlin and will begin my studies there in my first semester.</p>
          <p>During the entire funding period, I will still be within the standard time to degree for my degree program.</p>
          <p>Students from all countries are welcome to apply if they fulfil the eligibility criteria.</p>
        </main></body></html>
        """
        result = _augment_fu_berlin_deutschlandstipendium(parsed, html)
        study_rule = next(
            item for item in result.criteria
            if item[1] == "Study at Freie Universität Berlin"
        )
        self.assertIn("standard time to degree", study_rule[2])
        self.assertTrue(
            any(item[1] == "International applicants" for item in result.criteria)
        )
        self.assertTrue(
            all(url == FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL for url in result.criteria_sources.values())
        )

    def test_privacy_only_santander_page_is_not_promoted_as_a_scholarship(self):
        html = """
        <html><head><title>Scholarships of the Openbank Deutschland AG</title></head>
        <body><main>
          <h1>Scholarships of the Openbank Deutschland AG</h1>
          <p>The collection and processing of data is necessary to carry out a
          selection procedure for scholarships and to enable scholarships to
          be awarded to selected people.</p>
          <p>The following information must be provided in accordance with
          the General Data Protection Regulation when personal data is collected.</p>
          <p>Nationality, current student status, highest level of education,
          year of commencement and average grade are collected.</p>
        </main></body></html>
        """
        result = parse_scholarship_page(
            html,
            "https://www.uni-goettingen.de/en/707360.html",
            "Santander Sorgenfrei Scholarship 2026/2027",
        )
        self.assertIsNone(result)


    def test_application_submission_steps_are_not_misclassified_as_eligibility(self):
        html = """
        <html><body><main>
          <h1>International Student Scholarship</h1>
          <h2>Eligibility</h2>
          <p>Applicants must be enrolled at a recognised university.</p>
          <p>Applicants must submit the completed application through the online portal.</p>
          <p>Bewerber müssen ihre Unterlagen über das Bewerbungsportal einreichen.</p>
          <p>Applications are submitted only through the online portal.</p>
          <p>Die Bewerbung erfolgt ausschließlich online.</p>
        </main></body></html>
        """
        criteria = extract_criteria_from_html(html)
        process_steps = [
            item for item in criteria
            if item[0] == "application_requirements"
        ]
        eligibility = [
            item for item in criteria
            if item[0] not in {"application_requirements", "required_documents"}
            and _is_mandatory_criterion(item[0], item[2])
        ]
        self.assertEqual(len(process_steps), 4)
        self.assertTrue(all(not _is_mandatory_criterion(item[0], item[2]) for item in process_steps))
        self.assertTrue(any("enrolled at a recognised university" in item[2] for item in eligibility))

    def test_application_process_classification_does_not_hide_academic_eligibility(self):
        from app.extraction import _classify_eligibility_statement

        process_kind, _ = _classify_eligibility_statement(
            "Applicants must upload proof of their completed application through the portal."
        )
        study_kind, _ = _classify_eligibility_statement(
            "Applicants must hold a recognised bachelor's degree."
        )
        self.assertEqual(process_kind, "application_requirements")
        self.assertEqual(study_kind, "study_level")


    def test_target_audience_is_informational_unless_source_explicitly_restricts_it(self):
        from app.extraction import _classify_eligibility_statement, _is_mandatory_criterion

        cases = (
            ("The programme is aimed at early-career researchers.", False),
            ("The scholarship is intended for international students.", False),
            ("The programme is only for doctoral candidates.", True),
            ("The programme is restricted to doctoral candidates.", True),
            ("The scholarship is intended exclusively for doctoral candidates.", True),
            ("The award is designed only for doctoral applicants.", True),
            ("The programme is aimed exclusively at PhD students.", True),
            ("The award is reserved for doctoral students.", True),
            ("The scholarship is available exclusively to doctoral candidates.", True),
            ("For international students only, the award is available.", True),
            ("The award is limited to applicants enrolled at a German university.", True),
            ("Das Stipendium richtet sich ausschließlich an Promovierende.", True),
            ("Das Stipendium richtet sich nur an Promovierende.", True),
        )
        for statement, expected_mandatory in cases:
            with self.subTest(statement=statement):
                kind, _ = _classify_eligibility_statement(statement)
                self.assertEqual(kind, "target_audience")
                self.assertEqual(
                    _is_mandatory_criterion(kind, statement),
                    expected_mandatory,
                )

    def test_selection_timing_word_only_does_not_make_target_audience_exclusive(self):
        from app.extraction import _classify_eligibility_statement, _is_mandatory_criterion

        statement = (
            "The programme is aimed at early-career researchers, and candidates "
            "are shortlisted only after an interview."
        )
        kind, _ = _classify_eligibility_statement(statement)
        self.assertEqual(kind, "target_audience")
        self.assertFalse(_is_mandatory_criterion(kind, statement))

    def test_unlabelled_target_audience_statements_are_preserved_without_becoming_gates(self):
        html = """
        <html><body><main>
          <h1>International Research Scholarship</h1>
          <p>The programme is aimed at early-career researchers.</p>
          <p>The scholarship is restricted to doctoral candidates.</p>
          <p>The award is available exclusively to doctoral candidates.</p>
          <p>The programme is intended exclusively for doctoral students.</p>
          <p>The award is reserved for PhD candidates.</p>
        </main></body></html>
        """
        from app.extraction import _is_mandatory_criterion

        criteria = extract_criteria_from_html(html)
        audiences = [item for item in criteria if item[0] == "target_audience"]
        self.assertEqual(len(audiences), 5)
        self.assertFalse(_is_mandatory_criterion(audiences[0][0], audiences[0][2]))
        self.assertTrue(all(
            _is_mandatory_criterion(item[0], item[2])
            for item in audiences[1:]
        ))


class ThwsStibetExtractionTests(unittest.TestCase):
    def test_thws_stibet_i_keeps_semester_gate_and_does_not_make_selection_factors_mandatory(self):
        url = "https://international.thws.de/en/thws-international/ways-to-thws/formalities-and-finances/scholarships/"
        html = """
        <html><body><main>
          <h1>Scholarships</h1>
          <h2>DAAD-scholarship STIBET I</h2>
          <p>International students at THWS can apply for STIBET I scholarships, which are funded by the DAAD with resources from the Federal Foreign Office (AA), provided they have completed at least their third semester at THWS.</p>
          <p>The scholarship is available for a period of one or two months.</p>
          <p>Selection criteria include excellent academic performance, social engagement at THWS, financial need, and the expectation of successful completion within one year.</p>
        </main></body></html>
        """
        from app.extraction import _is_mandatory_criterion

        parsed = parse_scholarship_page(
            html,
            url,
            "DAAD STIBET I Scholarship for International Students",
        )
        self.assertIsNotNone(parsed)
        semester_rules = [
            item for item in parsed.criteria
            if "third semester" in item[2].casefold()
        ]
        self.assertTrue(
            semester_rules,
            "the published third-semester condition must remain visible in the extracted criteria",
        )
        for kind, _label, statement in parsed.criteria:
            if "financial need" in statement.casefold() or "social engagement" in statement.casefold():
                self.assertFalse(
                    _is_mandatory_criterion(kind, statement),
                    "selection factors must not silently become mandatory applicant gates",
                )


class WuerzburgStibetSectionExtractionTests(unittest.TestCase):
    BASE_URL = "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/"

    HTML = """
    <html><head><title>Scholarships and financial support - Student Affairs</title></head><body>
      <main>
        <div id="c765762" class="frame accordion">
          <div class="accordion__content">
            <p>International students studying in a higher semester of a Master course (at least 3rd semester) or State exam, finishing their studies in the winter term can apply for a study completion grant funded by the German Academic Exchange Service (DAAD) in order to prepare for their final exam if they meet certain requirements.</p>
            <p>Deadline: 30 June for students completing their studies until 31 March (winter semester).</p>
            <p>Deadline: 15 January for students completing their studies until 30 September (summer semester).</p>
            <p>Students who are eligible to apply for BAföG (notwithstanding that they receive any) or doing their master thesis abroad cannot apply for a study completion grant within this funding programme.</p>
            <p>There is no legal claim to receive a scholarship when applying.</p>
          </div>
        </div>
        <div id="c1264789" class="frame accordion">
          <div class="accordion__content">
            <p>After additional funds have been allocated by the German Academic Exchange Service (DAAD) in the STIBET I programme, the University of Würzburg can grant scholarships for more equal opportunities in the winter semester 2026/2027 to international students who have not obtained their Abitur in Germany.</p>
            <p>The scholarships are intended to help students overcome special challenges and living circumstances, e.g. students who are refugees, students with a disability (with a degree of at least 50%) and/or a chronic illness, students who care for minors in their own household or care for first and second degree relatives.</p>
            <p>Suitable evidence in German or English of the special challenges and living circumstances must be submitted with the application.</p>
            <p>The scholarships are intended for international students in a higher semester of a Master or state exam course (at least 3rd semester) or doctoral programme.</p>
            <p><strong>Eligibility</strong></p>
            <ul>
              <li>Students must be in good academic standing and show their personal qualification.</li>
              <li>Eligibility also depends on sufficient proof of indigence.</li>
              <li>Students who are entitled to apply for BAföG are not eligible.</li>
              <li>Applications proving the special need of students in a higher semester (3rd semester Master, state exam or doctoral degree) may be handed in until 04 September.</li>
              <li>There is no legal claim to receive a scholarship.</li>
            </ul>
          </div>
        </div>
      </main>
    </body></html>
    """

    def test_study_completion_fragment_does_not_inherit_equal_opportunities_rules(self):
        parsed = parse_scholarship_page(
            self.HTML,
            self.BASE_URL + "#c765762",
            "University of Würzburg – DAAD STIBET I Study Completion Grant",
        )
        self.assertIsNotNone(parsed)
        content = " ".join([parsed.description or ""] + [str(value) for value in parsed.fields.values()] + [item[2] for item in parsed.criteria]).casefold()
        self.assertIn("at least 3rd semester", content)
        self.assertIn("30 june", content)
        self.assertIn("15 january", content)
        self.assertNotIn("indigence", content)
        self.assertNotIn("equal opportunities", content)
        self.assertNotIn("chronic illness", content)

    def test_equal_opportunities_fragment_does_not_inherit_study_completion_rules(self):
        from app.matching import evaluate_criterion

        parsed = parse_scholarship_page(
            self.HTML,
            self.BASE_URL + "#c1264789",
            "University of Würzburg – DAAD STIBET I Equal Opportunities Scholarship",
        )
        self.assertIsNotNone(parsed)
        content = " ".join([parsed.description or ""] + [str(value) for value in parsed.fields.values()] + [item[2] for item in parsed.criteria]).casefold()
        self.assertIn("more equal opportunities", content)
        self.assertIn("chronic illness", content)
        self.assertIn("indigence", content)
        self.assertIn("04 september", content, "the no-year application window should be retained verbatim")
        sensitive_rules = [
            item for item in parsed.criteria
            if any(term in item[2].casefold() for term in ("refugee", "disability", "chronic illness", "care for minors"))
        ]
        self.assertTrue(sensitive_rules, "provider-published personal circumstances should remain visible")
        for kind, label, requirement in sensitive_rules:
            result = evaluate_criterion(
                {
                    "criterion_type": kind,
                    "criterion_label": label,
                    "requirement_text": requirement,
                    "is_mandatory": True,
                },
                {},
            )
            self.assertEqual(result["status"], "unknown")
            self.assertIn("does not ask you to disclose", result["explanation"])
        self.assertNotIn("30 june", content)
        self.assertNotIn("15 january", content)

        financial_rule = next(
            (item for item in parsed.criteria if "indigence" in item[2].casefold()),
            None,
        )
        self.assertIsNotNone(financial_rule, "financial indigence must remain visible as an extracted rule")
        if financial_rule is not None:
            result = evaluate_criterion(
                {
                    "criterion_type": financial_rule[0],
                    "criterion_label": financial_rule[1],
                    "requirement_text": financial_rule[2],
                    "is_mandatory": True,
                },
                {},
            )
            self.assertEqual(result["status"], "unknown")
            self.assertIn("does not ask for income", result["explanation"])

    def test_missing_curated_fragment_fails_closed_instead_of_parsing_full_index(self):
        parsed = parse_scholarship_page(
            self.HTML,
            self.BASE_URL + "#missing-section-anchor",
            "University of Würzburg – DAAD STIBET I Study Completion Grant",
        )
        self.assertIsNone(parsed)


class StatusAndTitleAccuracyRegressionTests(unittest.TestCase):
    def test_generic_apply_now_cta_does_not_mark_a_record_open(self):
        self.assertEqual(_classify_application_status("Apply now", None), "unknown")
        self.assertEqual(
            _classify_application_status("Apply now for this scholarship", "2099-01-01"),
            "unknown",
        )
        self.assertEqual(
            _classify_application_status("Apply now. Applications are open for the winter semester.", None),
            "open",
        )

    def test_schema_and_meta_iso_deadline_metadata_is_recovered(self):
        html = """
        <html><head>
          <script type="application/ld+json">
            {"@type": "JobPosting", "validThrough": "2027-01-15T23:59:00+01:00"}
          </script>
        </head><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
          <p>Funding: Monthly stipend.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(_parse_deadline_date(page.fields.get("deadline_text")), "2027-01-15")

        meta_html = """
        <html><head><meta itemprop="validThrough" content="2027-02-01"></head>
        <body><main>
          <h1>Example Scholarship | Example University</h1>
          <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
          <p>Funding: Monthly stipend.</p>
        </main></body></html>
        """
        meta_page = parse_scholarship_page(meta_html, "https://example.org/scholarship")
        self.assertIsNotNone(meta_page)
        assert meta_page is not None
        self.assertEqual(meta_page.title, "Example Scholarship")
        self.assertEqual(_parse_deadline_date(meta_page.fields.get("deadline_text")), "2027-02-01")

    def test_explicit_semester_application_windows_derive_statuses_without_inventing_years(self):
        window = "Application period: 1 May 2027 – 15 July 2027."
        self.assertEqual(
            _classify_application_status(window, "2027-07-15", today=date(2026, 12, 31)),
            "upcoming",
        )
        self.assertEqual(
            _classify_application_status(window, "2027-07-15", today=date(2027, 6, 1)),
            "open",
        )
        self.assertEqual(
            _classify_application_status(window, "2027-07-15", today=date(2027, 8, 1)),
            "closed",
        )
        self.assertEqual(
            _classify_application_status(
                "Applications for the summer semester 2027 are open from 1 December 2026 to 15 January 2027.",
                "2027-01-15",
                today=date(2026, 12, 31),
            ),
            "open",
        )
        self.assertEqual(_classify_application_status("Application deadline: 1 January 2099", "2099-01-01"), "unknown")
        self.assertEqual(
            _classify_application_status("Application period: 1 May – 15 July.", None, today=date(2026, 12, 31)),
            "unknown",
        )

    def test_structured_application_window_and_microdata_deadline_metadata(self):
        html = """
        <html><head>
          <script type="application/ld+json">
            {"@context": "https://schema.org", "@graph": [{
              "@type": "JobPosting",
              "applicationStartDate": "2099-05-01",
              "applicationEndDate": "2099-07-15T23:59:00+02:00"
            }]}
          </script>
        </head><body><main>
          <h1>Example Window Scholarship</h1>
          <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
          <p>Funding: Monthly stipend.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.org/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(_parse_deadline_date(page.fields.get("deadline_text")), "2099-07-15")
        self.assertIn("Application period: 2099-05-01 to 2099-07-15", page.fields["deadline_text"])
        self.assertEqual(page.application_status, "upcoming")
        self.assertTrue(any(name == "deadline_metadata" for name, _ in page.evidence))

        microdata_html = """
        <html><body><main>
          <h1>Microdata Scholarship</h1>
          <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
          <p>Funding: Monthly stipend.</p>
          <time itemprop="validThrough" datetime="2099-02-01">1 February 2099</time>
        </main></body></html>
        """
        microdata_page = parse_scholarship_page(microdata_html, "https://example.org/scholarship")
        self.assertIsNotNone(microdata_page)
        assert microdata_page is not None
        self.assertEqual(_parse_deadline_date(microdata_page.fields.get("deadline_text")), "2099-02-01")

    def test_title_suffix_cleanup_and_generic_title_rejection(self):
        from app.extraction import _clean_title_text

        self.assertEqual(
            _clean_title_text("Example Scholarship | Example Provider"),
            "Example Scholarship",
        )
        self.assertTrue(_is_generic_title("Home - Scholarship and Culture"))
        self.assertTrue(_is_generic_title("Doctoral scholarship"))
        self.assertTrue(_is_generic_title("Information for scholarship recipients:"))
        self.assertTrue(_is_generic_title("Become a scholarship holder!"))
        self.assertFalse(_is_generic_title("Evangelisches Studienwerk Doctoral Scholarship"))
        html = """
        <html><head><title>Home - Scholarship and Culture | Example Provider</title></head>
        <body><main>
          <h1>Home - Scholarship and Culture</h1>
          <p>Eligibility: Applicants must be enrolled in a degree programme.</p>
          <p>Funding: Monthly stipend.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(
            html,
            "https://example.org/scholarship",
            "Example Named Scholarship",
        )
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.title, "Example Named Scholarship")
        self.assertIsNone(parse_scholarship_page(html, "https://example.org/scholarship"))


    def test_extracts_german_application_portal_label(self) -> None:
        html = """
        <html><body><main>
          <h1>Hanns Seidel Scholarship for Apprentices</h1>
          <p>Der Zugang zu unserem Bewerbungsportal ist geöffnet.</p>
          <a href="https://portal.example.de/start">Bewerbungsportal</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.de/stipendium")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.fields["application_url"], "https://portal.example.de/start")
        self.assertIn(("application_url", "https://portal.example.de/start"), page.evidence)

    def test_extracts_german_zur_bewerbung_link(self) -> None:
        html = """
        <html><body><main>
          <h1>FES Scholarship for International Students</h1>
          <p>Eligibility: This scholarship is available to international students enrolled at a German university.</p>
          <h2>Bewerbung</h2>
          <p>Sie möchten sich bewerben? Dann geht es hier weiter:</p>
          <a href="https://www.example.org/studienfoerderung/bewerbung">Zur Bewerbung</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://www.example.org/stipendium")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(
            page.fields["application_url"],
            "https://www.example.org/studienfoerderung/bewerbung",
        )

    def test_extracts_online_portal_label_in_application_section(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Deutschlandstipendium</h1>
          <h2>How and where can you apply?</h2>
          <p>Applications can only be submitted via the online portal.</p>
          <a href="https://portal.example.edu/apply">online portal</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.edu/scholarships")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.fields["application_url"], "https://portal.example.edu/apply")

    def test_accessible_application_link_name_is_supported(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: International students at Example University may apply.</p>
          <a href="https://apply.example.edu/start" aria-label="Apply online">Open</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.edu/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertEqual(page.fields["application_url"], "https://apply.example.edu/start")

    def test_ambiguous_german_application_portals_are_not_guessed(self) -> None:
        html = """
        <html><body><main>
          <h1>Example Scholarship</h1>
          <p>Eligibility: Students at Example University may apply for this scholarship.</p>
          <a href="https://apply-one.example.edu">Bewerbungsportal</a>
          <a href="https://apply-two.example.edu">Bewerbungsportal</a>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.edu/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertNotIn("application_url", page.fields)

    def test_applicant_category_uses_structured_eligibility_criteria(self) -> None:
        html = """
        <html><body><main>
          <h1>Example DAAD Scholarship</h1>
          <p>This scholarship provides a short-term grant.</p>
          <h2>Who can apply?</h2>
          <p>International students at THWS can apply for the scholarship after their third semester.</p>
        </main></body></html>
        """
        page = parse_scholarship_page(html, "https://example.edu/scholarship")
        self.assertIsNotNone(page)
        assert page is not None
        self.assertTrue(page.criteria)
        self.assertEqual(page.applicant_category, "student")

    def test_classifies_doctoral_candidates_as_students(self) -> None:
        self.assertEqual(
            _classify_applicant_category("The programme is for international doctoral candidates."),
            "student",
        )
        self.assertEqual(
            _classify_applicant_category("The scholarship supports PhD applicants."),
            "student",
        )

    def test_classifies_apprentices_as_a_distinct_group(self) -> None:
        self.assertEqual(
            _classify_applicant_category("Hanns Seidel Scholarship for Apprentices"),
            "apprentice",
        )
        self.assertEqual(
            _classify_applicant_category("Stipendien für Auszubildende"),
            "apprentice",
        )

    def test_classifies_researchers_without_relabeling_students(self) -> None:
        self.assertEqual(
            _classify_applicant_category("A fellowship for early-career researchers."),
            "researcher",
        )
        self.assertEqual(
            _classify_applicant_category("Students may apply; faculty members review applications."),
            "student",
        )


if __name__ == "__main__":
    unittest.main()
