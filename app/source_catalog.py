"""Curated official German scholarship and funding source indexes.

Source pages are not scholarship records. The evidence-based extractor must
identify a specific opportunity before it is added to the catalogue.
"""

from app.database import get_connection


LEGACY_HEC_URL = "https://www.hec.gov.pk/Site/Scholarship/default.aspx"

LEGACY_KIEL_DEUTSCHLANDSTIPENDIUM_PDF_URL = "https://www.uni-kiel.de/gf-praesidium/de/recht/interne-richtlinien/guidelines-of-kiel-university-for-the-award-of-deutschlandstipendium"

GERMANY_SOURCES = (
    {"name": "German Federal Foreign Office – Scholarship Providers", "official_url": "https://www.auswaertiges-amt.de/en/visa-service/buergerservice/faq/01-stipendien/606688", "source_type": "official_index", "country": "Germany"},
    {
        "name": "Heinrich Böll Foundation – Scholarships",
        "official_url": "https://www.boell.de/en/scholarships",
        "funding_summary_override": (
            "International graduate scholarships: €992 per month base stipend, "
            "with a health-insurance allowance of up to €100 per month and other "
            "eligible supplements. International doctoral scholarships: €1,500 "
            "per month, with possible mobility, health-insurance and family allowances."
        ),
        "funding_summary_evidence_url": "https://www.boell.de/en/2025/05/14/financial-support",
        "source_type": "official_programme",
        "country": "Germany",
    },
    {
        "name": "Friedrich Ebert Foundation – Study Funding",
        "official_url": "https://www.fes.de/studienfoerderung",
        "programme_urls": (
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende",
            "https://www.fes.de/studienfoerderung/stipendium/grundfoerderung-fuer-auslaender-innen",
            "https://www.fes.de/studienfoerderung/stipendium/promotionsfoerderung-fuer-auslaender-innen",
        ),
        "programme_titles": {
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende": "FES Scholarship for Apprentices",
            "https://www.fes.de/studienfoerderung/stipendium/grundfoerderung-fuer-auslaender-innen": "FES Scholarship for International Students",
            "https://www.fes.de/studienfoerderung/stipendium/promotionsfoerderung-fuer-auslaender-innen": "FES Scholarship for International Doctoral Candidates",
        },
        "programme_funding_summary_overrides": {
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende": (
                "€300 per month education allowance. School-based trainees without "
                "training pay may also qualify for additional BAföG-based support."
            ),
        },
        "programme_funding_summary_evidence_urls": {
            "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende":
                "https://www.fes.de/studienfoerderung/faq/faq-fuer-bewerber-innen-der-ausbildungsfoerderung",
        },
        "source_type": "official_index",
        "country": "Germany",
    },
    {
        "name": "Rosa Luxemburg Foundation – Scholarship Department",
        "official_url": "https://www.rosalux.de/stiftung/studienwerk",
        "exclude_candidate_urls": (
            "https://www.rosalux.de/en/foundation/studienwerk/scholarships/study-scholarship",
            "https://www.rosalux.de/en/foundation/studienwerk/scholarships/doctoral-scholarship",
        ),
        "programme_urls": (
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/studienstipendium",
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium",
            "https://www.rosalux.de/berufliche-bildung",
        ),
        "programme_titles": {
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/studienstipendium": "Rosa Luxemburg Study Scholarship",
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium": "Rosa Luxemburg Doctoral Scholarship",
            "https://www.rosalux.de/berufliche-bildung": "Lux Like Ausbildung – Apprenticeship Scholarship",
        },
        "programme_funding_summary_overrides": {
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/studienstipendium": (
                "For international students, the current base scholarship is €992 per month, "
                "with possible supplements. Domestic study funding is income-dependent and "
                "BAföG-based; a €300 monthly study-cost allowance may also be available."
            ),
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium": (
                "For international doctoral candidates, the current base scholarship is "
                "€1,500 per month, plus a €100 mobility allowance and €20 flat-rate additional "
                "benefit. Domestic doctoral funding is currently €1,650 per month; a €100 "
                "research-cost allowance and other supplements may apply."
            ),
            "https://www.rosalux.de/berufliche-bildung": (
                "All Lux like Ausbildung scholarship holders receive a €300 per month "
                "education-cost allowance. Eligible school-based trainees may also apply "
                "for additional substitute benefits calculated using current BAföG rates."
            ),
        },
        "programme_funding_summary_evidence_urls": {
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/studienstipendium":
                "https://www.rosalux.de/stiftung/studienwerk/stipendien/foerderprogramm",
            "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium":
                "https://www.rosalux.de/stiftung/studienwerk/stipendien/foerderprogramm",
            "https://www.rosalux.de/berufliche-bildung":
                "https://www.rosalux.de/berufliche-bildung/faq-berufliche-bildung",
        },
        "source_type": "official_index",
        "country": "Germany",
    },
    {
        "name": "Friedrich Naumann Foundation – Scholarships",
        "official_url": "https://www.freiheit.org/scholarships",
        "programme_urls": (
            "https://www.freiheit.org/student-scholarships",
            "https://www.freiheit.org/scholarships-for-doctoral-students",
        ),
        "programme_titles": {
            "https://www.freiheit.org/student-scholarships":
                "Friedrich Naumann Foundation Student Scholarship",
            "https://www.freiheit.org/scholarships-for-doctoral-students":
                "Friedrich Naumann Foundation Doctoral Scholarship",
        },
        "programme_funding_summary_overrides": {
            "https://www.freiheit.org/student-scholarships": (
                "Student support is up to €934 per month, plus a €300 monthly "
                "study-cost allowance. Health-insurance and long-term-care "
                "insurance contributions may also be covered."
            ),
            "https://www.freiheit.org/scholarships-for-doctoral-students": (
                "Doctoral support is up to €1,200 per month, with a €100 monthly "
                "research-cost allowance. Health-insurance and long-term-care "
                "insurance contributions may also be covered."
            ),
        },
        "programme_funding_summary_evidence_urls": {
            "https://www.freiheit.org/student-scholarships": "https://www.freiheit.org/faq",
            "https://www.freiheit.org/scholarships-for-doctoral-students": "https://www.freiheit.org/faq",
        },
        "application_schedule_text": (
            "The official application portal is open from 1 - 30 April and "
            "from 1 - 31 October each year."
        ),
        "application_schedule_url": "https://www.freiheit.org/selection-process-0",
        "source_type": "official_index",
        "country": "Germany",
    },
    {"name": "Hanns Seidel Foundation – Scholarships", "official_url": "https://www.hss.de/stipendium/", "programme_urls": ("https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/", "https://www.hss.de/stipendium/foerderung/journalistisches-foerderprogramm/"), "programme_titles": {"https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/": "Hanns Seidel Scholarship for Apprentices", "https://www.hss.de/stipendium/foerderung/journalistisches-foerderprogramm/": "Hanns Seidel Journalism Scholarship"}, "source_type": "official_index", "country": "Germany"},
    {"name": "Catholic Academic Exchange Service (KAAD)", "provider_name": "Catholic Academic Exchange Service (KAAD)", "official_url": "https://www.kaad.de/en/stipendien/", "programme_urls": ("https://www.kaad.de/en/stipendien/stipendienprogramm-1", "https://www.kaad.de/en/stipendien/stipendienprogramm-2"), "programme_titles": {"https://www.kaad.de/en/stipendien/stipendienprogramm-1": "KAAD Scholarship Programme 1", "https://www.kaad.de/en/stipendien/stipendienprogramm-2": "KAAD Scholarship Programme 2"}, "source_type": "official_index", "country": "Germany"},
    {"name": "Avicenna Studienwerk – Scholarships and Funding Overview", "official_url": "https://www.avicenna-studienwerk.de/stipendium/", "source_type": "official_index", "country": "Germany"},
    {"name": "Avicenna Studienwerk – International Scholarship Programme", "official_url": "https://www.avicenna-studienwerk.de/internationales-stipendienprogramm/", "source_type": "official_programme", "country": "Germany"},
    {"name": "Evangelisches Studienwerk – Scholarships", "official_url": "https://www.evstudienwerk.de/english/our-mission-statement/", "programme_urls": ("https://www.evstudienwerk.de/english/scholarship-for-students/", "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/"), "programme_titles": {"https://www.evstudienwerk.de/english/scholarship-for-students/": "Evangelisches Studienwerk Scholarship for Students", "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/": "Evangelisches Studienwerk Doctoral Scholarship"}, "programme_eligibility_urls": {"https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/": ("https://www.evstudienwerk.de/english/scholarship-for-doctoral-students-faq/",)}, "source_type": "official_index", "country": "Germany"},
    {
        "name": "Alexander von Humboldt Foundation – Funding",
        "provider_name": "Alexander von Humboldt Foundation",
        "official_url": "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes",
        "programme_urls": (
            "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship",
        ),
        "programme_titles": {
            "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship": "Humboldt Research Fellowship",
        },
        "source_type": "official_index",
        "country": "Germany",
    },
    {"name": "German Research Foundation (DFG) – Research Funding Programmes", "official_url": "https://www.dfg.de/en/research-funding", "source_type": "official_index", "country": "Germany"},
    {"name": "University of Würzburg – Scholarships by Target Group", "official_url": "https://www.uni-wuerzburg.de/en/scholarships/by-target-group/", "source_type": "official_index", "country": "Germany"},
    {
        "name": "University of Würzburg – International Student Scholarships (STIBET I)",
        "provider_name": "University of Würzburg",
        "official_url": "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/",
        "source_type": "official_index",
        "country": "Germany",
        "programme_urls": (
            "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/#c765762",
            "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/#c1264789",
        ),
        "programme_titles": {
            "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/#c765762": "University of Würzburg – DAAD STIBET I Study Completion Grant",
            "https://www.uni-wuerzburg.de/en/studying-at-jmu/studienangelegenheiten/application-and-enrolment/international-degree-seeking-students/information-for-all-foreign-students/find-assistance-1/scholarships-and-financial-support/#c1264789": "University of Würzburg – DAAD STIBET I Equal Opportunities Scholarship",
        },
    },
    {"name": "University of Würzburg – Oskar Karl Forster Scholarship", "official_url": "https://www.uni-wuerzburg.de/en/stipendien/nach-zielgruppen/oskar-karl-forster-scholarship/", "source_type": "official_programme", "country": "Germany"},
    {
        "name": "University of Würzburg – Romana Schott Scholarship",
        "official_url": "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/romana-schott-scholarships/",
        "programme_urls": (
            "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/scientia-scholarship-programme/",
        ),
        "programme_titles": {
            "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/scientia-scholarship-programme/": "SCIENTIA Scholarship Programme",
        },
        "programme_provider_names": {
            "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/scientia-scholarship-programme/": "University of Würzburg",
        },
        "programme_source_names": {
            "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/scientia-scholarship-programme/": "University of Würzburg – SCIENTIA Scholarship Programme",
        },
        "source_type": "official_programme",
        "country": "Germany",
    },
    {
        "name": "University of Würzburg – Faculty of Medicine Scholarships",
        "official_url": "https://www.med.uni-wuerzburg.de/en/service/stipendien/",
        "exclude_candidate_urls": (
            "https://www.med.uni-wuerzburg.de/en/international/studienaufenthalt-im-ausland/sprachliche-voraussetzungen-und-sprachliche-vorbereitung/",
        ),
        "source_type": "official_index",
        "country": "Germany",
    },
    {
        "name": "Technical University of Applied Sciences Würzburg-Schweinfurt",
        "title": "DAAD STIBET I Scholarship for International Students",
        "provider_name": "Technical University of Applied Sciences Würzburg-Schweinfurt",
        "official_url": "https://international.thws.de/en/thws-international/ways-to-thws/formalities-and-finances/scholarships/",
        "application_schedule_text": (
            "Application period in a summer semester is from 1st of April till 30th of May. "
            "Application period in a winter semester is from 1st October till 5th of November."
        ),
        "application_schedule_url": "https://international.thws.de/en/thws-international/ways-to-thws/formalities-and-finances/scholarships/",
        "source_type": "official_programme",
        "country": "Germany",
    },
    {"name": "University of Kiel – Scholarships", "official_url": "https://www.uni-kiel.de/en/tf/study/scholarships", "source_type": "official_index", "country": "Germany"},
    {
        "name": "University of Kiel – Deutschlandstipendium",
        "title": "Germany Scholarship at Kiel University",
        "provider_name": "Kiel University",
        "official_url": "https://deutschlandstipendium-cau-kiel.de/en/",
        "eligibility_urls": (
            "https://deutschlandstipendium-cau-kiel.de/en/infos-fuer-stipendiatinnen/",
        ),
        "application_schedule_text": (
            "The next application window opens on July 1, 2027 and closes on "
            "August 1, 2027. This is the 2027/2028 Germany Scholarship "
            "application period at CAU Kiel."
        ),
        "application_schedule_url": "https://deutschlandstipendium-cau-kiel.de/en/",
        "funding_summary_override": (
            "€300 per month for 12 months, funded equally by the German Federal "
            "Ministry for Research, Technology and Space (BMFTR) and by "
            "foundations, companies, and private donors."
        ),
        "funding_summary_evidence_url": "https://deutschlandstipendium-cau-kiel.de/en/",
        "source_type": "official_programme",
        "country": "Germany",
    },
    {"name": "HAW Kiel – Deutschlandstipendium", "official_url": "https://www.haw-kiel.de/en/studium/studieninteressierte/studienfinanzierung-stipendien/deutschlandstipendium/stipendiatin-werden/", "source_type": "official_programme", "country": "Germany"},
    {
        "name": "Freie Universität Berlin – Deutschlandstipendium",
        "official_url": "https://www.fu-berlin.de/en/sites/deutschlandstipendium/index.html",
        "funding_summary_override": (
            "€300 per month for at least two semesters, with funding normally "
            "starting in October. Half is provided by the Federal Government "
            "and half by a private sponsor."
        ),
        "funding_summary_evidence_url": "https://www.fu-berlin.de/en/sites/deutschlandstipendium/index.html",
        "source_type": "official_programme",
        "country": "Germany",
    },
    {"name": "University of Regensburg – Deutschlandstipendium", "official_url": "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students", "source_type": "official_programme", "country": "Germany"},
    {
        "name": "University of Tübingen – Deutschlandstipendium",
        "official_url": "https://uni-tuebingen.de/en/21268",
        "exclude_candidate_urls": (
            "https://uni-tuebingen.de/en/study/student-life/student-finances/deutschlandstipendium-scholarships",
            "https://uni-tuebingen.de/en/study/student-life/student-finances/deutschlandstipendium-scholarships/",
        ),
        "source_type": "official_programme",
        "country": "Germany",
    },
    {"name": "University of Regensburg – International Office Study Grant and Funding", "official_url": "https://www.uni-regensburg.de/en/international/coming-to-regensburg/pursuing-a-degree-program/funding", "source_type": "official_index", "country": "Germany"},
    {
        "name": "University of Tübingen – DAAD STIBET Grants",
        "provider_name": "University of Tübingen",
        "official_url": "https://uni-tuebingen.de/en/273324",
        "exclude_candidate_urls": (
            "https://uni-tuebingen.de/en/international/study-in-tuebingen/degree-seeking-students/getting-started-and-orientation-for-international-students/stibet-grants/",
            "https://uni-tuebingen.de/en/international/study-in-tuebingen/degree-seeking-students/getting-started-and-orientation-for-international-students/stibet-grants",
        ),
        # The official page publishes three distinct grants inside separate
        # TYPO3 accordion groups. The fragments scope extraction to each award,
        # preventing one grant's eligibility/funding facts leaking into another.
        "programme_urls": (
            "https://uni-tuebingen.de/en/273324#c2171631",
            "https://uni-tuebingen.de/en/273324#c2171637",
            "https://uni-tuebingen.de/en/273324#c2171646",
        ),
        "programme_titles": {
            "https://uni-tuebingen.de/en/273324#c2171631": "DAAD STIBET Study Completion Grant",
            "https://uni-tuebingen.de/en/273324#c2171637": "DAAD STIBET Engagement Grant",
            "https://uni-tuebingen.de/en/273324#c2171646": "DAAD STIBET Equal Opportunity Grant",
        },
        "programme_provider_names": {
            "https://uni-tuebingen.de/en/273324#c2171631": "University of Tübingen",
            "https://uni-tuebingen.de/en/273324#c2171637": "University of Tübingen",
            "https://uni-tuebingen.de/en/273324#c2171646": "University of Tübingen",
        },
        "programme_source_names": {
            "https://uni-tuebingen.de/en/273324#c2171631": "University of Tübingen – DAAD STIBET Study Completion Grant",
            "https://uni-tuebingen.de/en/273324#c2171637": "University of Tübingen – DAAD STIBET Engagement Grant",
            "https://uni-tuebingen.de/en/273324#c2171646": "University of Tübingen – DAAD STIBET Equal Opportunity Grant",
        },
        "application_schedule_text": (
            "The official page lists application deadlines of 15 November, "
            "15 February, 15 May and 15 August."
        ),
        "application_schedule_url": "https://uni-tuebingen.de/en/273324",
        "source_type": "official_index",
        "country": "Germany",
    },
    {"name": "University of Göttingen – Scholarships and Funding for International Students", "official_url": "https://uni-goettingen.de/en/575849.html", "source_type": "official_index", "exclude_candidate_urls": ("https://uni-goettingen.de/en/707360.html",), "country": "Germany"},
    {
        "name": "University of Göttingen – Niedersachsenstipendium",
        "official_url": "https://uni-goettingen.de/en/306042.html",
        "exclude_candidate_urls": (
            "https://uni-goettingen.de/en/guideline+for+awarding+scholarships+at+g%c3%b6ttingen+university+/410786.html",
        ),
        "source_type": "official_programme",
        "country": "Germany",
    },
    {
        "name": "University of Göttingen – Deutschlandstipendium",
        "official_url": "https://uni-goettingen.de/en/218535.html",
        "exclude_candidate_urls": (
            "https://uni-goettingen.de/en/faq+for+applicants+and+scholarship+holders+%28pdf%29/491479.html",
            "https://uni-goettingen.de/en/guideline+for+awarding+scholarships+at+g%c3%b6ttingen+university/305186.html",
        ),
        "source_type": "official_programme",
        "country": "Germany",
    },
    {
        "name": "University of Göttingen – DAAD Award and Scholarship for Exceptional Commitment",
        "official_url": "https://uni-goettingen.de/en/689526.html",
        "exclude_candidate_urls": (
            "https://uni-goettingen.de/en/697997.html",
            "https://uni-goettingen.de/en/697998.html",
        ),
        "source_type": "official_index",
        "country": "Germany",
    },
    {"name": "University of Göttingen – Academic Degree Bursaries for International Students", "official_url": "https://www.uni-goettingen.de/en/516679.html", "source_type": "official_programme", "country": "Germany"},
    {"name": "University of Göttingen – Emergency Grants for Students in Financial Difficulty", "official_url": "https://www.uni-goettingen.de/en/516678.html", "source_type": "official_programme", "country": "Germany"},
    {"name": "Kühne Logistics University – Scholarships and Financial Aid", "official_url": "https://www.klu.org/student-life/student-services/scholarships-financial-aid", "source_type": "official_index", "country": "Germany"},
    {"name": "Kühne Logistics University – Deutschlandstipendium", "official_url": "https://www.klu.org/about-klu/student-services/scholarships/deutschlandstipendium", "source_type": "official_programme", "country": "Germany"},
)


# Compatibility name for the live source verification workflow.
OFFICIAL_SOURCES = GERMANY_SOURCES


OFFICIAL_DISCOVERY_TARGETS: tuple[tuple[str, str, str], ...] = ()


def seed_official_sources() -> int:
    """Run a one-time legacy catalogue reset, then sync Germany-only sources."""
    inserted = 0
    with get_connection() as connection:
        migration = connection.execute(
            "SELECT 1 FROM app_migrations WHERE name = ?",
            ("germany_catalog_reset_v1",),
        ).fetchone()
        if migration is None:
            connection.execute("DELETE FROM extraction_attempts")
            connection.execute("DELETE FROM discovery_candidates")
            connection.execute("DELETE FROM scholarships")
            connection.execute("UPDATE sources SET is_active = 0")
            connection.execute(
                "INSERT INTO app_migrations (name) VALUES (?)",
                ("germany_catalog_reset_v1",),
            )

        # The old source pointed directly to a PDF, which the HTML-only
        # discovery fetcher cannot process. The current English programme page
        # is now the active source; keep the historical PDF row inactive.
        connection.execute(
            "UPDATE sources SET is_active = 0 WHERE official_url = ?",
            (LEGACY_KIEL_DEUTSCHLANDSTIPENDIUM_PDF_URL,),
        )

        for source in GERMANY_SOURCES:
            already_exists = connection.execute(
                "SELECT 1 FROM sources WHERE official_url = ?",
                (source["official_url"],),
            ).fetchone()
            connection.execute(
                """INSERT INTO sources
                   (name, official_url, source_type, country, is_active)
                   VALUES (?, ?, ?, ?, 1)
                   ON CONFLICT(official_url) DO UPDATE SET
                     name = excluded.name,
                     source_type = excluded.source_type,
                     country = excluded.country,
                     is_active = 1""",
                (source["name"], source["official_url"], source["source_type"], source["country"]),
            )
            if already_exists is None:
                inserted += 1
    return inserted


def seed_official_discovery_targets() -> int:
    """Queue curated German programme pages for normal evidence extraction."""
    inserted = 0
    with get_connection() as connection:
        for source_url, candidate_url, title in OFFICIAL_DISCOVERY_TARGETS:
            source = connection.execute(
                "SELECT id FROM sources WHERE official_url = ? AND is_active = 1",
                (source_url,),
            ).fetchone()
            if source is None:
                continue
            cursor = connection.execute(
                """INSERT INTO discovery_candidates
                   (source_id, title, candidate_url, status)
                   VALUES (?, ?, ?, 'candidate')
                   ON CONFLICT(source_id, candidate_url) DO NOTHING""",
                (source["id"], title, candidate_url),
            )
            inserted += max(cursor.rowcount, 0)
    return inserted
