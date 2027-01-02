"""Conservative extraction of individual scholarship opportunities.

A page is only promoted when it looks like a specific opportunity page and
contains at least one scholarship-specific fact. Extracted records remain
unverified. Every populated fact is accompanied by its source evidence.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import ipaddress
import json
import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.database import get_connection


MAX_RESPONSE_BYTES = 2_000_000
USER_AGENT = "ScholarPathAI/0.4 (+official scholarship detail extractor)"
FIELD_LABELS = {
    "provider_name": ("scholarship provider", "offered by", "administered by", "sponsor"),
    "deadline_text": ("our next application deadlines", "the application deadline", "application deadline", "the deadline", "application closes", "deadline", "apply by", "closing date", "bewerbungsfrist", "bewerbungsschluss", "bewerbungszeitraum", "einsendeschluss", "bewerbung bis", "frist für die bewerbung"),
    "application_status": ("current status",),
    "funding_summary": ("funding", "scholarship value", "financial support", "tuition fee", "stipend"),
    "eligibility": ("eligibility", "who can apply", "eligible applicants"),
    "ineligibility": ("ineligibility", "who cannot apply", "who is not eligible", "not eligible", "nicht förderfähig"),
    "study_level": ("degree level", "study level", "level of study", "programme level", "program level"),
    "nationality": ("nationality", "citizenship", "eligible countries", "country of residence"),
    "academic_requirements": ("academic requirements", "minimum marks", "minimum gpa", "grade requirement"),
    "age_limit": ("age limit", "age requirement", "maximum age"),
    "required_documents": ("required documents", "documents required", "supporting documents"),
    "language_requirements": ("language requirements", "language proficiency", "english language requirement"),
    "work_experience": ("work experience", "professional experience", "years of experience"),
}
GENERIC_PAGE_TERMS = (
    "scholarship database", "funding partners", "application guide",
    "step by step guide", "scholarship applicants", "find funding",
    "scholarship programmes for", "scholarship programs for",
    "all scholarships", "scholarship index", "scholarships & financial aid",
    "promoting mutual understanding through exchanges",
    "information for scholarship recipients",
    "become a scholarship holder",
    "home - scholarship and culture",
)
OPPORTUNITY_TERMS = ("scholarship", "fellowship", "grant", "bursary", "bursaries", "studentship", "award", "programme", "program", "ugrad", "fulbright", "humphrey", "flta", "epos")
DATE_PATTERN = re.compile(
    r"(?i)\b(?:\d{1,2}[./ -](?:\d{1,2}|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)[./, -]+\d{2,4}|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{4})\b"
)
MONTH_NAME_PATTERN = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
UNYEARRED_DATE_PATTERN = re.compile(
    rf"(?i)\b(?:\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH_NAME_PATTERN}|"
    rf"{MONTH_NAME_PATTERN}\s+\d{{1,2}}(?:st|nd|rd|th)?)\b"
)
GERMAN_DATE_PATTERN = re.compile(
    r"(?i)\b(?P<day>\d{1,2})\.?\s+"
    r"(?P<month>januar|februar|märz|maerz|april|mai|juni|juli|august|"
    r"september|oktober|november|dezember)\s+(?P<year>\d{4})\b"
)
GERMAN_NUMERIC_DATE_PATTERN = re.compile(
    r"(?<!\d)(?P<day>\d{1,2})\.(?P<month>\d{1,2})\."
    r"(?P<year>\d{4})(?!\d)"
)
GERMAN_MONTHS = {
    "januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4,
    "mai": 5, "juni": 6, "juli": 7, "august": 8, "september": 9,
    "oktober": 10, "november": 11, "dezember": 12,
}
GERMAN_NUMERIC_DATE_RANGE_PATTERN = re.compile(
    r"(?i)\b(?P<start_day>\d{1,2})\.(?P<start_month>\d{1,2})\.?\s*[-–]\s*"
    r"(?P<end_day>\d{1,2})\.(?P<end_month>\d{1,2})\.?"
    r"(?:\s*\([^)]{1,40}\))?\s*(?P<year>\d{4})\b"
)
ISO_DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
ROLLING_PATTERN = re.compile(r"(?i)\b(rolling basis|no fixed deadline|applications? accepted throughout the year|open year[- ]round)\b")
RECURRING_WINDOW_CUE = re.compile(
    r"(?i)\b(?:each year|every year|annually|in a (?:summer|winter) semester)\b"
)
MONTH_NUMBER = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}
RECURRING_MONTH_PATTERN = (
    r"January|February|March|April|May|June|July|August|"
    r"September|October|November|December"
)
# Generic calls-to-action such as a standalone "Apply now" link are not evidence
# that an application window is currently open. Require application-window wording.
OPEN_PATTERN = re.compile(
    r"(?i)\b(?:applications?\s+(?:for\s+[^.;]{0,60}?\s+)?(?:are\s+|is\s+)?(?:now\s+)?open\b|"
    r"now accepting applications|currently accepting applications)\b"
)
UPCOMING_PATTERN = re.compile(
    r"(?i)\b(?:applications?\s+(?:for\s+[^.;]{0,60}?\s+)?(?:will|are expected to)\s+open|"
    r"opens? for applications|(?:online )?application portal (?:will )?open(?:s)?\s+(?:on|from|in)|"
    r"applications?\s+(?:for\s+[^.;]{0,60}?\s+)?(?:are\s+)?open(?:s)?\s+(?:on|from|starting|beginning))\b"
)
NEXT_CALL_OPEN_PATTERN = re.compile(
    r"(?i)\b(?:the\s+)?(?:next|upcoming|following)\s+"
    r"(?:application\s+)?(?:call|round|window)"
    r"(?:\s+for\s+applications?)?\s+(?:will\s+)?open(?:s)?\s+(?:on|from)\b"
)
DISCONTINUED_PATTERN = re.compile(r"(?i)\b(discontinued|programme has ended|program has ended|no longer offered)\b")
SHORTLISTED_PATTERN = re.compile(r"(?i)\b(shortlisted candidates|candidates? who (?:have been |were )?shortlisted|only for candidates? shortlisted|shortlist announced|interview shortlist)\b")
CLOSED_PATTERN = re.compile(r"(?i)\b(application portal (?:is|remains) closed|applications? (?:are )?currently not possible|eine bewerbung ist aktuell nicht möglich|bewerbungsportal ist (?:momentan )?geschlossen)\b")


@dataclass
class ExtractedPage:
    title: str
    description: str | None
    provider_name: str | None
    fields: dict[str, str] = field(default_factory=dict)
    criteria: list[tuple[str, str, str]] = field(default_factory=list)
    evidence: list[tuple[str, str]] = field(default_factory=list)
    application_status: str = "unknown"
    applicant_category: str = "unknown"
    evidence_sources: dict[tuple[str, str], str] = field(default_factory=dict)
    criteria_sources: dict[tuple[str, str, str], str] = field(default_factory=dict)


def _add_curated_criterion(
    parsed: ExtractedPage,
    kind: str,
    label: str,
    statement: str,
    evidence_url: str,
) -> None:
    """Attach a provider-specific fact while retaining its official provenance."""
    statement = _clean(statement)
    if not statement:
        return
    item = (kind, label, statement)
    if item not in parsed.criteria:
        parsed.criteria.append(item)
    parsed.criteria_sources[item] = evidence_url
    evidence_item = ("eligibility", statement)
    if evidence_item not in parsed.evidence:
        parsed.evidence.append(evidence_item)
    parsed.evidence_sources[evidence_item] = evidence_url


def _add_curated_field(
    parsed: ExtractedPage,
    name: str,
    value: str,
    evidence_url: str,
) -> None:
    """Set a curated field and record the page that supports it."""
    value = _clean(value)
    if not value:
        return
    parsed.fields[name] = value
    evidence_item = (name, value)
    if evidence_item not in parsed.evidence:
        parsed.evidence.append(evidence_item)
    parsed.evidence_sources[evidence_item] = evidence_url


def _clean(value: str) -> str:
    """Collapse whitespace and repair known missing-space joins in extracted page text."""
    # Strip invisible formatting characters copied from SharePoint pages.
    value = re.sub(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", value)
    text = " ".join(value.split()).strip()
    # Repair common SharePoint joins such as AnnualStipend, FullyFunded,
    # DairyScience, and 1000Ph.D. without splitting acronym endings like PhD.
    text = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)
    # Keep English ordinal suffixes attached to day numbers (30th, 1st, 2nd, 3rd).
    # Other digit-to-letter joins still need spacing (for example, 1000PhD).
    text = re.sub(r"(?<=\d)(?!(?:st|nd|rd|th)\b)(?=[A-Za-z])", " ", text, flags=re.I)
    # Repair letter-to-number joins in years and monetary amounts, plus
    # known SharePoint joins where both sides are lowercase.
    text = re.sub(r"(?<=[A-Za-z])(?=\d{4}\b)", " ", text)
    text = re.sub(r"(?i)\b(USD|PKR)(?=\d)", r"\1 ", text)
    text = re.sub(r"(?i)\b(States?)(under|at|for|to)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(without)(a)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(application)(to)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(The)female\b", r"\1 female", text)
    text = re.sub(r"(?i)(?<=\d)BST\b", " BST", text)
    # Repair verified missing-space joins observed in current HEC source pages.
    for left, right in (
        ("doctoral", "study"),
        ("a", "category"),
        ("be", "availing"),
        ("CSC's", "six"),
        ("all", "applicants"),
        ("guarantee", "final"),
        ("the", "applicant"),
        ("is", "the"),
        ("female", "nomination"),
        ("are", "required"),
        # Additional exact HEC SharePoint joins found in the saved eligibility
        # criteria after the targeted extraction.
        ("throughout", "the"),
        ("Researchers", "of"),
        ("division", "in"),
        ("Pakistan", "national"),
        ("at", "the"),
        ("the", "Commonwealth"),
        # Exact lowercase joins verified in the saved HEC Commonwealth record.
        ("submit", "their"),
        ("national", "university"),
        ("or", "actual"),
    ):
        text = re.sub(
            rf"(?i)\b({re.escape(left)})({re.escape(right)})\b",
            r"\1 \2",
            text,
        )
    # Repair exact joined tokens where the component words have no
    # regex word boundary between them. Keep this list limited to forms
    # verified in the official HEC pages; do not attempt general segmentation.
    for left, right in (
        ("doctoral", "study"),
        ("CSC's", "six"),
        ("a", "UK"),
        ("nomination", "process"),
        ("online", "application"),
        ("online", "applications"),
        ("Management", "and"),
        ("inclusion", "and"),
        ("and", "capacity"),
    ):
        text = re.sub(
            rf"(?i)(?<![A-Za-z]){re.escape(left + right)}(?![A-Za-z])",
            left + " " + right,
            text,
        )
    # A small number of source themes lose the space after this exact comma.
    text = re.sub(r"(?i)\b(access),(?=inclusion\b)", r"\1, ", text)

    # Repair observed missing spaces inside HEC development-theme phrases.
    text = re.sub(r"(?i)\bmanagement(?=and\b)", "management ", text)
    text = re.sub(r"(?i)\binclusion(?=and\b)", "inclusion ", text)
    text = re.sub(r"(?i)\band(?=capacity\b)", "and ", text)

    # These all-lowercase joins have no word boundary between their
    # component words, so repair the exact observed source forms explicitly.
    text = re.sub(r"(?i)\barerequired\b", "are required", text)
    text = re.sub(r"(?i)\bandEnvironmental\b", "and Environmental", text)
    text = re.sub(r"(?i)\bglobalpeace\b", "global peace", text)
    # Keep ordinal division references readable after SharePoint spacing repair.
    text = re.sub(r"(?i)\b(and|or)(?=\d(?:st|nd|rd|th)\b)", r"\1 ", text)
    text = re.sub(r"(?i)\b(2|3)\s+(nd|rd)\b", r"\1\2", text)
    # Repair unambiguous joins observed in official CCAP source copy.
    text = re.sub(r"(?i)\b(years?)(of)(experience)\b", r"\1 \2 \3", text)
    text = re.sub(r"(?i)\b(years?)(of)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(within)(technical|vocational)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(residents?)(of)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(permanent)(resident(?:s)?)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(eligible)(fields?)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(on)(behalf)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(of)(education)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(four-year)(bachelor)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(after)(selection)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(Institutional)(TOEFL)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(applicants?)(must)\b", r"\1 \2", text)
    text = re.sub(r"(?i)(U\.S\.)(?=[A-Za-z])", r"\1 ", text)
    # Additional joins observed in official USEFP CCIP/CCAP page copy.
    text = re.sub(r"(?i)\b(the)(listed)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(to)(the)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(of)(experience)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(United)(States)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(OR)(?=\(\d+\))", r"\1 ", text)
    # Repair recurring joined words in HEC SharePoint copy without attempting
    # unsafe general-purpose word segmentation.
    text = re.sub(r"(?i)\b(which)(is)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(have)(a)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(required)(to)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(in)(the)(relevant)\b", r"\1 \2 \3", text)
    text = re.sub(r"(?<=[A-Za-z])\(", " (", text)

    # Repair additional missing spaces and punctuation spacing found in CCIP/CCAP copy.
    text = re.sub(r"(?i)\b(may)(apply)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(permanent)(residency)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(State)(employees)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(a)(full-time)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(in)(the)\b", r"\1 \2", text)
    text = re.sub(r"(?i)\b(Department)(of)\b", r"\1 \2", text)
    text = re.sub(r"(?i)(i\.e\.)(?=\S)", r"\1 ", text)
    text = re.sub(r",(?=\S)", ", ", text)
    # Explicit final repairs for joined tokens observed in live HEC page output.
    # Keep these exact and conservative; do not attempt general word segmentation.
    for pattern, replacement in (
        (r"(?i)\bdoctoralstudy\b", "doctoral study"),
        (r"(?i)\bCSC'ssix\b", "CSC's six"),
        (r"(?i)\baUK\b", "a UK"),
        (r"(?i)\bnominationprocess\b", "nomination process"),
        (r"(?i)\bHATtests\b", "HAT tests"),
        (r"(?i)\bonline(applications?)\b", r"online \1"),
        (r"(?i)\bAccess,inclusion\b", "Access, inclusion"),
    ):
        text = re.sub(pattern, replacement, text)
    # Repair additional exact joins observed in live HEC announcement and
    # eligibility text. These are deliberately narrow to avoid splitting names.
    for left, right in (
        ("to", "pursue"),
        ("for", "the"),
        ("by", "the"),
        ("female", "nomination"),
        ("permanent", "resident"),
        ("field", "of"),
        ("candidates", "may"),
        ("before", "the"),
        ("in", "HAT"),
        ("may", "upload"),
        ("prescribed", "by"),
        ("to", "submit"),
        ("from", "the"),
    ):
        text = re.sub(
            rf"(?i)(?<![A-Za-z]){re.escape(left + right)}(?![A-Za-z])",
            left + " " + right,
            text,
        )
    text = re.sub(r"(?i)(?<![A-Za-z])Master'sand(?![A-Za-z])", "Master's and", text)
    # Preserve thousands separators in funding and other numeric values.
    text = re.sub(r"(?<=\d),\s+(?=\d{3}\b)", ",", text)
    return text


def _clean_preserving_lines(value: str) -> str:
    """Normalize extracted text line by line without flattening meaningful layout."""
    return "\n".join(
        _clean(line) if line.strip() else ""
        for line in value.splitlines()
    ).strip()


def _save_evidence(connection, scholarship_id: int, evidence: list[tuple[str, str]], evidence_url: str) -> None:
    """Append source evidence without deleting history or duplicating identical facts."""
    for field_name, evidence_text in evidence:
        connection.execute(
            """INSERT INTO scholarship_evidence
               (scholarship_id, field_name, evidence_text, evidence_url)
               SELECT ?, ?, ?, ?
               WHERE NOT EXISTS (
                   SELECT 1 FROM scholarship_evidence
                   WHERE scholarship_id = ?
                     AND field_name = ?
                     AND evidence_text = ?
                     AND evidence_url = ?
               )""",
            (scholarship_id, field_name, evidence_text, evidence_url,
             scholarship_id, field_name, evidence_text, evidence_url),
        )

def _split_criteria_statements(value: str) -> list[str]:
    """Split list items and sentences without breaking common academic abbreviations."""
    protected = value
    abbreviations = {
        "z. B.": "ZB_ABBREVIATION",
        "U.S.": "US_ABBREVIATION",
        "Ph.D.": "PHD_ABBREVIATION",
        "M.Phil.": "MPHIL_ABBREVIATION",
        "B.A.": "BA_ABBREVIATION",
        "M.A.": "MA_ABBREVIATION",
        "e.g.": "EG_ABBREVIATION",
        "i.e.": "IE_ABBREVIATION",
    }
    for original, token in abbreviations.items():
        protected = re.sub(re.escape(original), token, protected, flags=re.I)
    # Protect single-letter initials in names, e.g. "Hubert H. Humphrey".
    protected = re.sub(r"\b([A-Z])\.(?=\s+[A-Z])", r"\1INITIAL", protected)
    parts = re.split(r"\s*(?:\n+|(?<=[.!?])\s+(?=[A-Z“]))\s*", protected)
    restored = []
    for part in parts:
        for original, token in abbreviations.items():
            part = re.sub(token, original, part, flags=re.I)
        part = re.sub(r"\b([A-Z])INITIAL", r"\1.", part)
        cleaned = _clean(part)
        if (
            restored
            and re.match(r"(?i)^B\.\s+für Zweitausbildung\b", cleaned)
            and re.search(r"(?i)\bz\.$", restored[-1])
        ):
            # Some German provider pages split the abbreviation "z. B."
            # across separate list items or DOM text blocks. Rejoin the
            # continuation before returning criteria so the age condition
            # remains one complete, evidence-backed statement.
            restored[-1] = f"{restored[-1]} {cleaned}"
        elif cleaned and cleaned not in restored:
            restored.append(cleaned)
    # Keep a residence-duration exception attached to the 15-month rule.
    # The provider presents this as one condition, even when sentence splitting
    # would otherwise turn the exception into a separate, unmatchable criterion.
    merged = []
    for statement in restored:
        if (
            merged
            and re.search(r"\b15\s+months?\b|\b15\s+monate?\b", merged[-1], re.I)
            and re.search(
                r"\b(?:unless|exception|except|ausnahme|already studied in germany|"
                r"previously studied in germany|prepar\w*|bereits in deutschland studiert|"
                r"studienvorbereitung)\b",
                statement,
                re.I,
            )
        ):
            merged[-1] = f"{merged[-1]} {statement}"
        else:
            merged.append(statement)
    return merged


def _classify_eligibility_statement(statement: str) -> tuple[str, str]:
    """Assign a more useful criterion type to explicit applicant conditions."""
    text = statement.casefold()
    if re.fullmatch(
        r"(?i)wir akzeptieren ein sprachniveau von b2, auch ohne zertifikat[.!]?",
        statement.strip(),
    ):
        return "language_requirements", "German language level clarification"
    if re.search(
        r"\b(?:förderfähigkeit beschränkt sich nicht auf das absolvieren einer erstausbildung|"
        r"nicht auf die erstausbildung beschränkt|"
        r"studien- oder ausbildungsabbruch.{0,120}steht einer aufnahme.{0,80}nicht entgegen)\b",
        text,
    ):
        return "application_requirements", "Previous education or training clarification"
    # Instructions for completing or transmitting an application are process
    # steps, not personal eligibility gates. Keep them visible, but prevent
    # matching from treating a portal action as a qualification.
    if re.search(
        r"\b(?:must|should|required to|need to|needs to|please|müssen|muss|"
        r"erforderlich ist es|bitte)\s+(?:also\s+)?"
        r"(?:submit|upload|provide|send|complete|fill in|register|apply|contact|"
        r"einreichen|hochladen|vorlegen|ausfüllen|registrieren|kontaktieren|"
        r"bewerben)\b|"
        r"\b(?:applications?|application forms?)\s+(?:must|should|need to|can only)\s+"
        r"(?:be submitted|be completed|be uploaded|be filed)\b|"
        r"\b(?:applications?|application forms?)\s+(?:are|is)\s+"
        r"(?:submitted|completed|uploaded|filed)\s+(?:only\s+)?(?:through|via|using)\b|"
        r"\b(?:bewerbungen?|antr[aä]ge?)\s+(?:m[uü]ssen|muss|k[oö]nnen nur)\s+"
        r"(?:online\s+)?(?:eingereicht|gestellt|abgegeben|ausgefüllt)\s+werden\b|"
        r"\b(?:die )?bewerbung\s+erfolgt\s+(?:ausschließlich|nur)\s+"
        r"(?:online|über)\b|"
        r"\b(?:bewerber(?:innen)?|antragstellende?)\s+m[uü]ssen\b.{0,120}"
        r"\b(?:einreichen|hochladen|vorlegen|ausfüllen|abgeben|stellen)\b",
        statement,
        re.IGNORECASE,
    ):
        return "application_requirements", "Application process"
    # Keep broad audience descriptions separate from eligibility gates. Explicit
    # exclusivity is preserved in the text and later treated as a hard boundary;
    # neutral phrases such as "aimed at" remain descriptive only.
    if re.search(
        r"(?i)\b(?:aimed at|intended for|designed for|target(?:ed)? at|"
        r"(?:aimed|intended|designed|targeted) (?:only|exclusively) (?:at|for)|"
        r"(?:only|exclusively) (?:aimed|intended|designed|targeted) (?:at|for)|"
        r"only for|only to|only applicants?|only candidates?|only students?|"
        r"exclusively for|exclusively to|available (?:only|exclusively) to|"
        r"open (?:only|exclusively) to|restricted to|limited to|solely for|solely to|reserved for|"
        r"for\s+(?:international|domestic|doctoral|phd|master'?s|bachelor'?s|"
        r"undergraduate|postgraduate|graduate|early-career)\s+"
        r"(?:students?|candidates?|applicants?)\s+only|"
        r"for applicants? who|richtet sich (?:(?:ausschließlich|nur) )?an|"
        r"ist gedacht für|konzipiert für|ausschließlich für|ausschliesslich für|nur für|"
        r"zielgruppe sind)\b",
        statement,
    ):
        return "target_audience", "Target audience"
    if re.search(r"\b(?:under|less than|below)\s+\d{1,2}\s+years?\s+old\b|\b\d{1,2}\s+years?\s+old\b", text):
        return "age_limit", "Age limit"
    if re.search(r"\b(?:unter\s+\d{1,2}\s+jahre|jünger\s+als\s+\d{1,2}\s+jahre)\b", text):
        return "age_limit", "Age limit"
    if re.search(r"\b(?:werte der sozialen demokratie|values of social democracy|identifikation mit den werten der sozialen demokratie)\b", text):
        return "selection_criteria", "Programme fit and selection expectations"
    if re.search(
        r"\b(german language skills|command of the (?:english|german) language|"
        r"deutschkenntnisse|sprachkenntnisse)\b",
        text,
    ):
        return "language_requirements", "Language requirements"
    if re.search(
        r"(?i)(?:not|is not|are not)\s+(?:a\s+)?(?:prerequisite|requirement|necessary|required)|\bnot required\b",
        statement,
    ) and re.search(r"(?i)academic|outstanding achievement|grade|gpa|ects", statement):
        return "selection_criteria", "Academic assessment clarification"
    if re.search(r"(?i)\b(?:approximately|about|around)\s+\d+\s+ects\b|\bgenerally accepted\b.{0,100}\bects\b", statement):
        return "selection_criteria", "Academic progress guidance"
    if re.search(r"\b(above-average|academic performance|grades|gpa|school performance)\b", text):
        return "academic_requirements", "Academic requirements"
    if re.search(r"\b(bachelor(?:'s)?|master(?:'s)?|phd|doctoral|bachelorabschluss|bachelorstudium\w*)\b", text):
        return "study_level", "Study level"
    if re.search(
        r"\b(?:full-time|part-time)\s+(?:course|study|student|degree|programme|program)\b|"
        r"\b(university|higher education institution|enrolled|admitted)\b",
        text,
    ):
        return "study_level", "Study requirements"
    return "eligibility", "Eligibility"


def _is_mandatory_criterion(criterion_type: str, requirement_text: str) -> bool:
    """Infer mandatory status conservatively, preserving explicit preferences."""
    if re.fullmatch(
        r"(?i)wir akzeptieren ein sprachniveau von b2, auch ohne zertifikat[.!]?",
        requirement_text.strip(),
    ):
        # This sentence clarifies the accepted language level; it is not a
        # second, independent qualification that should be matched separately.
        return False
    if re.search(
        r"(?i)\bno\s+doctoral\s+completion\s+scholarships?\b|\bkeine\s+promotionsabschlussstipendien\b",
        requirement_text,
    ):
        # This describes a funding type the foundation does not offer; it is
        # not a personal exclusion that should make doctoral applicants fail.
        return False
    if criterion_type == "target_audience":
        # Neutral audience descriptions stay informational. Only wording that
        # explicitly limits who may apply becomes a mandatory boundary; words
        # such as "only" elsewhere in a selection explanation do not count.
        return bool(re.search(
            r"(?i)\b(?:only\s+(?:for|to|at|applicants?|candidates?|students?)|"
            r"exclusively\s+(?:for|to|at)|"
            r"(?:aimed|targeted)\s+(?:only|exclusively)\s+(?:at|for)|"
            r"(?:intended|designed)\s+(?:only|exclusively)\s+for|"
            r"(?:only|exclusively)\s+(?:aimed|targeted)\s+(?:at|for)|"
            r"(?:only|exclusively)\s+(?:intended|designed)\s+for|"
            r"(?:available|open)\s+(?:only|exclusively)\s+(?:to|for)|"
            r"(?:restricted|limited)\s+to|solely\s+(?:for|to)|reserved\s+for|"
            r"for\s+(?:[\w'’ -]+\s+){0,6}(?:students?|applicants?|candidates?|researchers?|scholars?|fellows?)\s+only|"
            r"(?:students?|applicants?|candidates?|researchers?)\s+(?:only|exclusively)|"
            r"may\s+only\s+(?:apply|be considered|participate)|"
            r"can\s+only\s+(?:apply|be considered|participate)|"
            r"must be|richtet sich (?:ausschließlich|nur) an|"
            r"ausschließlich\s+für|nur\s+für|vorbehalten)\b",
            requirement_text,
        ))
    if criterion_type in {"selection_process", "selection_criteria"}:
        # These describe award administration or ranking, not applicant eligibility.
        return False
    if criterion_type == "age_limit" and re.search(
        r"(?i)\bno\s+(?:upper\s+)?age\s+limit\b",
        requirement_text,
    ) and not re.search(
        r"(?i)\b(?:between\s+\d{1,2}\s+and\s+\d{1,2}|under\s+\d{1,2}|below\s+\d{1,2}|"
        r"less than\s+\d{1,2}|up to\s+\d{1,2}|\d{1,2}\s+years?\s+old)\b",
        requirement_text,
    ):
        # An explicit statement that there is no age ceiling is informational,
        # not a condition an applicant must satisfy.
        return False
    if criterion_type == "application_requirements" and re.search(
        r"(?i)\b(both (?:the )?(?:commonwealth|hec)|commonwealth and hec|hec and commonwealth)\b",
        requirement_text,
    ):
        # A dual-portal rule is a mandatory application step, even though it is
        # not a personal eligibility qualification.
        return True
    if criterion_type in {"required_documents", "application_requirements", "post_selection_requirement"}:
        # Supporting documents and post-award obligations are useful process
        # information, not conditions that determine initial applicant eligibility.
        return False
    if criterion_type in {
        "ineligibility", "age_limit", "category_i_eligibility", "category_ii_eligibility",
        "doctoral_admission", "doctoral_project_stage",
    }:
        # An extracted age-limit criterion is an explicit eligibility boundary,
        # even when the source phrases it as "40 years in case of..." rather
        # than using words such as "maximum" or "must".
        return True
    text = requirement_text.casefold()
    # In this source context, "should be between X and Y" states an age limit.
    if re.search(r"\bshould\s+be\s+between\s+\d", text):
        return True
    if re.search(
        r"\b(preferred|preferable|encouraged|recommended|desirable|an advantage|"
        r"priority (?:will be|is) given|particularly welcome|should be poised|poised to assume|"
        r"optional|not required|not mandatory|not compulsory|not essential|"
        r"not a prerequisite|nice to have|may be considered|can strengthen (?:the )?application|"
        r"wünschenswert|freiwillig|nicht erforderlich|nicht verpflichtend|keine voraussetzung|"
        r"von vorteil)\b",
        text,
    ):
        return False
    if criterion_type in {
        "eligibility", "nationality", "language_requirements",
        "academic_requirements", "study_level", "work_experience",
    }:
        # These statements came from an explicit applicant-requirements section.
        # Nationality/residence and experience conditions are mandatory unless
        # the preference language above explicitly marks them informational.
        return True
    if re.search(
        r"\b(must|required|mandatory|minimum|at least|no more than|maximum|"
        r"only|cannot|not eligible|ineligible|shall|must not|eligible|"
        r"citizens?|nationals?|residing|resident|currently enrolled|"
        r"hold|possess|completed|degree|years of education|years of experience|"
        r"between\s+\d|should be between\s+\d|currently working|active experience|proficient|"
        r"government school teachers?|early career|fluency|fluent)\b",
        text,
    ):
        return True
    return False

def _parse_deadline_date(value: str | None, *, today: date | None = None) -> str | None:
    """Return the next published closing date, or the latest past date if all rounds ended."""
    if not value:
        return None
    today = today or datetime.now(timezone.utc).date()

    numeric_window = GERMAN_NUMERIC_DATE_RANGE_PATTERN.search(value)
    if numeric_window:
        try:
            parsed = date(
                int(numeric_window.group("year")),
                int(numeric_window.group("end_month")),
                int(numeric_window.group("end_day")),
            )
            return parsed.isoformat()
        except ValueError:
            return None

    matches = sorted(
        [
            *DATE_PATTERN.finditer(value),
            *GERMAN_DATE_PATTERN.finditer(value),
            *GERMAN_NUMERIC_DATE_PATTERN.finditer(value),
            *ISO_DATE_PATTERN.finditer(value),
        ],
        key=lambda item: item.start(),
    )
    if not matches:
        return _next_recurring_deadline_date(value, today=today)

    # Prefer dates explicitly identified as closing dates, not application openings.
    closing_matches = [
        match for match in matches
        if re.search(
            r"(?i)(?:until|through|to|[-–—]|bis(?:\s+(?:zum|einschließlich(?:\s+zum)?))?|deadline(?:\s+is)?|closes?(?:\s+on)?|closing date|apply by|no later than)\s*$",
            value[max(0, match.start() - 48):match.start()],
        )
    ]
    # A dated next-call opening is not a closing deadline unless the same
    # published statement also provides a closing date for that next window.
    if NEXT_CALL_OPEN_PATTERN.search(value) and not closing_matches:
        return None

    # A lone application-opening date is not a closing deadline. This
    # commonly appears in German wording such as "Ab dem 1. April kannst du
    # dich bewerben" and English wording such as "the portal opens on 15 May".
    # When a closing date is also published, closing_matches above still wins.
    if not closing_matches:
        opening_prefix = re.compile(
            r"(?i)(?:\b(?:ab dem|ab|from|starting|beginning|open(?:s)?\s+from|"
            r"open(?:s)?\s+on|start(?:s|ing)?\s+on|begin(?:s|ning)?\s+on)\s*)$"
        )
        application_context = re.compile(
            r"(?i)\b(?:applications?|application portal|application window|"
            r"application period|bewerb\w*|portal)\b"
        )
        for match in matches:
            context_before = value[max(0, match.start() - 80):match.start()]
            context_after = value[match.end():match.end() + 120]
            if (
                opening_prefix.search(context_before)
                and application_context.search(context_before + " " + context_after)
            ):
                return None

    candidates = closing_matches or matches[:1]
    parsed_dates: list[date] = []
    for match in candidates:
        candidate = match.group(0).strip()
        german_match = GERMAN_DATE_PATTERN.fullmatch(candidate)
        if german_match:
            month = GERMAN_MONTHS[german_match.group("month").casefold()]
            try:
                parsed_dates.append(date(
                    int(german_match.group("year")),
                    month,
                    int(german_match.group("day")),
                ))
            except ValueError:
                continue
            continue

        # Dotted DD.MM.YYYY is an unambiguous German date. Slash-separated
        # dates are deliberately not accepted because their ordering varies.
        numeric_german = GERMAN_NUMERIC_DATE_PATTERN.fullmatch(candidate)
        if numeric_german:
            try:
                parsed_dates.append(date(
                    int(numeric_german.group("year")),
                    int(numeric_german.group("month")),
                    int(numeric_german.group("day")),
                ))
            except ValueError:
                continue
            continue

        # German official pages also publish standalone numeric dates such as
        # 15.06.2027. Parse the unambiguous dotted day-month-year form and ISO
        # dates; do not guess the meaning of ambiguous slash-separated dates.
        numeric_german = re.fullmatch(
            r"(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>\d{4})",
            candidate,
        )
        if numeric_german:
            try:
                parsed_dates.append(date(
                    int(numeric_german.group("year")),
                    int(numeric_german.group("month")),
                    int(numeric_german.group("day")),
                ))
            except ValueError:
                continue
            continue
        if ISO_DATE_PATTERN.fullmatch(candidate):
            try:
                parsed_dates.append(date.fromisoformat(candidate))
            except ValueError:
                continue
            continue

        # English university pages commonly use ordinal dates such as "November 30th, 2026".
        candidate = re.sub(r"(?i)(\d{1,2})(?:st|nd|rd|th)\b", r"\1", candidate)
        for date_format in (
            "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y",
            "%d %B %Y", "%d %b %Y",
        ):
            try:
                parsed_dates.append(datetime.strptime(candidate, date_format).date())
                break
            except ValueError:
                continue

    if not parsed_dates:
        return None
    upcoming = [item for item in parsed_dates if item >= today]
    selected = min(upcoming) if upcoming else max(parsed_dates)
    return selected.isoformat()


def _next_recurring_deadline_date(
    value: str,
    *,
    today: date,
) -> str | None:
    """Resolve the next closing date only when the source explicitly publishes a recurring schedule."""
    if not value:
        return None

    month = RECURRING_MONTH_PATTERN
    range_patterns = (
        re.compile(
            rf"(?i)\bfrom\s+(?P<start_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"(?:of\s+)?(?P<start_month>{month})\s+"
            rf"(?:till|to|through|until|[-–—])\s+"
            rf"(?P<end_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"(?:of\s+)?(?P<end_month>{month})\b"
        ),
        re.compile(
            rf"(?i)\bfrom\s+(?P<start_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"[-–—]\s*(?P<end_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"(?:of\s+)?(?P<end_month>{month})\b"
        ),
    )
    next_closings: list[date] = []

    # A date range is safe to roll forward only when the same published
    # statement explicitly says it repeats annually or by semester.
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", value):
        if not RECURRING_WINDOW_CUE.search(sentence):
            continue
        ranges_found = False
        for index, pattern in enumerate(range_patterns):
            for match in pattern.finditer(sentence):
                ranges_found = True
                start_month_name = (
                    match.group("start_month")
                    if index == 0
                    else match.group("end_month")
                )
                end_month_name = match.group("end_month")
                start_month = datetime.strptime(start_month_name[:3], "%b").month
                end_month = datetime.strptime(end_month_name[:3], "%b").month
                start_day = int(match.group("start_day"))
                end_day = int(match.group("end_day"))
                try:
                    date(2000, start_month, start_day)
                    date(2000, end_month, end_day)
                except ValueError:
                    continue

                for start_year in range(today.year - 1, today.year + 9):
                    try:
                        date(start_year, start_month, start_day)
                    except ValueError:
                        continue
                    end_year = start_year + int(
                        (end_month, end_day) < (start_month, start_day)
                    )
                    try:
                        end_value = date(end_year, end_month, end_day)
                    except ValueError:
                        continue
                    if end_value >= today:
                        next_closings.append(end_value)

        if ranges_found:
            continue

        # Standalone annual dates are accepted only in a sentence that
        # explicitly labels them as application deadlines/closing dates.
        if not re.search(
            r"(?i)\b(?:application\s+deadlines?|deadlines?|closing dates?|"
            r"application\s+closes?|bewerbungsfrist|bewerbungsschluss)\b",
            sentence,
        ):
            continue

        for match in UNYEARRED_DATE_PATTERN.finditer(sentence):
            token = match.group(0).strip()
            parsed = re.fullmatch(
                rf"(?i)(?:(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<month>{MONTH_NAME_PATTERN})|"
                rf"(?P<month_first>{MONTH_NAME_PATTERN})\s+(?P<day_first>\d{{1,2}})(?:st|nd|rd|th)?)",
                token,
            )
            if not parsed:
                continue
            day_value = int(parsed.group("day") or parsed.group("day_first"))
            month_value = datetime.strptime(
                (parsed.group("month") or parsed.group("month_first"))[:3],
                "%b",
            ).month
            for year_value in range(today.year, today.year + 9):
                try:
                    candidate = date(year_value, month_value, day_value)
                except ValueError:
                    continue
                if candidate >= today:
                    next_closings.append(candidate)
                    break

    return min(next_closings).isoformat() if next_closings else None


def _clean_title_text(value: str) -> str:
    """Collapse whitespace and drop trailing site-name segments such as " | Provider"."""
    title = _clean(value)
    while " | " in title:
        head, _separator, tail = title.rpartition(" | ")
        if not head.strip() or not tail.strip():
            break
        title = head.strip()
    return title


_GENERIC_TITLE_EXACT = frozenset({
    "scholarship", "scholarships", "funding", "welcome", "stipendium",
    "stipendien", "studienwerk", "studienförderung", "doctoral scholarship",
    "doctoral scholarships", "doctoral studies scholarship",
})


def _is_generic_title(value: str) -> bool:
    lowered = _clean_title_text(value).lower()
    if not lowered or lowered in _GENERIC_TITLE_EXACT:
        return True
    if re.match(r"^home\s*[-–—|]\s*", lowered):
        return True
    return any(term in lowered for term in GENERIC_PAGE_TERMS)


def _is_opportunity(candidate_title: str, page_title: str, page_url: str, body_text: str) -> bool:
    candidate = _clean_title_text(candidate_title)
    title = _clean_title_text(page_title)
    path = urlparse(page_url).path.lower()
    if _is_generic_title(candidate) or _is_generic_title(title):
        # A specific candidate link title can override generic site-wide H1/title metadata.
        if not candidate or _is_generic_title(candidate):
            return False
    searchable = f"{candidate} {title} {path}".lower()
    has_opportunity_identity = any(term in searchable for term in OPPORTUNITY_TERMS) or "/scholarships/" in path
    has_specific_fact = any(term in body_text.lower() for term in (
        "eligibility", "who can apply", "application deadline", "apply by",
        "funding", "funded by", "at least their third semester", "financial assistance", "financial difficulty", "short-term support",
        "registered the written thesis", "stipend", "tuition", "minimum gpa", "academic requirement",
        "application period", "applications open", "voraussetzungen",
        "bewerbungsfrist", "bewerbungsportal", "stipendium",
        "studienförderung", "förderung", "finanzielle unterstützung",
        "we support", "applicants must", "must be submitted",
        "financial aid", "requirements for the application", "bewerbungsvoraussetzungen",
        "residence permit", "come from a country", "belong to the catholic church",
        "have sufficient knowledge",
    ))
    return has_opportunity_identity and has_specific_fact


def _remove_site_chrome(soup: BeautifulSoup, page_url: str | None = None) -> BeautifulSoup:
    """Remove shared navigation and layout regions before reading programme facts."""
    for node in soup(["script", "style", "noscript", "svg", "nav", "footer", "aside"]):
        node.decompose()

    # FES programme pages embed cards for other scholarships in the same main
    # content area. They are navigation teasers, not requirements for the
    # programme being viewed; remove them before extracting any facts.
    hostname = (urlparse(page_url).hostname or "").casefold() if page_url else ""
    if hostname == "fes.de" or hostname.endswith(".fes.de"):
        for teaser in soup.select(".ce-teaser"):
            teaser.decompose()

    # Inspect the complete tree before decomposing anything. Removing a parent
    # Tag clears the attributes of its descendants in BeautifulSoup; mutating
    # during find_all iteration can therefore leave later nodes with attrs=None.
    nodes_to_remove = []
    for node in soup.find_all(True):
        role = str(node.get("role", "")).lower()
        aria_label = str(node.get("aria-label", "")).lower()
        classes_value = node.get("class", [])
        classes = " ".join(classes_value).lower() if isinstance(classes_value, list) else str(classes_value).lower()
        node_id = str(node.get("id", "")).lower()
        marker = " ".join((role, aria_label, classes, node_id))
        if role in {"navigation", "contentinfo"} or any(
            term in marker for term in ("breadcrumb", "sidebar", "site-nav", "navbar", "main-menu", "footer-menu")
        ):
            nodes_to_remove.append(node)

    # find_all() returns a snapshot, so defer mutation until inspection is done.
    # A parent may already have removed a nested candidate; skip detached nodes.
    for node in nodes_to_remove:
        if node.parent is not None:
            node.decompose()

    # Some universities publish distinct awards as separate sections on one
    # official overview page. A curated URL fragment identifies the exact
    # section; never fall back to the full index if that anchor disappears.
    fragment = urlparse(page_url).fragment if page_url else ""
    if fragment:
        selected_section = soup.find(id=fragment)
        if selected_section is not None:
            return selected_section
        return BeautifulSoup("", "html.parser")

    rich_content = soup.select_one(".ms-rtestate-field")
    if rich_content is not None:
        return rich_content
    return soup.find("main") or soup.find("article") or soup.body or soup


def _deadline_content_root(
    soup: BeautifulSoup,
    content_root: BeautifulSoup,
    page_url: str,
):
    """Include all SharePoint rich-content blocks when extracting programme deadlines.

    SharePoint pages may split the programme overview and the application
    timetable into separate ms-rtestate-field blocks. The general extractor
    still uses the selected primary block for title, eligibility and funding;
    deadline-only extraction can inspect the combined programme content.
    """
    # Fragment URLs target one curated award section. Never mix neighbouring
    # awards from the same overview page into that selected section.
    if urlparse(page_url).fragment:
        return content_root
    rich_content_fields = soup.select(".ms-rtestate-field")
    if len(rich_content_fields) <= 1:
        return content_root
    return BeautifulSoup(
        "".join(str(field) for field in rich_content_fields),
        "html.parser",
    )


def _find_labeled_text(content_root: BeautifulSoup, labels: tuple[str, ...], field_name: str) -> str | None:
    """Extract facts only from programme content, not navigation or generic headings."""
    for node in content_root.find_all(["p", "li", "td", "th", "dt", "dd"]):
        text = _clean(node.get_text(" ", strip=True))
        for label in labels:
            # Labels must begin the field text. A label appearing midway through
            # a navigation sentence is not a reliable field/value pair.
            separator = r"(?:\s*(?:(?:is|are)\s+|[:–—-]\s*)|\s+(?=zum\b))"
            match = re.search(
                rf"^\s*{re.escape(label)}{separator}(.+)$",
                text,
                re.I,
            )
            value = _clean(match.group(1)) if match else ""
            if not value and text.lower().rstrip(":") == label:
                # Only accept the immediately following sibling. A broad
                # document-order search can jump across unrelated sections
                # and attach an unrelated paragraph as this field's value.
                sibling = node.find_next_sibling()
                if sibling is not None and sibling.name in {"p", "li", "td", "dd"}:
                    value = _clean(sibling.get_text(" ", strip=True))
            if not value or len(value) > 1200:
                continue
            if field_name == "eligibility":
                # Reject short title-like labels such as "University Partnerships".
                meaningful_terms = (
                    "applicant", "citizen", "national", "resident", "degree", "enrolled",
                    "graduate", "undergraduate", "bachelor", "master", "phd", "doctor",
                    "age", "years", "experience", "must", "minimum", "completed",
                )
                if len(value.split()) < 3 and not any(term in value.lower() for term in meaningful_terms):
                    continue
            if field_name == "deadline_text":
                has_date = bool(
                    DATE_PATTERN.search(value)
                    or UNYEARRED_DATE_PATTERN.search(value)
                    or GERMAN_DATE_PATTERN.search(value)
                    or GERMAN_NUMERIC_DATE_PATTERN.search(value)
                    or GERMAN_NUMERIC_DATE_RANGE_PATTERN.search(value)
                    or ROLLING_PATTERN.search(value)
                )
                if not has_date:
                    continue
                # A long sibling paragraph can follow a bare "Application
                # deadline" label in malformed university markup. Do not copy
                # a whole eligibility/description paragraph just because it
                # contains a year; require an actual application-period or
                # closing-date cue when the value is not a concise date.
                if len(value) > 300 and not re.search(
                    r"(?i)\b(?:deadline|closing date|closes?|applications? close|"
                    r"available until|apply by|submit(?:ted)? by|no later than|"
                    r"application period|application window|bewerbungsfrist|"
                    r"bewerbungsschluss|bewerbungszeitraum|einsendeschluss|bis zum)\b",
                    value,
                ):
                    continue
            return value
    return None
def _has_explicit_not_supported_heading(content_root: BeautifulSoup) -> bool:
    """Identify provider headings that make every following list item an exclusion."""
    expected = {
        "unfortunately, we cannot support the following",
        "unfortunately, we cannot fund the following",
    }
    return any(
        _clean(heading.get_text(" ", strip=True)).rstrip(":?! .").casefold() in expected
        for heading in content_root.find_all(["h2", "h3", "h4", "h5"])
    )


def _find_heading_section(content_root: BeautifulSoup, heading_names: tuple[str, ...]) -> str | None:
    """Collect visible paragraph/list content beneath a matching section heading."""
    wanted = {name.casefold() for name in heading_names}
    for heading in content_root.find_all(["h2", "h3", "h4", "h5"]):
        heading_text = _clean(heading.get_text(" ", strip=True)).rstrip(":?! .").casefold()
        if heading_text not in wanted:
            continue
        chunks: list[str] = []
        nodes = heading.find_all_next(["h1", "h2", "h3", "h4", "h5", "p", "li", "td", "th"])
        section_nodes = []
        for node in nodes:
            if node.name in {"h1", "h2", "h3", "h4", "h5"}:
                break
            section_nodes.append(node)

        # List items are the atomic requirements when present. However, some
        # official pages (including USEFP CCAP) place an exclusion-introduction
        # paragraph between two separate lists under the same heading. Preserve
        # that marker in DOM order so the caller can split the second list into
        # ineligibility criteria without absorbing unrelated prose.
        list_items = [node for node in section_nodes if node.name == "li"]
        if list_items:
            selected_nodes = [
                node for node in section_nodes
                if node.name in {"li", "td", "th"}
                or (
                    node.name == "p"
                    and re.search(
                        r"(?i)individuals in the following circumstances are not eligible",
                        _clean(node.get_text(" ", strip=True)),
                    )
                )
            ]
        else:
            selected_nodes = [node for node in section_nodes if node.name in {"p", "td", "th"}]
        for node in selected_nodes:
            # Skip nested list items when their parent item already captures
            # the complete requirement.
            if node.name == "li" and node.find_parent("li"):
                continue
            value = _clean(node.get_text(" ", strip=True))
            if not value or value in chunks:
                continue
            if chunks and re.match(r"(?i)^b\.\s+für zweitausbildung\b", value):
                # Rejoin a wrapped German abbreviation: "z." + "B. für ...".
                chunks[-1] = f"{chunks[-1]} {value}"
            else:
                chunks.append(value)
        if chunks:
            return "\n".join(chunks)[:4000]
    return None


def _find_provider_statement(content_root: BeautifulSoup) -> str | None:
    """Extract a provider only when the page explicitly names who operates the award."""
    pattern = re.compile(
        r"\b(?:managed|administered|offered|provided)\s+by\s+(.+?)"
        r"(?:\s+(?:under|in accordance with|according to|"
        r"in the UK|in the United Kingdom|and are intended|to support)\b|[.;]|$)",
        re.I,
    )
    for paragraph in content_root.find_all("p"):
        value = _clean(paragraph.get_text(" ", strip=True))
        match = pattern.search(value)
        if match:
            provider = re.sub(r"^the\s+", "", _clean(match.group(1)), flags=re.I).strip(" ,:;")
            if not 3 <= len(provider) <= 240:
                continue
            # "Provided by important collaborative partners and/or researchers..."
            # describes supporting people, not the organisation operating the award.
            if re.search(
                r"(?i)\b(?:collaborative\s+partners?|partners?\s+and/or|"
                r"researchers?\s+at\s+your\s+own|academics?\s+at\s+your\s+own)\b",
                provider,
            ):
                continue
            return provider
    return None


def _find_study_destination(content_root: BeautifulSoup) -> str | None:
    """Extract a destination only when a page explicitly ties study to a named country."""
    countries = (
        "United States", "United Kingdom", "United Arab Emirates", "South Korea",
        "New Zealand", "Saudi Arabia", "South Africa", "United States of America",
        "Germany", "France", "Canada", "Australia", "Japan", "China", "Türkiye",
        "Turkey", "Sweden", "Norway", "Finland", "Netherlands", "Italy", "Spain",
        "Switzerland", "Ireland", "Pakistan",
    )
    country_pattern = "|".join(re.escape(country) for country in sorted(countries, key=len, reverse=True))
    pattern = re.compile(
        rf"\b(?:study|studying|graduate study|degree programme|degree program)"
        rf"[^.?!]{{0,100}}?\b(?:in|at universities all over)\s+(?:the\s+)?({country_pattern})\b",
        re.I,
    )
    for paragraph in content_root.find_all("p"):
        value = _clean(paragraph.get_text(" ", strip=True))
        match = pattern.search(value)
        if match:
            # Return canonical country spelling from the maintained allow-list.
            matched = match.group(1).casefold()
            return next(country for country in countries if country.casefold() == matched)
    return None


def _find_application_url(content_root: BeautifulSoup, page_url: str) -> str | None:
    """Find one unambiguous application destination explicitly linked by the provider."""
    strong_label = re.compile(
        r"(?i)\b(?:apply\s+now|apply\s+online|online\s+application(?:\s+form)?|"
        r"application\s+portal|online\s+portal|application\s+forms?|"
        r"start\s+(?:a\s+)?new\s+application|submit\s+(?:an?\s+)?application|"
        r"application\s+form|application\s+system|"
        r"bewerbungsportal|antragsportal|bewerbungsformular|online[-\s]?bewerbung|"
        r"zur\s+bewerbung|jetzt\s+bewerben|online\s+bewerben|"
        r"bewerbung\s+(?:starten|einreichen|absenden)|antrag\s+stellen|"
        r"zum\s+(?:online[-\s]?)?antrag)\b"
    )
    contextual_action = re.compile(
        r"(?i)\b(?:apply\s+online|submit\s+(?:the\s+)?application\s+online|"
        r"online\s+application|application\s+portal|online\s+portal|"
        r"start\s+(?:a\s+)?new\s+application|"
        r"bewerbungsportal|online[-\s]?bewerbung|zur\s+bewerbung|"
        r"bewerbung\s+(?:starten|einreichen|absenden)|antrag\s+stellen)\b"
    )
    application_headings = {
        "how to apply", "how do i apply", "how and where can you apply",
        "how and where can i apply", "application", "application process",
        "application submission", "application procedure", "apply online",
        "application portal", "bewerbung", "bewerbungen", "bewerben",
        "wie bewerbe ich mich", "wie kann ich mich bewerben",
        "wie kann man sich bewerben", "wie kann ich mich anmelden",
        "bewerbungsprozess", "bewerbungsverfahren", "antragstellung",
        "online-bewerbung", "online bewerbung", "bewerbungsportal",
        "so bewerben sie sich", "wie erfolgt die bewerbung",
    }
    generic_cta = {
        "here", "click here", "apply", "application", "portal", "link",
        "hier", "hier klicken", "zum portal", "zum bewerbungsportal",
    }
    source = urlparse(page_url)
    candidates: dict[str, int] = {}

    for anchor in content_root.find_all("a", href=True):
        visible_label = _clean(anchor.get_text(" ", strip=True))
        accessible_label = _clean(str(anchor.get("aria-label") or ""))
        title_label = _clean(str(anchor.get("title") or ""))
        label = " ".join(
            value for value in dict.fromkeys(
                (visible_label, accessible_label, title_label)
            ) if value
        )
        parent_text = _clean(anchor.parent.get_text(" ", strip=True)) if anchor.parent else label
        previous_heading = anchor.find_previous(["h1", "h2", "h3", "h4", "h5"])
        heading_text = (
            _clean(previous_heading.get_text(" ", strip=True))
            .rstrip(":?!.")
            .casefold()
            if previous_heading else ""
        )
        in_application_section = heading_text in application_headings

        if strong_label.search(label):
            score = 3
        elif in_application_section and label.casefold() in generic_cta:
            score = 2
        elif contextual_action.search(parent_text) and label.casefold() in generic_cta:
            score = 1
        else:
            continue

        href = str(anchor.get("href", "")).strip()
        if not href or href.startswith("#"):
            continue
        target = urljoin(page_url, href)
        parsed = urlparse(target)
        if (
            parsed.scheme.casefold() != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or (parsed.scheme, parsed.netloc, parsed.path, parsed.query)
               == (source.scheme, source.netloc, source.path, source.query)
            or parsed.path.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"))
        ):
            continue
        candidates[target] = max(score, candidates.get(target, 0))

    if not candidates:
        return None
    highest_score = max(candidates.values())
    best = [url for url, score in candidates.items() if score == highest_score]
    return best[0] if len(best) == 1 else None

def _find_funding_statement(content_root: BeautifulSoup) -> str | None:
    """Capture explicit funding prose in paragraphs or unwrapped provider text."""
    indicators = (
        "scholarship funds", "funds graduate study", "grant funds",
        "the grant funds", "the scholarship covers", "the grant covers",
        "financial support includes", "provides a stipend",
    )

    def is_funding_statement(value: str) -> bool:
        lowered = value.casefold()
        has_monthly_amount = (
            re.search(r"(?i)\b\d[\d.,]*\s*(?:€|euro)\b", value)
            and re.search(r"(?i)\b(?:monatlich|pro monat|im monat|monthly|per month)\b", value)
        )
        has_award_amount = (
            re.search(r"(?i)(?:€\s*\d[\d.,]*|\d[\d.,]*\s*(?:€|euro))", value)
            and re.search(r"(?i)\b(?:scholarship|grant|stipend|financial support|funding|award)\b", value)
        )
        return len(value) >= 30 and (
            any(term in lowered for term in indicators)
            or has_monthly_amount
            or has_award_amount
        )

    for paragraph in content_root.find_all(["p", "li", "dd", "dt"]):
        value = _clean(paragraph.get_text(" ", strip=True))
        if is_funding_statement(value):
            return value[:1200]

    # Some university pages put award summaries in bold text nodes rather than
    # paragraphs. Read only unwrapped visible text and leave links/navigation out.
    block_tags = {"p", "li", "dd", "dt", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"}
    for text_node in content_root.find_all(string=True):
        parent = text_node.parent
        if (
            parent is None
            or parent.name in {"a", "script", "style", "noscript"}
            or parent.name in block_tags
            or parent.find_parent(list(block_tags)) is not None
        ):
            continue
        value = _clean(str(text_node))
        if is_funding_statement(value):
            return value[:1200]
    return None


def _extract_description_criteria(description: str) -> list[tuple[str, str, str]]:
    """Extract only explicit applicant or host-eligibility statements from programme prose."""
    sentences = _split_criteria_statements(description)
    extracted: list[tuple[str, str, str]] = []
    applicant_actor = re.compile(
        r"(?i)\b(applicants?|candidates?|students?|participants?|scholars?|fellows?|"
        r"professionals?|teachers?|officials?)\b"
    )
    host_actor = re.compile(
        r"(?i)\b(non[- ]?U\.?S\.?|international|higher education|post[- ]?secondary|"
        r"academic|educational)?\s*(institutions?|universit(?:y|ies)|libraries|museums|hospitals|"
        r"ministries)\b"
    )
    explicit_requirement = re.compile(
        r"(?i)\b(must|must be|must have|required to|are required|is required|"
        r"only candidates|eligible to|eligible applicants|eligible host)\b"
    )
    for raw in sentences:
        sentence = _clean(raw)
        if not sentence or len(sentence) > 1000 or not explicit_requirement.search(sentence):
            continue
        # The USEFP Specialist page contains a malformed source sentence:
        # "... eligible to host a U.S. scholar or profession although the
        # Fulbright Specialists Program." Do not turn that corrupted wording
        # into a formal host-institution eligibility criterion. Keep the raw
        # paragraph in description evidence for human review.
        if re.search(r"\bprofession(?:al)?\s+although\s+the\b", sentence, re.I):
            continue
        lowered = sentence.casefold()
        if host_actor.search(sentence) and re.search(r"(?i)\b(eligible to host|may include|are eligible|eligible institutions)\b", sentence):
            extracted.append(("institution_eligibility", "Eligible host institutions", sentence))
        elif applicant_actor.search(sentence) and re.search(r"(?i)\b(applicants?|candidates?|students?|participants?|scholars?|fellows?|professionals?|teachers?|officials?)\s+(?:must|required|are required|should)", sentence):
            extracted.append(("eligibility", "Eligibility from programme description", sentence))
    return extracted


def _is_applicant_eligibility_statement(statement: str) -> bool:
    """Reject directory taxonomy and broad discovery copy masquerading as criteria."""
    value = _clean(statement)
    if not value:
        return False
    # DAAD and foundation directories describe categories of funding providers.
    # A student mentioned after an organisation category is not an applicant rule.
    if re.match(
        r"(?i)^(?:denominational|religious|faith[- ]based|private|public|"
        r"corporate|government(?:al)?|non[- ]?profit)\s+"
        r"(?:organisations?|organizations?|institutions?|foundations?|associations?)\s*:",
        value,
    ):
        return False
    if re.match(
        r"(?i)^(?:organisations?|organizations?|institutions?|foundations?|"
        r"associations?)\s*:\s*(?:students?|applicants?|candidates?)\b",
        value,
    ):
        return False
    if re.match(
        r"(?i)^(?:your answer to all of the above|sie konnten alle punkte mit ja|"
        r"please make sure you have reviewed)\b",
        value,
    ):
        return False
    # General directory invitations are not eligibility conditions for a
    # particular scholarship opportunity.
    if re.search(
        r"(?i)\b(?:students?|applicants?)\s+(?:can|may)\s+apply\s+"
        r"(?:to|for)\s+(?:various|different|a range of|many)\b",
        value,
    ):
        return False
    if re.search(
        r"(?i)\b(?:various|different|a range of)\s+"
        r"(?:scholarships?|funding options?|funding opportunities)\b",
        value,
    ):
        return False
    if re.match(
        r"(?i)^(?:then please contact|if the hsf is not represented|"
        r"please submit your application|dann nehmen sie bitte kontakt|"
        r"reichen sie ihre bewerbung)\b",
        value,
    ):
        return False
    # Explanations about how the provider consults the national training
    # register are administrative guidance, not conditions an applicant must
    # satisfy. Keep the actual recognised-occupation condition itself.
    if re.match(
        r"(?i)^(?:für die entscheidung über den zugang zur förderung|"
        r"im bereich der bundesrechtlich geregelten ausbildungsberufe ist "
        r"dieses verzeichnis)\b",
        value,
    ):
        return False
    # Keep explicit clarifications that protect applicants from false exclusions.
    # Drop only the introductory sentence when it contains no substantive rule.
    lowered_value = value.casefold()
    if lowered_value.startswith("zur auslegung der fördervoraussetzungen"):
        return "förderfähigkeit beschränkt sich nicht" in lowered_value
    if lowered_value.startswith(
        "ein vor der aufnahme in die förderung erfolgter studien- oder ausbildungsabbruch"
    ):
        return True
    if re.match(
        r"(?i)^bewerber(?:innen|:innen)? sollten folgende kriterien erfüllen\b",
        value,
    ):
        return False
    # Calls to action and promotional prompts are page navigation, not
    # applicant conditions. Keep genuine requirements even when they sit near
    # these snippets in the same section.
    if re.match(
        r"(?i)^(?:jetzt über stipendien|du suchst ein stipendium|"
        r"dann kannst du bei der seite|mehr erfahren|jetzt online bewerben)\b",
        value,
    ):
        return False
    if re.match(r"(?i)^speak german at an adequate level\b", value):
        return False
    # Provider marketing and application-page instructions are not eligibility rules.
    if re.match(
        r"(?i)^(?:das neue förderprogramm|stipendium für die berufliche ausbildung\s*[–-]\s*"
        r"das bietet dir|individuelle betreuung durch mentor|hier kannst du prüfen|"
        r"die restlichen, unpersönlicheren felder|lux like ausbildung\s*[–-])",
        value,
    ):
        return False
    if re.search(
        r"(?i)\b(?:es gibt|existieren) unterschiedliche "
        r"(?:stipendienprogramme|förderprogramme)\b",
        value,
    ):
        return False
    # Funding amounts describe the award, not a condition the applicant must meet.
    if (
        re.search(r"(?i)\b(?:stipendium|scholarship|funding|förderung)\b", value)
        and re.search(r"(?i)\b\d[\d.,]*\s*(?:€|euro)\b", value)
        and re.search(r"(?i)\b(?:im monat|monatlich|pro monat|per month|monthly)\b", value)
    ):
        return False
    return True


def _extract_unlabelled_criteria(content_root: BeautifulSoup) -> list[tuple[str, str, str]]:
    """Scrape eligibility statements from ordinary paragraphs and lists.

    Providers often publish requirements without an 'Eligibility' heading or
    labelled fields. This fallback scans visible page content, but only keeps
    statements that explicitly describe applicant conditions; it never invents
    missing thresholds or turns selection preferences into hard requirements.
    """
    extracted: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    requirement_signal = re.compile(
        r"(?i)\b(?:must|must not|required|are required|is required|"
        r"should have|should hold|need to|needs to|eligible|ineligible|"
        r"not eligible|only applicants|only candidates|can apply|may apply|"
        r"cannot apply|preferred|preferable|desirable|recommended|encourage(?:d|s)?|"
        r"particularly welcome|priority (?:will be|is) given|at least|minimum of|maximum age|no older than|"
        r"no more than|between \d|professional experience|from the following countries|"
        r"aimed at|intended for|intended to help|designed for|target(?:ed)? at|"
        r"(?:aimed|intended|designed|targeted) (?:only|exclusively) (?:at|for)|"
        r"only for|only applicants?|only candidates?|only students?|"
        r"exclusively for|exclusively to|available only to|available exclusively to|open only to|open exclusively to|"
        r"restricted to|limited to|solely for|reserved for|ausschließlich für|nur für|richtet sich (?:(?:ausschließlich|nur) )?an|"
        r"ist gedacht für|konzipiert für|zielgruppe sind|"
        r"citizens? of|nationals? of|resident in|residing in|"
        r"hold a (?:bachelor|master|doctoral)|have completed|"
        r"müssen|muss|sollten|soll|voraussetzung(?:en)?|erforderlich|"
        r"mindestens|höchstens|nicht förderfähig|förderfähig|"
        r"studieren|erlernen|engagiert|engagieren|identifizieren|"
        r"haben|sind|stehen|erhalten|ausbildung|ausbildungsberuf|"
        r"ausbildungsjahr\w*|ausbildungsvertrag|sprachkenntnisse|deutschkenntnisse|"
        r"wir akzeptieren ein sprachniveau|sprachniveau|"
        r"unter \d{1,2}\s+jahre|wohnsitz|anerkannt(?:e|en|er))\b"
    )
    applicant_signal = re.compile(
        r"(?i)\b(?:applicants?|candidates?|students?|graduates?|"
        r"doctoral candidates?|postdocs?|researchers?|scholars?|"
        r"international students?|citizens?|nationals?|residents?|"
        r"bewerber(?:innen|:innen)?|studierende|promovierende|"
        r"auszubildende|azubis|ausländer(?:innen|:innen)?|"
        r"geflüchtete|staatsangehörige|personen|menschen)\b"
    )
    raw_values: list[str] = []
    implied_applicant_condition = re.compile(
        r"(?i)^(?:come from\b|have not been\b|hold (?:a|an)\b|"
        r"are already studying\b|wish to pursue\b|would like to pursue\b|"
        r"belong to\b|have sufficient knowledge\b|have a university degree\b|"
        r"are of\b|currently reside\b|eligibility (?:also )?depends on\b)"
    )
    for node in content_root.find_all(["p", "li", "dd", "dt"]):
        raw = _clean(node.get_text(" ", strip=True))
        if not raw or len(raw) < 4 or len(raw) > 1400:
            continue
        if raw_values and re.match(r"(?i)^b\.\s+für zweitausbildung\b", raw):
            # Repair a source line break in the German abbreviation "z. B.".
            raw_values[-1] = f"{raw_values[-1]} {raw}"
        elif (
            raw_values
            and re.search(
                r"(?i)\b(?:command|knowledge|proficiency|fluency|understanding|ability|mastery)\s*$",
                raw_values[-1],
            )
            and re.match(r"(?i)^(?:of|in|for|with|at)\b", raw)
        ):
            raw_values[-1] = f"{raw_values[-1]} {raw}"
        else:
            raw_values.append(raw)

    # A few official university pages place applicant rules as bare text between
    # italic section labels and empty paragraph tags instead of wrapping them in
    # <p> elements. Include only unwrapped visible text; the same strict
    # requirement/applicant checks below still decide whether it is a criterion.
    block_tags = {"p", "li", "dd", "dt", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"}
    for text_node in content_root.find_all(string=True):
        parent = text_node.parent
        if (
            parent is None
            or parent.name in {"a", "script", "style", "noscript"}
            or parent.name in block_tags
            or parent.find_parent(list(block_tags)) is not None
        ):
            continue
        raw = _clean(str(text_node))
        if raw and 4 <= len(raw) <= 1400 and raw not in raw_values:
            raw_values.append(raw)

    # Some foundations phrase eligibility as "we support [group] who ...".
    # Preserve the exact supported applicant group and study condition.
    for node in content_root.find_all("p"):
        paragraph = _clean(node.get_text(" ", strip=True))
        match = re.search(
            r"(?i)\b(?:we support|the foundation supports|foundation supports)\s+"
            r"(.+?)\s+who\s+(.+?)(?:[.!?]|$)",
            paragraph,
        )
        if match:
            statement = _clean(f"{match.group(1)} who {match.group(2)}")
            if applicant_signal.search(statement) and len(statement) >= 24:
                key = statement.casefold()
                if key not in seen and _is_applicant_eligibility_statement(statement):
                    extracted.append(("eligibility", "Eligible applicant group", statement))
                    seen.add(key)

    # Keep source-framed preferences separate from mandatory conditions.
    for node in content_root.find_all("p"):
        paragraph = _clean(node.get_text(" ", strip=True))
        match = re.search(r"(?i)\bdo you have (.+?\?)\s*then\b", paragraph)
        if match:
            statement = _clean(match.group(1))
            key = statement.casefold()
            if len(statement) >= 24 and key not in seen:
                extracted.append(("selection_criteria", "Selection preferences", statement))
                seen.add(key)

    for raw in raw_values:
        raw_is_implied_list_condition = bool(implied_applicant_condition.match(raw))
        if len(raw) < 24 or (
            not requirement_signal.search(raw) and not raw_is_implied_list_condition
        ):
            continue
        for statement in _split_criteria_statements(raw):
            statement = _clean(statement)
            key = statement.casefold()
            statement_is_implied_list_condition = bool(
                implied_applicant_condition.match(statement)
            )
            if not statement or key in seen or len(statement) < 24 or len(statement) > 1000:
                continue
            if (
                not requirement_signal.search(statement)
                and not statement_is_implied_list_condition
            ):
                continue
            if not _is_applicant_eligibility_statement(statement):
                continue
            # A condition must identify applicants, or be an unmistakable
            # qualification fragment such as "at least two years of experience".
            has_actor = bool(applicant_signal.search(statement))
            has_qualification = bool(re.search(
                r"(?i)\b(?:degree|bachelor|master|doctorate|phd|gpa|grade|"
                r"academic|language|sprachniveau|ielts|toefl|experience|age|nationality|"
                r"citizenship|residence|enrol(?:led|ment)|study level|"
                r"studium|ausbildung|ausbildungsberuf|ausbildungsjahr\w*|"
                r"hochschule|fachhochschule|deutschkenntnisse|sprachkenntnisse|"
                r"noten|leistungen|engagement|engagiert|identifikation|identifizieren|staatsangehörigkeit|"
                r"aufenthaltstitel|berufserfahrung|ausbildungsvertrag|abschluss|semester)\b",
                statement,
            ))
            if not (has_actor or has_qualification or statement_is_implied_list_condition):
                continue
            lowered = statement.casefold()
            classified_kind, classified_label = _classify_eligibility_statement(statement)
            if re.fullmatch(
                r"(?i)wir akzeptieren ein sprachniveau von b2, auch ohne zertifikat[.!]?",
                statement,
            ):
                kind, label = classified_kind, classified_label
            elif classified_kind == "target_audience":
                # Preserve audience wording as its own criterion type so the
                # mandatory-status check can distinguish descriptive reach
                # from an explicit applicant-only restriction.
                kind, label = classified_kind, classified_label
            elif re.search(r"(?i)\b(preferred|preferable|desirable|recommended|encourage(?:d|s)?|"
                         r"particularly welcome|priority (?:will be|is) given|welcome applications|"
                         r"an advantage|besonders willkommen|engagiert(?:e|en)?|"
                         r"ausdrücklich zu einer bewerbung ermutigt|bevorzugt berücksichtigt)\b", statement):
                kind, label = "selection_criteria", "Selection preference"
            elif re.search(r"(?i)\b(ineligible|not eligible|cannot apply|must not)\b", statement):
                kind, label = "ineligibility", "Ineligibility"
            elif re.search(r"(?i)\b(language|ielts|toefl|german|english proficiency|"
                            r"deutschkenntnisse|sprachkenntnisse|sprachniveau)\b", statement):
                kind, label = "language_requirements", "Language requirements"
            elif re.search(r"(?i)\b(age|years old|younger than|older than|"
                            r"unter \d{1,2} jahre|über \d{1,2} jahre)\b", statement):
                kind, label = "age_limit", "Age requirements"
            elif re.search(r"(?i)\b(nationality|citizenship|citizen|national|resident|residing|"
                            r"staatsangehörigkeit|staatsangehörige|aufenthaltstitel|wohnsitz|"
                            r"ausländer|geflüchtete)\b", statement):
                kind, label = "nationality", "Nationality and residence"
            elif re.search(r"(?i)\b(bachelor|master|doctorate|phd|degree|enrolled|graduate|"
                            r"studium|ausbildung|ausbildungsberuf|hochschule|semester|promotion)\b", statement):
                kind, label = "study_level", "Academic qualification"
            elif re.search(r"(?i)\b(experience|professional|employment|employed|work|"
                            r"berufserfahrung|ausbildungsvertrag)\b", statement):
                kind, label = "work_experience", "Work experience"
            else:
                kind, label = "eligibility", "Eligibility"
            extracted.append((kind, label, statement))
            seen.add(key)
    return extracted


def extract_criteria_from_html(html: str, page_url: str | None = None) -> list[tuple[str, str, str]]:
    """Extract eligibility from a linked official requirements page."""
    soup = BeautifulSoup(html, "html.parser")
    content_root = _remove_site_chrome(soup, page_url)
    section_specs = {
        "eligibility": (
            "Eligibility", "Eligibility Criteria", "Who can apply", "Eligible applicants",
            "Scholarship for Studies", "Requirements", "Wer kann sich bewerben",
            "Voraussetzungen", "Fördervoraussetzungen", "Bewerbungsvoraussetzungen",
            "Vorausgesetzt werden", "Was bringst du mit?",
            "Requirements for the application for a scholarship",
            "Requirements for the application for doctoral scholarship support",
        ),
        "ineligibility": (
            "Ineligibility", "Who cannot apply", "Who is not eligible",
            "Unfortunately, we cannot support the following",
            "Unfortunately, we cannot fund the following",
        ),
        "study_level": ("Degree Level", "Study Level", "Level of Study", "Academic qualification"),
        "nationality": ("Nationality Requirements", "Citizenship Requirements", "Eligible Nationalities", "Eligible Countries"),
        "academic_requirements": ("Academic Requirements", "Academic Eligibility", "Minimum Academic Requirements", "Minimum Grades", "Minimum GPA"),
        "age_limit": ("Age Limit", "Age Requirements", "Age Eligibility"),
        "required_documents": ("Required Documents", "Documents Required", "Supporting Documents"),
        "language_requirements": ("Language Requirements", "Language Proficiency", "English Language Requirements"),
        "work_experience": ("Work Experience", "Professional Experience", "Relevant Experience"),
    }
    found: list[tuple[str, str, str]] = []
    for kind, headings in section_specs.items():
        section = _find_heading_section(content_root, headings)
        if not section:
            continue
        for statement in _split_criteria_statements(section):
            statement = _clean(statement)
            if (
                statement
                and len(statement) >= 18
                and _is_applicant_eligibility_statement(statement)
            ):
                criterion_kind, criterion_label = (
                    _classify_eligibility_statement(statement) if kind == "eligibility"
                    else (kind, kind.replace("_", " ").title())
                )
                found.append((criterion_kind, criterion_label, statement))
    found.extend(_extract_unlabelled_criteria(content_root))
    unique = []
    seen = set()
    for item in found:
        key = item[2].casefold()
        if key not in seen:
            unique.append(item)
            seen.add(key)
    return unique


def _extract_ccip_criteria(content_root: BeautifulSoup) -> list[tuple[str, str, str]]:
    """Extract CCIP requirements from its official overview and FAQ answers."""
    page_text = _clean(content_root.get_text(" ", strip=True))
    criteria: list[tuple[str, str, str]] = []

    # These are explicit conditions stated in the programme overview.
    overview_rules = (
        ("eligibility", "Applicants must be resident in Pakistan."),
        ("eligibility", "Applicants must currently be employed in one of the listed eligible fields."),
        ("eligibility", "Applicants must have 14–15 years of education (a two-year bachelor's degree) as the programme's stated standard route."),
        ("eligibility", "Applicants must have English-language proficiency."),
        ("eligibility", "Applicants must demonstrate potential to make a positive impact on Pakistan's future development."),
        ("eligibility", "Applicants must demonstrate leadership."),
    )
    criteria.extend((kind, "Eligibility", text) for kind, text in overview_rules)

    # FAQ answers explicitly clarify the degree and experience rules.
    faq_rules = (
        ("target_audience", "The programme is intended for young professionals with a two-year bachelor's degree and less than three years of work experience."),
        ("eligibility", "Applicants with a three-year bachelor's degree may apply if they are currently working in one of the specified eligible fields."),
        ("ineligibility", "Applicants who hold a four-year bachelor's degree are ineligible."),
        ("ineligibility", "Applicants who hold a master's degree are ineligible."),
        ("ineligibility", "Applicants currently enrolled in a master's programme are ineligible."),
        ("post_selection_requirement", "After selection, applicants must obtain at least 400 on the Institutional TOEFL (ITP) to qualify."),
    )
    labels = {
        "eligibility": "Eligibility",
        "ineligibility": "Ineligibility",
        "target_audience": "Target audience",
        "post_selection_requirement": "Post-selection requirement",
    }
    criteria.extend((kind, labels[kind], text) for kind, text in faq_rules)

    # Keep these records only when the corresponding official FAQ content is
    # actually present on the fetched page; do not infer rules from the URL.
    required_phrases = (
        "less than 3 years of work experience",
        "three year bachelors degree",
        "four years bachelors degree",
        "master's degree",
        "currently enrolled into a master's program",
        "minimum of 400",
    )
    if not any(phrase in page_text.casefold() for phrase in required_phrases):
        return []

    fields_present = {
        "overview": "The applicants must be resident in Pakistan",
        "two_year": "2 year Bachelor's degree",
        "three_year": "three year Bachelors degree",
        "four_year": "four years Bachelors degree",
        "masters": "Master's degree",
        "toefl": "minimum of 400",
    }
    # The source page's FAQ wording can vary in whitespace and apostrophes;
    # verify the principal eligibility content before using the structured set.
    if fields_present["overview"].casefold() not in page_text.casefold():
        return []
    return criteria


def _recurring_application_window_status(
    body_text: str,
    *,
    today: date | None = None,
) -> str | None:
    """Classify explicit recurring application windows without inventing a deadline year."""
    today = today or datetime.now(timezone.utc).date()
    if not RECURRING_WINDOW_CUE.search(body_text):
        return None

    month = RECURRING_MONTH_PATTERN
    ranges: list[tuple[int, int, int, int]] = []
    patterns = (
        re.compile(
            rf"(?i)\bfrom\s+(?P<start_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"(?:of\s+)?(?P<start_month>{month})\s+"
            rf"(?:till|to|through|until|[-–—])\s+"
            rf"(?P<end_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"(?:of\s+)?(?P<end_month>{month})\b"
        ),
        re.compile(
            rf"(?i)\bfrom\s+(?P<start_day>\d{{1,2}})(?:st|nd|rd|th)?\s*"
            rf"[-–—]\s*(?P<end_day>\d{{1,2}})(?:st|nd|rd|th)?\s+"
            rf"(?P<end_month>{month})\b"
        ),
    )
    for index, pattern in enumerate(patterns):
        for match in pattern.finditer(body_text):
            start_month_name = (
                match.group("start_month")
                if index == 0
                else match.group("end_month")
            )
            end_month_name = match.group("end_month")
            start_month = MONTH_NUMBER[start_month_name.casefold()]
            end_month = MONTH_NUMBER[end_month_name.casefold()]
            start_day = int(match.group("start_day"))
            end_day = int(match.group("end_day"))
            try:
                # Validate each month/day pair without attaching a calendar year.
                date(2000, start_month, start_day)
                date(2000, end_month, end_day)
            except ValueError:
                continue
            ranges.append((start_month, start_day, end_month, end_day))

    if not ranges:
        return None

    next_starts: list[date] = []
    for start_month, start_day, end_month, end_day in ranges:
        try:
            start_this_year = date(today.year, start_month, start_day)
            end_this_year = date(today.year, end_month, end_day)
        except ValueError:
            continue

        if end_this_year < start_this_year:
            # Support a published window that crosses New Year.
            try:
                end_this_year = date(today.year + 1, end_month, end_day)
            except ValueError:
                continue

        if start_this_year <= today <= end_this_year:
            return "open"

        if today < start_this_year:
            next_starts.append(start_this_year)
        else:
            try:
                next_starts.append(date(today.year + 1, start_month, start_day))
            except ValueError:
                continue

    return "upcoming" if next_starts else None


def _classify_application_status(
    body_text: str,
    deadline_date: str | None,
    source_status: str | None = None,
    *,
    today: date | None = None,
) -> str:
    """Classify availability against one explicit UTC date, preserving deadline-day access."""
    today = today or datetime.now(timezone.utc).date()
    normalized = ""
    if source_status:
        normalized = _clean(source_status).casefold().replace("-", " ").replace("_", " ")

    # Definitive terminal states take precedence over all inferred date/status
    # signals. An explicit "open" flag is not enough to override an expired
    # closing date: providers sometimes leave stale status labels on old rounds.
    if normalized == "discontinued" or DISCONTINUED_PATTERN.search(body_text):
        return "discontinued"
    if normalized == "shortlisted only" or SHORTLISTED_PATTERN.search(body_text):
        return "shortlisted_only"

    # A published recurring schedule or a dated next call describes the next
    # opportunity, so it takes precedence over a stale "closed" flag from the
    # previous round. It still does not turn an opening date into a deadline.
    recurring_status = _recurring_application_window_status(body_text, today=today)
    next_call_open_date = _next_application_call_open_date(body_text, today=today)
    if next_call_open_date:
        opening_value = datetime.strptime(next_call_open_date, "%Y-%m-%d").date()
        if today < opening_value:
            return "upcoming"
    if recurring_status:
        return recurring_status

    if deadline_date:
        try:
            deadline_value = datetime.strptime(deadline_date, "%Y-%m-%d").date()
            if (
                deadline_value < today
                and deadline_date != next_call_open_date
                and recurring_status is None
            ):
                return "closed"
        except ValueError:
            # An unreadable date must not be used to infer either open or closed.
            pass

    # An explicit dated application window takes precedence over a stale
    # closed flag and generic open wording. This lets the current next round
    # replace yesterday's closure label while retaining deadline-day access.
    window_start = _application_window_start_date(body_text, today=today)
    if window_start and deadline_date:
        try:
            start_value = datetime.strptime(window_start, "%Y-%m-%d").date()
            end_value = datetime.strptime(deadline_date, "%Y-%m-%d").date()
        except ValueError:
            start_value = end_value = None
        if start_value is not None and end_value is not None:
            if today < start_value:
                return "upcoming"
            if start_value <= today <= end_value:
                return "open"

    # Without a newer published window, an explicit provider closure remains
    # authoritative; expired closing dates are checked above.
    if normalized == "closed" or CLOSED_PATTERN.search(body_text):
        return "closed"

    # A generic rolling/annual statement must not revive an explicitly expired
    # application cycle on a page that still contains a stale deadline.
    if ROLLING_PATTERN.search(body_text):
        return "open"

    explicit_statuses = {
        "open": "open",
        "currently open": "open",
        "accepting applications": "open",
        "upcoming": "upcoming",
        "not yet open": "upcoming",
    }
    if normalized in explicit_statuses:
        return explicit_statuses[normalized]
    if OPEN_PATTERN.search(body_text):
        return "open"
    if UPCOMING_PATTERN.search(body_text):
        return "upcoming"
    return "unknown"


def _next_application_call_open_date(body_text: str, *, today: date | None = None) -> str | None:
    """Extract the opening date, not the closing date, from a published next-call window."""
    today = today or datetime.now(timezone.utc).date()
    match = NEXT_CALL_OPEN_PATTERN.search(body_text)
    if not match:
        return None
    date_text = body_text[match.end():match.end() + 120]
    date_matches = sorted(
        [
            *DATE_PATTERN.finditer(date_text),
            *GERMAN_DATE_PATTERN.finditer(date_text),
            *GERMAN_NUMERIC_DATE_PATTERN.finditer(date_text),
            *ISO_DATE_PATTERN.finditer(date_text),
        ],
        key=lambda item: item.start(),
    )
    if not date_matches:
        return None
    # Parse only the first date after "next call/window opens". Passing the
    # whole sentence to the deadline parser can select the later closing date.
    opening_date = _parse_deadline_date(date_matches[0].group(0).strip(), today=today)
    if not opening_date:
        return None
    try:
        datetime.strptime(opening_date, "%Y-%m-%d")
    except ValueError:
        return None
    return opening_date


def _application_window_start_date(body_text: str, *, today: date | None = None) -> str | None:
    """Return the first explicit start date from a dated application window."""
    today = today or datetime.now(timezone.utc).date()
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", body_text):
        if not re.search(
            r"(?i)\b(?:application|applications|application period|application window|"
            r"bewerbungszeitraum|bewerbungsfrist|bewerbungsphase|bewerbung)\b",
            sentence,
        ):
            continue
        if not re.search(
            r"(?i)\b(?:open|opens?|period|window|from|between|until|through|"
            r"vom|bis|ab dem|zeitraum|frist|closes?)\b",
            sentence,
        ):
            continue
        date_matches = sorted(
            [
                *DATE_PATTERN.finditer(sentence),
                *GERMAN_DATE_PATTERN.finditer(sentence),
                *GERMAN_NUMERIC_DATE_PATTERN.finditer(sentence),
                *ISO_DATE_PATTERN.finditer(sentence),
            ],
            key=lambda item: item.start(),
        )
        if len(date_matches) < 2:
            continue
        connector = sentence[date_matches[0].end():date_matches[1].start()]
        if not re.search(r"(?i)(?:[-–—]|\bto\b|\buntil\b|\bthrough\b|\bbis\b|\band\b|\bund\b)", connector):
            continue
        start_value = _parse_deadline_date(date_matches[0].group(0).strip(), today=today)
        if start_value:
            return start_value
    return None


def _classify_applicant_category(body_text: str) -> str:
    """Classify the primary audience using explicit programme or eligibility wording."""
    text = _clean(body_text).casefold()
    if re.search(
        r"\b(?:universit(?:y|ies)|institutions?|organisations?|organizations?)\s+(?:may|can)\s+apply\b",
        text,
    ):
        return "institution"

    # A passing mention of faculty in a reference-letter or partner section
    # is not enough to classify the intended applicant. Require audience or
    # programme wording; this takes precedence over degree words in faculty
    # training programme titles.
    faculty_audience = re.search(
        r"\b(?:for|to|among)\s+(?:university\s+)?(?:faculty members?|professors?|academic staff)\b|"
        r"\b(?:faculty members?|professors?|academic staff)\s+(?:may|can|are eligible to)\s+apply\b|"
        r"\b(?:faculty training|faculty development|university faculty programme|university faculty program)\b",
        text,
    )
    if faculty_audience:
        return "faculty"

    # Apprentices and vocational trainees are a distinct applicant group; do
    # not collapse them into university students or working professionals.
    apprentice_audience = re.search(
        r"\b(?:scholarship|stipendium|grant|funding|support|programme|program)\s+for\s+"
        r"(?:apprentices?|trainees?|people in vocational training)\b|"
        r"\b(?:apprentices?|trainees?)\s+(?:may|can|are eligible to)\s+apply\b|"
        r"\b(?:ausbildungsstipendium|stipendium für auszubildende|förderung für auszubildende|"
        r"für auszubildende|auszubildende können sich bewerben)\b",
        text,
    )
    if apprentice_audience:
        return "apprentice"

    # Page titles and extracted eligibility criteria help when a provider uses
    # no literal "students may apply" sentence. Doctoral/PhD candidates remain
    # in the student group for the broad applicant-group label.
    student_audience = re.search(
        r"\b(?:scholarship|stipendium|grant|fellowship|funding|support|award|"
        r"programme|program|bursary|bursaries)\s+for\s+"
        r"(?:(?:international|prospective|currently enrolled|undergraduate|graduate|"
        r"postgraduate|doctoral|ph\.?d\.?|master'?s|bachelor'?s|university|college)\s+)*students?\b|"
        r"\b(?:for|to|aimed at|intended for|available to|targeted at)\s+"
        r"(?:(?:international|prospective|currently enrolled|undergraduate|graduate|"
        r"postgraduate|doctoral|ph\.?d\.?|master'?s|bachelor'?s|university|college)\s+)*students?\b|"
        r"\bstudents?\b[^.;!?]{0,120}\b(?:may|can|are eligible to|are entitled to)\s+apply\b|"
        r"\bmaster'?s\b|\bphd\b|"
        r"\b(?:undergraduate|graduate|doctoral|ph\.?d\.?|master'?s|bachelor'?s)\s+"
        r"(?:students?|candidates?|applicants?)\b|"
        r"\b(?:ph\.?d\.?|doctoral)\s+(?:candidates?|applicants?)\b|"
        r"\b(?:studierende|studierenden|student(?:innen|en))\b",
        text,
    )
    if student_audience:
        return "student"

    if re.search(r"\b(recent graduates?|alumni|postgraduate applicants?)\b", text):
        return "graduate"

    researcher_audience = re.search(
        r"\b(?:for|to|aimed at|intended for|available to)\s+"
        r"(?:(?:early[- ]career|experienced|senior|postdoctoral|post[- ]doctoral)\s+)*researchers?\b|"
        r"\b(?:postdoctoral|post[- ]doctoral)\s+researchers?\b|"
        r"\bresearchers?\s+(?:may|can|are eligible to)\s+apply\b|"
        r"\b(?:fellowship|funding|programme|program)\s+for\s+scientists?\b",
        text,
    )
    if researcher_audience:
        return "researcher"

    if re.search(
        r"\b(mid[- ]career professionals?|young professionals?|senior professionals?|"
        r"senior (?:U\.S\. )?scholars?|scholars? and professionals?|"
        r"working professionals?|employed professionals?|professionals with|"
        r"teachers?|administrators?|government officials?|Pakistani officials?)\b",
        text,
    ):
        return "professional"
    return "unknown"


_STRUCTURED_DEADLINE_KEYS = frozenset({
    "validthrough", "applicationdeadline", "application_deadline",
    "applicationclosedate", "application_close_date", "applicationenddate",
    "application_end_date", "closingdate", "closing_date",
})
_STRUCTURED_START_KEYS = frozenset({
    "applicationstartdate", "application_start_date", "applicationopendate",
    "application_open_date", "applicationwindowstart", "application_window_start",
})


def _structured_date(value) -> str | None:
    """Normalize an explicit schema date while preserving the provider's exact day."""
    if isinstance(value, dict):
        value = value.get("@value") or value.get("value")
    if not isinstance(value, str):
        return None
    cleaned = _clean(value)
    if not cleaned:
        return None
    iso_match = ISO_DATE_PATTERN.search(cleaned)
    if iso_match:
        try:
            return date.fromisoformat(iso_match.group(0)).isoformat()
        except ValueError:
            pass
    parsed = _parse_deadline_date(cleaned, today=date(1900, 1, 1))
    if parsed:
        return parsed
    if (
        DATE_PATTERN.search(cleaned)
        or GERMAN_DATE_PATTERN.search(cleaned)
        or GERMAN_NUMERIC_DATE_PATTERN.search(cleaned)
    ):
        return cleaned
    return None


def _extract_structured_deadlines(soup: BeautifulSoup) -> list[str]:
    """Read explicit closing dates and application windows from schema metadata."""
    found: list[str] = []

    def add_value(value) -> None:
        normalized = _structured_date(value)
        if normalized and normalized not in found:
            found.append(normalized)

    for tag in soup.find_all("meta"):
        key = (
            tag.get("itemprop") or tag.get("property") or tag.get("name") or ""
        ).strip().casefold()
        if key in _STRUCTURED_DEADLINE_KEYS or key in _STRUCTURED_START_KEYS:
            add_value(tag.get("content") or tag.get("datetime") or "")

    # Schema.org microdata can also use <time itemprop="validThrough">.
    for tag in soup.find_all(attrs={"itemprop": True}):
        if tag.name == "meta":
            continue
        key = str(tag.get("itemprop") or "").strip().casefold()
        if key in _STRUCTURED_DEADLINE_KEYS or key in _STRUCTURED_START_KEYS:
            add_value(
                tag.get("content")
                or tag.get("datetime")
                or tag.get_text(" ", strip=True)
            )

    def walk(node) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        start_value = None
        end_value = None
        for key, value in node.items():
            normalized_key = str(key).rsplit("/", 1)[-1].lstrip("@").casefold()
            if normalized_key in _STRUCTURED_START_KEYS:
                start_value = _structured_date(value) or start_value
            elif normalized_key in _STRUCTURED_DEADLINE_KEYS:
                end_value = _structured_date(value) or end_value
            elif isinstance(value, (dict, list)):
                walk(value)
        if start_value and end_value:
            window = f"Application period: {start_value} to {end_value}"
            if window not in found:
                found.append(window)
        elif end_value:
            add_value(end_value)

    for script in soup.find_all("script"):
        script_type = str(script.get("type") or "").casefold()
        if "ld+json" not in script_type:
            continue
        raw = script.string or script.get_text() or ""
        raw = raw.strip()
        if raw.startswith("<!--"):
            raw = raw[4:].lstrip()
        if raw.endswith("-->"):
            raw = raw[:-3].rstrip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[9:-3].strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            continue
        walk(payload)
    return found


def parse_scholarship_page(html: str, page_url: str, candidate_title: str | None = None) -> ExtractedPage | None:
    soup = BeautifulSoup(html, "html.parser")
    structured_deadlines = _extract_structured_deadlines(soup)
    content_root = _remove_site_chrome(soup, page_url)
    deadline_root = _deadline_content_root(soup, content_root, page_url)
    deadline_body_text = _clean(deadline_root.get_text(" ", strip=True))

    h1 = content_root.find("h1")
    page_title = _clean_title_text(h1.get_text(" ", strip=True)) if h1 else ""
    if not page_title or _is_generic_title(page_title):
        title_tag = soup.find("title")
        tag_title = _clean_title_text(title_tag.get_text(" ", strip=True)) if title_tag else ""
        if tag_title and not _is_generic_title(tag_title):
            page_title = tag_title
    candidate_title = _clean_title_text(candidate_title or "")
    title = candidate_title if candidate_title and _is_generic_title(page_title) else (page_title or candidate_title)
    if not title or _is_generic_title(title):
        return None

    body_text = _clean(content_root.get_text(" ", strip=True))
    fields: dict[str, str] = {}
    evidence: list[tuple[str, str]] = []
    for field_name, labels in FIELD_LABELS.items():
        field_root = deadline_root if field_name == "deadline_text" else content_root
        value = _find_labeled_text(field_root, labels, field_name)
        if value:
            fields[field_name] = value[:1200]
            evidence.append((field_name, value[:1200]))

    # Preserve a date stated in natural language, e.g. "The application deadline is
    # November 30th, 2026." This wording is common on university pages and is
    # not always exposed as a colon-delimited field.
    # Preserve all separately published, labelled application windows. Many
    # university pages omit the year from recurring semester dates; retain the
    # provider wording instead of inventing a year or inferring open/closed status.
    labelled_deadlines = []
    for node in deadline_root.find_all(["p", "li", "td", "dd"]):
        value = _clean(node.get_text(" ", strip=True))
        match = re.match(r"(?i)^(?:application )?deadline\s*[:–—-]\s*(.+)$", value)
        if match and (
            UNYEARRED_DATE_PATTERN.search(match.group(1))
            or DATE_PATTERN.search(match.group(1))
            or GERMAN_DATE_PATTERN.search(match.group(1))
            or GERMAN_NUMERIC_DATE_PATTERN.search(match.group(1))
            or GERMAN_NUMERIC_DATE_RANGE_PATTERN.search(match.group(1))
        ):
            labelled_deadlines.append(_clean(match.group(1)))
    if labelled_deadlines:
        fields["deadline_text"] = " / ".join(dict.fromkeys(labelled_deadlines))[:1200]
        evidence.append(("deadline_text", fields["deadline_text"]))

    if "deadline_text" not in fields:
        deadline_marker = re.search(r"(?i)\bapplication deadline\b", deadline_body_text)
        date_match = DATE_PATTERN.search(deadline_body_text, deadline_marker.end()) if deadline_marker else None
        if date_match:
            fields["deadline_text"] = date_match.group(0)
            evidence.append(("deadline_text", fields["deadline_text"]))

    # Some official providers publish several application windows beneath a
    # dedicated deadlines heading instead of a labelled field.
    if "deadline_text" not in fields:
        deadline_section = _find_heading_section(
            deadline_root,
            ("Application Deadlines", "Our Next Application Deadlines", "Deadlines", "Application", "How to Apply", "Bewerbungsfristen", "Bewerbungsfrist", "Bewerbungsschluss", "Bewerbungszeitraum", "Einsendeschluss"),
        )
        if deadline_section and (DATE_PATTERN.search(deadline_section) or GERMAN_DATE_PATTERN.search(deadline_section) or GERMAN_NUMERIC_DATE_PATTERN.search(deadline_section) or GERMAN_NUMERIC_DATE_RANGE_PATTERN.search(deadline_section)):
            fields["deadline_text"] = deadline_section[:1200]
            evidence.append(("deadline_text", fields["deadline_text"]))

    # German providers often publish application windows as dated list items
    # without a separate heading or an English "deadline" label.
    if "deadline_text" not in fields:
        application_windows = []
        for node in deadline_root.find_all(["p", "li", "td", "dd"]):
            value = _clean(node.get_text(" ", strip=True))
            has_date = DATE_PATTERN.search(value) or UNYEARRED_DATE_PATTERN.search(value) or GERMAN_DATE_PATTERN.search(value) or GERMAN_NUMERIC_DATE_PATTERN.search(value) or GERMAN_NUMERIC_DATE_RANGE_PATTERN.search(value)
            has_window_marker = re.search(
                r"(?i)\b(?:bis(?:\s+(?:zum|einschließlich(?:\s+zum)?))?|ab dem|vom|zwischen dem|until|application (?:period|window|deadline)|"
                r"bewerbungs(?:frist|schluss|zeitraum|portal)|einsendeschluss|bewerbung bis|frist für die bewerbung|closing date|applications? close|"
                r"applications?\s+(?:for\s+[^.]{0,80}\s+)?(?:are\s+|is\s+)?(?:now\s+)?open\s+(?:from|on|until|through))\b",
                value,
            )
            if has_date and has_window_marker:
                application_windows.append(value)
        if application_windows:
            fields["deadline_text"] = " / ".join(application_windows)[:1200]
            evidence.append(("deadline_text", fields["deadline_text"]))

    if structured_deadlines:
        structured_value = " / ".join(structured_deadlines)[:1200]
        if "deadline_text" not in fields:
            fields["deadline_text"] = structured_value
            evidence.append(("deadline_text", fields["deadline_text"]))
            evidence.append((
                "deadline_metadata",
                "Deadline details read from schema.org JSON-LD or page metadata.",
            ))
        elif _parse_deadline_date(fields.get("deadline_text")) is None:
            fields["deadline_text"] = (fields["deadline_text"] + " / " + structured_value)[:1200]
            evidence = [item for item in evidence if item[0] != "deadline_text"]
            evidence.append(("deadline_text", fields["deadline_text"]))
            evidence.append((
                "deadline_metadata",
                "Deadline details read from schema.org JSON-LD or page metadata.",
            ))

    if not _is_opportunity(candidate_title or title, page_title or title, page_url, body_text):
        return None

    # Official programme pages often use section headings and bullet lists
    # instead of inline "Eligibility: ..." labels.
    section_specs = {
        "eligibility": (
            "Eligibility Criteria", "Eligibility", "Who can apply", "Eligible applicants",
            "Technical Eligibility Requirements", "Wer kann sich bewerben",
            "Voraussetzungen", "Fördervoraussetzungen", "Bewerbungsvoraussetzungen",
            "Vorausgesetzt werden", "Was bringst du mit?",
            "Requirements for the application for a scholarship",
            "Requirements for the application for doctoral scholarship support",
        ),
        "ineligibility": (
            "Ineligibility", "Who cannot apply", "Who is not eligible",
            "Unfortunately, we cannot support the following",
            "Unfortunately, we cannot fund the following",
        ),
        "study_level": ("Degree Level", "Study Level", "Level of Study", "Eligible Degree Levels"),
        "nationality": ("Nationality Requirements", "Citizenship Requirements", "Eligible Nationalities", "Eligible Countries"),
        "academic_requirements": ("Academic Requirements", "Academic Eligibility", "Minimum Academic Requirements", "Minimum Grades", "Minimum GPA"),
        "age_limit": ("Age Limit", "Age Requirements", "Age Eligibility"),
        "required_documents": ("Required Documents", "Documents Required", "Supporting Documents"),
        "language_requirements": ("Language Requirements", "Language Proficiency", "English Language Requirements"),
        "work_experience": ("Work Experience", "Professional Experience", "Relevant Experience"),
    }
    if "irgac" in page_url.casefold() or "irgac" in title.casefold():
        section_specs["eligibility"] = (*section_specs["eligibility"], "Requirements")

    for field_name, headings in section_specs.items():
        section = _find_heading_section(content_root, headings)
        if not section:
            continue
        existing = fields.get(field_name)
        if existing and existing in section:
            merged = section
        elif existing and section in existing:
            merged = existing
        elif existing:
            merged = f"{existing} {section}"
        else:
            merged = section
        if merged != existing:
            fields[field_name] = merged[:4000]
            evidence.append((field_name, fields[field_name]))

    # Some German providers introduce exclusions with a standalone label
    # rather than an HTML heading. Preserve the following list as exclusions.
    for marker in content_root.find_all(["p", "h2", "h3", "h4", "h5"]):
        marker_text = _clean(marker.get_text(" ", strip=True)).rstrip(":?! .").casefold()
        if marker_text != "nicht förderfähig":
            continue
        excluded_items = []
        for node in marker.find_all_next(["h1", "h2", "h3", "h4", "h5", "li"]):
            if node.name in {"h1", "h2", "h3", "h4", "h5"}:
                break
            item_text = _clean(node.get_text(" ", strip=True))
            if item_text and item_text not in excluded_items:
                excluded_items.append(item_text)
        if excluded_items:
            fields["ineligibility"] = "\n".join(excluded_items)[:4000]
            evidence.append(("ineligibility", fields["ineligibility"]))
        break

    # Some official pages place exclusion rules inside a broader technical
    # eligibility section. Split at the explicit exclusion-introduction sentence.
    embedded_ineligibility_context = (
        _has_explicit_not_supported_heading(content_root)
        or "nicht förderfähig" in body_text.casefold()
    )
    eligibility_section = fields.get("eligibility")
    if eligibility_section:
        statements = _split_criteria_statements(eligibility_section)
        marker_index = next(
            (
                index for index, statement in enumerate(statements)
                if re.search(
                    r"(?i)^(?:individuals in the following circumstances are not eligible|nicht förderfähig)",
                    statement,
                )
            ),
            None,
        )
        if marker_index is not None:
            eligible_statements = statements[:marker_index]
            excluded_statements = statements[marker_index + 1:]
            fields["eligibility"] = "\n".join(eligible_statements)
            if excluded_statements:
                fields["ineligibility"] = "\n".join(excluded_statements)
                evidence.append(("ineligibility", fields["ineligibility"]))
                embedded_ineligibility_context = True

    # Provider and destination can be extracted from explicit programme prose.
    if "provider_name" not in fields:
        provider_statement = _find_provider_statement(content_root)
        if provider_statement:
            fields["provider_name"] = provider_statement
            evidence.append(("provider_name", provider_statement))
    if "study_destination" not in fields:
        destination = _find_study_destination(content_root)
        if destination:
            fields["study_destination"] = destination
            evidence.append(("study_destination", destination))

    # Application links must be explicit links on the official opportunity page.
    application_url = _find_application_url(content_root, page_url)
    if application_url:
        fields["application_url"] = application_url
        evidence.append(("application_url", application_url))

    # Funding is often described in a normal paragraph rather than a labelled row.
    if "funding_summary" not in fields:
        funding = _find_funding_statement(content_root)
        if funding:
            fields["funding_summary"] = funding
            evidence.append(("funding_summary", funding))

    # Avoid site-wide meta descriptions and boilerplate organization copy.
    description = None
    for paragraph in content_root.find_all("p"):
        candidate = _clean(paragraph.get_text(" ", strip=True))
        lowered = candidate.lower()
        if len(candidate) < 50:
            continue
        if "provides opportunities and scholarships" in lowered or "welcome to" in lowered:
            continue
        if any(term in lowered for term in (
            "scholarship", "fellowship", "grant", "programme", "program",
            "stipendium", "förderung", "studierende", "promovierende",
        )):
            description = candidate[:1200]
            break

    # A deadline by itself is not enough to establish a meaningful opportunity.
    if not any(name != "deadline_text" for name in fields) and not description:
        return None
    if not any(name != "deadline_text" for name in fields) and len(description or "") < 100:
        return None

    # Do not mistake the website operator (og:site_name) for the scholarship
    # provider. Populate this only from an explicit provider label on the page.
    provider = fields.get("provider_name")

    criteria: list[tuple[str, str, str]] = []
    for field_name in (
        "eligibility", "ineligibility", "study_level", "nationality",
        "academic_requirements", "age_limit", "required_documents",
        "language_requirements", "work_experience",
    ):
        if field_name in fields:
            # Keep distinct statements separate so one optional sentence cannot
            # downgrade a mandatory requirement elsewhere in the same section.
            statements = _split_criteria_statements(fields[field_name])
            for statement in statements:
                statement = _clean(statement)
                if not statement or not _is_applicant_eligibility_statement(statement):
                    continue
                if re.search(
                    r"(?i)^(?:all program activities will be in english|"
                    r"no translation services will be provided)",
                    statement,
                ):
                    continue
                if re.search(
                    r"(?i)^be a pakistani citizen \(dual citizens are eligible$",
                    statement,
                ):
                    # The page already states the Pakistani passport/citizenship
                    # qualification separately. Preserve only the additional
                    # dual-citizenship clarification to avoid a duplicate rule.
                    statement = (
                        "Dual citizenship is generally permitted, subject to "
                        "the source's stated exclusions."
                    )
                # These CCAP sentences explain programme delivery, not applicant
                # eligibility. Language proficiency itself remains a criterion.
                if re.search(
                    r"(?i)^(?:all program activities will be in english|"
                    r"no translation services will be provided)",
                    statement,
                ):
                    continue
                # Broad ineligibility sections can contain history and selection copy.
                # Only bypass this filter under an explicit "cannot support" heading.
                # Preserve literal regex word boundaries so explicit exclusions
                # remain detectable in the merged pull-request build.
                if field_name == "ineligibility" and not embedded_ineligibility_context and not re.search(
                    r"\b(ineligible|not eligible|not be accepted|will not be accepted|"
                    r"cannot apply|cannot be nominated|not eligible to|are excluded|"
                    r"dual .{0,30}national(?:ity|s)?|employees? of|contractors? of|"
                    r"alumni of|already availed|already studying|applied for immigration|"
                    r"attended graduate school|long[- ]term .{0,20}experience)\b",
                    statement,
                    re.I,
                ):
                    continue
                exception_match = re.search(
                    r"(?i)\b(?:with the exception of|except for|except|excluding)\b\s+(.+)$",
                    statement,
                ) if field_name == "eligibility" else None
                if exception_match:
                    eligible_part = statement[:exception_match.start()].rstrip(" ,;:")
                    excluded_part = exception_match.group(1).strip(" )(.")
                    if re.search(r"(?i)dual citizens are eligible", eligible_part):
                        eligible_part = re.sub(
                            r"(?i)\s*\(?dual citizens are eligible\)?\s*",
                            " ",
                            eligible_part,
                        ).strip(" ,;:")
                        if eligible_part:
                            criteria.append(("eligibility", "Eligibility", eligible_part))
                        criteria.append((
                            "eligibility", "Eligibility",
                            "Dual citizenship is generally permitted, subject to the source's stated exclusions.",
                        ))
                    elif eligible_part:
                        criteria.append(("eligibility", "Eligibility", eligible_part))
                    if excluded_part:
                        criteria.append((
                            "ineligibility",
                            "Ineligibility",
                            f"{excluded_part} (excluded by the source's stated exception)",
                        ))
                else:
                    criterion_kind, criterion_label = (
                        _classify_eligibility_statement(statement) if field_name == "eligibility"
                        else (field_name, field_name.replace("_", " ").title())
                    )
                    criteria.append((criterion_kind, criterion_label, statement))

    if description:
        evidence.append(("description", description))
        # Descriptive copy is used only when it contains explicit eligibility
        # language and a clearly identified applicant or host actor.
        criteria.extend(_extract_description_criteria(description))

    # Fallback for official pages that publish eligibility as ordinary prose
    # or list items without an explicit Eligibility heading or field label.
    fallback_criteria = _extract_unlabelled_criteria(content_root)
    existing_text = {item[2].casefold() for item in criteria}
    for item in fallback_criteria:
        if item[2].casefold() not in existing_text:
            criteria.append(item)
            existing_text.add(item[2].casefold())

    if urlparse(page_url).path.casefold().endswith("/ccip.cfm"):
        ccip_criteria = _extract_ccip_criteria(content_root)
        if ccip_criteria:
            criteria = [item for item in criteria if item[0] == "institution_eligibility"]
            criteria.extend(ccip_criteria)
            evidence.append((
                "eligibility",
                "CCIP eligibility overview and FAQ answers captured from the official programme page.",
            ))

    if urlparse(page_url).path.casefold().endswith("/ccap.cfm"):
        # The official CCAP page repeats the Pakistani citizenship condition
        # in its dual-citizenship bullet. Keep the passport qualification and
        # the dual-citizenship clarification, but avoid a duplicate citizen rule.
        criteria = [
            item for item in criteria
            if not _clean(item[2]).casefold().startswith("be a pakistani citizen")
        ]
        # The broad dual-citizenship exclusion already covers an applicant
        # whose spouse is a U.S. citizen or permanent resident. Retain that
        # broader source rule rather than storing the spouse-only duplicate.
        has_broader_family_exclusion = any(
            item[0] == "ineligibility"
            and "dual u.s." in item[2].casefold()
            and "spouse" in item[2].casefold()
            for item in criteria
        )
        if has_broader_family_exclusion:
            criteria = [
                item for item in criteria
                if not (
                    item[0] == "ineligibility"
                    and re.search(
                        r"(?i)^individuals who are married to a u\.s\. citizen\b",
                        _clean(item[2]),
                    )
                )
            ]

        # These are alternative qualification routes, not cumulative rules.
        government_route = next((
            item for item in criteria
            if item[0] == "eligibility"
            and "full-time government official" in item[2].casefold()
            and "10 years" in item[2].casefold()
        ), None)
        administrator_route = next((
            item for item in criteria
            if item[0] == "eligibility"
            and "full-time education administrator" in item[2].casefold()
            and "5 years" in item[2].casefold()
        ), None)
        if government_route and administrator_route:
            combined_route = (
                "Applicants must qualify through either of these routes: "
                "(1) be a full-time government official or educational association "
                "professional with at least 10 years of experience overseeing technical "
                "or vocational institutions of higher education in Pakistan; OR "
                "(2) be a full-time education administrator with at least 5 years of "
                "experience as an administrator within technical or vocational "
                "institutions in Pakistan."
            )
            first_index = criteria.index(government_route)
            criteria = [
                item for item in criteria
                if item is not government_route and item is not administrator_route
            ]
            criteria.insert(first_index, (
                "eligibility", "Alternative professional eligibility routes", combined_route
            ))

    # Normalize every final criterion after all special-case assembly so custom
    # CCAP/CCIP rules receive the same evidence-backed spacing repairs.
    criteria = [
        (kind, label, _clean(requirement))
        for kind, label, requirement in criteria
        if _clean(requirement)
    ]

    # Description is returned separately from fields, so normalize it explicitly too.
    description = _clean(description) if description else None

    deadline_date = _parse_deadline_date(fields.get("deadline_text"))
    status_text = body_text
    if fields.get("deadline_text") and fields["deadline_text"] not in status_text:
        status_text = status_text + "\n" + fields["deadline_text"]
    application_status = _classify_application_status(
        status_text, deadline_date, fields.get("application_status")
    )
    # Use programme identity and extracted eligibility, not unrelated page-wide text.
    category_criterion_types = {
        "eligibility", "target_audience", "study_level", "academic_requirements",
    }
    category_eligibility_text = " ".join(
        requirement
        for kind, _label, requirement in criteria
        if kind in category_criterion_types
    )
    applicant_category = _classify_applicant_category(
        " ".join((
            title, page_title, fields.get("eligibility", ""),
            category_eligibility_text, description or "",
        ))
    )
    return ExtractedPage(title[:300], description, provider, fields, criteria, evidence,
                         application_status, applicant_category)



VILLIGST_DOCTORAL_FAQ_URL = (
    "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students-faq/"
)


def _augment_villigst_doctoral_faq(
    parsed: ExtractedPage, html: str, faq_url: str = VILLIGST_DOCTORAL_FAQ_URL
) -> ExtractedPage:
    """Add doctoral FAQ clarifications to the existing award, retaining FAQ evidence."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), faq_url)
    page_text = _clean(root.get_text(" ", strip=True))

    def add(kind: str, label: str, statement: str) -> None:
        statement = _clean(statement)
        item = (kind, label, statement)
        if not statement or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = faq_url
        evidence_item = ("eligibility", statement)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = faq_url

    if re.search(r"(?i)must provide evidence of admission.{0,100}doctorate", page_text):
        add(
            "doctoral_admission",
            "Admission to doctoral studies",
            "Applicants must provide evidence of admission (authorisation) to do a doctorate.",
        )
    if re.search(r"(?i)do not have to be enrolled during the doctorate", page_text):
        add(
            "application_requirements",
            "Doctoral enrolment clarification",
            "Applicants do not have to be enrolled at the university during the doctorate.",
        )
    if re.search(r"(?i)working longer than one year at your project", page_text):
        add(
            "application_requirements",
            "Doctoral project started more than one year ago",
            "If you have worked on your doctoral project for longer than one year, you may still apply; explain separately why you are applying now.",
        )
    if re.search(r"(?i)older than 35.{0,100}can i apply", page_text):
        add(
            "age_limit",
            "Age exception",
            "Applicants older than 35 may apply; explain the reasons for pursuing a doctorate in your CV.",
        )
    if re.search(r"(?i)work is already in the final phase cannot be considered", page_text):
        add(
            "doctoral_project_stage",
            "Doctoral project stage",
            "Applicants whose doctoral project is already in its final phase cannot be considered.",
        )
    return parsed




GOETTINGEN_EMERGENCY_GRANT_URL = "https://www.uni-goettingen.de/en/516678.html"
GOETTINGEN_ACADEMIC_BURSARY_URL = "https://www.uni-goettingen.de/en/516679.html"
AVICENNA_INTERNATIONAL_PROGRAMME_URL = "https://www.avicenna-studienwerk.de/internationales-stipendienprogramm/"
VILLIGST_STUDENT_SCHOLARSHIP_URL = "https://www.evstudienwerk.de/english/scholarship-for-students/"
VILLIGST_DOCTORAL_SCHOLARSHIP_URL = "https://www.evstudienwerk.de/english/scholarship-for-doctoral-students/"


def _augment_goettingen_emergency_grant(
    parsed: ExtractedPage,
    html: str,
    source_url: str = GOETTINGEN_EMERGENCY_GRANT_URL,
) -> ExtractedPage:
    """Capture Göttingen's emergency grant without inventing an award amount or deadline."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Emergency Grants for Students in Financial Difficulty"
    parsed.provider_name = "University of Göttingen"

    if (
        "international students" in page_text
        and ("financial difficulty" in page_text or "financial difficulties" in page_text)
        and ("3rd semester" in page_text or "third semester" in page_text)
    ):
        _add_curated_criterion(
            parsed, "eligibility", "International student status and study stage",
            "The grant is for international students at the University of Göttingen who are normally at least in their third semester.",
            source_url,
        )
    if "financed most" in page_text and ("unexpected financial difficulty" in page_text or "unexpected financial difficulties" in page_text):
        _add_curated_criterion(
            parsed, "eligibility", "Financial circumstances",
            "Applicants must have financed most of their studies themselves and be experiencing unexpected financial difficulty while studying at Göttingen.",
            source_url,
        )
    if "maximum of six months" in page_text:
        _add_curated_field(
            parsed, "funding_summary",
            "Short-term partial financial support for up to six months. The university states that the support does not cover all living expenses; no fixed amount is published on this page.",
            source_url,
        )
    if "beihilfe@uni-goettingen.de" in page_text:
        _add_curated_criterion(
            parsed, "application_requirements", "Contact before applying",
            "Applicants should contact the University of Göttingen International Office for detailed information and advice before applying.",
            source_url,
        )
    parsed.application_status = _classify_application_status(
        page_text, _parse_deadline_date(parsed.fields.get("deadline_text")), parsed.fields.get("application_status")
    )
    _add_curated_field(parsed, "application_status", parsed.application_status, source_url)
    return parsed


def _augment_goettingen_academic_bursary(
    parsed: ExtractedPage,
    html: str,
    source_url: str = GOETTINGEN_ACADEMIC_BURSARY_URL,
) -> ExtractedPage:
    """Capture Göttingen's DAAD-funded completion bursary with its thesis-registration gate."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Academic Degree Bursaries for International Students"
    parsed.provider_name = "University of Göttingen"

    if "international students" in page_text and "partial scholarships" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "International student status",
            "The bursaries are partial scholarships for international students at the University of Göttingen.",
            source_url,
        )
    if "financed most" in page_text and ("about to complete" in page_text or "completing their studies" in page_text):
        _add_curated_criterion(
            parsed, "eligibility", "Study completion and self-financing",
            "Applicants must have financed most of their studies themselves and be approaching completion of their studies at the University of Göttingen.",
            source_url,
        )
    if "registered the written thesis" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Thesis registration",
            "Applicants must have registered the written thesis for their current course of study.",
            source_url,
        )
    if "maximum of six months" in page_text:
        _add_curated_field(
            parsed, "funding_summary",
            "Partial bursary support for a maximum of six months. The official page does not publish a fixed amount.",
            source_url,
        )
    if "beihilfe@uni-goettingen.de" in page_text:
        _add_curated_criterion(
            parsed, "application_requirements", "Contact for application advice",
            "Applicants should contact the University of Göttingen International Office for information and advice about the bursary.",
            source_url,
        )
    parsed.application_status = _classify_application_status(
        page_text, _parse_deadline_date(parsed.fields.get("deadline_text")), parsed.fields.get("application_status")
    )
    _add_curated_field(parsed, "application_status", parsed.application_status, source_url)
    return parsed


def _augment_avicenna_international_programme(
    parsed: ExtractedPage,
    html: str,
    source_url: str = AVICENNA_INTERNATIONAL_PROGRAMME_URL,
) -> ExtractedPage:
    """Extract the Avicenna ISP's international study routes, status and distinct funding rates."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Avicenna International Scholarship Programme"
    parsed.provider_name = "Avicenna Studienwerk"

    if "international muslim" in page_text and ("studierende" in page_text or "students" in page_text):
        _add_curated_criterion(
            parsed, "eligibility", "Intended applicant group",
            "The programme is intended for international Muslim students and doctoral candidates; the provider also names imams and religious personnel as target groups.",
            source_url,
        )
    if "überdurchschnittliches leistungspotential" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Academic potential",
            "Applicants must demonstrate above-average potential for study or research.",
            source_url,
        )
    if "soziales, kulturelles oder politisches engagement" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Social or civic engagement",
            "Applicants must demonstrate social, cultural or political engagement.",
            source_url,
        )
    if "masterstudium oder promotion" in page_text and "staatlich anerkannten hochschule" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Eligible study route",
            "Applicants must intend to pursue a master's degree or doctorate at a state-recognised higher-education institution in Germany.",
            source_url,
        )
    if "praktische ausbildung beim islamkolleg deutschland" in page_text:
        _add_curated_criterion(
            parsed, "application_requirements", "Theology applicants",
            "Applicants intending to pursue theology must complete practical training at Islamkolleg Deutschland.",
            source_url,
        )
    if "bildungsinländer" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Provider-defined Bildungsinländer category",
            "The provider states that applicants it classifies as Bildungsinländer:innen are not eligible. This is the provider's specific German administrative category and should not be inferred from nationality alone.",
            source_url,
        )
    if "bachelorstudium" in page_text and "nicht förderfähig" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Bachelor's study",
            "Bachelor's degree study is listed as ineligible for the International Scholarship Programme.",
            source_url,
        )
    if "teilzeit" in page_text and "nicht förderfähig" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Part-time study",
            "Part-time study is listed as ineligible for the International Scholarship Programme.",
            source_url,
        )
    if "staatsexamen" in page_text and "nicht förderfähig" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "State examination programmes",
            "State examination programmes (Staatsexamen) are listed as ineligible.",
            source_url,
        )
    if "doppelförderung" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Concurrent scholarship funding",
            "Double funding through another gifted-student scholarship foundation is excluded.",
            source_url,
        )
    if "zweiten masterstudium" in page_text or "zweite promotion" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Second degree route",
            "Funding for a second master's degree or a second doctorate is excluded.",
            source_url,
        )

    funding_markers = ("844 €", "1275 €", "1275€")
    if any(marker in page_text for marker in funding_markers) and "mobilitätspauschale" in page_text:
        _add_curated_field(
            parsed, "funding_summary",
            "Study route: €844 monthly stipend, plus a €100 monthly health-insurance subsidy and €100 monthly mobility allowance. Doctoral route: €1,275 monthly stipend, plus a €100 monthly health-insurance subsidy and €100 monthly mobility allowance. The page also lists conditional benefits: a €276 family supplement, a one-time €100/€50 start or book allowance, and a €2,050 doctoral printing-cost grant. These additional benefits are subject to the stated conditions and available funds.",
            source_url,
        )
    if "gesamte dauer des masterstudiums" in page_text and "36 monate" in page_text:
        _add_curated_criterion(
            parsed, "other_information", "Funding duration",
            "Master's funding is provided for the standard duration of the degree, with possible extension; doctoral funding is available for a maximum of 36 months.",
            source_url,
        )

    if "01.03." in page_text and "15.04.2026" in page_text:
        _add_curated_field(
            parsed, "deadline_text",
            "01 March–15 April 2026 for funding beginning 1 October 2026; this published application window has ended.",
            source_url,
        )
        _add_curated_field(parsed, "deadline_date", "2026-04-15", source_url)
    if (
        "eine bewerbung ist aktuell nicht möglich" in page_text
        or "bewerbungsportal ist momentan geschlossen" in page_text
        or "bewerbungsportal ist derzeit geschlossen" in page_text
    ):
        parsed.application_status = "closed"
        _add_curated_field(parsed, "application_status", "closed", source_url)
    if not parsed.fields.get("application_url"):
        application_link = root.find("a", href=re.compile(r"bewerbung\.avicenna-studienwerk\.de", re.I))
        if application_link:
            _add_curated_field(parsed, "application_url", str(application_link.get("href")), source_url)
    return parsed


def _augment_villigst_student_scholarship(
    parsed: ExtractedPage,
    html: str,
    source_url: str = VILLIGST_STUDENT_SCHOLARSHIP_URL,
) -> ExtractedPage:
    """Capture Villigst student rules while surfacing rather than resolving its funding discrepancy."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Evangelisches Studienwerk Scholarship for Students"
    parsed.provider_name = "Evangelisches Studienwerk"

    if "proven social commitment" in page_text and "suitability for the course of studies" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Social commitment and study suitability",
            "Applicants must demonstrate social commitment and suitability for their chosen course of study.",
            source_url,
        )
    if "membership in a protestant church" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Protestant church membership",
            "Membership in a Protestant church is a formal criterion, but the provider says exceptions are possible and non-members may apply for committee review.",
            source_url,
        )
    if "section 8 of the german federal training assistance act" in page_text or "section 8" in page_text and "bafög" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Citizenship category",
            "The provider accepts citizens of an EU member or accession country, or applicants with another citizenship that qualifies under Section 8 of the German Federal Training Assistance Act (BAföG). The provider also describes support for German citizens studying at universities elsewhere in Europe.",
            source_url,
        )
    if "good german language skills" in page_text and ("testdaf" in page_text or "dsh" in page_text):
        _add_curated_criterion(
            parsed, "language_requirements", "German language proficiency",
            "Applicants without German citizenship must demonstrate good German-language skills; the page names DSH and TestDaF.",
            source_url,
        )
    if "valid qualification for university studies" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "University entrance qualification",
            "Applicants must hold a valid qualification for university studies.",
            source_url,
        )
    if "3rd subject-related semester" in page_text or "third subject-related semester" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Study progress at application",
            "At the time of application, students must not have advanced beyond the third subject-related semester.",
            source_url,
        )
    if "double degree" in page_text and "first commenced" in page_text:
        _add_curated_criterion(
            parsed, "application_requirements", "Double-degree semester calculation",
            "For applicants pursuing a double degree, the semester count in the course first commenced is decisive.",
            source_url,
        )
    if "older than 45" in page_text and "special application" in page_text:
        _add_curated_criterion(
            parsed, "application_requirements", "Applicants older than 45",
            "Applicants older than 45 must submit a separate special application; the page does not describe this as an automatic exclusion.",
            source_url,
        )
    if "part-time studies" in page_text and ("cannot support" in page_text or "cannot be supported" in page_text):
        _add_curated_criterion(
            parsed, "ineligibility", "Part-time study",
            "Part-time study is not supported by this scholarship.",
            source_url,
        )
    if "exclusively apply for support for a masters course" in page_text or "exclusively apply for support for a master" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Master's-only or second-course applications",
            "The provider says applicants cannot apply exclusively for support for a master's course or a second course of study.",
            source_url,
        )

    if "855 euros" in page_text and "992 euros" in page_text:
        _add_curated_field(
            parsed, "funding_summary",
            "The official page contains conflicting figures: its overview says up to €855 per month plus €300 for study costs, while a later section says up to €992 per month plus a study-cost allowance. The page does not reconcile the amounts; applicants should confirm the current rate with the provider before relying on either figure.",
            source_url,
        )
    if "15th january" in page_text and "15th july" in page_text:
        _add_curated_field(
            parsed, "deadline_text",
            "Recurring annual deadlines: 15 January for acceptance for the winter semester and 15 July for acceptance for the summer semester. These are recurring provider deadlines; no calendar year is stated on the page.",
            source_url,
        )
    if not parsed.fields.get("application_url"):
        application_url = _find_application_url(root, source_url)
        if application_url:
            _add_curated_field(parsed, "application_url", application_url, source_url)
    parsed.application_status = _classify_application_status(
        page_text, _parse_deadline_date(parsed.fields.get("deadline_text")), parsed.fields.get("application_status")
    )
    _add_curated_field(parsed, "application_status", parsed.application_status, source_url)
    return parsed


def _augment_villigst_doctoral_scholarship(
    parsed: ExtractedPage,
    html: str,
    source_url: str = VILLIGST_DOCTORAL_SCHOLARSHIP_URL,
) -> ExtractedPage:
    """Capture Villigst doctoral requirements, current funding and recurring deadlines."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Evangelisches Studienwerk Doctoral Scholarship"
    parsed.provider_name = "Evangelisches Studienwerk"

    if "membership of a protestant church" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Protestant church membership",
            "Membership of a Protestant church is a formal criterion; the provider's doctoral FAQ describes justified exceptions.",
            source_url,
        )
    if "above-average study and examination performance" in page_text:
        _add_curated_criterion(
            parsed, "academic_requirements", "Academic performance",
            "Applicants must have above-average study and examination performance; the page gives final grades of at least 'good' (or 'fully satisfactory' in law) as its stated standard.",
            source_url,
        )
    if "degree giving entitlement to a doctorate" in page_text:
        _add_curated_criterion(
            parsed, "eligibility", "Doctoral qualification",
            "Applicants must hold a degree that gives entitlement to pursue a doctorate.",
            source_url,
        )
    if "admission to the doctorate by the university" in page_text:
        _add_curated_criterion(
            parsed, "doctoral_admission", "Admission to doctoral studies",
            "Applicants must have admission to the doctorate from the university.",
            source_url,
        )
    if "foreign degree" in page_text and "university in the federal republic of germany" in page_text:
        _add_curated_criterion(
            parsed, "doctoral_admission", "Applicants with a foreign degree",
            "Applicants with a foreign degree may apply if they have been admitted to a university in Germany for doctoral study.",
            source_url,
        )
    if "work is already in the final phase cannot be considered" in page_text:
        _add_curated_criterion(
            parsed, "ineligibility", "Doctoral project stage",
            "Applicants whose doctoral work is already in its final phase cannot be considered.",
            source_url,
        )
    if "1.750 euro" in page_text or "1,750 euro" in page_text:
        _add_curated_field(
            parsed, "funding_summary",
            "€1,750 per month plus a €100 monthly research allowance. The scholarship is initially awarded for three years and may be extended, up to a maximum of four and a half years.",
            source_url,
        )
    if "first business day in december" in page_text and "first business day in june" in page_text:
        _add_curated_field(
            parsed, "deadline_text",
            "Recurring annual application windows: 1 September to the first business day in December, and 1 March to the first business day in June. No calendar year is specified on the provider page.",
            source_url,
        )
    if not parsed.fields.get("application_url"):
        application_url = _find_application_url(root, source_url)
        if application_url:
            _add_curated_field(parsed, "application_url", application_url, source_url)
    parsed.application_status = _classify_application_status(
        page_text, _parse_deadline_date(parsed.fields.get("deadline_text")), parsed.fields.get("application_status")
    )
    _add_curated_field(parsed, "application_status", parsed.application_status, source_url)
    return parsed


OSKAR_KARL_FORSTER_URL = (
    "https://www.uni-wuerzburg.de/en/stipendien/nach-zielgruppen/oskar-karl-forster-scholarship/"
)
ROMANA_SCHOTT_URL = (
    "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/romana-schott-scholarships/"
)
SCIENTIA_SCHOLARSHIP_URL = (
    "https://www.uni-wuerzburg.de/en/equity/wro/scholarships-and-funding-opportunities/scientia-scholarship-programme/"
)
HUMBOLDT_RESEARCH_FELLOWSHIP_URL = (
    "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship"
)
AMEND_SCHOLARSHIP_URL = "https://www.med.uni-wuerzburg.de/en/service/stipendien/"
AMEND_FUNDING_GUIDELINES_URL = (
    "https://www.med.uni-wuerzburg.de/fileadmin/03000000/user_upload/dateien_studiendekanat/Stipendien/Foerdergrundsaetze_Studienstiftung_Amend_30.03.2015.pdf"
)


REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://www.uni-regensburg.de/en/studies/deutschlandstipendium/information-for-students"
)


def _augment_regensburg_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Capture Regensburg's current call, study-stage rules and supporting evidence."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if "you are enrolled on a degree programme at the university of regensburg" in page_text:
        add(
            "eligibility",
            "Study at the University of Regensburg",
            "Applicants must be enrolled on a degree programme at the University of Regensburg. Prospective students may participate in the selection process, but can receive funding only if they actually start the Regensburg degree programme.",
        )
    if "within the standard period of study" in page_text:
        add(
            "eligibility",
            "Study duration",
            "Applicants must be studying within the standard period of study for their degree programme.",
        )
    if "students on doctoral programmes are not eligible" in page_text:
        add(
            "ineligibility",
            "Doctoral students",
            "Students enrolled on doctoral programmes are not eligible for this scholarship.",
        )
    if "students of all degree programmes" in page_text:
        add(
            "other_information",
            "Eligible subject areas",
            "The university awards scholarships across degree programmes, including both unrestricted awards and some subject-specific awards. The current page lists Computer Science, Data Science, Business Administration, Economics, Law, Dentistry, Physics and other subjects; availability depends on the funded places in each call.",
        )
    if "300.00 eur per month" in page_text:
        add_field("funding_summary", "€300 per month, initially for one year.")
        add(
            "other_information",
            "Funding amount and duration",
            "The scholarship provides €300 per month and is initially awarded for one year, within the standard period of study. Funding depends on available funds.",
        )
    if "start of the application period" in page_text and "2 november 2026" in page_text and "15 november 2026" in page_text:
        add_field("deadline_text", "2–15 November 2026 (applications close on 15 November 2026).")
        add_field("deadline_date", "2026-11-15")
        today = datetime.now(timezone.utc).date()
        start = datetime(2026, 11, 2).date()
        end = datetime(2026, 11, 15).date()
        parsed.application_status = "upcoming" if today < start else ("open" if today <= end else "closed")
        add_field("application_status", parsed.application_status)
        add(
            "application_requirements",
            "2027 funding round",
            "The application period for the summer semester 2027 and winter semester 2027–28 is 2–15 November 2026. The university plans to award scholarships from April 2027.",
        )
    if "valid" in page_text and "studiennachweis" in page_text and "certificate of higher education entrance qualification" in page_text:
        add(
            "required_documents",
            "Application documents",
            "For the winter 2026/27 application round, the university lists a valid Studiennachweis (not an Immatrikulationsbescheinigung), higher-education entrance qualification certificate, previous academic records where available, and applicable evidence of previous degrees, academic commitment and extracurricular activities. The online form gives the current round-specific instructions.",
        )
    if "society commitment" in page_text and "willingness to take on responsibility" in page_text:
        add(
            "selection_criteria",
            "Additional selection factors",
            "Selection considers talent and academic performance. Documented social commitment, willingness to take responsibility, achievements and relevant personal or educational circumstances may also be considered; these are selection factors, not universal mandatory gates.",
        )
    return parsed


TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://uni-tuebingen.de/en/study/student-life/student-finances/deutschlandstipendium-scholarships"
)


def _augment_tuebingen_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Keep Tübingen's grade routes, exclusions and live annual deadline distinct."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if "students in their first semester" in page_text and "not poorer than 1.40" in page_text:
        add(
            "category_i_eligibility",
            "First-semester applicants",
            "Students beginning their first semester in winter semester 2026/27 must be enrolled in their major degree programme at the University of Tübingen and have a German university-entrance qualification average of 1.40 or better.",
        )
    if "students in their second semester" in page_text and "average grade of studies to date 1.40 or better" in page_text:
        add(
            "category_ii_eligibility",
            "Continuing students",
            "Students from their second semester onward must have a current average grade of 1.40 or better in their studies to date; Law students may qualify with at least 9 points. The required transcript must show the calculated average and earned ECTS credits.",
        )
    if "students doing higher degrees (master)" in page_text and "average grade of 1.40 or better in your first degree" in page_text:
        add(
            "category_iii_eligibility",
            "Master's applicants",
            "Master's applicants must have achieved an average grade of 1.40 or better in their first degree. Applicants who have already completed coursework in the Master's programme must also provide a current official transcript showing the grade average and ECTS credits.",
        )
    if "foreign high school diploma" in page_text and "conversion to the german grading system" in page_text:
        add(
            "application_requirements",
            "Foreign qualifications",
            "Applicants with foreign university-entrance or Bachelor's qualifications must have their grades converted to the German grading system. The university states that applications using an unconverted foreign average grade will not be considered.",
        )
    exclusions = []
    for phrase, label in (
        ("does not support doctoral students", "doctoral students"),
        ("part-time students", "part-time students"),
        ("come-to-prepare students", "Come-to-Prepare students"),
        ("students at the leibniz kolleg", "students at Leibniz Kolleg"),
        ("guest students", "guest students"),
    ):
        if phrase in page_text:
            exclusions.append(label)
    if exclusions:
        add(
            "ineligibility",
            "Excluded study categories",
            "The scholarship does not support " + ", ".join(exclusions) + ".",
        )
    if "300 euros per month" in page_text and "one year at a time" in page_text:
        add_field("funding_summary", "€300 per month for one year.")
        add(
            "other_information",
            "Funding amount and duration",
            "The scholarship provides €300 per month for one year at a time. Funding is independent of income and can be combined with BAföG; the maximum funding period is generally tied to the standard period of study.",
        )
    if "1.11. to 30.11.2026" in page_text:
        add_field("deadline_text", "1–30 November 2026 (applications close on 30 November 2026).")
        add_field("deadline_date", "2026-11-30")
        today = datetime.now(timezone.utc).date()
        start = datetime(2026, 11, 1).date()
        end = datetime(2026, 11, 30).date()
        parsed.application_status = "upcoming" if today < start else ("open" if today <= end else "closed")
        add_field("application_status", parsed.application_status)
        add(
            "application_requirements",
            "2027 funding round",
            "The application period for summer semester 2027 and winter semester 2027/28 is 1–30 November 2026. Applications are submitted through the university's online portal.",
        )
    if "long-term extracurricular" in page_text and "voluntary work" in page_text:
        add(
            "selection_criteria",
            "Additional selection factors",
            "Awards, special achievements, long-term extracurricular activity and voluntary work may strengthen an application. Personal or family circumstances may also be considered by the university, but are not universal mandatory requirements and are not collected by the matcher.",
        )
    if "requesting a transcript of records" in page_text and "must not be older than october 15" in page_text:
        add(
            "required_documents",
            "Transcript validity",
            "The current transcript must show the calculated grade average and ECTS credits and carry the examination office's stamp and signature. The university says it must not be older than 15 October of the application year.",
        )
    if "special case 1: students of the medicine program" in page_text and "special case 2: students of the dentistry program" in page_text:
        add(
            "other_information",
            "Medicine and dentistry evidence routes",
            "Medicine and dentistry applicants have programme-stage-specific evidence rules. Medicine applicants submit the relevant preclinical grade overview or a Physikum/clinical-section grade average of 1.40 or better. Dentistry applicants follow separate evidence rules under the applicable examination regulations, including grade 1.0 thresholds at specified examination stages. Applicants should check the current university instructions for the exact stage-specific document.",
        )
    if "tax identification number" in page_text:
        add(
            "application_requirements",
            "Application administration",
            "The university asks applicants to provide a tax identification number in the online application. This is an application-administration detail and is not collected in the ScholarPath profile.",
        )
    return parsed


GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL = (
    "https://uni-goettingen.de/en/306042.html"
)


def _augment_goettingen_niedersachsenstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL,
) -> ExtractedPage:
    """Capture Göttingen's Lower Saxony Scholarship without treating priority groups as hard gates."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Lower Saxony Scholarship (Niedersachsenstipendium)"
    parsed.provider_name = parsed.provider_name or "University of Göttingen"

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if "already enrolled at göttingen university" in page_text and "not on leave of absence" in page_text:
        add(
            "eligibility",
            "University of Göttingen enrolment",
            "Applicants must be enrolled at the University of Göttingen and must not be on leave of absence at the beginning of the funding period.",
        )
    if "university entrance qualifications required for studying" in page_text and "student account" in page_text:
        add(
            "eligibility",
            "Prospective students",
            "Applicants who already hold the university entrance qualification required for their intended studies and will start a degree at Göttingen in the near future may apply. Enrolment and an active Göttingen student account are required before the application can be completed.",
        )
    if "doctoral/phd students are not eligible" in page_text:
        add(
            "ineligibility",
            "Doctoral students",
            "Doctoral students are not eligible for the Niedersachsenstipendium.",
        )
    if "500 euros" in page_text and "one-off grant" in page_text:
        add_field("funding_summary", "One-time grant of €500.")
        add(
            "other_information",
            "Funding amount",
            "The Niedersachsenstipendium is a one-time grant of €500, not a recurring monthly stipend.",
        )
    if "educationally disadvantaged backgrounds" in page_text and "first-generation students" in page_text:
        add(
            "selection_criteria",
            "Priority and selection considerations",
            "The university considers academic talent and achievement alongside educational disadvantage, first-generation university status, migration-related barriers, special personal circumstances and outstanding voluntary work. These are selection considerations and may be reviewed by the university; ScholarPath does not infer or request sensitive personal circumstances.",
        )
    if "the application portal was open from 1 september 2026 to 30 september 2026" in page_text:
        add_field("deadline_text", "1–30 September 2026 (the 2026 application window has closed).")
        add_field("deadline_date", "2026-09-30")
        today = datetime.now(timezone.utc).date()
        start = datetime(2026, 9, 1).date()
        end = datetime(2026, 9, 30).date()
        parsed.application_status = "upcoming" if today < start else ("open" if today <= end else "closed")
        add_field("application_status", parsed.application_status)
        add(
            "application_requirements",
            "2026 application round",
            "The official page states that the application portal was open from 1 to 30 September 2026 for the winter semester 2026/27 award round. The page does not confirm a later application window; check the university's current announcement before applying.",
        )
    if "no need for letters of motivation or recommendation" in page_text:
        add(
            "other_information",
            "Motivation and recommendation letters",
            "The university states that motivation letters and recommendation letters are not required and are not considered positively for this application.",
        )
    if "application portal" in page_text and "student portal" in page_text:
        add(
            "application_requirements",
            "Application submission",
            "Applications are submitted through the university's eCampus portal and must include the signed cover sheet and supporting documents requested in the current guidelines. The portal may not support every function on smartphones.",
        )
    return parsed


GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://uni-goettingen.de/en/218535.html"
)
GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GUIDELINES_URL = (
    "https://www.uni-goettingen.de/de/document/download/b65629c7b10e4a6216bc47550a07878f-en.pdf/Richtlinie%20zum%20Deutschlandstipendium_Fassung%20vom%2020.08.2025%20-%20EN.pdf"
)
GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GERMAN_URL = "https://www.uni-goettingen.de/de/218535.html"


def _augment_goettingen_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Capture Göttingen's Germany Scholarship, keeping programme gates and selection factors distinct."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    parsed.title = "Deutschlandstipendium – University of Göttingen"
    parsed.provider_name = "University of Göttingen"

    def add(
        kind: str,
        label: str,
        statement: str,
        evidence_url: str = GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GUIDELINES_URL,
    ) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = evidence_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = evidence_url

    def add_field(
        name: str,
        value: str,
        evidence_url: str = source_url,
    ) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = evidence_url

    add(
        "eligibility",
        "University of Göttingen study and admission",
        "Applicants must meet the admission requirements for their intended degree programme and be about to start studying at the University of Göttingen or already be enrolled there. Enrolment and a Göttingen student account are required before the application is submitted.",
    )
    add(
        "eligibility",
        "Eligible subject areas",
        "The scholarship is open to students of any subject at the University of Göttingen. Awards may be allocated separately by faculty, degree programme or subject area.",
    )
    add(
        "eligibility",
        "Study duration",
        "At the time of application, applicants must not have exceeded the standard period of study for the degree programme. The guideline permits an extension of up to two subject semesters for specified important reasons, subject to provider review and supporting evidence.",
    )
    add(
        "eligibility",
        "Enrolment at the start of funding",
        "Applicants must not be on a leave of absence at the beginning of the funding period. Payment also requires continued enrolment at the University of Göttingen.",
    )
    add(
        "ineligibility",
        "Doctoral and exchange students",
        "Doctoral students and exchange students are not eligible for the Göttingen Deutschlandstipendium.",
        source_url,
    )
    add(
        "other_information",
        "Nationality and income",
        "Applicants of all nationalities may apply. The scholarship is awarded irrespective of income; financial need is not an eligibility requirement.",
        source_url,
    )
    add(
        "selection_criteria",
        "Academic performance",
        "Selection combines talent and academic performance. The initial academic score is calculated according to the applicant's degree type and study stage using the applicable entrance-qualification grades, degree grades and/or completed coursework. The university guideline contains separate rules by programme and semester; there is no single universal GPA cutoff for every applicant.",
    )
    add(
        "selection_criteria",
        "Achievements and engagement",
        "Additional selection factors include awards and prizes, previous professional activity or internships, and extracurricular voluntary, social, university, political or community engagement. Motivation and readiness to accept responsibility may also be considered.",
        source_url,
    )
    add(
        "selection_criteria",
        "Special personal circumstances",
        "The university may consider documented special personal or family circumstances as part of selection. These circumstances are sensitive and are reviewed by the provider; ScholarPath does not request or infer them for automatic matching.",
    )
    add(
        "required_documents",
        "Academic records",
        "Applicants may need to provide their university entrance qualification, passed coursework and examination records, and completed degree certificates relevant to their degree type and current study stage.",
    )
    add(
        "required_documents",
        "Achievements and engagement evidence",
        "Applicants should provide supporting evidence for any awards, prizes, previous professional activity, internships or extracurricular engagement claimed in the application. Only documented criteria can be considered.",
    )
    add(
        "required_documents",
        "Document language",
        "Documents in a language other than German or English must be submitted with a certified German translation. The university may request original evidence.",
    )
    add(
        "application_requirements",
        "Online application and signed cover sheet",
        "Applications are submitted through the university's eCampus application portal. After submitting the online form, applicants must upload the generated signed cover sheet and all required supporting documents to the university's upload portal by the deadline. Incomplete or late applications are excluded.",
        source_url,
    )
    add(
        "other_information",
        "Motivation and recommendation letters",
        "The university states that a CV, motivation letter and recommendation letter are not required and are not positively considered when submitted.",
        source_url,
    )
    add(
        "other_information",
        "Other funding",
        "The Deutschlandstipendium can generally be received alongside BAföG. Other talent- and performance-related material funding may be restricted under the scholarship rules and must be checked with the university.",
    )

    add_field("funding_summary", "€300 per month as a non-repayable grant for one year.")
    add_field("deadline_text", "1–30 September 2027 for the winter semester 2027/28; the 2026–27 application round has ended.")
    add_field("deadline_date", "2027-09-30")
    add_field("application_url", "https://ecampus.uni-goettingen.de/")
    today = datetime.now(timezone.utc).date()
    start = datetime(2027, 9, 1).date()
    end = datetime(2027, 9, 30).date()
    parsed.application_status = "upcoming" if today < start else ("open" if today <= end else "closed")
    add_field("application_status", parsed.application_status)
    add(
        "other_information",
        "Funding period",
        "The scholarship is normally paid for one year, from 1 October of the award year to 30 September of the following year.",
        source_url,
    )
    add(
        "application_requirements",
        "Next application round",
        "The university's current German-language programme information gives 1–30 September 2027 as the next application period for the winter semester 2027/28. The 2026–27 round has ended; applicants should recheck the university announcement before the next call opens.",
        GOETTINGEN_DEUTSCHLANDSTIPENDIUM_GERMAN_URL,
    )
    return parsed


KLU_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://www.klu.org/about-klu/student-services/scholarships/deutschlandstipendium"
)


def _augment_klu_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = KLU_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Preserve KLU's prospective-student route and distinguish selection from gates."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        statement = _clean(statement)
        item = (kind, label, statement)
        if not statement or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", statement)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if re.search(r"fulfill the admission criteria for studies at klu", page_text) and re.search(
        r"already enrolled in a degree program at klu or have been admitted to klu", page_text
    ):
        add(
            "eligibility",
            "KLU admission and study status",
            "Applicants must meet the admission requirements for their KLU degree programme and either already be enrolled in a KLU degree programme or have been admitted and plan to start soon.",
        )

    if re.search(r"very good grades", page_text) and re.search(
        r"study starters and current klu students will be evaluated separately", page_text
    ):
        add(
            "selection_criteria",
            "Academic performance",
            "Selection is merit-based and prioritises very good grades. Applicants who have not started at KLU are assessed mainly on their university entrance qualification or latest degree; current KLU students are assessed mainly on their verified KLU GPA, including consideration of exam grades not yet recorded. KLU says successful applicants typically have a GPA of 1.7 or better, but does not publish this as a fixed minimum eligibility threshold.",
        )

    if re.search(r"special achievements, awards, and prizes", page_text) and re.search(
        r"voluntary work or societal, social, and political engagement", page_text
    ):
        add(
            "selection_criteria",
            "Additional selection factors",
            "Where the applicant's GPA is good to very good, selection may also consider awards and special achievements, previous work experience or internships, voluntary and other societal engagement, and relevant personal or family circumstances. These are selection considerations, not universal mandatory requirements.",
        )

    if re.search(r"300 euros monthly for 12 months", page_text):
        add_field(
            "funding_summary",
            "€300 per month for 12 months.",
        )
        add(
            "other_information",
            "Funding amount and duration",
            "The scholarship provides €300 per month for a one-year funding period.",
        )

    if re.search(r"march 27 - may 31, 2026", page_text):
        add_field(
            "deadline_text",
            "27 March–31 May 2026 (the published 2026 application window has closed; no later date is confirmed on this page).",
        )
        add_field("deadline_date", "2026-05-31")
        # The generic parser runs before this provider-specific augmentation;
        # set the persisted status from the exact dates on KLU's official page.
        today = datetime.now(timezone.utc).date()
        application_start = datetime(2026, 3, 27).date()
        application_end = datetime(2026, 5, 31).date()
        if today < application_start:
            parsed.application_status = "upcoming"
        elif today <= application_end:
            parsed.application_status = "open"
        else:
            parsed.application_status = "closed"
        add_field("application_status", parsed.application_status)
        add(
            "application_requirements",
            "Published application window",
            "The published application window for the September 2026–August 2027 funding period was 27 March–31 May 2026 and has closed. The official page does not yet confirm a later application deadline.",
        )

    if re.search(r"sept(?:ember)?\.?\s+2026\s*[-–]\s*aug(?:ust)?\.?\s+2027", page_text):
        add(
            "other_information",
            "2026–2027 funding period",
            "The published funding period for this round is September 2026 to August 2027.",
        )

    if re.search(r"following the call for application sent out by the dean of programs", page_text):
        add(
            "application_requirements",
            "Application process",
            "KLU opens the application portal after the Dean of Programs issues a call for applications. Applicants submit information and supporting documentation relevant to the published selection criteria.",
        )

    return parsed


def _augment_oskar_karl_forster(parsed: ExtractedPage, html: str, source_url: str = OSKAR_KARL_FORSTER_URL) -> ExtractedPage:
    """Preserve Oskar Karl Forster's semester exception and evidence nuances."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if re.search(r"one-time grant for the purchase of books or other learning materials", page_text):
        add_field(
            "funding_summary",
            "One-time grant of €100–€500 for books or other learning materials, including laptops and tablets. Dissertation-printing support is possible only in exceptional cases.",
        )
        add(
            "other_information",
            "Grant purpose and amount",
            "This is a one-time educational-materials grant of €100–€500 for books, laptops, tablets or other learning materials—not general living-cost funding. Dissertation-printing support is possible only in exceptional cases.",
        )

    if re.search(r"from the second semester onwards", page_text):
        add(
            "study_level",
            "Minimum study semester",
            "Applicants in non-Master's programmes must be enrolled from the second semester onwards; the second-semester restriction does not apply to Master's students.",
        )
    if re.search(r"enrolment at the university of würzburg must be proven", page_text):
        add(
            "eligibility",
            "University of Würzburg enrolment",
            "Applicants must be currently enrolled at the University of Würzburg and provide a current certificate of enrolment with the application.",
        )
    if re.search(r"gifted and needy students", page_text):
        add(
            "eligibility",
            "Financial need",
            "Applicants must demonstrate financial need. Receiving BAföG is accepted as evidence; otherwise the provider assesses relevant supporting income documents.",
        )
    if re.search(r"particularly outstanding academic achievements are not a prerequisite", page_text):
        add(
            "selection_criteria",
            "Academic performance clarification",
            "Particularly outstanding academic achievements are not required. The provider looks for the usual academic progress for the semester reached; around 20 ECTS per semester is described as an indicator of continued progress, not a fixed minimum.",
        )
    if re.search(r"can only be claimed once", page_text):
        add(
            "application_requirements",
            "One-time grant",
            "The grant can generally be received only once; the recipient must later provide proof that the grant was used for the approved purchase.",
        )
    if re.search(r"foreign documents can only be utilised in officially certified translations or in english-language copies", page_text):
        add(
            "application_requirements",
            "Foreign-language documents",
            "Foreign documents must be submitted as officially certified translations or in English-language copies.",
        )
    if re.search(r"approval of a university lecturer", page_text):
        add(
            "application_requirements",
            "Lecturer confirmation",
            "For a books or learning-materials grant, a full-time University of Würzburg lecturer must confirm that the planned purchase is appropriate and confirm the applicant's funding eligibility in light of previous study progress.",
        )
    if re.search(r"printing costs of dissertations", page_text):
        add(
            "application_requirements",
            "Exceptional dissertation-printing support",
            "In exceptional cases, a grant may be requested for dissertation printing costs; the provider applies a separate personal-income assessment to this type of support.",
        )
    return parsed




HAW_KIEL_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://www.haw-kiel.de/en/studium/studieninteressierte/studienfinanzierung-stipendien/deutschlandstipendium/stipendiatin-werden/"
)


def _augment_haw_kiel_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = HAW_KIEL_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Capture HAW Kiel's distinct enrolment, grade and study-progress rules."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if re.search(r"studying or intends to study at haw kiel", page_text) and re.search(
        r"within the standard period of study", page_text
    ):
        add(
            "eligibility",
            "Study at HAW Kiel",
            "At the beginning of the funding period, applicants must be studying or intend to study at HAW Kiel within the standard period of study. Applicants starting or transferring to HAW Kiel must enrol by the end of the stated enrolment period.",
        )

    if re.search(r"grade of better than 2\.0", page_text):
        add(
            "academic_requirements",
            "Entry qualification grade",
            "Applicants who are about to start at HAW Kiel or have not yet completed a semester there must have a university entrance qualification grade better than 2.0 in the German grading system.",
        )

    if re.search(r"at least half of the ects per semester", page_text):
        add(
            "academic_requirements",
            "Study progress",
            "Continuing HAW Kiel students must have completed at least half of the ECTS credits per semester required by their degree curriculum and must not have exceeded the standard period of study when the funding period begins.",
        )

    if re.search(r"top 20%", page_text) and re.search(r"master", page_text):
        add(
            "application_requirements",
            "Academic ranking evidence",
            "For applicants transferring from another university and applicants entering a Master's programme, the provider requests evidence of placement within the top 20% of the previous degree cohort. The page says currently enrolled HAW Kiel students do not need to provide this top-20% proof.",
        )

    if re.search(r"foreign universities or schools", page_text) and re.search(
        r"grade converted by uniassist", page_text
    ):
        add(
            "required_documents",
            "Foreign qualification grade conversion",
            "Applicants with foreign school or university certificates must submit the grade converted to the German grading system by uni-assist by the scholarship application deadline. Master's applicants must also submit cohort-ranking evidence in German or English.",
        )

    if re.search(r"current overview of grades from qis", page_text) and re.search(
        r"current certificate of study", page_text
    ):
        add(
            "required_documents",
            "Current HAW Kiel students",
            "Currently enrolled HAW Kiel students must provide a current grade overview from QIS and a current certificate of study. Students who have not completed a full semester at HAW Kiel must also provide their university entrance qualification certificate.",
        )

    if re.search(r"online portal", page_text) and re.search(r"applicable application deadline", page_text):
        add(
            "application_requirements",
            "Application deadline",
            "Applications are submitted through the online portal. The current deadline is stated in that portal; no fixed future deadline is confirmed on the programme information page.",
        )

    if re.search(r"special achievements, awards and prizes from the last two years", page_text):
        add(
            "selection_criteria",
            "Additional selection factors",
            "The selection process may also consider awards and achievements from the last two years, previous work, internships or voluntary service lasting at least six months, and current extracurricular engagement lasting at least one year. These are additional selection factors, not universal mandatory requirements.",
        )

    return parsed


FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://www.fu-berlin.de/en/sites/deutschlandstipendium/index.html"
)


def _augment_fu_berlin_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Capture Freie Universität Berlin's own award and intake conditions."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if (
        re.search(
            r"(?:enrollment at|enrolled (?:as a )?student at|enrolled at) "
            r"fre[i]?e universität(?: berlin)?",
            page_text,
        )
        or re.search(r"enrollment at fre ie universität berlin", page_text)
        or re.search(r"letter of acceptance from fre[i]?e universität berlin", page_text)
    ):
        add(
            "eligibility",
            "Study at Freie Universität Berlin",
            "Applicants must either be degree students at Freie Universität Berlin within the standard time to degree during the funding period, or hold a letter of acceptance to start a degree programme there.",
        )

    if re.search(
        r"all nations and all parts of society|students from all countries|all nationalities",
        page_text,
    ):
        add(
            "target_audience",
            "International applicants",
            "Applicants from all nationalities and backgrounds may apply, subject to the programme's study and funding conditions.",
        )

    if re.search(r"always awarded for the winter semester", page_text) and re.search(
        r"not possible to start.*summer semester", page_text
    ):
        add(
            "application_requirements",
            "Funding start",
            "Freie Universität Berlin awards this scholarship for the winter semester only; a new award cannot start in the summer semester.",
        )

    if re.search(r"application period for the funding year 2026/2027", page_text) and re.search(
        r"application period ended", page_text
    ):
        add(
            "application_requirements",
            "Application period",
            "The application period for the 2026/2027 funding year has ended. The page does not confirm the next application deadline.",
        )

    if re.search(r"300 euros per month", page_text):
        add(
            "funding_information",
            "Funding amount",
            "The scholarship provides €300 per month. The programme page states a minimum funding period of two semesters starting in October; extensions are possible.",
        )

    return parsed


KIEL_DEUTSCHLANDSTIPENDIUM_URL = (
    "https://deutschlandstipendium-cau-kiel.de/en/"
)


def _augment_kiel_deutschlandstipendium(
    parsed: ExtractedPage,
    html: str,
    source_url: str = KIEL_DEUTSCHLANDSTIPENDIUM_URL,
) -> ExtractedPage:
    """Add Kiel-specific routes and distinguish eligibility from selection factors."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if (
        re.search(r"all prospective students of kiel university", page_text)
        and re.search(r"already enrolled at kiel university", page_text)
    ):
        add(
            "eligibility",
            "Study at Kiel University",
            "Applicants must meet Kiel University's admission requirements and either be preparing to start a programme at Kiel University or already be enrolled there. The scholarship is linked to studying at Kiel University.",
        )

    if re.search(r"university entrance qualification", page_text) and re.search(
        r"recognized for university studies at the university of kiel", page_text
    ):
        add(
            "application_requirements",
            "Foreign qualifications",
            "A foreign university entrance qualification is acceptable when it is recognized for university study at Kiel University.",
        )

    if (
        re.search(r"second or supplementary degree", page_text)
        and re.search(r"master.?s degree programs", page_text)
    ):
        add(
            "target_audience",
            "Eligible study routes",
            "First degrees, second degrees, supplementary degree programmes and Master's programmes are generally eligible.",
        )

    if re.search(r"merit-based financial support exceeding €?30 per month", page_text):
        add(
            "ineligibility",
            "Other merit-based funding",
            "Applicants who already receive merit-based financial support exceeding €30 per month are not eligible for this funding period. The provider says this depends on the amount and type of funding.",
        )

    if re.search(r"(?:deadline.{0,80}2026/2027|2026/2027.{0,80}has passed)", page_text) and re.search(
        r"2027/2028.{0,120}beginning of 2027", page_text
    ):
        add(
            "application_requirements",
            "Application period",
            "The 2026/2027 application deadline has passed. The provider says the 2027/2028 deadline will be published at the beginning of 2027; no exact future deadline is confirmed yet.",
        )

    if re.search(r"curriculum vitae", page_text) and re.search(
        r"letter of motivation", page_text
    ):
        add(
            "required_documents",
            "Application documents",
            "Prepare a curriculum vitae and a motivation letter. The provider also requests a university entrance qualification certificate; additional certificates and evidence are submitted when applicable.",
        )

    if re.search(r"special achievements, awards", page_text) and re.search(
        r"viewed favorably", page_text
    ):
        add(
            "selection_criteria",
            "Additional selection factors",
            "The selection process also views recent achievements, awards or prizes, vocational training, internships or voluntary service lasting at least two months, and current extracurricular or non-academic involvement favorably. These are selection factors, not universal mandatory eligibility requirements.",
        )

    if re.search(r"software challenge", page_text) and re.search(
        r"computer science", page_text
    ):
        add(
            "application_requirements",
            "Software Challenge route",
            "Applicants using the Software Challenge route for Computer Science must submit the Software Challenge scholarship certificate and a recommendation letter from a teacher, tutor or the programme's sponsoring association.",
        )

    return parsed


def _augment_romana_schott(parsed: ExtractedPage, html: str, source_url: str = ROMANA_SCHOTT_URL) -> ExtractedPage:
    """Add nomination-process details without collecting sensitive personal data."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if re.search(r"awarded to needy female students of all faculties", page_text):
        add(
            "eligibility",
            "Applicant group and financial need",
            "The fund is intended for female students of all faculties who meet its financial-need rules under BAföG. Gender and financial circumstances are not assessed by this matcher; applicants must review the official provider process privately.",
        )
    if re.search(r"generally three years", page_text) and re.search(r"150\.00 € per month", page_text):
        add_field(
            "funding_summary",
            "€150 per month for students without children; child supplement may apply. The current programme page and its 2026 call publish different child-supplement amounts, so applicants should confirm the applicable amount with the University before relying on it.",
        )
        add(
            "other_information",
            "Funding amount and duration",
            "The published standard funding period is three years, with extensions possible. Students without children receive €150 per month. A child supplement is available, but the current programme page and its 2026 call list different amounts; confirm the applicable amount with the University.",
        )

    if re.search(r"despite obstacles", page_text):
        add(
            "other_information",
            "Programme focus",
            "The fund supports female students who have overcome obstacles in pursuing university studies; the University particularly highlights support for students with children. This is programme information, not a request for personal profile data.",
        )

    if re.search(r"not possible to apply for a scholarship on one's own", page_text):
        add(
            "application_requirements",
            "Nomination required",
            "Students cannot apply independently. A proposal from an eligible University of Würzburg faculty member is required, and a consultation with a staff member of the University Women's Representative is obligatory.",
        )
    if re.search(r"application deadline.*?march 31 and september 30", page_text):
        add(
            "application_requirements",
            "Proposal deadlines",
            "The proposal procedure has two annual deadlines: 31 March and 30 September for consideration at the next Equal Opportunities Commission meeting.",
        )
    if re.search(r"the justification for the proposal", page_text) and re.search(r"proposal form", page_text):
        add(
            "required_documents",
            "Nomination and application documents",
            "The proposal must include an expert justification of the student's subject and personal suitability, a brief statement from an eligible faculty body, and the student's completed proposal form with the additional requested documents.",
        )
    if re.search(r"no benefits will be granted if you are not in need", page_text):
        add(
            "eligibility",
            "Funding during leave semesters",
            "No benefits are paid for semesters of leave; the provider also confirms that funding is limited to applicants who meet its financial-need assessment.",
        )
    return parsed


def _augment_scientia_scholarship(
    parsed: ExtractedPage,
    html: str,
    source_url: str = SCIENTIA_SCHOLARSHIP_URL,
) -> ExtractedPage:
    """Replace inherited Romana-Schott fields with SCIENTIA-specific facts."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    parsed.criteria.clear()
    parsed.criteria_sources.clear()
    parsed.evidence.clear()
    parsed.evidence_sources.clear()
    parsed.fields.pop("deadline_text", None)
    parsed.fields.pop("deadline_date", None)
    parsed.provider_name = "University of Würzburg"
    parsed.title = "SCIENTIA Scholarship Programme"
    parsed.applicant_category = "professional"

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    description = (
        "SCIENTIA supports junior female scientists at the University of Würzburg "
        "during transitional phases between career steps, including the completion "
        "of postdoctoral projects and preparation for further research funding."
    )
    if "excellent junior female scientists" in page_text:
        add_field("description", description)
        add(
            "other_information",
            "Programme purpose and applicant group",
            "The provider describes SCIENTIA as supporting junior female scientists at JMU in transitional career phases. ScholarPath does not collect gender or other sensitive personal information in applicant profiles; applicants should review the provider's published criteria privately.",
        )

    if "close connection to jmu" in page_text:
        add(
            "eligibility",
            "JMU connection for doctoral researchers",
            "Doctoral junior researchers must demonstrate a close connection to the University of Würzburg from application through the end of the funding period, for example access to work or laboratory space. The page also identifies doctoral researchers in difficult situations as eligible to apply.",
        )

    if "attendance at a general information session is mandatory" in page_text:
        add(
            "application_requirements",
            "Mandatory information session",
            "Before applying, applicants must attend one in-person general information session. The current published options are 3 February 2027 at 11:00 a.m. in German or 15 February 2027 at 9:00 a.m. in English. Applicants must register by email at jmu-gleichstellungsfoerderung@uni-wuerzburg.de.",
        )

    if "personal consultation" in page_text and "doctoral degree scholarship" in page_text:
        add(
            "application_requirements",
            "Additional consultation for doctoral applicants",
            "Applicants for a doctoral degree scholarship must also complete a personal consultation with the appropriate staff member from the Office of the University Women's Representative after the mandatory information session.",
        )

    if "maximum of 12 months" in page_text:
        funding = (
            "Usually up to 12 months. The amount depends on qualification level and "
            "personal circumstances; the current programme page does not publish a fixed amount."
        )
        add_field("funding_summary", funding)
        add(
            "other_information",
            "Funding duration and amount",
            "The scholarship period is usually a maximum of 12 months. The amount depends on the qualification level and personal situation; no single fixed amount is published on the current programme page.",
        )

    if "in spring by 31 march" in page_text and "in autumn until 30 september" in page_text:
        deadline = (
            "Spring call: application deadline 31 March 2027. "
            "Autumn call: application deadline 30 September each year."
        )
        add_field("deadline_text", deadline)
        add(
            "application_requirements",
            "Recurring application deadlines",
            "The provider publishes two calls each year: spring by 31 March and autumn until 30 September. The current page also publishes the February 2027 mandatory information sessions for the spring call.",
        )
        parsed.application_status = "upcoming"

    return parsed


def _augment_humboldt_research_fellowship(
    parsed: ExtractedPage,
    html: str,
    source_url: str = HUMBOLDT_RESEARCH_FELLOWSHIP_URL,
) -> ExtractedPage:
    """Separate the 2027 call opening from the scholarship's closing deadline."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    parsed.criteria.clear()
    parsed.criteria_sources.clear()
    parsed.evidence.clear()
    parsed.evidence_sources.clear()
    parsed.fields.pop("deadline_text", None)
    parsed.fields.pop("deadline_date", None)
    parsed.provider_name = "Alexander von Humboldt Foundation"
    parsed.title = "Humboldt Research Fellowship"
    parsed.applicant_category = "professional"

    def add(kind: str, label: str, statement: str) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    add_field(
        "description",
        "The Humboldt Research Fellowship supports postdoctoral and experienced researchers from countries other than Germany to conduct a research stay in Germany.",
    )
    if "postdoctoral researchers, experienced researchers" in page_text:
        add(
            "eligibility",
            "Career stage and nationality",
            "The programme is for postdoctoral and experienced researchers from all countries excluding Germany.",
        )
    if "during the last four years" in page_text or "last four years" in page_text:
        add(
            "study_level",
            "Postdoctoral career window",
            "Postdoctoral applicants should have completed their doctorate within the last four years, or be completing it before the selection meeting and be able to provide a written summary of their findings.",
        )
        add(
            "eligibility",
            "Postdoctoral publications",
            "Postdoctoral applicants must have publications in academic journals and by publishing houses that are reviewed according to international standards.",
        )
    if "during the last twelve years" in page_text or "last twelve years" in page_text:
        add(
            "study_level",
            "Experienced researcher career window",
            "Experienced researcher applicants should have completed their doctorate within the last twelve years.",
        )
        add(
            "eligibility",
            "Experienced researcher profile",
            "Experienced researchers need an extensive publication record, including important papers in which they acted as thematic lead, and a leadership role commensurate with their career level.",
        )
    add(
        "other_information",
        "Research stay",
        "The fellowship supports a 6–24 month research stay in Germany for postdoctoral researchers. The experienced-researcher route publishes a 6–18 month duration.",
    )
    if "€3,000" in _clean(root.get_text(" ", strip=True)) and "€3,600" in _clean(root.get_text(" ", strip=True)):
        add_field(
            "funding_summary",
            "Postdoctoral researchers: €3,000 per month plus additional benefits for 6–24 months. Experienced researchers: €3,600 per month plus additional benefits for 6–18 months.",
        )

    if "next call will open on march 15, 2027" in page_text:
        schedule = (
            "The next application call opens on 15 March 2027. This is an opening date, "
            "not a closing deadline. The Foundation expects to publish the updated "
            "application procedure and timeline in February 2027."
        )
        add_field("application_schedule_text", schedule)
        # The previous November 2026 call is full; the next announced call is in the future.
        parsed.application_status = "upcoming"

    return parsed


HEINRICH_BOLL_APPLICATION_URL = "https://www.boell.de/en/applying-scholarship"
HEINRICH_BOLL_APPLICATION_URL = "https://www.boell.de/en/applying-scholarship"
HEINRICH_BOLL_FAQ_URL = "https://www.boell.de/en/2026/03/26/frequently-asked-questions-about-application-process"



def _augment_amend_medical_scholarship(
    parsed: ExtractedPage,
    html: str,
    source_url: str = AMEND_SCHOLARSHIP_URL,
) -> ExtractedPage:
    """Capture the current Amend call and its linked foundation principles."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), source_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()
    linked_guidelines = any(
        (urlparse(anchor.get("href", "")).path or "").endswith(".pdf")
        and "foerdergrundsaetze_studienstiftung_amend" in anchor.get("href", "").casefold()
        for anchor in root.find_all("a", href=True)
    )

    def add(
        kind: str,
        label: str,
        statement: str,
        evidence_url: str = source_url,
    ) -> None:
        item = (kind, label, _clean(statement))
        if not item[2] or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", item[2])
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = evidence_url

    def add_field(name: str, value: str) -> None:
        value = _clean(value)
        if not value:
            return
        parsed.fields[name] = value
        evidence_item = (name, value)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if "2027" in page_text and re.search(r"€\s*300,\s*00", page_text):
        add_field("funding_summary", "€300 per month, starting in summer semester 2027.")
        add(
            "other_information",
            "Funding amount and start",
            "The current call offers €300 per month starting in summer semester 2027.",
        )

    if re.search(r"bewerbungsschluss.*30\.11\.2026", page_text):
        add_field(
            "deadline_text",
            "30 November 2026 (published deadline for the summer-semester 2027 call).",
        )
        add(
            "application_requirements",
            "Application deadline",
            "The published application deadline is 30 November 2026 for funding starting in summer semester 2027.",
        )

    if re.search(r"abiturdurchschnitt von mindestens 2,\s*5", page_text):
        add(
            "academic_requirements",
            "Abitur grade",
            "Applicants must meet the published Abitur average requirement of 2.5 or better in the German grading system.",
        )

    if re.search(r"physikum mit der note.*sehr gut", page_text):
        add(
            "academic_requirements",
            "Physikum result",
            "Applicants must have completed the Physikum with the grade 'very good'.",
        )

    if re.search(r"regelstudiendauer ab physikum", page_text):
        add(
            "study_level",
            "Funding period in medical studies",
            "Funding is provided within the standard study period counted from completion of the Physikum.",
        )

    if re.search(r"leistungsnachweise", page_text):
        add(
            "application_requirements",
            "Ongoing academic progress",
            "Recipients must submit copies of their academic achievement records to the foundation at the end of each semester.",
        )

    if all(
        re.search(pattern, page_text)
        for pattern in (
            r"lebenslauf",
            r"motivationsschreiben",
            r"abiturzeugnis",
            r"bescheinigung über das abgeschlossene physikum",
        )
    ):
        add(
            "required_documents",
            "Application documents",
            "The current call requests a CV, motivation letter, Abitur certificate and proof of completed Physikum. A BAföG notice should also be supplied if the applicant receives BAföG.",
        )

    if linked_guidelines:
        add(
            "eligibility",
            "Medical studies and dissertation project",
            "The linked foundation principles state that the scholarship is for medical students at Julius-Maximilians-Universität Würzburg who are preparing a dissertation leading to the Dr. med. degree. The dissertation topic and its start date are requested.",
            AMEND_FUNDING_GUIDELINES_URL,
        )
        add(
            "other_information",
            "Possible completion extension",
            "The linked foundation principles allow an application for up to three additional months after the State Examination to complete the dissertation, subject to the stated examination and dissertation grades.",
            AMEND_FUNDING_GUIDELINES_URL,
        )

    if re.search(r"konto einricht", page_text):
        add(
            "other_information",
            "Payment arrangements",
            "The current call states that the recipient must arrange a university account for scholarship payments.",
        )

    return parsed


def _augment_heinrich_boll_faq(
    parsed: ExtractedPage,
    faq_html: str,
    application_html: str = "",
    faq_url: str = HEINRICH_BOLL_FAQ_URL,
    application_url: str = HEINRICH_BOLL_APPLICATION_URL,
) -> ExtractedPage:
    """Attach official FAQ and application-page clarifications to the same HBS award."""
    faq_root = _remove_site_chrome(BeautifulSoup(faq_html, "html.parser"), faq_url)
    faq_text = _clean(faq_root.get_text(" ", strip=True)).casefold()
    application_text = ""
    if application_html:
        application_root = _remove_site_chrome(
            BeautifulSoup(application_html, "html.parser"), application_url
        )
        application_text = _clean(application_root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str, source_url: str = faq_url) -> None:
        statement = _clean(statement)
        item = (kind, label, statement)
        if not statement or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = source_url
        evidence_item = ("eligibility", statement)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = source_url

    if re.search(r"(?:level b2 or dsh ii|dsh ii or b2)", faq_text):
        add(
            "language_requirements",
            "German language proficiency",
            "International applicants must provide proof of German language proficiency at B2 or DSH II, even when their degree programme is taught in English.",
        )

    if re.search(r"we do not set any age limits", faq_text):
        add(
            "age_limit",
            "Age limit clarification",
            "The Foundation sets no age limit for international graduate and PhD applicants; applicants educated in Germany are subject to BAföG age rules.",
        )

    if re.search(r"priority will be given to international students and phd candidates from dac countries", faq_text):
        add(
            "selection_criteria",
            "Priority applicant groups",
            "Applicants from DAC countries are prioritised, particularly those who have completed their previous degree abroad and have not yet moved to Germany; this is a preference, not an exclusive nationality requirement.",
        )

    if re.search(r"very good academic performance", faq_text) and re.search(r"civic engagement", faq_text):
        add(
            "selection_criteria",
            "Academic and civic profile",
            "Selection considers academic performance, civic engagement, political interest and fit with the Foundation's aims; no fixed minimum grade-point average is published.",
        )

    if re.search(
        r"(?:only accept applications submitted via our online portal|only applications submitted via our online portal are accepted)",
        application_text,
    ) or re.search(
        r"(?:only accept applications submitted via our online portal|only applications submitted via our online portal are accepted)",
        faq_text,
    ):
        add(
            "application_requirements",
            "Application submission",
            "Applications must be submitted through the Foundation's online application portal; applications by post are not accepted.",
        )

    if re.search(r"part-time degree programs are not eligible for funding", faq_text):
        add(
            "study_level",
            "Master's study format",
            "For Master's applicants, part-time degree programmes are not eligible for funding.",
        )

    if re.search(r"(?:completed their first degree abroad|already have a first professional degree)", faq_text):
        add(
            "study_level",
            "Master's entry route",
            "For international Master's applicants, a first degree such as a Bachelor's degree must be completed abroad before starting the Master's programme in Germany.",
        )

    if re.search(r"completed their graduate degree abroad", faq_text):
        add(
            "study_level",
            "Doctoral entry route",
            "For international PhD applicants, the previous graduate degree must have been completed abroad and the intended doctoral programme must be in Germany.",
        )

    if re.search(r"have identified a supervisor", faq_text) and re.search(r"completed initial preparatory work", faq_text):
        add(
            "application_requirements",
            "Doctoral application preparation",
            "PhD applicants should have a defined research topic, a prepared exposé, an identified supervisor and completed initial preparatory work; proof of doctoral admission or a supervisor's confirmation is required, but the formal university confirmation may follow later in the selection process.",
        )

    if re.search(r"standard duration of four semesters or more", application_text):
        add(
            "study_level",
            "Master's programme duration and format",
            "For international Master's applicants, the programme must be full-time at a state-recognised university in Germany and have a standard duration of at least four semesters.",
            application_url,
        )

    if re.search(r"any bafög payments or funding from another institution.*?must be discontinued prior to the start", faq_text):
        add(
            "application_requirements",
            "Other funding",
            "BAföG payments or funding from another institution for the same purpose must be discontinued before this scholarship begins; previous funding periods may count towards the maximum PhD funding period.",
        )

    if re.search(r"documents in german", faq_text) and re.search(r"phd candidates must write the abstract", faq_text):
        add(
            "application_requirements",
            "Application language",
            "Application documents are expected in German; references, expert reports and translations may be in English. PhD applicants must write the exposé abstract in German, while the exposé itself may be in English.",
        )

    return parsed


FES_APPRENTICESHIP_FAQ_URL = (
    "https://www.fes.de/studienfoerderung/faq/faq-fuer-bewerber-innen-der-ausbildungsfoerderung"
)


def _augment_fes_apprenticeship_faq(
    parsed: ExtractedPage, html: str, faq_url: str = FES_APPRENTICESHIP_FAQ_URL
) -> ExtractedPage:
    """Add official FAQ clarifications to the existing FES apprenticeship award."""
    root = _remove_site_chrome(BeautifulSoup(html, "html.parser"), faq_url)
    page_text = _clean(root.get_text(" ", strip=True)).casefold()

    def add(kind: str, label: str, statement: str) -> None:
        statement = _clean(statement)
        item = (kind, label, statement)
        if not statement or item in parsed.criteria:
            return
        parsed.criteria.append(item)
        parsed.criteria_sources[item] = faq_url
        evidence_item = ("eligibility", statement)
        if evidence_item not in parsed.evidence:
            parsed.evidence.append(evidence_item)
        parsed.evidence_sources[evidence_item] = faq_url

    if re.search(r"duale, schulische und außerbetriebliche ausbildungsgänge", page_text):
        add(
            "application_requirements",
            "Supported apprenticeship formats",
            "The FES apprenticeship scholarship can support dual, school-based and extra-company vocational training.",
        )
    if re.search(r"staatlich anerkannten prüfung", page_text):
        add(
            "eligibility",
            "State-recognised training qualification",
            "The vocational training must be in a legally regulated occupation and lead to a state-recognized examination, including eligible BBiG, HwO, federally regulated healthcare or equivalent state-regulated occupations.",
        )
        add(
            "ineligibility",
            "Unregulated training",
            "Training in an occupation that is not legally regulated, or that does not end with a state-recognized examination, is not funded.",
        )
    if re.search(r"zu beginn der ausbildung.{0,120}45\.\s*lebensjahr", page_text):
        add(
            "age_limit",
            "Age at the start of training",
            "At the start of vocational training, applicants generally must not yet have reached 45 years of age; statutory exceptions may apply.",
        )
    if re.search(r"45\.\s*lebensjahr", page_text):
        add(
            "application_requirements",
            "Statutory age exceptions",
            "The age guideline refers to statutory exceptions under §10 BAföG. Applicants who have reached the stated age should review the current rule privately with the provider.",
        )
    if re.search(r"§\s*8\s*baf[oö]g", page_text):
        add(
            "nationality",
            "Eligible legal-status groups",
            "Applicants must belong to an eligible person group under §8 BAföG. The law lists several nationality, residence and employment-related routes; check the current official rules privately.",
        )
    if re.search(r"nicht auf die erstausbildung beschränkt", page_text):
        add(
            "application_requirements",
            "Previous education or training",
            "The FES apprenticeship scholarship is not limited to a first vocational qualification; a previously completed or discontinued apprenticeship or study programme does not automatically exclude an applicant.",
        )
    if re.search(r"teilzeitberufsausbildung.{0,100}bbig", page_text):
        add(
            "application_requirements",
            "Part-time vocational training",
            "Part-time vocational training may be funded if it complies with the Vocational Training Act (BBiG).",
        )
    if re.search(r"nicht in der spd engagieren|kein(?:e|en)? mitgliedschaft.{0,80}spd", page_text):
        add(
            "application_requirements",
            "Party membership",
            "Membership in the Social Democratic Party (SPD) is not required.",
        )

    if re.search(r"derzeit ist keine bewerbung möglich", page_text):
        if not parsed.fields.get("deadline_text"):
            deadline_text = (
                "The 2026 application window was expected from 16 March to 17 May 2026. "
                "The official FAQ currently says applications are not possible; no later intake date is published there."
            )
            parsed.fields["deadline_text"] = deadline_text
            parsed.fields["deadline_date"] = "2026-05-17"
            parsed.evidence.append(("deadline_text", deadline_text))
            parsed.evidence_sources[("deadline_text", deadline_text)] = faq_url
        parsed.application_status = "closed"

    return parsed


HEC_KNOWLEDGE_CORRIDOR_BASE = (
    "https://www.hec.gov.pk/english/scholarshipsgrants/US-Pakcorridor/Pages/"
)
HEC_KNOWLEDGE_CORRIDOR_PAGES = {
    "overview": "default.aspx",
    "eligibility": "Eligibility-Criteria.aspx",
    "how_to_apply": "How-to-Apply.aspx",
    "hat": "HAT.aspx",
    "priority_subjects": "Priority-Subject-Areas.aspx",
    "faq": "FAQ.aspx",
}


def _hec_content_root(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    return _remove_site_chrome(soup)


def _hec_visible_items(root: BeautifulSoup) -> list[str]:
    """Read atomic visible HEC content from paragraphs, lists, and table cells."""
    values = []
    for node in root.find_all(["p", "li", "td", "th"]):
        if node.name == "li" and node.find_parent("li"):
            continue
        if node.name == "p" and node.find_parent(["li", "td", "th"]):
            continue
        if node.name in {"td", "th"} and node.find_parent(["td", "th"]):
            continue
        value = _clean(node.get_text(" ", strip=True))
        if value and value not in values:
            values.append(value)
    return values


def _hec_priority_subject_items(root: BeautifulSoup) -> list[str]:
    """Prefer atomic official list items and preserve explicit HTML line breaks."""
    list_items = [
        _clean(node.get_text(" ", strip=True))
        for node in root.find_all("li")
        if not node.find_parent("li")
    ]
    if len(list_items) >= 2:
        candidates = list_items
    else:
        candidates = []
        for node in root.find_all(["p", "td", "th"]):
            if node.find_parent(["li", "td", "th"]):
                continue
            # SharePoint frequently uses <br> as the separator between
            # subject areas inside a single paragraph. Preserve those breaks.
            candidates.extend(
                _clean(line)
                for line in node.get_text("\n", strip=True).splitlines()
                if _clean(line)
            )
        if not candidates:
            candidates = _hec_visible_items(root)

    result: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        item = _clean(re.sub(r"^\s*\d+\s*[.)]\s*", "", item))
        # The official HEC page joins these two separate subject entries in
        # its rendered text. Split only this observed, unambiguous boundary.
        item = re.sub(r"(?i)\b(Engineering)(Automotive)\b", r"\1\n\2", item)
        if "\n" in item:
            parts = [part.strip() for part in item.splitlines() if part.strip()]
            for part in parts:
                key = re.sub(r"[^a-z0-9]+", "", part.casefold())
                if key and key not in seen:
                    seen.add(key)
                    result.append(part)
            continue
        item = re.sub(
            r"(?i)^following is the list of preferred subject areas?/subjects "
            r"in which scholarship under the .*? is offered effective "
            r"(?:fall|spring|summer).{0,80}?\s+",
            "",
            item,
        ).strip()
        if not item:
            continue
        key = re.sub(r"[^a-z0-9]+", "", item.casefold())
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _parse_hec_knowledge_corridor(pages: dict[str, tuple[str, str]]) -> ExtractedPage | None:
    """Aggregate the official HEC programme pages while retaining page-level provenance."""
    if "overview" not in pages or "eligibility" not in pages:
        return None

    roots = {name: _hec_content_root(html) for name, (html, _) in pages.items()}
    urls = {name: url for name, (_, url) in pages.items()}
    title = "US-Pakistan Knowledge Corridor PhD Scholarship"
    fields: dict[str, str] = {
        "study_level": "PhD",
        "study_destination": "United States",
    }
    evidence: list[tuple[str, str]] = []
    evidence_sources: dict[tuple[str, str], str] = {}
    criteria: list[tuple[str, str, str]] = []
    criteria_sources: dict[tuple[str, str, str], str] = {}

    def add_evidence(field_name: str, value: str, page_name: str) -> None:
        if field_name == "priority_subject_areas":
            # Preserve the subject-list line structure and apply the same
            # verified HEC spacing repairs used for the displayed field.
            value = "\n".join(
                cleaned for line in value.splitlines()
                if (cleaned := _clean(line))
            )
            value = re.sub(r"(?i)\bandEnvironmental\b", "and Environmental", value)
        else:
            value = _clean_preserving_lines(value)
            value = re.sub(r"(?i)\barerequired\b", "are required", value)
        if not value:
            return
        item = (field_name, value)
        if item not in evidence:
            evidence.append(item)
        evidence_sources[item] = urls[page_name]

    def add_criterion(kind: str, label: str, value: str, page_name: str) -> None:
        value = _clean_preserving_lines(value)
        # Apply the observed FAQ repair at the final criterion boundary too.
        # This guards against markup extraction paths that preserve the joined
        # source token after an earlier normalization pass.
        value = re.sub(r"(?i)\barerequired\b", "are required", value)
        if not value:
            return
        # Collapse source-copy duplicates that differ only in punctuation,
        # spacing, or invisible formatting characters.
        def normalize_criterion(text: str) -> str:
            text = re.sub(r"(?i)^\s*(?:[a-z]\s*[\.\)]\s*|[\u2022•\-–]\s*)", "", text)
            return re.sub(r"[^a-z0-9]+", "", text.casefold())

        normalized = normalize_criterion(value)
        if any(
            old_kind == kind and old_label == label
            and normalize_criterion(old_value) == normalized
            for old_kind, old_label, old_value in criteria
        ):
            return
        item = (kind, label, value)
        criteria.append(item)
        criteria_sources[item] = urls[page_name]

    overview_root = roots["overview"]
    # Prefer a programme-purpose statement over historical background about
    # the bilateral initiative. If the page has no useful programme summary,
    # leave description empty rather than mislabel historical context.
    overview_items = _hec_visible_items(overview_root)
    description = next(
        (value for value in overview_items
         if len(value) >= 70
         and not re.search(r"(?i)\b(phase\s*[-–]?\s*\d|ECNEC|revised later|approved by ECNEC)\b", value)
         and re.search(r"(?i)(ph\.?d|doctoral).{0,100}(scholarship|study)|"
                       r"(scholarship|study).{0,100}(ph\.?d|doctoral)", value)
         and re.search(r"(?i)(pakistani students|students from pakistan|study in the united states)", value)),
        None,
    )
    description_evidence = description
    if not description:
        overview_text = " ".join(overview_items)
        description_evidence = next(
            (value for value in overview_items
             if re.search(
                 r"(?i)award\s+1,?000\s+ph\.?d\.?\s+scholarships?.{0,100}"
                 r"pakistani students.{0,100}us universities",
                 value,
             )),
            None,
        )
        if description_evidence:
            description = (
                "PhD scholarships for outstanding Pakistani students to pursue "
                "doctoral study at universities in the United States under the "
                "US–Pakistan Knowledge Corridor."
            )
    if description:
        description = description[:1200]
        # Evidence retains the exact official source wording; the displayed
        # summary may be a concise paraphrase grounded in that wording.
        add_evidence("description", description_evidence or description, "overview")

    # HEC's eligibility page uses ordinary paragraphs and list items rather
    # than semantic heading elements. Keep each source statement atomic.
    eligibility_items = _hec_visible_items(roots["eligibility"])
    active_category: str | None = None
    for value in eligibility_items:
        low = value.casefold()
        if re.search(r"(?i)category\s*ii\b", value):
            active_category = "Category II"
        elif re.search(r"(?i)category\s*i\b", value):
            active_category = "Category I"
        # HEC's general eligibility list may render this direct requirement
        # simply as "Pakistani/AJK nationals", without an applicant/must prefix.
        if re.search(r"(?i)pakistani\s*/?\s*aj\s*&?\s*k\s+nationals?\b", low) or (
            re.match(r"(?i)^\s*(?:be|must be|applicants? must be)\b", value)
            and re.search(r"(?i)pakistani\s*/?\s*aj\s*&?\s*k", low)
            and re.search(r"(?i)national|permanent resident|dual national", low)
        ):
            add_criterion("nationality", "Nationality", value, "eligibility")
        elif re.search(r"(?i)(four[- ]year|16 years|sixteen years|b\.?s\.?|b\.?sc|b\.?e\.?)", value) and re.search(r"(?i)(bachelor|education|degree)", value):
            add_criterion("academic_requirements", "Minimum education", value, "eligibility")
        elif re.search(r"(?i)(second division|second division|division)", value):
            add_criterion("academic_requirements", "Academic record", value, "eligibility")
        elif re.search(r"(?i)\b(age|years?|regular government|all other applicants)\b", value) and re.search(r"\b(40|35)\b", value):
            # Some HEC page layouts put both age bands in one paragraph.
            # Emit one clearly labelled criterion per threshold so neither
            # applicant group disappears during extraction.
            age_bands = set(re.findall(r"\b(40|35)\s*(?:years?|yrs?)\b", value, re.I))
            if not age_bands:
                age_bands = set(re.findall(r"\b(40|35)\b", value))
            for age in sorted(age_bands, key=int, reverse=True):
                age_label = (
                    "Maximum age – specified public-sector applicants"
                    if age == "40"
                    else "Maximum age – all other applicants"
                )
                add_criterion("age_limit", age_label, value, "eligibility")
        elif re.search(r"(?i)(another scholarship|any other scholarship|availing.*scholarship)", value):
            add_criterion("ineligibility", "Other scholarship", value, "eligibility")
        elif re.search(r"(?i)(ph\.?d holders?|already.*ph\.?d|doctoral degree holders?|those having ph\.?d\s+degree)", value):
            add_criterion("ineligibility", "Existing PhD holders", value, "eligibility")
        elif re.search(r"(?i)(category\s*i\b|top\s*50|qs.*50)", value) and (
            re.search(r"(?i)(secured admission|admission in|must have|must secure)", value)
            or not value.rstrip().endswith(":")
        ):
            add_criterion(
                "category_i_eligibility", "Category I – admission to a QS top-50 US university",
                value, "eligibility",
            )
        elif re.search(r"(?i)(category\s*ii\b|51\s*[-–]\s*100|qs.*100)", value) and (
            re.search(r"(?i)(secured admission|admission in|must have|must secure)", value)
            or not value.rstrip().endswith(":")
        ):
            # Eligibility page is authoritative for the 51–100 range. Do not
            # replace it with the malformed phrase in the FAQ page.
            add_criterion(
                "category_ii_eligibility", "Category II – admission to a QS 51–100 US university",
                value, "eligibility",
            )
        elif re.search(r"(?i)(gre|hat).*(300|60\s*%)|(300|60\s*%).*(gre|hat)", value):
            score_label = (
                f"GRE or HAT score – {active_category}"
                if active_category else "GRE or HAT score"
            )
            add_criterion("academic_requirements", score_label, value, "eligibility")
        elif (
            len(value) > 35
            and not re.search(
                r"(?i)^(?:those who satisfy|for this category.*prospective applicant|"
                r"the following requirements|eligibility criteria)\b",
                value.strip(),
            )
            and re.search(r"(?i)(eligible|applicant|admission|university|degree)", value)
        ):
            add_criterion("eligibility", "Eligibility", value, "eligibility")

    # FAQ provides additional requirements and clarifications, but only capture
    # explicit rules; questions and unrelated process commentary are not criteria.
    if "faq" in roots:
        for value in _hec_visible_items(roots["faq"]):
            if re.search(r"(?i)(toefl|ielts).*(not required)|(not required).*(toefl|ielts)", value):
                add_criterion("language_requirements", "English-language tests", value, "faq")
            elif re.search(r"(?i)\bJ[- ]?1\b", value) and re.search(r"(?i)(visa|only)", value):
                add_criterion("post_selection_requirement", "Visa requirement", value, "faq")
            elif re.search(r"(?i)(return to pakistan|serve.*years|bond|contract)", value):
                add_criterion("post_selection_requirement", "Post-study obligation", value, "faq")
            elif (
                re.search(
                    r"(?i)(?:2\s*nd|second)\s*(?:/|,|and|or)\s*(?:3\s*rd|third)\s*division|"
                    r"(?:3\s*rd|third)\s*(?:/|,|and|or)\s*(?:2\s*nd|second)\s*division",
                    value,
                )
                and re.search(r"(?i)(academic career|entire career|throughout.*career|all.*career|degree)", value)
            ):
                add_criterion("academic_requirements", "Academic record – FAQ clarification", value, "faq")
            elif re.search(r"(?i)(gre|hat).*(300|60\s*%)|(300|60\s*%).*(gre|hat)", value) and re.search(
                r"(?i)all candidates|all applicants|every candidate|every applicant", value
            ):
                add_criterion("academic_requirements", "GRE or HAT score – all applicants", value, "faq")
            elif re.search(r"(?i)(confirmed admission|domicile|passport|attested academic)", value):
                add_criterion("required_documents", "Application requirements", value, "faq")

    # The FAQ says the GRE/HAT threshold applies to every candidate, independently
    # of university admission. Keep that shared rule once; retain the separate
    # Category I/II university-admission conditions.
    if any(
        kind == "academic_requirements" and label == "GRE or HAT score – all applicants"
        for kind, label, _value in criteria
    ):
        retained = []
        for item in criteria:
            kind, label, _value = item
            if (
                kind == "academic_requirements"
                and "GRE or HAT score" in label
                and label != "GRE or HAT score – all applicants"
            ):
                # Category headings are not consistently exposed in HEC's
                # page markup, so labels may be Category I, Category II, or
                # generic. The FAQ's all-applicant clarification supersedes
                # every narrower duplicate score label.
                criteria_sources.pop(item, None)
            else:
                retained.append(item)
        criteria = retained

    # Keep category-specific tuition separate from benefits shared by both categories.
    # Preserve the official wording; never calculate a combined funding total.
    category_i_funding: list[str] = []
    category_ii_funding: list[str] = []
    shared_funding: list[str] = []
    if "faq" in roots:
        for value in _hec_visible_items(roots["faq"]):
            if not re.search(
                r"(?i)(USD|PKR|tuition|stipend|health insurance|airfare|fully funded)",
                value,
            ):
                continue
            is_tuition = bool(re.search(r"(?i)tuition", value))
            is_category_i = bool(re.search(r"(?i)category\s*i\b", value))
            is_category_ii = bool(re.search(r"(?i)category\s*ii\b", value))
            # The official FAQ may state the tuition amounts without repeating
            # the category name in the same paragraph. Preserve its explicit
            # distinction: fully funded tuition is Category I; tuition capped
            # at USD 12,000 is Category II.
            if is_category_i or (is_tuition and re.search(r"(?i)fully funded", value)):
                category_i_funding.append(value)
            elif is_category_ii or (
                is_tuition
                and re.search(r"(?i)up to\s+USD\s*12,?000", value)
            ):
                category_ii_funding.append(value)
            else:
                shared_funding.append(value)

    funding_sections = []
    if category_i_funding:
        funding_sections.append(
            "Category I (QS 1–50):\n" + "\n".join(dict.fromkeys(category_i_funding))
        )
    if category_ii_funding:
        funding_sections.append(
            "Category II (QS 51–100):\n" + "\n".join(dict.fromkeys(category_ii_funding))
        )
    if shared_funding:
        funding_sections.append(
            "Benefits stated without a category restriction:\n"
            + "\n".join(dict.fromkeys(shared_funding))
        )
    if funding_sections:
        fields["funding_summary"] = "\n\n".join(funding_sections)[:4000]
        add_evidence("funding_summary", fields["funding_summary"], "faq")

    # Only accept the portal when the official how-to page links to it.
    if "how_to_apply" in roots:
        portal_links = []
        for anchor in roots["how_to_apply"].find_all("a", href=True):
            target = urljoin(urls["how_to_apply"], str(anchor.get("href", "")).strip())
            parsed = urlparse(target)
            if parsed.scheme == "https" and parsed.hostname == "scholarship.hec.gov.pk":
                portal_links.append(target)
        if portal_links:
            fields["application_url"] = sorted(set(portal_links))[0]
            add_evidence("application_url", fields["application_url"], "how_to_apply")

    if "priority_subjects" in roots:
        relevant = _hec_priority_subject_items(roots["priority_subjects"])
        if relevant:
            value = "\n".join(relevant)[:4000]
            fields["priority_subject_areas"] = value
            add_evidence("priority_subject_areas", value, "priority_subjects")

    # The landing page's generic "open" wording is not a dated intake notice.
    # Without a verified current advertisement, status remains unknown.
    fields["application_status"] = "unknown"
    add_evidence("study_level", "PhD", "overview")
    add_evidence("study_destination", "United States", "overview")
    add_evidence("application_status", "No current intake advertisement was established by the programme pages inspected.", "overview")

    provider = "Higher Education Commission (HEC)"
    add_evidence("provider_name", provider, "overview")

    # Normalize every extracted field at the output boundary, preserving line breaks.
    for field_name, field_value in list(fields.items()):
        if isinstance(field_value, str):
            fields[field_name] = "\n".join(
                _clean(line) if line.strip() else ""
                for line in field_value.splitlines()
            ).strip()
    # Final output-boundary normalization: keep stored criteria/evidence
    # consistent with the already-normalized programme fields. Rebuild the
    # provenance maps alongside the values so repaired facts retain sources.
    normalized_criteria: list[tuple[str, str, str]] = []
    normalized_criteria_sources: dict[tuple[str, str, str], str] = {}
    for kind, label, value in criteria:
        cleaned_label = _clean_preserving_lines(label)
        cleaned_value = _clean_preserving_lines(value)
        item = (kind, cleaned_label, cleaned_value)
        if item not in normalized_criteria:
            normalized_criteria.append(item)
        source_url = criteria_sources.get((kind, label, value))
        if source_url:
            normalized_criteria_sources[item] = source_url

    normalized_evidence: list[tuple[str, str]] = []
    normalized_evidence_sources: dict[tuple[str, str], str] = {}
    for field_name, value in evidence:
        if field_name == "priority_subject_areas":
            cleaned_value = "\n".join(
                cleaned for line in value.splitlines()
                if (cleaned := _clean(line))
            )
        else:
            cleaned_value = _clean_preserving_lines(value)
        item = (field_name, cleaned_value)
        if cleaned_value and item not in normalized_evidence:
            normalized_evidence.append(item)
        source_url = evidence_sources.get((field_name, value))
        if source_url and cleaned_value:
            normalized_evidence_sources[item] = source_url

    return ExtractedPage(
        _clean(title), _clean(description) if description else None,
        _clean(provider) if provider else None, fields,
        normalized_criteria, normalized_evidence, "unknown", "student",
        normalized_evidence_sources, normalized_criteria_sources,
    )


async def _fetch_hec_knowledge_corridor(
    client: httpx.AsyncClient, overview_html: str, overview_url: str
) -> ExtractedPage | None:
    pages: dict[str, tuple[str, str]] = {
        "overview": (overview_html, overview_url)
    }
    for name, filename in HEC_KNOWLEDGE_CORRIDOR_PAGES.items():
        if name == "overview":
            continue
        url = urljoin(HEC_KNOWLEDGE_CORRIDOR_BASE, filename)
        html, error = await _fetch_page(
            client, url, allowed_source_url=HEC_KNOWLEDGE_CORRIDOR_BASE
        )
        if html:
            pages[name] = (html, url)
    return _parse_hec_knowledge_corridor(pages)



HEC_COMMONWEALTH_2027_URL = (
    "https://www.hec.gov.pk/english/HECAnnouncements/Pages/CW-Scholarship.aspx"
)


def _parse_hec_commonwealth_announcement(
    html: str, page_url: str = HEC_COMMONWEALTH_2027_URL
) -> ExtractedPage | None:
    """Extract the 2027–28 Commonwealth call from its official HEC announcement."""
    root = _hec_content_root(html)
    items = _hec_visible_items(root)
    body_text = _clean(root.get_text(" ", strip=True))
    if not items or not re.search(r"(?i)commonwealth.*2027\s*[-/]\s*28|2027\s*[-/]\s*28.*commonwealth", body_text):
        return None

    title = "Commonwealth Scholarship Programme (Master’s & PhD) for Academic Year 2027-28"
    provider = "Commonwealth Scholarship Commission (CSC)"
    fields: dict[str, str] = {
        "study_destination": "United Kingdom",
        "study_level": "Master's and PhD",
    }
    evidence: list[tuple[str, str]] = []
    evidence_sources: dict[tuple[str, str], str] = {}
    criteria: list[tuple[str, str, str]] = []
    criteria_sources: dict[tuple[str, str, str], str] = {}

    def add_evidence(name: str, value: str) -> None:
        value = _clean_preserving_lines(value)
        if not value:
            return
        item = (name, value)
        if item not in evidence:
            evidence.append(item)
        evidence_sources[item] = page_url

    def add_criterion(kind: str, label: str, value: str) -> None:
        value = _clean_preserving_lines(value)
        if not value:
            return
        existing_index = next(
            (index for index, old in enumerate(criteria)
             if old[0] == kind and old[1] == label),
            None,
        )
        if existing_index is not None:
            old_kind, old_label, old_value = criteria[existing_index]
            if value.casefold() not in old_value.casefold():
                merged = _clean(old_value + " " + value)
                old_item = (old_kind, old_label, old_value)
                new_item = (old_kind, old_label, merged)
                criteria[existing_index] = new_item
                criteria_sources.pop(old_item, None)
                criteria_sources[new_item] = page_url
            return
        item = (kind, label, value)
        criteria.append(item)
        criteria_sources[item] = page_url

    # Use the actual course-of-study description, not the introductory
    # nominating-agency paragraph, as the scholarship description.
    description = next(
        (item for item in items
         if re.search(r"(?i)full[- ]time taught master", item)
         and re.search(r"(?i)phd", item)
         and re.search(r"(?i)university|study", item)),
        None,
    )
    if description:
        add_evidence("description", description[:1600])
    add_evidence("provider_name", provider)
    add_evidence("study_destination", "United Kingdom")
    add_evidence("study_level", "Master's and PhD")

    # Preserve each explicit HEC requirement as a separate criterion with the
    # announcement URL as its provenance.
    for item in items:
        low = item.casefold()
        if (re.match(r"(?i)^\s*(?:be|must be|applicants? must be)\b", item)
            and re.search(r"(?i)\b(pakistani|ajk)\b", item)
            and re.search(r"(?i)\b(nationals?|citizens?|residents?)\b", item)):
            add_criterion("nationality", "Nationality and residency", item)
        elif re.search(r"no upper age limit", low):
            add_criterion("age_limit", "Age limit", item)
        elif re.search(r"master", low) and re.search(r"16 years", low) and re.search(r"first division", low):
            add_criterion("academic_requirements", "Master's degree requirement", item)
        elif re.search(r"phd", low) and re.search(r"17\s*/?\s*18 years", low) and re.search(r"first division", low):
            add_criterion("academic_requirements", "PhD degree requirement", item)
        elif re.search(r"second\s*/\s*third division|second/third division", low) and re.search(r"terminal|latest|last degree", low):
            add_criterion("academic_requirements", "Terminal-degree division requirement", item)
        elif "result-awaiting" in low or ("result awaiting" in low):
            add_criterion("academic_requirements", "Result-awaiting candidates", item)
        elif re.search(r"\bhat\b", low) and re.search(r"60\s*(?:out of 100|/100)", low):
            add_criterion("academic_requirements", "Minimum HAT score", item)
        elif re.search(r"hat[- ]?(?:i|ii|iii|iv)\b", low) and re.search(r"only|acceptable|categories", low):
            add_criterion("academic_requirements", "Accepted HAT categories", item)
        elif re.search(r"hat", low) and re.search(r"october 25,? 2024|25 october 2024", low):
            add_criterion("academic_requirements", "HAT score validity", item)
        elif re.search(r"merit", low) and re.search(r"hat score", low):
            add_criterion("selection_criteria", "Merit calculation", item)
        elif re.search(r"same test score|tie", low) and re.search(r"percentage|last completed degree", low):
            add_criterion("selection_criteria", "Tie-break rule", item)
        elif re.search(r"female|45\s*%", low) and re.search(r"nomination", low):
            add_criterion("selection_criteria", "Female nomination representation", item)
        elif (
            re.search(r"both.*(?:hec|commonwealth).*portal|both websites", low)
            or (
                re.search(r"\b(required|must|sole responsibility|ensure)\b", low)
                and re.search(r"\b(application|apply|submit)\w*\b", low)
                and re.search(r"\b(commonwealth and hec|hec and commonwealth)\b", low)
                and re.search(r"\b(portal|website)s?\b", low)
            )
        ):
            add_criterion("application_requirements", "Dual-portal application", item)
        elif re.search(r"final selection", low) and re.search(r"commonwealth scholarship commission", low):
            statements = _split_criteria_statements(item)
            nomination_statement = next(
                (
                    statement for statement in statements
                    if re.search(r"(?i)nomination process", statement)
                    and re.search(r"(?i)\bhec\b", statement)
                ),
                None,
            )
            final_statement = next(
                (
                    statement for statement in statements
                    if re.search(r"(?i)final selection", statement)
                    and re.search(r"(?i)commonwealth scholarship commission", statement)
                    # A later "does not guarantee" sentence repeats the same
                    # authority rather than adding a distinct selection rule.
                    and not re.search(r"(?i)does not guarantee", statement)
                ),
                None,
            )
            # Keep one HEC nomination statement and one CSC final-selection
            # statement. Ignore repeated paraphrases in the same source block.
            authority_parts = list(dict.fromkeys(
                part for part in (nomination_statement, final_statement) if part
            ))
            if authority_parts:
                add_criterion(
                    "selection_process",
                    "Final selection authority",
                    " ".join(authority_parts),
                )
        elif re.search(r"nomination process", low) and re.search(r"hec", low):
            for statement in _split_criteria_statements(item):
                if re.search(r"(?i)nomination process", statement) and re.search(r"(?i)\bhec\b", statement):
                    add_criterion("selection_process", "HEC nomination role", statement)
        # Development themes are programme context, not individual eligibility
        # conditions. They are stored separately below, never as criteria.

    # Capture the exact closing-date statement. The date is explicit on this
    # official page, so application status can be calculated from the date.
    deadline_item = next(
        (item for item in items if re.search(r"(?i)(closing date|application deadline|deadline)", item)
         and DATE_PATTERN.search(item)),
        None,
    )
    if deadline_item:
        date_match = DATE_PATTERN.search(deadline_item)
        fields["deadline_text"] = deadline_item[:500]
        add_evidence("deadline_text", deadline_item)
    else:
        date_match = None

    # Keep both CSC programme routes as evidence. The HEC portal is the
    # single canonical application_url field; both submissions are required.
    csc_urls: list[str] = []
    hec_urls: list[str] = []
    for anchor in root.find_all("a", href=True):
        target = urljoin(page_url, str(anchor.get("href", "")).strip())
        parsed = urlparse(target)
        if parsed.scheme != "https":
            continue
        host = (parsed.hostname or "").casefold()
        if host == "cscuk.fcdo.gov.uk" and "/scholarships/" in parsed.path:
            if target not in csc_urls:
                csc_urls.append(target)
        elif host == "scholarship.hec.gov.pk":
            if target not in hec_urls:
                hec_urls.append(target)

    if hec_urls:
        fields["application_url"] = hec_urls[0]
    for url in csc_urls:
        add_evidence("application_portal", url)
    for url in hec_urls:
        add_evidence("application_portal", url)

    # Record development themes as factual context, not as eligibility rules.
    theme_items = [
        item for item in items
        if re.search(r"(?i)(science and technology for development|strengthening health systems|"
                     r"innovation and entrepreneurship|global peace|resilience and response|"
                     r"access, inclusion and opportunity)", item)
    ]
    if theme_items:
        theme_items = [_clean_preserving_lines(item) for item in theme_items]
        fields["development_themes"] = "\n".join(theme_items)[:2000]
        add_evidence("development_themes", fields["development_themes"])

    deadline_date = _parse_deadline_date(fields.get("deadline_text"))
    if deadline_date:
        fields["deadline_date"] = deadline_date
        add_evidence("deadline_date", deadline_date)
    application_status = _classify_application_status(body_text, deadline_date)
    fields["application_status"] = application_status
    add_evidence("application_status", application_status)

    # Normalize every field and criterion while preserving provenance and line breaks.
    for field_name, field_value in list(fields.items()):
        if isinstance(field_value, str):
            fields[field_name] = "\n".join(
                _clean(line) if line.strip() else ""
                for line in field_value.splitlines()
            ).strip()

    normalized_criteria: list[tuple[str, str, str]] = []
    normalized_criteria_sources: dict[tuple[str, str, str], str] = {}
    for kind, label, value in criteria:
        item = (kind, _clean_preserving_lines(label), _clean_preserving_lines(value))
        if item not in normalized_criteria:
            normalized_criteria.append(item)
        source_url = criteria_sources.get((kind, label, value))
        if source_url:
            normalized_criteria_sources[item] = source_url

    normalized_evidence: list[tuple[str, str]] = []
    normalized_evidence_sources: dict[tuple[str, str], str] = {}
    for field_name, value in evidence:
        cleaned_value = _clean_preserving_lines(value)
        item = (field_name, cleaned_value)
        if cleaned_value and item not in normalized_evidence:
            normalized_evidence.append(item)
        source_url = evidence_sources.get((field_name, value))
        if source_url and cleaned_value:
            normalized_evidence_sources[item] = source_url

    return ExtractedPage(
        _clean_preserving_lines(title),
        _clean_preserving_lines(description) if description else None,
        _clean_preserving_lines(provider), fields, normalized_criteria, normalized_evidence,
        application_status, "student", normalized_evidence_sources, normalized_criteria_sources,
    )


def augment_curated_programme(
    parsed: ExtractedPage | None,
    html: str,
    page_url: str,
    candidate_title: str | None = None,
    provider_name: str | None = None,
) -> ExtractedPage | None:
    """Apply source-specific, evidence-checked rules in both legacy and live discovery.

    If the generic parser cannot classify a curated page, a narrowly allow-listed
    augmenter may still build a record from facts it can verify in that page.
    No record is returned from this fallback unless it produces eligibility criteria.
    """
    normalized_url = page_url.rstrip("/")
    augmenters = (
        (REGENSBURG_DEUTSCHLANDSTIPENDIUM_URL, _augment_regensburg_deutschlandstipendium),
        (GOETTINGEN_DEUTSCHLANDSTIPENDIUM_URL, _augment_goettingen_deutschlandstipendium),
        (GOETTINGEN_NIEDERSACHSENSTIPENDIUM_URL, _augment_goettingen_niedersachsenstipendium),
        (GOETTINGEN_EMERGENCY_GRANT_URL, _augment_goettingen_emergency_grant),
        (GOETTINGEN_ACADEMIC_BURSARY_URL, _augment_goettingen_academic_bursary),
        (AVICENNA_INTERNATIONAL_PROGRAMME_URL, _augment_avicenna_international_programme),
        (VILLIGST_STUDENT_SCHOLARSHIP_URL, _augment_villigst_student_scholarship),
        (VILLIGST_DOCTORAL_SCHOLARSHIP_URL, _augment_villigst_doctoral_scholarship),
        (TUEBINGEN_DEUTSCHLANDSTIPENDIUM_URL, _augment_tuebingen_deutschlandstipendium),
        (KLU_DEUTSCHLANDSTIPENDIUM_URL, _augment_klu_deutschlandstipendium),
        (OSKAR_KARL_FORSTER_URL, _augment_oskar_karl_forster),
        (KIEL_DEUTSCHLANDSTIPENDIUM_URL, _augment_kiel_deutschlandstipendium),
        (HAW_KIEL_DEUTSCHLANDSTIPENDIUM_URL, _augment_haw_kiel_deutschlandstipendium),
        (FU_BERLIN_DEUTSCHLANDSTIPENDIUM_URL, _augment_fu_berlin_deutschlandstipendium),
        (ROMANA_SCHOTT_URL, _augment_romana_schott),
        (SCIENTIA_SCHOLARSHIP_URL, _augment_scientia_scholarship),
        (HUMBOLDT_RESEARCH_FELLOWSHIP_URL, _augment_humboldt_research_fellowship),
        (AMEND_SCHOLARSHIP_URL, _augment_amend_medical_scholarship),
    )
    augmenter = next(
        (function for url, function in augmenters if normalized_url == url.rstrip("/")),
        None,
    )
    if augmenter is None:
        return parsed

    created_fallback = parsed is None
    if parsed is None:
        parsed = ExtractedPage(
            title=_clean(candidate_title or "") or normalized_url,
            description=None,
            provider_name=_clean(provider_name or "") or None,
            fields={},
            criteria=[],
            evidence=[],
            application_status="unknown",
            applicant_category="student",
        )

    parsed = augmenter(parsed, html, page_url)
    if created_fallback and not parsed.criteria:
        return None
    return parsed


def _is_hec_knowledge_corridor_overview_url(url: str) -> bool:
    """Recognize only the official HEC host and expected corridor overview path."""
    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").casefold().rstrip(".")
        path = parsed.path.casefold()
        return (
            hostname in {"hec.gov.pk", "www.hec.gov.pk"}
            and "/us-pakcorridor/pages/" in path
            and path.endswith("/default.aspx")
        )
    except ValueError:
        return False


def _safe_official_origin(url: str) -> tuple[str, int] | None:
    """Normalize a public HTTPS origin, rejecting IP literals and nonstandard ports."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port
        if (
            parsed.scheme.casefold() != "https"
            or not host
            or parsed.username
            or parsed.password
            or port not in (None, 443)
        ):
            return None
        normalized_host = host.encode("idna").decode("ascii").casefold().rstrip(".")
        if (
            not normalized_host
            or normalized_host == "localhost"
            or normalized_host.endswith((".localhost", ".local", ".internal"))
            or "." not in normalized_host
        ):
            return None
        try:
            ipaddress.ip_address(normalized_host)
        except ValueError:
            pass
        else:
            return None
        return normalized_host, 443
    except (UnicodeError, ValueError):
        return None


DAAD_REDIRECT_HOSTS = frozenset({
    "daad.de",
    "www.daad.de",
    "www2.daad.de",
    "daad.pk",
    "www.daad.pk",
})
GOETTINGEN_REDIRECT_HOSTS = frozenset({
    "uni-goettingen.de",
    "www.uni-goettingen.de",
})


def _is_permitted_official_origin(
    allowed_origin: tuple[str, int] | None,
    candidate_origin: tuple[str, int] | None,
) -> bool:
    """Share the same-origin and exact DAAD HTTPS redirect policy across fetchers."""
    if allowed_origin is None or candidate_origin is None:
        return False
    if allowed_origin == candidate_origin:
        return True
    same_https_port = allowed_origin[1] == candidate_origin[1] == 443
    daad_alias = (
        allowed_origin[0] in DAAD_REDIRECT_HOSTS
        and candidate_origin[0] in DAAD_REDIRECT_HOSTS
    )
    goettingen_alias = (
        allowed_origin[0] in GOETTINGEN_REDIRECT_HOSTS
        and candidate_origin[0] in GOETTINGEN_REDIRECT_HOSTS
    )
    return same_https_port and (daad_alias or goettingen_alias)


async def _fetch_page(
    client: httpx.AsyncClient,
    url: str,
    allowed_source_url: str | None = None,
) -> tuple[str | None, str | None]:
    origin = _safe_official_origin(url)
    allowed_origin = _safe_official_origin(allowed_source_url) if allowed_source_url else origin
    if origin is None or allowed_origin is None or origin != allowed_origin:
        return None, "Candidate URL is outside its configured official HTTPS origin."
    try:
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                return None, f"HTTP {response.status_code}"
            if _safe_official_origin(str(response.url)) != origin:
                return None, "Cross-origin redirect was not followed."
            if "text/html" not in response.headers.get("content-type", "").lower():
                return None, "Candidate did not return HTML."
            length = response.headers.get("content-length")
            if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
                return None, "Page exceeds the response size limit."
            chunks = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    return None, "Page exceeded the response size limit."
                chunks.append(chunk)
            body = b"".join(chunks)
            try:
                decoded = body.decode(response.encoding or "utf-8", errors="replace")
            except LookupError:
                # A malformed or unsupported charset label must not abort the
                # entire live-source scan; UTF-8 replacement decoding is safe.
                decoded = body.decode("utf-8", errors="replace")
            return decoded, None
    except httpx.TimeoutException:
        return None, "Request timed out."
    except httpx.HTTPError as exc:
        return None, f"HTTP request failed: {type(exc).__name__}"


async def extract_candidate_details(
    reprocess: bool = False,
    candidate_ids: list[int] | None = None,
) -> list[dict]:
    """Visit candidates, optionally restricting work to an explicit ID allow-list."""
    if candidate_ids is not None:
        if reprocess:
            raise ValueError("Use either global reprocess or targeted candidate_ids, not both.")
        candidate_ids = list(dict.fromkeys(int(value) for value in candidate_ids))
        if not candidate_ids:
            return []
    with get_connection() as connection:
        if reprocess:
            # Preserve historical rows and evidence. Re-run candidates and update
            # matching records in place; rejected pages remain auditable.
            connection.execute("DELETE FROM extraction_attempts")
            connection.execute("UPDATE discovery_candidates SET status = 'candidate'")
        candidate_filter = ""
        candidate_params: tuple = ()
        if candidate_ids is not None:
            placeholders = ",".join("?" for _ in candidate_ids)
            candidate_filter = f" AND c.id IN ({placeholders})"
            candidate_params = tuple(candidate_ids)
        candidates = [dict(row) for row in connection.execute(
            """SELECT c.id, c.source_id, c.title AS candidate_title, c.candidate_url,
                      s.official_url AS source_official_url
               FROM discovery_candidates c
               JOIN sources s ON s.id = c.source_id
               WHERE c.status = 'candidate'
                 AND NOT EXISTS (
                     SELECT 1 FROM extraction_attempts a
                     WHERE a.candidate_id = c.id
                       AND a.status <> 'failed'
                 )""" + candidate_filter + """ ORDER BY CASE
                   WHEN s.source_type = 'official_database' THEN 0
                   WHEN s.name LIKE 'DAAD%' THEN 1
                   ELSE 2
               END, c.id""",
            candidate_params,
        ).fetchall()]

    timeout = httpx.Timeout(15.0, connect=6.0)
    limits = httpx.Limits(max_connections=3, max_keepalive_connections=2)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    results = []
    async with httpx.AsyncClient(timeout=timeout, limits=limits, headers=headers,
                                 follow_redirects=False) as client:
        for candidate in candidates:
            html, error = await _fetch_page(
                client, candidate["candidate_url"], candidate["source_official_url"]
            )
            candidate_path = urlparse(candidate["candidate_url"]).path.casefold()
            is_hec_corridor_overview = _is_hec_knowledge_corridor_overview_url(
                candidate["candidate_url"]
            )
            is_hec_commonwealth_announcement = (
                (urlparse(candidate["candidate_url"]).hostname or "").casefold() == "www.hec.gov.pk"
                and candidate_path.endswith("/cw-scholarship.aspx")
                and "/hecannouncements/pages/" in candidate_path
            )
            if html and is_hec_corridor_overview:
                parsed = await _fetch_hec_knowledge_corridor(
                    client, html, candidate["candidate_url"]
                )
            elif html and is_hec_commonwealth_announcement:
                parsed = _parse_hec_commonwealth_announcement(
                    html, candidate["candidate_url"]
                )
            else:
                parsed = parse_scholarship_page(html, candidate["candidate_url"], candidate["candidate_title"]) if html else None
            if (
                parsed
                and (urlparse(candidate["candidate_url"]).hostname or "").casefold() == "www.fes.de"
                and urlparse(candidate["candidate_url"]).path.rstrip("/").casefold()
                == "/studienfoerderung/stipendium/stipendien-auszubildende"
            ):
                faq_html, _faq_error = await _fetch_page(
                    client, FES_APPRENTICESHIP_FAQ_URL
                )
                if faq_html:
                    parsed = _augment_fes_apprenticeship_faq(
                        parsed, faq_html, FES_APPRENTICESHIP_FAQ_URL
                    )

            if parsed or html:
                parsed = augment_curated_programme(
                    parsed,
                    html or "",
                    candidate["candidate_url"],
                    candidate.get("candidate_title"),
                )

            if (
                parsed
                and (urlparse(candidate["candidate_url"]).hostname or "").casefold() == "www.boell.de"
                and urlparse(candidate["candidate_url"]).path.rstrip("/").casefold()
                == "/en/scholarships"
            ):
                faq_html, _faq_error = await _fetch_page(client, HEINRICH_BOLL_FAQ_URL)
                application_html, _application_error = await _fetch_page(
                    client, HEINRICH_BOLL_APPLICATION_URL
                )
                if faq_html:
                    parsed = _augment_heinrich_boll_faq(
                        parsed,
                        faq_html,
                        application_html or "",
                        HEINRICH_BOLL_FAQ_URL,
                        HEINRICH_BOLL_APPLICATION_URL,
                    )

            if (
                parsed
                and (urlparse(candidate["candidate_url"]).hostname or "").casefold() == "www.evstudienwerk.de"
                and urlparse(candidate["candidate_url"]).path.rstrip("/").casefold()
                == "/english/scholarship-for-doctoral-students"
            ):
                faq_html, _faq_error = await _fetch_page(
                    client, VILLIGST_DOCTORAL_FAQ_URL
                )
                if faq_html:
                    parsed = _augment_villigst_doctoral_faq(
                        parsed, faq_html, VILLIGST_DOCTORAL_FAQ_URL
                    )

            status = "failed" if error else ("insufficient_evidence" if parsed is None else "extracted")
            message = error or (None if parsed else "Page was not classified as a specific opportunity or lacked explicit scholarship facts.")

            with get_connection() as connection:
                if parsed:
                    cursor = connection.execute(
                        """INSERT INTO scholarships
                           (source_id, title, provider_name, study_destination, funding_summary, application_url, deadline_text, deadline_date,
                            status, source_record_url, application_status, applicant_category)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'unverified', ?, ?, ?)
                           ON CONFLICT(source_id, source_record_url) DO UPDATE SET
                               title = excluded.title,
                               provider_name = excluded.provider_name,
                               country = NULL,
                               study_destination = excluded.study_destination,
                               application_url = excluded.application_url,
                               funding_summary = excluded.funding_summary,
                               deadline_text = excluded.deadline_text,
                               deadline_date = excluded.deadline_date,
                               status = 'unverified',
                               application_status = excluded.application_status,
                               applicant_category = excluded.applicant_category,
                               last_checked_at = CURRENT_TIMESTAMP,
                               updated_at = CURRENT_TIMESTAMP
                           RETURNING id""",
                        (candidate["source_id"], parsed.title, parsed.provider_name,
                         parsed.fields.get("study_destination"), parsed.fields.get("funding_summary"),
                         parsed.fields.get("application_url"), parsed.fields.get("deadline_text"),
                         _parse_deadline_date(parsed.fields.get("deadline_text")),
                         candidate["candidate_url"], parsed.application_status, parsed.applicant_category),
                    ).fetchone()
                    scholarship_id = cursor["id"]
                    # Evidence is append-only: preserve earlier source snapshots.
                    # Exact repeats are skipped by _save_evidence.
                    for evidence_item in parsed.evidence:
                        evidence_url = parsed.evidence_sources.get(
                            evidence_item, candidate["candidate_url"]
                        )
                        _save_evidence(
                            connection, scholarship_id, [evidence_item], evidence_url
                        )
                    connection.execute("DELETE FROM eligibility_criteria WHERE scholarship_id = ?", (scholarship_id,))
                    for criterion_type, label, requirement in parsed.criteria:
                        connection.execute(
                            """INSERT INTO eligibility_criteria
                               (scholarship_id, criterion_type, criterion_label,
                                requirement_text, is_mandatory, evidence_url)
                               VALUES (?, ?, ?, ?, ?, ?)""",
                            (scholarship_id, criterion_type, label, requirement,
                             int(_is_mandatory_criterion(criterion_type, requirement)),
                             parsed.criteria_sources.get(
                                 (criterion_type, label, requirement), candidate["candidate_url"]
                             )),
                        )
                    connection.execute("UPDATE discovery_candidates SET status = 'promoted' WHERE id = ?", (candidate["id"],))
                elif not error:
                    # A successfully fetched page that lacks opportunity evidence
                    # is rejected. A network/HTTP failure must not erase prior facts.
                    rejected_row = connection.execute(
                        """SELECT id FROM scholarships
                           WHERE source_id = ? AND source_record_url = ?""",
                        (candidate["source_id"], candidate["candidate_url"]),
                    ).fetchone()
                    if rejected_row:
                        scholarship_id = rejected_row["id"]
                        # Retain previously captured facts and evidence for audit history.
                        # The rejected trust status keeps this row out of the normal feed.
                        connection.execute(
                            """UPDATE scholarships SET status = 'rejected',
                               last_checked_at = CURRENT_TIMESTAMP,
                               updated_at = CURRENT_TIMESTAMP
                               WHERE id = ?""",
                            (scholarship_id,),
                        )
                    connection.execute("UPDATE discovery_candidates SET status = 'reviewed' WHERE id = ?", (candidate["id"],))
                connection.execute(
                    """INSERT INTO extraction_attempts (candidate_id, status, message)
                       VALUES (?, ?, ?)""",
                    (candidate["id"], status, message),
                )
            results.append({"candidate_id": candidate["id"], "title": candidate["candidate_title"],
                            "status": status, "message": message})
    return results
