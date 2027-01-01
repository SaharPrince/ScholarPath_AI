"""Offline regression tests for official German scholarship page extraction."""
import unittest

from app.extraction import (
    _parse_deadline_date,
    augment_curated_programme,
    parse_scholarship_page,
)
from app.source_catalog import GERMANY_SOURCES


AVICENNA_URL = "https://www.avicenna-studienwerk.de/internationales-stipendienprogramm/"
VILLIGST_STUDENT_URL = "https://www.evstudienwerk.de/english/scholarship-for-students/"
VILLIGST_DOCTORAL_URL = "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/"
GOETTINGEN_EMERGENCY_URL = "https://www.uni-goettingen.de/en/516678.html"
GOETTINGEN_BURSARY_URL = "https://www.uni-goettingen.de/en/516679.html"


def parse_curated(html, url, title, provider):
    parsed = parse_scholarship_page(html, url, title)
    return augment_curated_programme(parsed, html, url, title, provider)


class ProviderPageRegressionTests(unittest.TestCase):
    def test_avicenna_isp_extracts_closed_status_deadline_funding_and_exclusions(self):
        html = """
        <html><head><title>Internationales Stipendienprogramm (ISP) – Avicenna-Studienwerk e.V.</title></head>
        <body><main><article><div class="entry-content">
          <p>Das internationale Stipendienprogramm fördert internationale muslimische Studierende und Promovierende.</p>
          <p>Eine Bewerbung ist aktuell nicht möglich.</p>
          <h2>Finanzielle Förderung</h2>
          <p>Die finanzielle Förderung besteht aus einem monatlichen Stipendium. Die Stipendien müssen nicht zurückgezahlt werden.</p>
          <h4>Studienförderung</h4>
          <h5>844 €</h5><p>monatliche Stipendienrate</p>
          <h5>100 €</h5><p>monatlicher Zuschuss zur Krankenversicherung</p>
          <h5>100 €</h5><p>monatliche Mobilitätspauschale</p>
          <h4>Promotionsförderung</h4>
          <h5>1275 €</h5><p>monatliche Stipendienrate</p>
          <h5>100 €</h5><p>monatlicher Zuschuss zur Krankenversicherung</p>
          <h5>100 €</h5><p>monatliche Mobilitätspauschale</p>
          <p>Das Stipendienprogramm richtet sich an internationale Studierende und Promovierende,
          die an einer Hochschule in Deutschland ein Masterstudium oder eine Promotion absolvieren wollen.</p>
          <h4>Bewerbungsvoraussetzungen</h4>
          <ul>
            <li>Überdurchschnittliches Leistungspotential für das Studium/die Forschung</li>
            <li>Soziales, kulturelles oder politisches Engagement</li>
            <li>Masterstudium oder Promotion an einer staatlich anerkannten Hochschule in Deutschland</li>
            <li>Praktische Ausbildung beim Islamkolleg Deutschland, sofern ein Theologiestudium angestrebt wird</li>
            <li>Nicht förderfähig: Bachelorstudium</li>
            <li>Studium in Teilzeit</li>
            <li>Staatsexamen</li>
          </ul>
          <p>Die Doppelförderung durch andere Begabtenförderwerke sowie die Förderung eines zweiten Masterstudiums oder einer zweiten Promotion sind ausgeschlossen.</p>
          <p>Das Bewerbungsportal ist momentan geschlossen.</p>
          <h3>Bewerbungszeitraum:</h3><p>01.03. – 15.04.2026</p>
          <a href="https://bewerbung.avicenna-studienwerk.de/">JETZT BEWERBEN</a>
        </div></article></main></body></html>
        """
        parsed = parse_curated(
            html, AVICENNA_URL,
            "Avicenna Studienwerk – International Scholarship Programme",
            "Avicenna Studienwerk",
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.application_status, "closed")
        self.assertEqual(parsed.fields.get("deadline_date"), "2026-04-15")
        self.assertEqual(_parse_deadline_date(parsed.fields.get("deadline_text")), "2026-04-15")
        funding = parsed.fields.get("funding_summary", "")
        self.assertIn("€844", funding)
        self.assertIn("€1,275", funding)
        self.assertIn("€100", funding)
        self.assertEqual(
            parsed.fields.get("application_url"),
            "https://bewerbung.avicenna-studienwerk.de/",
        )
        self.assertTrue(any(kind == "ineligibility" and "Bachelor" in statement for kind, _, statement in parsed.criteria))
        self.assertTrue(any(url == AVICENNA_URL for url in parsed.evidence_sources.values()))
        self.assertTrue(any(url == AVICENNA_URL for url in parsed.criteria_sources.values()))

    def test_villigst_student_page_keeps_exception_routes_funding_conflict_and_recurring_deadlines(self):
        html = """
        <html><head><title>Scholarship for students » Evangelisches Studienwerk Villigst</title></head>
        <body><article><h1>Scholarship for students</h1><main><div id="the-blocks">
          <section class="block block-textabschnitt">
            <h2>Scholarships for Students</h2>
            <p>Our financial scholarship includes up to 855 Euros monthly plus 300 Euros for cost of studies.</p>
            <p>Evangelisches Studienwerk awards scholarships for studying at universities in Germany.</p>
            <p>The financial scholarship includes up to 992 Euros monthly plus an allowance for cost of studies.</p>
            <h2>Requirements for the application for a scholarship</h2>
            <ul>
              <li>Proven social commitment and proven suitability for the course of studies.</li>
              <li>Membership in a Protestant church (exceptions are possible: non-members may apply for committee review).</li>
              <li>Citizenship of an EU member or accession country or other citizenship in accordance with Section 8 of the German Federal Training Assistance Act (BAföG).</li>
              <li>For applicants without German citizenship: good German language skills (DSH or TestDaF).</li>
              <li>Valid qualification for university studies.</li>
              <li>At the time of application, students must not have advanced beyond the 3rd subject-related semester.</li>
              <li>Applicants older than 45 must also enclose a special application.</li>
            </ul>
            <p>We cannot support any students in part-time studies.</p>
            <p>It is not possible to exclusively apply for support for a Masters course or a second course of studies.</p>
            <h2>Application deadlines and fees</h2>
            <p>The application deadline for acceptance for the winter semester is 15th January.</p>
            <p>The application deadline for acceptance for the summer semester is 15th July.</p>
            <p>The processing charge is 12 euros.</p>
            <a href="https://www.villigst.net/ESW/bew/startbew.nsf/MailNeuesPasswort?OpenForm&bewerbertyp=GF">Go to the online application portal</a>
          </section>
        </div></main></article></body></html>
        """
        parsed = parse_curated(
            html, VILLIGST_STUDENT_URL,
            "Evangelisches Studienwerk Scholarship for Students",
            "Evangelisches Studienwerk",
        )
        self.assertIsNotNone(parsed)
        self.assertIn("conflicting figures", parsed.fields.get("funding_summary", ""))
        self.assertIn("€855", parsed.fields.get("funding_summary", ""))
        self.assertIn("€992", parsed.fields.get("funding_summary", ""))
        deadline = parsed.fields.get("deadline_text", "")
        self.assertIn("15 January", deadline)
        self.assertIn("15 July", deadline)
        self.assertIsNone(_parse_deadline_date(deadline))
        joined = " ".join(statement for _, _, statement in parsed.criteria)
        self.assertIn("third subject-related semester", joined)
        self.assertIn("DSH", joined)
        self.assertIn("exceptions are possible", joined)
        self.assertIn("older than 45", joined)
        self.assertEqual(
            parsed.fields.get("application_url"),
            "https://www.villigst.net/ESW/bew/startbew.nsf/MailNeuesPasswort?OpenForm&bewerbertyp=GF",
        )

    def test_villigst_doctoral_page_keeps_recurring_periods_and_final_phase_exclusion(self):
        html = """
        <html><head><title>Scholarship for doctoral students » Evangelisches Studienwerk Villigst</title></head>
        <body><article><h1>Scholarship for doctoral students</h1><main><div id="the-blocks">
          <section class="block block-textabschnitt">
            <h2>Our scholarship for doctoral students</h2>
            <p>The full scholarship is currently 1.750 Euro per month. Doctoral candidates receive a research allowance of 100 Euro.</p>
            <p>Scholarships are initially granted for three years and may be extended to four and a half years.</p>
            <p>Applications from doctoral students whose work is already in the final phase cannot be considered for a doctoral scholarship.</p>
            <h2>Requirements for the application for doctoral scholarship support</h2>
            <ul>
              <li>Membership of a Protestant church (exceptions in justified cases).</li>
              <li>Quickly completed degree.</li>
              <li>Above-average study and examination performance.</li>
              <li>Degree giving entitlement to a doctorate.</li>
              <li>Admission to the doctorate by the university.</li>
              <li>Students with a foreign degree can apply if admitted to a university in the Federal Republic of Germany for a doctorate.</li>
            </ul>
            <h2>Application periods</h2>
            <p>1.9. to the first business day in December (midnight).</p>
            <p>1.3. to the first business day in June (midnight).</p>
            <a href="https://www.villigst.net/ESW/bew/startbew.nsf/MailNeuesPasswort?OpenForm&bewerbertyp=Promotion">Register for the online application for a doctorate</a>
          </section>
        </div></main></article></body></html>
        """
        parsed = parse_curated(
            html, VILLIGST_DOCTORAL_URL,
            "Evangelisches Studienwerk Doctoral Scholarship",
            "Evangelisches Studienwerk",
        )
        self.assertIsNotNone(parsed)
        funding = parsed.fields.get("funding_summary", "")
        self.assertIn("€1,750", funding)
        self.assertIn("€100", funding)
        deadline = parsed.fields.get("deadline_text", "")
        self.assertIn("first business day in December", deadline)
        self.assertIn("first business day in June", deadline)
        self.assertIsNone(_parse_deadline_date(deadline))
        self.assertTrue(any(kind == "ineligibility" and "final phase" in statement for kind, _, statement in parsed.criteria))
        self.assertTrue(any(kind == "doctoral_admission" for kind, _, _ in parsed.criteria))

    def test_goettingen_emergency_grant_fallback_does_not_invent_amount_or_deadline(self):
        html = """
        <html><body><main>
          <h1>Emergency Grants for Students in Financial Difficulty</h1>
          <p>International students of Göttingen University, regularly at least in their 3rd semester,
          who find themselves in unexpected financial difficulty while studying at Göttingen University
          and who have financed most their studies on their own can receive short-term support.</p>
          <p>The support provides financial assistance without completely covering all living expenses.
          The scholarships are awarded for a maximum of six months. An application is required.</p>
          <p>Contact Nina Giebel for detailed information and advice. Email: beihilfe@uni-goettingen.de</p>
        </main></body></html>
        """
        parsed = augment_curated_programme(
            None, html, GOETTINGEN_EMERGENCY_URL,
            "University of Göttingen – Emergency Grants for Students in Financial Difficulty",
            "University of Göttingen",
        )
        self.assertIsNotNone(parsed)
        self.assertIn("six months", parsed.fields.get("funding_summary", ""))
        self.assertNotIn("€", parsed.fields.get("funding_summary", ""))
        self.assertIsNone(parsed.fields.get("deadline_text"))
        self.assertTrue(any("third semester" in statement for _, _, statement in parsed.criteria))

    def test_goettingen_academic_bursary_fallback_requires_registered_thesis(self):
        html = """
        <html><body><main>
          <h1>Academic Degree Bursaries</h1>
          <p>Through DAAD funding, the bursary committee awards partial scholarships to international students.</p>
          <p>They are intended for students who have financed most of their studies themselves and are about to complete their studies at the University of Göttingen.</p>
          <p>The scholarships are awarded for a maximum of six months. Applicants must have registered the written thesis of their current course of study.</p>
        </main></body></html>
        """
        parsed = augment_curated_programme(
            None, html, GOETTINGEN_BURSARY_URL,
            "University of Göttingen – Academic Degree Bursaries for International Students",
            "University of Göttingen",
        )
        self.assertIsNotNone(parsed)
        joined = " ".join(statement for _, _, statement in parsed.criteria)
        self.assertIn("registered the written thesis", joined)
        self.assertIn("financed most", joined)
        self.assertIn("six months", parsed.fields.get("funding_summary", ""))
        self.assertIsNone(parsed.fields.get("deadline_text"))

    def test_scientia_page_has_its_own_provider_funding_and_mandatory_2027_sessions(self):
        html = """
        <html><body><main>
          <h1>SCIENTIA Scholarship Programme</h1>
          <p>Excellent junior female scientists at JMU can apply for the SCIENTIA scholarship programme.</p>
          <h2>Award Criteria</h2>
          <p>SCIENTIA supports junior female academics in transitional phases in the event that further qualification is not immediately possible.</p>
          <p>All doctoral junior researchers who can prove a close connection to JMU from the time of application until the end of the funding period are eligible to apply.</p>
          <p>Before submitting an application, attendance at a general information session is mandatory and a prerequisite for applying.</p>
          <ul>
            <li>February 3, 2027, at 11:00 a.m.: Information session in German</li>
            <li>February 15, 2027, at 9:00 a.m.: Information session in English</li>
          </ul>
          <p>Attendance at one of the two sessions is mandatory. Please register by email at jmu-gleichstellungsfoerderung@uni-wuerzburg.de.</p>
          <p>For applicants for a doctoral degree scholarship, a personal consultation is also mandatory afterward.</p>
          <p>The scholarship period is usually a maximum of 12 months. The amount depends on the qualification level and the personal situation.</p>
          <p>The call for applications takes place twice a year: in spring by 31 March and in autumn until 30 September.</p>
        </main></body></html>
        """
        from app.extraction import SCIENTIA_SCHOLARSHIP_URL

        parsed = parse_curated(
            html,
            SCIENTIA_SCHOLARSHIP_URL,
            "SCIENTIA Scholarship Programme",
            "University of Würzburg",
        )
        self.assertEqual(parsed.provider_name, "University of Würzburg")
        self.assertEqual(parsed.title, "SCIENTIA Scholarship Programme")
        self.assertIn("up to 12 months", parsed.fields["funding_summary"])
        self.assertIn("31 March 2027", parsed.fields["deadline_text"])
        self.assertIn("15 February 2027", " ".join(x[2] for x in parsed.criteria))
        self.assertTrue(any("mandatory information session" in x[2].lower() for x in parsed.criteria))
        self.assertEqual(parsed.application_status, "upcoming")

    def test_humboldt_opening_schedule_is_not_written_as_a_deadline(self):
        html = """
        <html><body><main>
          <h1>Humboldt Research Fellowship</h1>
          <p>Postdoctoral researchers, experienced researchers, all countries (excluding Germany), 6–24-month research stay in Germany.</p>
          <p>We have received the maximum number of applications for the November 2026 call. The next call will open on March 15, 2027.</p>
          <p>We will publish the new application procedure and timeline in February 2027.</p>
          <h2>Postdocs</h2>
          <p>The fellowship amount is €3,000 plus additional benefits and lasts from 6 to 24 months.</p>
          <h2>Experienced researchers</h2>
          <p>The fellowship amount is €3,600 plus additional benefits and lasts from 6 to 18 months.</p>
          <p>Did you complete your doctorate during the last four years?</p>
          <p>Did you complete your doctorate during the last twelve years?</p>
        </main></body></html>
        """
        from app.extraction import HUMBOLDT_RESEARCH_FELLOWSHIP_URL

        parsed = parse_curated(
            html,
            HUMBOLDT_RESEARCH_FELLOWSHIP_URL,
            "Humboldt Research Fellowship",
            "Alexander von Humboldt Foundation",
        )
        self.assertEqual(parsed.application_status, "upcoming")
        self.assertIsNone(parsed.fields.get("deadline_text"))
        self.assertIn("opens on 15 March 2027", parsed.fields["application_schedule_text"])
        self.assertIn("€3,000", parsed.fields["funding_summary"])
        self.assertIn("€3,600", parsed.fields["funding_summary"])
        self.assertIsNone(_parse_deadline_date(parsed.fields.get("deadline_text")))

    def test_humboldt_funding_record_uses_direct_curated_page(self):
        source = next(
            item for item in GERMANY_SOURCES
            if item["name"] == "Alexander von Humboldt Foundation – Funding"
        )
        from app.extraction import HUMBOLDT_RESEARCH_FELLOWSHIP_URL
        self.assertIn(HUMBOLDT_RESEARCH_FELLOWSHIP_URL, source["programme_urls"])

    def test_humboldt_and_scientia_are_separate_curated_programmes(self):
        sources = {source["name"]: source for source in GERMANY_SOURCES}
        humboldt = sources["Alexander von Humboldt Foundation – Funding"]
        self.assertEqual(len(humboldt["programme_urls"]), 1)
        self.assertEqual(
            humboldt["programme_titles"][humboldt["programme_urls"][0]],
            "Humboldt Research Fellowship",
        )
        romant = sources["University of Würzburg – Romana Schott Scholarship"]
        scientia_url = romant["programme_urls"][0]
        self.assertEqual(romant["programme_titles"][scientia_url], "SCIENTIA Scholarship Programme")
        self.assertEqual(romant["programme_provider_names"][scientia_url], "University of Würzburg")
        self.assertEqual(romant["programme_source_names"][scientia_url], "University of Würzburg – SCIENTIA Scholarship Programme")

    def test_villigst_doctoral_followup_is_catalogued_for_live_discovery(self):
        source = next(
            source for source in GERMANY_SOURCES
            if source["name"].startswith("Evangelisches Studienwerk")
        )
        self.assertEqual(
            source["programme_eligibility_urls"][VILLIGST_DOCTORAL_URL],
            ("https://www.evstudienwerk.de/english/scholarship-for-doctoral-students-faq/",),
        )


    def test_tuebingen_stibet_fragments_keep_each_grants_facts_separate(self):
        html = """
        <html><head><title>DAAD STIBET Grants</title></head><body><main>
          <div id="c2171631">
            <h2>Target group</h2>
            <p>The grant is only offered to international students and doctoral candidates who are nearing completion of their studies and encountering unexpected financial difficulties. It is usually €550 with a maximum funding period of 3 months.</p>
            <p>Excluded are individuals who have completed their education in Germany and individuals with German citizenship.</p>
          </div>
          <div id="c2171637">
            <h2>Target group</h2>
            <p>The scholarship is only offered to students and doctoral candidates who have demonstrated outstanding commitment to the international context of their university and who encounter unexpected financial difficulties. It is usually €550 with a maximum funding period of 3 months.</p>
            <p>Excluded are individuals who have completed their education in Germany and individuals with German citizenship.</p>
          </div>
          <div id="c2171646">
            <h2>Target group</h2>
            <p>The STIBET Opportunity Scholarship is aimed at students and doctoral candidates who are facing particular challenges in their studies that cause them to have increased expenses. It usually amounts to €300 with a maximum funding period of 5 months.</p>
            <p>Excluded are individuals who have completed their education in Germany and individuals with German citizenship.</p>
          </div>
        </main></body></html>
        """
        cases = (
            (
                "c2171631",
                "DAAD STIBET Study Completion Grant",
                "nearing completion",
                "outstanding commitment",
                "€550",
                "€300",
            ),
            (
                "c2171637",
                "DAAD STIBET Engagement Grant",
                "outstanding commitment",
                "nearing completion",
                "€550",
                "€300",
            ),
            (
                "c2171646",
                "DAAD STIBET Equal Opportunity Grant",
                "increased expenses",
                "nearing completion",
                "€300",
                "€550",
            ),
        )
        for fragment, title, expected, excluded, amount, other_amount in cases:
            with self.subTest(grant=title):
                parsed = parse_scholarship_page(
                    html,
                    f"https://uni-tuebingen.de/en/273324#{fragment}",
                    title,
                )
                self.assertIsNotNone(parsed)
                self.assertIn(amount, parsed.fields.get("funding_summary", ""))
                self.assertNotIn(other_amount, parsed.fields.get("funding_summary", ""))
                description = parsed.description or ""
                self.assertIn(expected, description)
                self.assertNotIn(excluded, description)
                self.assertTrue(parsed.criteria)



if __name__ == "__main__":
    unittest.main()
