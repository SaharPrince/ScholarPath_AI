"""Conservative, evidence-linked matching of a student profile to scholarships.

Profile data is evaluated in memory and is never written to the scholarship database.
Unknown or unsupported criteria are surfaced as needing review, never guessed.
"""
from __future__ import annotations

import ipaddress
import math
import re
import unicodedata
from urllib.parse import urlsplit
from typing import Any


def _number(value: Any) -> float | None:
    # Booleans are integers in Python, but are never valid measurements.
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _profile_number(
    profile: dict[str, Any],
    field: str,
    minimum: float,
    maximum: float,
) -> float | None:
    """Accept a numeric answer only when it falls inside the UI's valid domain."""
    number = _number(profile.get(field))
    if number is None or not minimum <= number <= maximum:
        return None
    return number


def _boolean(value: Any) -> bool | None:
    """Accept only actual JSON booleans; never interpret strings or numbers as consent/status."""
    return value if isinstance(value, bool) else None


def _text(value: Any) -> str:
    """Return text profile values safely; malformed JSON objects stay unknown."""
    return value.strip() if isinstance(value, str) else ""


def _contains_region_alias(text: str, aliases: tuple[str, ...]) -> bool:
    """Match region abbreviations as tokens, never as arbitrary substrings."""
    for alias in aliases:
        pattern = r"(?<![a-z0-9])" + re.escape(alias.casefold()) + r"(?![a-z0-9])"
        if re.search(pattern, text.casefold()):
            return True
    return False


def _safe_public_https_url(value: Any) -> str | None:
    """Expose only absolute public HTTPS links from the trusted scholarship catalogue."""
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    if "\\" in value or any(ord(char) < 32 or char.isspace() for char in value):
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if (
            parsed.scheme.casefold() != "https"
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or port not in (None, 443)
        ):
            return None
        normalized_host = host.encode("idna").decode("ascii").casefold().rstrip(".")
        if (
            normalized_host == "localhost"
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
        return value
    except (UnicodeError, ValueError):
        return None


def _result(state: str, explanation: str) -> dict[str, str]:
    return {"status": state, "explanation": explanation}


def _mandatory_state(criterion: dict[str, Any]) -> bool | None:
    """Return True/False for valid metadata, or None when classification is malformed."""
    if "is_mandatory" not in criterion:
        return True  # Backward compatibility for older catalogue rows.
    value = criterion["is_mandatory"]
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    return None


def _restricted_audience_study_levels(requirement_text: str) -> set[str]:
    """Extract study levels from an explicitly exclusive target-audience statement."""
    value = re.sub(r"\s+", " ", _text(requirement_text)).casefold()
    restrictive = re.search(
        r"\b(?:only|exclusively|restricted to|limited to|solely|"
        r"available only|available exclusively|open only|open exclusively|reserved for|"
        r"ausschließlich|ausschliesslich|nur|vorbehalten)\b",
        value,
    )
    if not restrictive:
        return set()

    # Require the level to describe applicants/students/candidates or a study
    # programme. A prerequisite degree mentioned in the same sentence alone
    # must not be mistaken for the audience being restricted.
    audience_suffix = r"(?:students?|applicants?|candidates?|researchers?|scholars?|fellows?|programme|program|degree programme|degree program)"
    patterns = {
        "phd": rf"\b(?:ph\.?d\.?|doctoral|doctorate)\s+{audience_suffix}\b|\b(?:promovierende|doktorand(?:innen|en)?)\b|\b{audience_suffix}\s+(?:for|in)\s+(?:a\s+)?(?:ph\.?d\.?|doctoral|doctorate)\b",
        "master": rf"\b(?:master(?:'s)?|postgraduate)(?:\s+(?:and|or)\s+(?:ph\.?d\.?|doctoral|doctorate))?\s+{audience_suffix}\b|\b(?:masterstudierende|masterstudent(?:innen|en)?)\b|\b{audience_suffix}\s+(?:for|in)\s+(?:a\s+)?(?:master(?:'s)?|postgraduate)\b",
        "bachelors": rf"\b(?:bachelor(?:'s)?|undergraduate)\s+{audience_suffix}\b|\b{audience_suffix}\s+(?:for|in)\s+(?:a\s+)?(?:bachelor(?:'s)?|undergraduate)\b",
        "intermediate": rf"\b(?:intermediate|hssc|higher secondary)\s+{audience_suffix}\b",
        "matric": rf"\b(?:matric|ssc|secondary school)\s+{audience_suffix}\b",
        "vocational_training": r"\b(?:apprentices?|vocational trainees?|auszubildende)\b",
    }
    return {
        level for level, pattern in patterns.items()
        if re.search(pattern, value, re.IGNORECASE)
    }


def _explicit_applicant_study_levels(value: str) -> set[str]:
    """Read study levels only when they are explicitly named as an applicant group."""
    level = (
        r"(?:bachelor(?:['’]s)?|undergraduate|master(?:['’]s)?|postgraduate|"
        r"ph\.?d\.?|doctoral|doctorate|intermediate|hssc|matric|ssc|"
        r"vocational(?:\s+training)?|ausbildung|apprenticeship|ms|mphil)"
    )
    pattern = re.compile(
        rf"\b(?:for|available to|open to|intended for|designed for|"
        rf"restricted to|limited to)\s+(?:both\s+)?"
        rf"(?P<levels>{level}(?:\s*(?:,|and|or|&|/)\s*(?:the\s+)?{level}){{0,5}})"
        rf"\s+(?:students?|applicants?|candidates?|scholars?)\b",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(value))
    if not matches:
        return set()
    groups = [match.group("levels") for match in matches]
    patterns = {
        "matric": r"\b(?:matric|ssc)\b",
        "intermediate": r"\b(?:intermediate|hssc)\b",
        "bachelors": r"\b(?:bachelor(?:['’]s)?|undergraduate)\b",
        "master": r"\b(?:master(?:['’]s)?|postgraduate|ms|mphil)\b",
        "phd": r"\b(?:ph\.?d\.?|doctoral|doctorate)\b",
        "vocational_training": r"\b(?:vocational(?:\s+training)?|ausbildung|apprenticeship)\b",
    }
    return {
        key for key, expression in patterns.items()
        if any(re.search(expression, group, re.IGNORECASE) for group in groups)
    }


def _target_study_level_key(value: Any) -> str | None:
    """Normalize the applicant's next intended study level for matching."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _text(value).casefold()).strip()
    aliases = {
        "matric": {"matric", "ssc", "secondary", "secondary school"},
        "intermediate": {"intermediate", "hssc", "college", "fa", "f a", "fsc", "f sc", "ics", "i com"},
        "bachelors": {"bachelor", "bachelors", "bachelor s", "undergraduate", "undergraduate degree", "bs", "b s"},
        "master": {"master", "masters", "master s", "postgraduate", "ms", "mphil", "m phil"},
        "phd": {"phd", "ph d", "doctoral", "doctorate"},
        "vocational_training": {"vocational training", "ausbildung", "apprenticeship", "vocational"},
    }
    for key, options in aliases.items():
        if normalized in options:
            return key
    return None


_EXPERIENCE_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}


def _minimum_experience_years(text: str) -> float | None:
    """Read explicit numeric or common written-English year thresholds."""
    match = re.search(
        r"\b(?:at least|minimum(?: of)?|a minimum of|no less than)?\s*"
        r"(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
        r"nineteen|twenty)\s+years?\b",
        text,
        re.I,
    )
    if not match:
        return None
    token = match.group(1).casefold()
    if token in _EXPERIENCE_NUMBER_WORDS:
        return float(_EXPERIENCE_NUMBER_WORDS[token])
    try:
        value = float(token)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def _requires_post_degree_experience(text: str) -> bool:
    """Detect explicit wording that counts experience only after a first degree."""
    return bool(re.search(
        r"\bafter\s+(?:(?:completing|obtaining|earning)\s+)?"
        r"(?:the\s+)?(?:first|initial|bachelor'?s?|undergraduate)\s+"
        r"(?:academic\s+)?(?:university\s+)?(?:degree|qualification)\b",
        text,
        re.I,
    ))


def evaluate_criterion(criterion: dict[str, Any], profile: dict[str, Any]) -> dict[str, str]:
    """Return pass/fail/unknown for one mandatory criterion."""
    kind = _text(criterion.get("criterion_type")).lower()
    label = _text(criterion.get("criterion_label"))
    text = re.sub(r"\s+", " ", _text(criterion.get("requirement_text"))).strip()
    lower = f"{label} {text}".lower()

    # Older catalogue rows may omit this flag, so absence retains the
    # historical mandatory default. When present, however, accept only actual
    # booleans or SQLite's integer 0/1 representation. A string such as
    # "false" is malformed metadata, not permission to evaluate a preference
    # as a hard eligibility gate.
    mandatory = _mandatory_state(criterion)
    if mandatory is None:
        return _result("unknown", "The provider's requirement classification needs review; no eligibility decision was inferred.")
    if kind in {"selection_criteria", "selection_process"} or mandatory is False:
        return _result("informational", "This is selection or programme information, not a mandatory eligibility check.")

    # Sensitive circumstances are not collected or inferred by this matcher.
    if re.search(
        r"(?i)financial(?:ly)?\s+(?:need|needy|disadvantaged|hardship)|"
        r"financial\s+(?:circumstances|situation|hardship|challenges?)|"
        r"low[- ]income|means[- ]tested|means\s+test|indigence|poverty|economically\s+disadvantaged|"
        r"household\s+income|"
        r"parent(?:s|al)?\s+income|baf[oö]g|income\s+assessment|"
        r"finanzielle\s+(?:bed[uü]rftigkeit|notlage|lage|schwierigkeiten)|"
        r"einkommensverh[aä]ltnisse|familien(?:-)?einkommen|haushaltseinkommen|elterneinkommen|"
        r"einkommensschwach|soziale\s+bed[uü]rftigkeit",
        lower,
    ):
        return _result(
            "unknown",
            "The provider assesses financial need separately. This matcher does not ask for income, family finances, or financial documents; review the official provider's confidential process.",
        )

    if re.search(
        r"(?i)\b(?:refugee|asylum\s+(?:seeker|status)|disabilit(?:y|ies)|disabled|"
        r"chronic\s+illness|medical\s+(?:condition|history)|health\s+(?:condition|status)|"
        r"diagnos(?:is|ed)|religion|religious|denomination|faith\s+(?:affiliation|identity|membership)|"
        r"race|racial|ethnic(?:ity|\s+group|\s+background)?|caste|"
        r"muslim|christian|protestant|catholic|jewish|judaism|buddhist|buddhism|hindu|hinduism|"
        r"sikh|sikhism|orthodox|anglican|church\s+membership|church\s+member|"
        r"members?\s+of\s+(?:a|the)\s+church|"
        r"political\s+(?:engagement|activity|activities|party|affiliation|membership)|"
        r"members?\s+of\s+(?:a|the)\s+political\s+part(?:y|ies)|"
        r"politisch(?:es|er|e)?\s+engagement|politische\s+partei|parteimitglied|"
        r"parteizugehoerigkeit|parteizugehörigkeit|politische\s+ueberzeugung|politische\s+überzeugung|"
        r"konfession(?:ell|elle|eller|ellen)?|glaubensgemeinschaft|religioese\s+gemeinschaft|"
        r"religionszugehoerigkeit|religionszugehörigkeit|kirchenmitgliedschaft|kirchenzugehoerigkeit|"
        r"kirchenzugehörigkeit|mitglied(?:er|schaft)\s+(?:einer|der)\s+kirche|weltanschauung|"
        r"geschlecht(?:sidentitaet|szugehoerigkeit)?|geschlechtsidentitaet|geschlechtsidentität|sexuelle\s+orientierung|"
        r"weiblich|maennlich|männlich|intergeschlechtlich|trans(?:sexuell|identitaet|identität)|"
        r"geschlechtliche\s+identit[aä]t|"
        r"alleinerziehend|alleinerziehende|betreuungspflicht(?:en)?|pflegeverantwortung|"
        r"pflege von\s+(?:kindern|angeh[oö]rigen)|minderj[aä]hrige\s+kinder|"
        r"sexual\s+orientation|gender\s+identity|"
        r"gender|women|woman|female|men|man|male|transgender|non[- ]?binary|single\s+parent|"
        r"minor\s+child(?:ren)?|caregiv(?:er|ing)|care\s+responsibilit(?:y|ies)|"
        r"family\s+responsibilit(?:y|ies)|social\s+democra(?:cy|tic)|"
        r"political\s+(?:beliefs?|ideolog(?:y|ies)|alignment)|gesellschaftspolitisch|werte[n]?\s+der\s+sozialen\s+demokratie)\b",
        lower,
    ):
        return _result(
            "unknown",
            "The provider lists a personal, political, or sensitive circumstance for this opportunity. This matcher does not ask you to disclose it; review the official condition privately with the provider.",
        )

    if kind == "target_audience":
        restricted_levels = _restricted_audience_study_levels(text)
        if restricted_levels:
            target_level = _target_study_level_key(profile.get("target_study_level"))
            if target_level is None:
                return _result(
                    "unknown",
                    "Choose your intended study level to check this scholarship's restricted applicant group.",
                )
            if target_level in restricted_levels:
                return _result(
                    "pass",
                    "Your intended study level matches the provider's restricted applicant group.",
                )
            names = {
                "matric": "Matric / secondary",
                "intermediate": "Intermediate",
                "bachelors": "Bachelor's / undergraduate",
                "master": "Master's / postgraduate",
                "phd": "PhD / doctoral",
                "vocational_training": "vocational training",
            }
            allowed = ", ".join(names[level] for level in sorted(restricted_levels))
            return _result(
                "fail",
                f"This opportunity is restricted to {allowed} applicants, not your selected study level.",
            )
        return _result(
            "unknown",
            "The provider restricts the target audience, but the audience is not a study level this matcher can safely compare. Review the official condition.",
        )

    # Named-university enrolment is distinct from enrolment in a country.
    source_text = f"{label} {text}"
    institution_match = re.search(
        r"(?:enrolled|registered|matriculated|students?)\s+(?:at|in)\s+(?:the\s+)?"
        r"([A-Z][A-Za-zÀ-ÿ0-9&.'-]*(?:\s+(?:of|the|and|[A-Z][A-Za-zÀ-ÿ0-9&.'-]*)){0,5})",
        source_text,
    )
    if not institution_match:
        institution_match = re.search(
            r"eingeschrieben\s+an\s+der\s+"
            r"([A-Z][A-Za-zÀ-ÿ0-9&.'-]*(?:\s+(?:of|the|and|[A-Z][A-Za-zÀ-ÿ0-9&.'-]*)){0,5})",
            source_text,
        )
    institution_clause = ""
    if institution_match:
        clause_start = max(
            source_text.rfind(".", 0, institution_match.start()),
            source_text.rfind(";", 0, institution_match.start()),
            source_text.rfind("!", 0, institution_match.start()),
            source_text.rfind("?", 0, institution_match.start()),
        ) + 1
        clause_ends = [
            position for position in (
                source_text.find(".", institution_match.end()),
                source_text.find(";", institution_match.end()),
                source_text.find("!", institution_match.end()),
                source_text.find("?", institution_match.end()),
            )
            if position >= 0
        ]
        clause_end = min(clause_ends) if clause_ends else len(source_text)
        institution_clause = source_text[clause_start:clause_end]

    if institution_match and not re.search(
        r"\b(?:not eligible|ineligible|excluded|not entitled|not funded|cannot be funded|not accepted)\b",
        institution_clause,
        re.IGNORECASE,
    ):
        required_institution = institution_match.group(1).strip(" .,:;")
        if not re.fullmatch(
            r"(?i)(?:a|any|recognized|german|public|national)\s+(?:recognized\s+)?university(?:\s+in\s+germany)?",
            required_institution,
        ):
            def canonical_institution(value: str) -> str:
                # Normalize accents before comparing official English/German
                # institution names (e.g. Würzburg / Wuerzburg).
                # German transliterations must normalize consistently: ü/ue,
                # ö/oe, ä/ae, and ß/ss are common in applicant-entered names.
                transliterated = (
                    value.casefold()
                    .replace("ä", "ae")
                    .replace("ö", "oe")
                    .replace("ü", "ue")
                    .replace("ß", "ss")
                )
                folded = unicodedata.normalize("NFKD", transliterated)
                ascii_folded = "".join(
                    character for character in folded
                    if not unicodedata.combining(character)
                )
                normalized = re.sub(r"[^a-z0-9]+", " ", ascii_folded).strip()
                aliases = {
                    "tu berlin": "technical university of berlin",
                    "technical university berlin": "technical university of berlin",
                    "university of wurzburg": "julius maximilians university of wuerzburg",
                    "university of wuerzburg": "julius maximilians university of wuerzburg",
                    "julius maximilians universitaet wuerzburg": "julius maximilians university of wuerzburg",
                    "julius maximilians university wurzburg": "julius maximilians university of wuerzburg",
                }
                return aliases.get(normalized, normalized)

            applicant_institution = canonical_institution(
                _text(profile.get("current_university_name"))
            )
            required_normalized = canonical_institution(required_institution)
            enrolled_here = _boolean(profile.get("currently_enrolled_at_current_university"))
            if not applicant_institution:
                return _result("unknown", "If you wish, enter the name of your current university to check this institution-specific condition.")
            if enrolled_here is None:
                return _result("unknown", "Confirm whether you are currently enrolled at the university you entered.")
            if not enrolled_here:
                return _result("fail", "This opportunity requires current enrolment at the named university.")
            # Require canonical equality. Substring matching can incorrectly
            # accept a similarly named but different university.
            if required_normalized != applicant_institution:
                return _result("fail", f"The published condition requires enrolment at {required_institution}.")
            # If the same source criterion also specifies remaining semesters,
            # continue so both the institution and duration conditions are checked.
            if not re.search(
                r"\b(?:at least|minimum of)\s*(?:\d+|one|two|three|four|five|six)\s+(?:full\s+)?semesters?\b.{0,100}\b(?:remaining|left)\b|"
                r"\b(?:remaining|left)\s+(?:at least\s+)?(?:\d+|one|two|three|four|five|six)\s+semesters?\b",
                lower,
            ):
                return _result("pass", f"You confirmed current enrolment at {required_institution}.")


    if kind == "category_ii_eligibility" and re.search(r"applied to begin.*?tu berlin|applied.*?tu berlin", lower):
        applied = _boolean(profile.get("applied_to_current_university"))
        if applied is None:
            return _result("unknown", "Confirm whether you have applied to start a programme at TU Berlin in the upcoming winter semester.")
        return _result(
            "pass" if applied else "fail",
            "You confirmed that you have applied to start a programme at TU Berlin in the upcoming winter semester."
            if applied else "This route requires an application to begin studies at TU Berlin in the upcoming winter semester.",
        )

    if re.search(r"(?:not have been in germany for more than|have not been in germany for more than|not been in germany for more than|no more than)\s*15\s*months?|(?:nicht länger als|nicht mehr als|höchstens)\s*15\s*monate?", lower):
        months = _profile_number(profile, "months_in_germany", 0, 1200)
        if months is None:
            return _result("unknown", "Add how many months you have been in Germany to check this residence-duration rule.")
        if months <= 15:
            return _result("pass", f"You reported {months:g} months in Germany; the published maximum is 15 months.")
        if re.search(r"\b(?:unless|exception|except|already studied|previously studied|prepar\w*|ausnahme|bereits in deutschland studiert|studienvorbereitung)\b", lower):
            exception = _text(profile.get("residence_duration_exception")).lower()
            if exception == "none":
                return _result("fail", "You reported more than 15 months in Germany and indicated that neither published exception applies.")
            if exception not in {"prior_study", "study_preparation"}:
                return _result("unknown", "You reported more than 15 months in Germany. Check whether the provider's prior-study or study-preparation exception applies.")
            return _result("pass", "You reported a provider-listed exception to the 15-month residence rule; confirm the evidence directly with the foundation.")
        return _result("fail", f"You reported {months:g} months in Germany; the published maximum is 15 months and no exception is stated in this criterion.")

    if ("residence permit" in lower or "aufenthaltserlaubnis" in lower) and re.search(r"(?:study|studies|studying|studienzweck|studium)", lower):
        permit = _text(profile.get("german_residence_permit")).lower()
        if permit not in {"study", "other", "none"}:
            return _result("unknown", "Select whether your German residence permit is for study purposes.")
        return _result("pass" if permit == "study" else "fail",
                       "Your German residence permit is for study purposes." if permit == "study"
                       else "This programme requires a German residence permit for study purposes.")

    if re.search(r"(?:already (?:be )?studying in germany|currently enrolled.*germany|an einer deutschen hochschule eingeschrieben|bereits an einer deutschen hochschule studieren)", lower):
        enrolled = _boolean(profile.get("currently_enrolled_in_germany"))
        if enrolled is None:
            return _result("unknown", "Confirm whether you are currently enrolled at a German university.")
        if not enrolled:
            return _result("fail", "This programme requires current enrolment at a German university.")
        # Some providers combine current-enrolment and minimum-remaining-duration
        # conditions in one bullet. Do not let enrolment alone bypass the duration check.
        if not re.search(r"(?:at least|minimum of|mindestens)\s*(?:6|six|sechs)\s*months?.{0,80}(?:remaining|left|rest|verbleib)", lower):
            return _result("pass", "You confirmed current enrolment in Germany.")

    timing_matched = False
    semester_minimum = re.search(
        r"\b(?:at least|minimum of)\s*(\d+|one|two|three|four|five|six)\s+(?:full\s+)?semesters?\b.{0,100}\b(?:remaining|left)\b|"
        r"\b(\d+|one|two|three|four|five|six)\s+(?:full\s+)?(?:remaining\s+)?semesters?\b.{0,100}\b(?:remaining|left|before|until|prior to|complete|completion|finish|end)\b|"
        r"\b(?:remaining|left)\s+(?:at least\s+)?(\d+|one|two|three|four|five|six)\s+semesters?\b|"
        r"mindestens\s+(\d+|ein|eine|zwei|drei|vier|fünf|sechs)\s+(?:volle\s+)?semester?(?:\s+der\s+regelstudienzeit)?\s+(?:müssen\s+)?verbleib",
        lower,
    )
    if semester_minimum:
        raw_minimum = next(group for group in semester_minimum.groups() if group is not None)
        semester_words = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
            "ein": 1, "eine": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6,
        }
        minimum_semesters = int(raw_minimum) if raw_minimum.isdigit() else semester_words[raw_minimum]
        remaining = _profile_number(profile, "remaining_semesters_in_program", 0, 30)
        if remaining is None:
            return _result("unknown", "Add how many semesters remain in your current study programme to check this requirement.")
        if remaining < minimum_semesters:
            return _result("fail", f"You reported {remaining:g} semesters remaining; at least {minimum_semesters} are required.")
        timing_matched = True

    if re.search(
        r"\b(?:at least|minimum of)\s+(?:half|50\s*%)\s+(?:of\s+)?(?:the\s+)?(?:standard|regular)\s+(?:study\s+)?(?:period|duration)\s+(?:must\s+)?remain|"
        r"mindestens\s+die\s+h[aä]lfte\s+der\s+regelstudienzeit\s+(?:muss\s+)?verbleib",
        lower,
    ):
        remaining = _profile_number(profile, "remaining_semesters_in_program", 0, 30)
        standard = _profile_number(profile, "standard_programme_semesters", 1, 30)
        if remaining is None or standard is None or standard <= 0:
            return _result("unknown", "Add the standard total and remaining semesters of your programme to check the half-duration rule.")
        minimum = standard / 2
        if remaining < minimum:
            return _result("fail", f"You reported {remaining:g} of {standard:g} standard semesters remaining; at least half ({minimum:g}) must remain.")
        timing_matched = True

    if re.search(
        r"\b(?:three|3)\s+semesters?\s+before\s+(?:the\s+)?(?:end|completion)\s+of\s+(?:the\s+)?(?:standard|regular)\s+(?:study\s+)?(?:period|duration)|"
        r"\b(?:until|up to|no later than)\s+(?:three|3)\s+semesters?\s+before\s+(?:the\s+)?(?:end|completion)\b|"
        r"\bbis\s+drei\s+semester\s+vor\s+ende\s+der\s+regelstudienzeit\b",
        lower,
    ):
        remaining = _profile_number(profile, "remaining_semesters_in_program", 0, 30)
        if remaining is None:
            return _result("unknown", "Add how many semesters remain in your standard study period to check this application window.")
        if remaining < 3:
            return _result("fail", f"You reported {remaining:g} semesters remaining; this application window requires at least 3 semesters before the standard end.")
        timing_matched = True

    semester = _profile_number(profile, "current_semester_in_program", 1, 30)
    if re.search(r"from the second semester onwards|from the second semester onward", lower):
        target_level = _text(profile.get("target_study_level")).lower()
        if re.search(r"does not apply to master's students|does not apply to master'?s students", lower):
            if target_level in {"master", "masters", "master's"}:
                return _result("pass", "The provider exempts Master's students from the second-semester restriction.")
            if not target_level:
                return _result("unknown", "Choose your intended study level to check whether the Master's exemption applies.")
        if semester is None:
            return _result("unknown", "Add your current semester to check the second-semester requirement.")
        if semester < 2:
            return _result("fail", "This scholarship requires at least the second semester for non-Master's study programmes.")
        return _result("pass", "You have reached the second semester required for this scholarship.")

    if re.search(r"\bafter\s+(?:the\s+)?first\s+semester\b|\bnach\s+dem\s+ersten\s+semester\b", lower):
        if semester is None:
            return _result("unknown", "Add your current semester to check whether you have completed the first semester.")
        if semester < 2:
            return _result("fail", "This application window opens after completion of the first semester.")
        timing_matched = True
    if re.search(
        r"\b(?:before|prior to)\s+(?:or\s+at\s+)?(?:the\s+)?(?:beginning|start)\s+of\s+(?:the\s+)?first\s+semester\b|"
        r"\bby\s+the\s+beginning\s+of\s+the\s+first\s+semester\b|"
        r"\bvor\s+oder\s+zu\s+beginn\s+des\s+ersten\s+(?:hochschul)?semesters\b",
        lower,
    ):
        stage = _text(profile.get("first_semester_timing")).lower()
        if stage not in {"not_started", "at_beginning", "after_beginning", "later_semester"}:
            return _result("unknown", "Confirm whether the Master's programme has not started, is at the beginning of semester 1, or is already underway.")
        if stage in {"after_beginning", "later_semester"}:
            return _result("fail", "This application window is limited to before or the beginning of the first semester.")
        timing_matched = True
    if re.search(r"\bafter\s+(?:the\s+)?fourth\s+semester\b|\bnach\s+dem\s+vierten\s+semester\b", lower) and re.search(
        r"\b(?:until|through|by)\s+(?:the\s+)?end\s+of\s+(?:the\s+)?sixth\s+semester\b|\bbis\s+(?:zum\s+)?ende\s+des\s+sechsten\s+semesters\b",
        lower,
    ):
        if semester is None:
            return _result("unknown", "Add your current semester to check the medical-study application window.")
        if not 5 <= semester <= 6:
            return _result("fail", "This medical-study application window is after semester 4 and through the end of semester 6.")
        timing_matched = True

    if timing_matched:
        return _result("pass", "Your reported study timing meets the published application window.")

    if re.search(r"(?:at least|minimum of|mindestens)\s*(?:6|six|sechs)\s*months?.{0,80}(?:remaining|left|rest|verbleib)", lower):
        remaining = _profile_number(profile, "months_remaining_in_program", 0, 120)
        if remaining is None:
            return _result("unknown", "Add how many months remain in your current study programme.")
        return _result("pass" if remaining >= 6 else "fail",
                       f"You reported {remaining:g} months remaining; at least 6 are required.")

    if re.search(
        r"(?:at the beginning of the first and no later than the beginning of the second|"
        r"first and.*second year|spätestens am anfang des zweiten|"
        r"am anfang des ersten.*ausbildungsjahr)",
        lower,
    ):
        year = _profile_number(profile, "apprenticeship_year", 1, 5)
        if year is None:
            return _result("unknown", "Add your current apprenticeship year to check this application window.")
        if year < 1 or year > 2:
            return _result("fail", "This FES application window closes at the beginning of the second apprenticeship year.")
        if year == 1:
            return _result("pass", "You reported that you are in the first apprenticeship year, within the published application window.")
        stage = _text(profile.get("apprenticeship_second_year_stage")).lower()
        if stage == "beginning":
            return _result("pass", "You reported that you are at the beginning of the second apprenticeship year.")
        if stage == "later":
            return _result("fail", "The FES application window closes at the beginning of the second apprenticeship year.")
        return _result("unknown", "You reported the second apprenticeship year. Confirm whether you are still at its beginning.")

    if re.search(
        r"(?:state[- ]recognized|state recognized|state[- ]regulated|state regulated|staatlich anerkannt|anerkannt(?:e|en|er)?\s+(?:durch|nach)\s+(?:das?\s+)?(?:bbig|hwo)|"
        r"bbig|hwo|bundesgesetzlich geregelt.{0,80}gesundheitswesen|landesrechtlich geregelt)",
        lower,
    ) and re.search(r"(?:training|occupation|ausbildung|ausbildungsberuf|berufsausbildung|bbig|hwo)", lower):
        recognized = _boolean(profile.get("recognized_apprenticeship"))
        if recognized is None:
            return _result("unknown", "Confirm whether your apprenticeship is recognised under the training framework listed by the provider.")
        return _result("pass" if recognized else "fail",
                       "Your apprenticeship is marked as recognised under the provider's listed framework." if recognized
                       else "This award requires an apprenticeship recognised under the provider's listed framework.")

    if re.search(r"(?:training contract|contract for training|ausbildungsvertrag|written confirmation.*training place)", lower):
        contract = _boolean(profile.get("has_training_contract"))
        if contract is None:
            return _result("unknown", "Confirm whether you have an apprenticeship contract or written training-place offer.")
        return _result("pass" if contract else "fail",
                       "You have a training contract or written offer." if contract
                       else "This award requires an apprenticeship contract or written offer.")

        return _result("informational", "This is selection or programme information, not a mandatory eligibility check.")

    if kind == "nationality":
        required_pakistani = any(x in lower for x in ("pakistani", "pakistan", "ajk", "azad jammu"))
        if required_pakistani:
            nationality = _text(profile.get("nationality")).lower()
            residence = _text(profile.get("residence_country")).lower()
            if not nationality:
                return _result("unknown", "Add your nationality to check this requirement.")
            if nationality not in {"pakistani", "pakistan", "pakistani national"}:
                return _result("fail", "The published requirement is limited to Pakistani/AJ&K applicants.")
            if any(x in lower for x in ("permanent resident", "permanent residency", "resident of")):
                if not residence:
                    return _result("unknown", "Add your country of permanent residence.")
                if residence not in {"pakistan", "pakistani"}:
                    return _result("fail", "The published requirement also requires permanent residence in Pakistan/AJ&K.")
            if "dual national" in lower or "dual nationals" in lower:
                dual = _boolean(profile.get("dual_national"))
                if dual is None:
                    return _result("unknown", "Tell us whether you hold another nationality.")
                if dual:
                    return _result("fail", "The official criteria exclude dual nationals.")
            if "domicile" in lower or "local certificate" in lower or "province" in lower:
                region_aliases = {
                    "Punjab": ("punjab",),
                    "Sindh": ("sindh",),
                    "Khyber Pakhtunkhwa": ("khyber pakhtunkhwa", "kpk", "k.p."),
                    "Balochistan": ("balochistan",),
                    "Islamabad Capital Territory": ("islamabad", "ict"),
                    "Azad Jammu and Kashmir": ("azad jammu", "ajk"),
                    "Gilgit-Baltistan": ("gilgit-baltistan", "gilgit baltistan", "gb"),
                }
                required_regions = [name for name, aliases in region_aliases.items()
                                    if _contains_region_alias(lower, aliases)]
                domicile = _text(profile.get("domicile_region")).lower()
                if len(required_regions) != 1:
                    return _result("unknown", "The official domicile rule lists multiple or unclear regions; it needs a closer check.")
                if not domicile:
                    return _result("unknown", "Choose your province or region of domicile to check this scholarship.")
                if domicile != required_regions[0].lower():
                    return _result("fail", f"This scholarship requires domicile in {required_regions[0]}.")
            return _result("pass", "Your nationality and any supplied domicile details meet the published rule.")
        if "domicile" in lower or "local certificate" in lower or "province" in lower:
            region_aliases = {
                "Punjab": ("punjab",),
                "Sindh": ("sindh",),
                "Khyber Pakhtunkhwa": ("khyber pakhtunkhwa", "kpk", "k.p."),
                "Balochistan": ("balochistan",),
                "Islamabad Capital Territory": ("islamabad", "ict"),
                "Azad Jammu and Kashmir": ("azad jammu", "ajk"),
                "Gilgit-Baltistan": ("gilgit-baltistan", "gilgit baltistan", "gb"),
            }
            required_regions = [name for name, aliases in region_aliases.items()
                                if _contains_region_alias(lower, aliases)]
            domicile = _text(profile.get("domicile_region")).lower()
            if len(required_regions) != 1:
                return _result("unknown", "The official domicile rule lists multiple or unclear regions; it needs a closer check.")
            if not domicile:
                return _result("unknown", "Choose your province or region of domicile to check this scholarship.")
            if domicile != required_regions[0].lower():
                return _result("fail", f"This scholarship requires domicile in {required_regions[0]}.")
            return _result("pass", f"Your domicile in {required_regions[0]} meets the published regional rule.")
        return _result("unknown", "This nationality rule needs a specific check against the official wording.")

    if kind == "language_requirements":
        # The profile currently captures German CEFR proficiency only. Never
        # compare an English (or otherwise unspecified) language requirement
        # against that field merely because both use CEFR labels.
        german_language_requirement = re.search(
            r"\b(?:german\s+(?:language|skills?|proficiency|knowledge|level|fluency)|"
            r"(?:language|skills?|proficiency|knowledge|level|fluency)\s+(?:in\s+)?german|"
            r"deutschkenntnisse|deutsche?n?\s+sprachkenntnisse|"
            r"(?:sprachkenntnisse|sprachniveau)\s+(?:in\s+)?deutsch|"
            r"kenntnisse\s+der\s+deutschen\s+sprache|"
            r"deutsch\s+(?:auf|level|niveau)\b)",
            lower,
        )
        if not german_language_requirement:
            return _result(
                "unknown",
                "This language condition is not an explicitly identifiable German-proficiency rule. The profile does not yet collect the required language-specific evidence; review it with the provider.",
            )

        levels = {"NONE": 0, "A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}
        required_levels = {
            value.upper()
            for value in re.findall(r"\b(A1|A2|B1|B2|C1|C2)\b", text, re.IGNORECASE)
        }
        if len(required_levels) > 1:
            return _result(
                "unknown",
                "The source lists multiple German proficiency levels, which may be conditional on the programme language or applicant route. The current profile cannot determine which threshold applies.",
            )
        if not required_levels:
            return _result(
                "unknown",
                "The source requires German skills but does not state one unambiguous CEFR minimum; confirm the provider's standard.",
            )

        language = _text(profile.get("german_language_level")).upper()
        if not language or language not in levels:
            return _result("unknown", "Select your German language level to check this requirement.")
        required_level = next(iter(required_levels))
        minimum = levels[required_level]
        return _result(
            "pass" if levels[language] >= minimum else "fail",
            f"Your German level ({language}) {'meets' if levels[language] >= minimum else 'is below'} the published minimum ({required_level}).",
        )

    if kind == "age_limit":
        if "no upper age limit" in lower or "no age limit" in lower:
            return _result("informational", "The source explicitly states there is no upper age limit.")
        if re.search(r"(?i)\b(?:older than|over)\s+\d+\b", lower) and re.search(
            r"(?i)\b(?:special|additional)\s+(?:application|request|form)\b", lower
        ):
            return _result(
                "informational",
                "The age condition calls for an additional application or special request; it is not an automatic age-based rejection. Review the provider's instructions.",
            )
        if re.search(r"(?i)\b(?:older than|over)\s+\d+\b", lower) and re.search(
            r"(?i)\b(?:can|may)\s+i\s+apply\b.{0,180}\b(?:yes|you can|you may)\b|\b(?:can|may)\s+apply\b|\beligible to apply\b", lower
        ):
            return _result(
                "informational",
                "The provider explicitly allows applicants above the stated age to apply in the described circumstances. Review the provider's explanation requirements; do not treat this wording as an automatic age-based rejection.",
            )
        age = _profile_number(profile, "age", 13, 100)
        if age is None:
            return _result("unknown", "Add your age to check the published age limit.")
        limits = [
            int(value)
            for value in re.findall(r"\b(\d{2})\s*(?:years?|yrs?|jahre?)\b", lower)
        ]
        if re.search(r"(?i)\b(?:exceptions?|ausnahmen?)\b", lower):
            if limits and age >= min(limits):
                return _result(
                    "unknown",
                    "You are at or above the stated age guideline, but the provider describes exceptions. Review those exceptions privately with the provider; no family or personal-circumstance details are requested here.",
                )
        range_match = (
            re.search(r"\bbetween\s+(\d{2})\s+and\s+(\d{2})\s*(?:years?|yrs?)?\b", lower)
            or re.search(r"\b(\d{2})\s*(?:-|–|to)\s*(\d{2})\s*(?:years?|yrs?)?\b", lower)
        )
        if range_match:
            minimum, maximum = (int(range_match.group(1)), int(range_match.group(2)))
            if minimum > maximum:
                return _result("unknown", "The published age range is inconsistent and needs provider review.")
            if minimum <= age <= maximum:
                return _result("pass", f"Your age ({int(age)}) is within the published range of {minimum}–{maximum}.")
            return _result("fail", f"Your age ({int(age)}) is outside the published range of {minimum}–{maximum}.")

        if not limits:
            return _result("unknown", "The age wording needs manual review; no numeric limit was safely identified.")

        # If the source publishes multiple distinct age thresholds, do not
        # choose the smallest one by default. Those values may belong to
        # different applicant categories (for example, degree level or
        # employment group); without a supported category-specific parser,
        # the result must remain unknown rather than produce a false pass/fail.
        if len(set(limits)) > 1:
            return _result(
                "unknown",
                "The source lists more than one age threshold or applicant category; confirm the applicable limit with the provider.",
            )

        limit = limits[0]
        if any(word in lower for word in ("minimum age", "at least", "not younger than", "minimum of")):
            ok = age >= limit
            return _result("pass" if ok else "fail",
                           f"Your age ({int(age)}) {'meets' if ok else 'is below'} the published minimum of {limit}.")

        # Strict upper-bound wording ("under 45", "younger than 45",
        # German "unter/jünger als 45") excludes applicants at the boundary.
        strict_maximum = re.search(
            r"(?i)\b(?:under|younger than|less than|below|unter|jünger als)\s+(?:the age of\s+)?(\d{2})\s*(?:years?|yrs?|jahre?)?\b",
            lower,
        )
        if strict_maximum:
            strict_limit = int(strict_maximum.group(1))
            ok = age < strict_limit
            return _result(
                "pass" if ok else "fail",
                f"Your age ({int(age)}) {'is below' if ok else 'does not meet'} the strict age limit of under {strict_limit}.",
            )

        qualified = any(_boolean(profile.get(k)) is True for k in (
            "regular_government_employee", "public_university_faculty", "approved_rd_researcher"
        ))
        flags = ("regular_government_employee", "public_university_faculty", "approved_rd_researcher")
        if "all other cases" in lower and qualified:
            return _result("informational", "This lower age limit applies to other applicants; your profile indicates a specified public-sector category.")
        if "all other cases" in lower and not qualified and all(_boolean(profile.get(k)) is None for k in flags):
            return _result("unknown", "Confirm whether you belong to one of the specified public-sector employment categories before applying the general age limit.")
        if "regular government" in lower or "public sector" in lower or "approved r&d" in lower:
            if not qualified:
                if all(_boolean(profile.get(k)) is not False for k in flags):
                    return _result("unknown", "Confirm whether you are a regular government employee, public university faculty member, or approved R&D researcher.")
                return _result("informational", "The higher public-sector age limit does not apply to the employment category you selected.")
        ok = age <= limit
        return _result("pass" if ok else "fail",
                       f"Your age ({int(age)}) is within the published maximum of {limit}." if ok
                       else f"Your age ({int(age)}) is above the published maximum of {limit}.")

    if kind == "ineligibility":
        if "other scholarship" in lower or "other scholarship" in text.lower():
            value = _boolean(profile.get("receiving_other_scholarship"))
            if value is None:
                return _result("unknown", "Tell us whether you are currently receiving another scholarship.")
            return _result("fail" if value else "pass",
                           "The source excludes applicants receiving another scholarship." if value
                           else "You indicated that you are not receiving another scholarship.")
        if "phd" in lower and ("having phd" in lower or "already hold" in lower or "phd degree" in lower):
            value = _boolean(profile.get("has_phd"))
            if value is None:
                return _result("unknown", "Tell us whether you already hold a PhD.")
            return _result("fail" if value else "pass",
                           "The source excludes applicants who already hold a PhD." if value
                           else "You indicated that you do not already hold a PhD.")
        return _result("unknown", "This exclusion needs a specific answer or manual review.")

    if re.search(r"(?:doctoral|phd|promotion|promovierende|promotionsstudium)", lower) and re.search(r"(?:admission|admitted|zulassung|zugelassen)", lower):
        admitted = _boolean(profile.get("doctoral_admission_confirmed"))
        if admitted is None:
            return _result("unknown", "Confirm whether you have formal admission to the doctoral programme.")
        return _result("pass" if admitted else "fail",
                       "You confirmed formal admission to doctoral studies." if admitted
                       else "This programme requires formal admission to doctoral studies.")

    if kind == "doctoral_admission":
        admitted = _boolean(profile.get("doctoral_admission_confirmed"))
        if admitted is None:
            return _result("unknown", "Confirm whether a university or doctoral committee has formally admitted you to doctoral studies.")
        return _result(
            "pass" if admitted else "fail",
            "You confirmed formal admission to doctoral studies." if admitted
            else "This scholarship requires formal admission to doctoral studies before applying.",
        )

    if kind == "doctoral_project_stage":
        final_phase = _boolean(profile.get("doctoral_project_final_phase"))
        if final_phase is None:
            return _result("unknown", "Confirm whether your doctoral project is already in its final phase.")
        return _result(
            "fail" if final_phase else "pass",
            "The provider excludes doctoral projects already in their final phase." if final_phase
            else "You indicated that your doctoral project is not yet in its final phase.",
        )

    if kind in {"academic_requirements", "study_level", "category_i_eligibility", "category_ii_eligibility"}:
        target = _text(profile.get("target_study_level")).lower()
        target_key = _target_study_level_key(target)
        explicit_applicant_levels = _explicit_applicant_study_levels(lower)
        study_level_matched = False
        if len(explicit_applicant_levels) > 1:
            if target_key is None:
                return _result("unknown", "Choose your intended study level to check the applicant group named by the provider.")
            if target_key not in explicit_applicant_levels:
                names = {
                    "matric": "Matric / secondary",
                    "intermediate": "Intermediate",
                    "bachelors": "Bachelor's / undergraduate",
                    "master": "Master's / postgraduate",
                    "phd": "PhD / doctoral",
                    "vocational_training": "vocational training",
                }
                allowed = ", ".join(names[level] for level in sorted(explicit_applicant_levels))
                return _result("fail", f"This opportunity is for {allowed} applicants, not your selected study level.")
            study_level_matched = True
        else:
            if re.search(r"\b(?:for|starting|admission to|completed their)\s+(?:a\s+)?master(?:'s)?\b", lower) or "master scholarship" in lower:
                if not target:
                    return _result("unknown", "Choose your intended study level to check this Master's-specific requirement.")
                if target in {"bachelors", "bachelor", "undergraduate"}:
                    return _result("fail", "This scholarship criterion is for Master's applicants, not undergraduate study.")
                if target not in {"master", "masters", "master's"}:
                    return _result("informational", "This rule applies to Master's applicants, not your selected study level.")
            if re.search(r"\b(?:for|starting|admission to|completed their)\s+(?:a\s+)?(?:phd|doctoral)\b", lower) or "phd scholarship" in lower:
                if not target:
                    return _result("unknown", "Choose your intended study level to check this PhD-specific requirement.")
                if target in {"bachelors", "bachelor", "undergraduate"}:
                    return _result("fail", "This scholarship criterion is for PhD applicants, not undergraduate study.")
                if target not in {"phd", "doctoral"}:
                    return _result("informational", "This rule applies to PhD applicants, not your selected study level.")

        if re.search(r"\b(?:not eligible|not funded|cannot be funded|excluded|not supported)\b", lower):
            excluded_level = None
            if re.search(r"\b(?:bachelor(?:'s)?|undergraduate|grundstudium)\b", lower):
                excluded_level = "bachelors"
            elif re.search(r"\b(?:master(?:'s)?|postgraduate)\b", lower):
                excluded_level = "master"
            if excluded_level:
                if not target:
                    return _result("unknown", "Choose your intended study level to check this programme-level exclusion.")
                aliases = {
                    "bachelors": {"bachelors", "bachelor", "undergraduate"},
                    "master": {"master", "masters", "master's", "postgraduate"},
                }
                if target in aliases[excluded_level]:
                    return _result("fail", f"This programme explicitly excludes {excluded_level} study.")
                return _result("informational", f"The exclusion applies to {excluded_level} study, not your selected study level.")

        if re.search(r"\b(?:completed|finished)\s+(?:a\s+)?bachelor(?:'s)?\s+degree\b|\b(?:abgeschlossen(?:e[snr]?)?\s+)?bachelor(?:-?studium|-?abschluss)\b", lower):
            current_level = _text(profile.get("current_education_level")).lower()
            if current_level not in {"bachelors", "masters", "phd"}:
                if not current_level:
                    return _result("unknown", "Choose your highest completed education level to check the completed-Bachelor requirement.")
                return _result("fail", "This programme requires a completed Bachelor's degree.")
            return _result("pass", "Your reported completed education level includes a Bachelor's degree.")

        if "university degree" in lower or "university qualification" in lower:
            completed_degree_required = re.search(
                r"\b(?:must|should|need to|have to|are required to)\s+(?:already\s+)?"
                r"(?:have|hold|possess|complete|completed)\b.{0,60}\b(?:university degree|university qualification)\b|"
                r"\b(?:have|hold|possess)\s+(?:a\s+)?(?:recognized\s+)?university\s+(?:degree|qualification)\b|"
                r"\b(?:applicants?|candidates?)\s+with\s+(?:a\s+)?(?:recognized\s+)?"
                r"university\s+(?:degree|qualification)\b|"
                r"\b(?:completed|holding|holder of)\b.{0,60}\b(?:university degree|university qualification)\b|"
                r"\b(?:university degree|university qualification)\s+(?:is\s+)?(?:required|mandatory)\b",
                lower,
            )
            if not completed_degree_required:
                return _result(
                    "unknown",
                    "The source mentions a university degree but does not clearly establish whether it is a completed prerequisite or the funded study level; review the official wording.",
                )
            current_level = _text(profile.get("current_education_level")).lower()
            level_ranks = {"below_matric": 0, "matric": 1, "intermediate": 2, "bachelors": 3, "masters": 4, "phd": 5}
            rank = level_ranks.get(current_level)
            if rank is None:
                return _result("unknown", "Choose your highest completed education level to check the university-degree requirement.")
            if rank < level_ranks["bachelors"]:
                return _result("fail", "This requirement needs a completed university degree.")
            if "professional experience" in lower or "work experience" in lower:
                post_degree = _requires_post_degree_experience(lower)
                field = (
                    "professional_experience_after_degree_years"
                    if post_degree else "professional_experience_years"
                )
                years = _profile_number(profile, field, 0, 60)
                if years is None:
                    if post_degree:
                        return _result(
                            "unknown",
                            "Add your relevant professional experience completed after your first university degree in years to check this requirement.",
                        )
                    return _result("unknown", "Add your relevant professional experience in years to check this requirement.")
                minimum = _minimum_experience_years(lower) or 0.01
                if years < minimum:
                    return _result("fail", f"You reported {years:g} years of experience; the published minimum is {minimum:g}.")
            return _result("pass", "Your completed university degree meets this qualification requirement.")

        if "professional experience" in lower or "work experience" in lower:
            post_degree = _requires_post_degree_experience(lower)
            field = (
                "professional_experience_after_degree_years"
                if post_degree else "professional_experience_years"
            )
            years = _profile_number(profile, field, 0, 60)
            if years is None:
                if post_degree:
                    return _result(
                        "unknown",
                        "Add your relevant professional experience completed after your first university degree in years to check this requirement.",
                    )
                return _result("unknown", "Add your relevant professional experience in years to check this requirement.")
            minimum = _minimum_experience_years(lower) or 0.01
            return _result("pass" if years >= minimum else "fail",
                           f"You reported {years:g} years of experience; the published minimum is {minimum:g}."
                           if minimum > 0.01 else
                           ("Your reported professional experience meets the source's experience condition."
                            if years > 0 else "The source requires professional experience."))

        # Match school and college entry requirements against the student's latest completed level.
        current_level = _text(profile.get("current_education_level")).lower()
        level_ranks = {"below_matric": 0, "matric": 1, "intermediate": 2, "bachelors": 3, "masters": 4, "phd": 5}
        current_rank = level_ranks.get(current_level)
        target = _text(profile.get("target_study_level")).lower()
        target_aliases = {
            "matric": {"matric", "ssc", "secondary"},
            "intermediate": {"intermediate", "hssc", "college", "fa", "f.a.", "fsc", "f.sc.", "ics", "i.com"},
            "bachelors": {"bachelor", "bachelors", "undergraduate", "undergraduate degree"},
            "master": {"master", "masters", "postgraduate", "ms", "mphil"},
            "phd": {"phd", "doctoral", "doctorate"},
        }
        target_key = next((key for key, aliases in target_aliases.items()
                           if target in aliases), target)
        required_level = None
        completed_qualification = re.search(r"\b(pass(?:ed)?|complet(?:e|ed)|qualification|certificate|marks in)\b", lower)
        if completed_qualification and re.search(r"\b(matric(?:ulation)?|ssc|secondary school certificate)\b", lower):
            required_level = "matric"
        elif completed_qualification and re.search(r"\b(intermediate|hssc|higher secondary|f\.?a\.?|f\.?sc\.?|i\.?cs|i\.?com)\b", lower):
            required_level = "intermediate"
        if required_level:
            if current_rank is None:
                return _result("unknown", "Choose the highest education level you have completed (Matric, Intermediate, Bachelor's or higher).")
            required_rank = level_ranks[required_level]
            if current_rank < required_rank:
                return _result("fail", f"This opportunity requires {required_level.title()} to be completed; your highest completed level is {current_level.replace('_', ' ').title()}.")
            if not any(term in lower for term in ("marks", "aggregate", "percentage", "percent")):
                return _result("pass", f"Your completed {required_level.title()} qualification meets this education-level requirement.")
        if re.search(r"\b(for|admission to|apply for)\s+intermediate\b", lower):
            if not target:
                return _result("unknown", "Choose what you plan to study next to check this Intermediate opportunity.")
            if target_key != "intermediate":
                return _result("informational", "This opportunity is for Intermediate study, not your selected next study level.")
        if re.search(r"\b(for|admission to|apply for)\s+(?:matric|ssc)\b", lower):
            if not target:
                return _result("unknown", "Choose what you plan to study next to check this Matric opportunity.")
            if target_key != "matric":
                return _result("informational", "This opportunity is for Matric study, not your selected next study level.")

        # Compare clearly stated academic marks thresholds without treating GPA,
        # division, entry-test scores, or unrelated percentages as equivalent.
        if (not re.search(r"\b(?:hat|gre)\b", lower)
                and any(term in lower for term in ("marks", "aggregate", "percentage", "percent"))):
            if re.search(
                r"\b(?:maximum|max\.?|at most|not more than|no more than|below|less than|under|"
                r"not exceed(?:s|ed)?|does not exceed|must not exceed)\s*(?:of\s*)?"
                r"\d{1,3}(?:\.\d+)?\s*(?:%|percent|marks?)",
                lower,
            ):
                return _result(
                    "unknown",
                    "The provider includes an upper percentage or marks limit. This combined range needs manual review before it can be compared safely.",
                )
            percentage_matches = list(re.finditer(
                r"(?:minimum|at least|not less than|above|aggregate of|score of)\s*(\d{1,3}(?:\.\d+)?)\s*%?",
                lower,
            ))
            distinct_thresholds = {
                float(match.group(1)) for match in percentage_matches
            }
            if len(distinct_thresholds) > 1:
                return _result(
                    "unknown",
                    "The provider lists more than one percentage threshold, possibly for different applicant groups. Review which threshold applies to your qualification with the provider.",
                )
            if percentage_matches and ("%" in lower or "percent" in lower or "marks" in lower):
                percentage = _number(profile.get("academic_percentage"))
                minimum_percentage = float(percentage_matches[0].group(1))
                if not 0 <= minimum_percentage <= 100:
                    return _result("unknown", "The published percentage threshold is outside the valid 0–100 range and needs manual review.")
                if percentage is None:
                    return _result("unknown", "Add the percentage marks from your latest completed class to check this academic requirement.")
                if not 0 <= percentage <= 100:
                    return _result("unknown", "Enter percentage marks between 0 and 100; this value cannot be compared safely.")
                if percentage < minimum_percentage:
                    return _result("fail", f"Your reported marks ({percentage:g}%) are below the published minimum of {minimum_percentage:g}%.")
                return _result("pass", f"Your reported marks ({percentage:g}%) meet the published minimum of {minimum_percentage:g}%.")

        if "cgpa" in lower:
            if re.search(
                r"\b(?:maximum|max\.?|at most|not more than|no more than|below|less than|under|"
                r"not exceed(?:s|ed)?|does not exceed|must not exceed)\b.{0,40}\b(?:cgpa|cumulative grade point average)\b|"
                r"\b(?:cgpa|cumulative grade point average)\b.{0,40}\b(?:maximum|max\.?|at most|"
                r"not more than|no more than|below|less than|under|not exceed(?:s|ed)?|does not exceed)\b",
                lower,
            ) or re.search(
                r"\b(?:cgpa|cumulative grade point average)\b.{0,40}\b(?:between|from|range(?: of)?)\b|"
                r"\b(?:cgpa|cumulative grade point average)\b.{0,25}\d+(?:\.\d+)?\s*(?:to|[-–])\s*\d+(?:\.\d+)?|"
                r"\b(?:between|from)\s+\d+(?:\.\d+)?\s*(?:and|to|[-–])\s*\d+(?:\.\d+)?"
                r".{0,20}\b(?:cgpa|cumulative grade point average)\b",
                lower,
            ):
                return _result(
                    "unknown",
                    "The provider includes an upper CGPA limit or range. Review the complete grading rule with the provider.",
                )
            threshold_matches = list(re.finditer(
                r"(?:minimum|min\.?|at least|required|of)?\s*(?:a\s+)?(?:cgpa|cumulative grade point average)\s*(?:of|:)?\s*(\d+(?:\.\d+)?)\s*(?:/\s*(\d+(?:\.\d+)?))?",
                lower,
            ))
            distinct_thresholds = {
                (
                    float(match.group(1)),
                    float(match.group(2)) if match.group(2) else 4.0,
                )
                for match in threshold_matches
            }
            if len(distinct_thresholds) > 1:
                return _result(
                    "unknown",
                    "The provider lists more than one CGPA threshold or grading scale, possibly for different applicant groups. Review the applicable threshold with the provider.",
                )
            if threshold_matches:
                threshold_match = threshold_matches[0]
                reported_cgpa = _number(profile.get("cgpa"))
                minimum_cgpa = float(threshold_match.group(1))
                scale = float(threshold_match.group(2)) if threshold_match.group(2) else 4.0
                if reported_cgpa is None:
                    return _result("unknown", "Add your CGPA to check this published academic requirement.")
                if not 0 <= reported_cgpa <= scale:
                    return _result("unknown", f"Enter a CGPA between 0 and {scale:g}; this value cannot be compared safely.")
                if not 0 <= minimum_cgpa <= scale:
                    return _result("unknown", f"The published CGPA threshold is outside the provider's {scale:g}-point scale and needs manual review.")
                return _result(
                    "pass" if reported_cgpa >= minimum_cgpa else "fail",
                    f"Your reported CGPA ({reported_cgpa:g}/{scale:g}) "
                    f"{'meets' if reported_cgpa >= minimum_cgpa else 'is below'} "
                    f"the published minimum of {minimum_cgpa:g}/{scale:g}.",
                )

        if "relevant field" in lower or "relevant subject" in lower:
            return _result("unknown", "Your degree subject must match the scholarship's approved field of study; compare it with the official subject list.")

        if "accepted hat categories" in label.lower() or ("hat-i" in lower and "hat-iv" in lower):
            category = _text(profile.get("hat_category")).upper()
            if not category:
                return _result("unknown", "Select your HAT category (I, II, III or IV).")
            if category not in {"HAT-I", "HAT-II", "HAT-III", "HAT-IV"}:
                return _result("fail", "The source accepts only HAT-I, HAT-II, HAT-III or HAT-IV.")
            return _result("pass", "Your HAT category is one of the categories accepted by the source.")

        requirement_lower = text.casefold()
        if (
            re.search(r"\bhat\b", requirement_lower)
            and re.search(r"\bgre\b", requirement_lower)
            and (" or " in requirement_lower or "/" in requirement_lower)
        ):
            gre_threshold_match = re.search(
                r"\bgre\b.{0,50}?\b(\d{3})\b",
                requirement_lower,
            )
            hat_threshold_match = re.search(
                r"\bhec[-\s]?hat\b.{0,50}?\b(\d{1,3})(?:\s*%)?(?!\w)",
                requirement_lower,
            )
            if not gre_threshold_match or not hat_threshold_match:
                return _result(
                    "unknown",
                    "The source does not state clear GRE and HEC-HAT score thresholds; confirm the accepted alternative with the provider.",
                )
            minimum_gre = int(gre_threshold_match.group(1))
            minimum_hat = int(hat_threshold_match.group(1))
            if not 260 <= minimum_gre <= 340 or not 1 <= minimum_hat <= 100:
                return _result(
                    "unknown",
                    "The published GRE or HEC-HAT threshold is outside the valid score range and needs manual review.",
                )
            selected_test = _text(profile.get("test_score_type")).lower()
            hat = _profile_number(profile, "hat_score", 0, 100)
            gre = _profile_number(profile, "gre_score", 0, 340)

            # The adaptive form asks the applicant to choose one accepted test.
            # When a choice is present, never let an unrelated/stale score field
            # satisfy the alternative on the applicant's behalf. Keep the
            # legacy either-score behavior only for callers that omit the choice.
            if selected_test == "hat":
                if hat is None:
                    return _result("unknown", "Add your HEC-HAT score to check this alternative requirement.")
                meets_requirement = hat >= minimum_hat
                selected_label = "HEC-HAT"
                reported_score = hat
                minimum_score = minimum_hat
            elif selected_test == "gre":
                if gre is None:
                    return _result("unknown", "Add your GRE score to check this alternative requirement.")
                meets_requirement = gre >= minimum_gre
                selected_label = "GRE"
                reported_score = gre
                minimum_score = minimum_gre
            else:
                hat_ok = hat is not None and hat >= minimum_hat
                gre_ok = gre is not None and gre >= minimum_gre
                if hat_ok or gre_ok:
                    return _result(
                        "pass",
                        f"At least one accepted test score meets the published GRE {minimum_gre} / HEC-HAT {minimum_hat}% alternative.",
                    )
                if hat is None and gre is None:
                    return _result("unknown", "Add your GRE or HEC-HAT score to check this alternative requirement.")
                return _result(
                    "fail",
                    f"Neither supplied test score meets the published GRE {minimum_gre} / HEC-HAT {minimum_hat}% alternative.",
                )

            return _result(
                "pass" if meets_requirement else "fail",
                f"Your selected {selected_label} score ({reported_score:g}) "
                f"{'meets' if meets_requirement else 'is below'} the published minimum of {minimum_score:g}.",
            )

        if "hat" in lower and re.search(r"\b(?:minimum|min(?:imum)? score|score of)\s*(?:of\s*)?\d{1,3}", lower):
            score = _profile_number(profile, "hat_score", 0, 100)
            if score is None:
                return _result("unknown", "Add your HAT score to check this requirement.")
            match = re.search(r"\b(?:minimum|min(?:imum)? score|score of)\s*(?:of\s*)?(\d{1,3})", lower)
            minimum = float(match.group(1)) if match else 60.0
            return _result("pass" if score >= minimum else "fail",
                           f"Your HAT score is {score:g}; the stated minimum is {minimum:g}.")

        if re.search(r"\bgre\b", lower) and re.search(r"\b300\b", lower):
            score = _profile_number(profile, "gre_score", 0, 340)
            if score is None:
                return _result("unknown", "Add your GRE score to check this requirement.")
            return _result("pass" if score >= 300 else "fail",
                           f"Your GRE score is {score:g}; the stated minimum is 300.")

        years_match = re.search(r"\b(16|17|18)\s*(?:/\s*(17|18)\s*)?years?\b", lower)
        if years_match and ("degree" in lower or "education" in lower or "bachelor" in lower or "master" in lower):
            years = _profile_number(profile, "years_of_education", 0, 30)
            if years is None:
                return _result("unknown", "Add the total years of completed higher education.")
            required = [int(x) for x in years_match.groups() if x]
            minimum = min(required)
            return _result("pass" if years >= minimum else "fail",
                           f"You reported {years:g} years of education; this criterion requires {minimum} or more.")

        if "first division" in lower or "second division" in lower or "third division" in lower:
            division = _text(profile.get("latest_degree_division")).lower()
            if not division:
                return _result("unknown", "Select the division/class of your latest completed degree.")
            if division in {"other", "gpa", "cgpa", "percentage", "unknown"}:
                return _result("unknown", "Your grading system needs comparison with the scholarship's official division-equivalence rules.")
            if "not have a second/third" in lower or "not have second" in lower:
                if division in {"second", "third", "2nd", "3rd"}:
                    return _result("fail", "The source excludes a Second/Third Division in the latest degree.")
                ok = division in {"first", "1st"}
            elif "first division" in lower:
                ok = division in {"first", "1st"}
            else:
                return _result("unknown", "This academic division rule needs manual review.")
            return _result("pass" if ok else "fail",
                           "Your reported degree division meets this rule." if ok
                           else "Your reported degree division does not meet this rule.")

        if "top 50" in lower or "qs 1–50" in lower or "qs 1-50" in lower:
            rank = _profile_number(profile, "university_qs_rank", 1, 2000)
            admitted = _boolean(profile.get("admission_confirmed"))
            if rank is None or admitted is None:
                return _result("unknown", "Add your university's QS rank and confirm whether you have admission.")
            ok = rank <= 50 and admitted
            return _result("pass" if ok else "fail",
                           "Your admission and university rank meet the top-50 rule." if ok
                           else "This category requires confirmed admission to a QS top-50 university.")
        if "top 51-100" in lower or "top 51–100" in lower or "51-100" in lower or "51–100" in lower:
            rank = _profile_number(profile, "university_qs_rank", 1, 2000)
            admitted = _boolean(profile.get("admission_confirmed"))
            if rank is None or admitted is None:
                return _result("unknown", "Add your university's QS rank and confirm whether you have admission.")
            ok = 51 <= rank <= 100 and admitted
            return _result("pass" if ok else "fail",
                           "Your admission and university rank meet the QS 51–100 rule." if ok
                           else "This category requires confirmed admission to a QS 51–100 university.")

        if "phd" in lower and ("already hold" in lower or "phd degree" in lower):
            value = _boolean(profile.get("has_phd"))
            if value is None:
                return _result("unknown", "Tell us whether you already hold a PhD.")
            return _result("fail" if value else "pass",
                           "You already hold a PhD." if value else "You do not already hold a PhD.")

        if study_level_matched and not re.search(
            r"\d|\b(?:must|shall|required|need to|have to|should|minimum|maximum|"
            r"at least|at most|more than|less than|between|marks?|percent(?:age)?|"
            r"cgpa|gpa|grade|score|degree|qualification|experience|enrolled|"
            r"admission|language|field of study|residen(?:ce|t)|nationality|"
            r"domicile|age|eligible|income)\b",
            lower,
        ):
            return _result(
                "pass",
                "Your intended study level is included in the provider-listed applicant group.",
            )
        return _result("unknown", "This academic requirement is shown for transparency but needs a specific check.")

    if kind in {"required_documents", "application_requirements"}:
        return _result("informational", "Application preparation item: review this requirement before applying. It is not treated as an applicant-eligibility failure.")

    return _result("unknown", "This requirement is preserved from the source but is not yet safe to automate.")


def match_scholarship(scholarship: dict[str, Any], criteria: list[dict[str, Any]],
                      profile: dict[str, Any]) -> dict[str, Any]:
    # Keep source provenance visible all the way through the matching response.
    # A usable HTTPS evidence link is counted separately from extracted text:
    # text without a verifiable public source URL must never look fully sourced.
    criteria_records = [
        item for item in criteria
        if isinstance(item, dict) and _text(item.get("requirement_text"))
    ]
    criteria_evidence_linked_count = sum(
        _safe_public_https_url(item.get("evidence_url")) is not None
        for item in criteria_records
    )
    criteria_evidence_total_count = len(criteria_records)
    if not criteria_records:
        criteria_evidence_status = "unavailable"
    elif criteria_evidence_linked_count == criteria_evidence_total_count:
        criteria_evidence_status = "linked"
    elif criteria_evidence_linked_count:
        criteria_evidence_status = "partial"
    else:
        criteria_evidence_status = "missing"

    source_evidence = []
    raw_evidence = scholarship.get("evidence")
    if isinstance(raw_evidence, list):
        for item in raw_evidence[:20]:
            if not isinstance(item, dict):
                continue
            evidence_text = item.get("evidence_text")
            evidence_text = evidence_text.strip()[:1200] if isinstance(evidence_text, str) else ""
            evidence_url = _safe_public_https_url(item.get("evidence_url"))
            field_name = item.get("field_name")
            field_name = field_name.strip()[:80] if isinstance(field_name, str) else ""
            if evidence_text or evidence_url:
                source_evidence.append({
                    "field_name": field_name or "Source detail",
                    "evidence_text": evidence_text,
                    "evidence_url": evidence_url,
                })

    last_checked_at = scholarship.get("last_checked_at")
    if not isinstance(last_checked_at, str) or len(last_checked_at) > 64:
        last_checked_at = None

    checks = []
    for criterion in criteria:
        outcome = evaluate_criterion(criterion, profile)
        checks.append({
            "criterion_id": criterion.get("id"),
            "criterion_type": criterion.get("criterion_type"),
            "criterion_label": criterion.get("criterion_label"),
            "requirement_text": criterion.get("requirement_text"),
            "evidence_url": _safe_public_https_url(criterion.get("evidence_url")),
            **outcome,
        })

    # Category I and II are alternative routes, not simultaneous conditions.
    category_checks = [c for c in checks if c["criterion_type"] in {
        "category_i_eligibility", "category_ii_eligibility"
    }]
    if any(c["status"] == "pass" for c in category_checks):
        # Category I and II are alternative eligibility routes. Once one route
        # is positively satisfied, an unknown or failed check in the other
        # route must not block the overall result.
        for item in category_checks:
            if item["status"] != "pass":
                item["status"] = "informational"
                item["explanation"] = "This is an alternative scholarship category; another category's admission rule is met."

    mandatory = [c for c in checks if c["status"] != "informational"]
    if not mandatory:
        checks.append({
            "criterion_id": None,
            "criterion_type": "review",
            "criterion_label": "Eligibility criteria unavailable",
            "requirement_text": "No mandatory structured criteria are recorded for this scholarship.",
            "evidence_url": _safe_public_https_url(scholarship.get("source_url")),
            "status": "unknown",
            "explanation": "We cannot safely mark this scholarship as eligible without structured mandatory criteria.",
        })
        mandatory = [checks[-1]]
    failed = [c for c in mandatory if c["status"] == "fail"]
    unknown = [c for c in mandatory if c["status"] == "unknown"]
    if failed:
        status = "not_eligible"
    elif unknown:
        status = "needs_more_information"
    else:
        status = "likely_eligible"

    return {
        "id": scholarship["id"],
        "title": scholarship["title"],
        "provider_name": scholarship.get("provider_name"),
        "study_destination": scholarship.get("study_destination") or scholarship.get("country"),
        "funding_summary": scholarship.get("funding_summary"),
        "deadline_text": scholarship.get("deadline_text"),
        "deadline_date": scholarship.get("deadline_date"),
        "application_status": scholarship.get("application_status", "unknown"),
        "verification_status": scholarship.get("status", "unverified"),
        "source_scan_stale": bool(scholarship.get("is_stale", False)),
        "source_scan_age_seconds": scholarship.get("stale_age_seconds"),
        "source_name": scholarship.get("source_name"),
        "source_url": _safe_public_https_url(scholarship.get("source_url")),
        "source_metadata": scholarship.get("source_metadata") if isinstance(scholarship.get("source_metadata"), dict) else {},
        "data_quality_warnings": scholarship.get("data_quality_warnings") if isinstance(scholarship.get("data_quality_warnings"), list) else [],
        "application_url": _safe_public_https_url(scholarship.get("application_url")),
        "last_checked_at": last_checked_at,
        "criteria_evidence_status": criteria_evidence_status,
        "criteria_evidence_linked_count": criteria_evidence_linked_count,
        "criteria_evidence_total_count": criteria_evidence_total_count,
        "source_evidence": source_evidence,
        "match_status": status,
        "checks_passed": sum(c["status"] == "pass" for c in checks),
        "checks_failed": len(failed),
        "checks_unknown": len(unknown),
        "checks": checks,
    }


def _target_level_mismatch(scholarship: dict[str, Any], criteria: list[dict[str, Any]], profile: dict[str, Any]) -> str | None:
    """Return a clear mismatch reason when an award is explicitly for another study level.

    This deliberately filters only explicit level-specific opportunities. Generic
    awards and unclear criteria remain visible as 'needs more information'.
    """
    # Malformed mandatory metadata is not safe evidence for filtering a result.
    # Keep the opportunity visible and let criterion evaluation return unknown.
    for criterion in criteria:
        if (
            criterion.get("criterion_type") in {
                "target_audience", "study_level", "academic_requirements",
                "category_i_eligibility", "category_ii_eligibility",
            }
            and _mandatory_state(criterion) is None
        ):
            return None

    target_raw = _text(profile.get("target_study_level")).lower()
    target = re.sub(r"[^a-z0-9]+", " ", target_raw).strip()
    target_aliases = {
        "matric": {"matric", "ssc", "secondary"},
        "intermediate": {"intermediate", "hssc", "college", "fa", "f.a.", "fsc", "f.sc.", "ics", "i.com"},
        "bachelors": {"bachelor", "bachelors", "bachelor's", "undergraduate", "undergraduate degree", "bs", "b.s."},
        "master": {"master", "masters", "master's", "postgraduate", "ms", "mphil", "m.phil"},
        "phd": {"phd", "doctoral", "doctorate"},
        "vocational_training": {"vocational training", "ausbildung", "apprenticeship", "vocational"},
    }
    target_key = next(
        (
            key for key, aliases in target_aliases.items()
            if any(
                re.search(rf"\b{re.escape(re.sub(r'[^a-z0-9]+', ' ', alias).strip())}\b", target)
                for alias in aliases
            )
        ),
        target,
    )
    if target_key not in {"matric", "intermediate", "bachelors", "master", "phd", "vocational_training"}:
        return None

    title = _text(scholarship.get("title")).lower()
    # Classify an award's study level from its title and explicit study-level
    # criteria only. Loose mentions of a degree inside ordinary eligibility or
    # language criteria (for example "master's or doctoral degree") describe a
    # prerequisite or aspiration, not the award's target level.
    primary_criteria_text = " ".join(
        f"{item.get('criterion_label') or ''} {item.get('requirement_text') or ''}"
        for item in criteria
        if _mandatory_state(item) is True
        and item.get("criterion_type") in {
            "study_level", "target_audience", "academic_requirements",
        }
    ).lower()
    text = re.sub(r"[^a-z0-9]+", " ", f"{title} {primary_criteria_text}").strip()
    if target_key in {"matric", "intermediate", "bachelors"} and re.search(
        r"\b(?:graduate|postgraduate)\s+(?:students?|applicants?|degree|scholarships?)\b|"
        r"\b(?:graduates?|postgraduates?)\s+and\s+(?:phd|doctoral)\b",
        text,
    ):
        target_names = {
            "matric": "Matric", "intermediate": "Intermediate",
            "bachelors": "Bachelor's / undergraduate",
        }
        return (
            "This opportunity is for graduate/postgraduate applicants, not "
            f"{target_names[target_key]} study."
        )

    # Require explicit programme/applicant wording; a mention of a degree as
    # a prerequisite (e.g. 16 years of education) is not enough to classify.
    level_patterns = {
        "matric": r"\b(?:matric|ssc|secondary school)\s+(?:scholarship|programme|program|applicants?|admission|study)\b|\bfor\s+(?:matric|ssc)\b",
        "intermediate": r"\b(?:intermediate|hssc|higher secondary)\s+(?:scholarship|programme|program|applicants?|admission|study)\b|\bfor\s+(?:intermediate|hssc)\b",
        "bachelors": r"\b(?:bachelor(?:s| s)?|undergraduate)\s+(?:scholarship|programme|program|applicants?|admission|study)\b|\bfor\s+(?:bachelor(?:s| s)?|undergraduate)\b",
        "master": r"\b(?:master(?:s| s)?|postgraduate|ms|mphil)\s+(?:scholarship|programme|program|applicants?|admission|study)\b|\bfor\s+(?:a\s+)?(?:master(?:s| s)?|postgraduate|ms|mphil)\b",
        "phd": r"\b(?:phd|doctoral|doctorate)\s+(?:scholarship|programme|program|applicants?|admission|study)\b|\bfor\s+(?:a\s+)?(?:phd|doctoral|doctorate)\b",
        "vocational_training": r"\b(?:ausbildung|auszubildende|apprenticeship|vocational training)\s+(?:scholarship|programme|program|applicants?|admission|study|place)\b|\bfor\s+(?:ausbildung|auszubildende|apprenticeship)\b",
    }
    # A named multi-level award must not be narrowed by a later subclause that
    # describes extra conditions for only one of its applicant groups.
    level_phrase = r"(?:bachelor(?: s)?|undergraduate|master(?: s)?|postgraduate|phd|doctoral|intermediate|hssc|matric|ssc)"
    if re.search(
        rf"\b(?:open to|available to|for)\s+(?:both\s+)?{level_phrase}\s+(?:and|or)\s+"
        rf"{level_phrase}\s+(?:students?|applicants?|candidates?)\b",
        text,
    ):
        return None

    explicit_levels = {level for level, pattern in level_patterns.items() if re.search(pattern, text)}
    # Audience-only wording often says "restricted to doctoral candidates"
    # rather than "doctoral scholarship". Use that explicit restriction as a
    # study-level boundary, but do not infer a boundary from neutral audiences
    # or optional selection preferences.
    for criterion in criteria:
        if (
            criterion.get("criterion_type") == "target_audience"
            and _mandatory_state(criterion) is True
        ):
            explicit_levels.update(
                _restricted_audience_study_levels(
                    _text(criterion.get("requirement_text"))
                )
            )
    if (re.search(r"\b(?:promotionsstipendium|promotionsförderung|promovierende|doktorand(?:innen|en)?|doctoral|phd)\b", title)
            or re.search(r"promotions[-\s]*f[oö]rderung", title)):
        explicit_levels.add("phd")
    if re.search(r"\b(?:ausbildung|auszubildende|ausbildungsvertrag|apprenticeship)\b", title):
        explicit_levels.add("vocational_training")
    if not explicit_levels or target_key in explicit_levels:
        return None

    # Multi-level awards (e.g. Master's and PhD) are valid for either named level.
    if target_key in {"master", "phd"} and len(explicit_levels) > 1 and explicit_levels <= {"master", "phd"}:
        return None
    target_names = {
        "matric": "Matric", "intermediate": "Intermediate",
        "bachelors": "Bachelor's / undergraduate", "master": "Master's",
        "phd": "PhD",
        "vocational_training": "vocational training / Ausbildung",
    }
    available = ", ".join(target_names[level] for level in sorted(explicit_levels))
    return f"This opportunity is explicitly for {available} study, not {target_names[target_key]} study."


def match_profile_to_scholarships(rows: list[dict[str, Any]], criteria_by_id: dict[int, list[dict[str, Any]]],
                                  profile: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    for row in rows:
        criteria = criteria_by_id.get(row["id"], [])
        mismatch = _target_level_mismatch(row, criteria, profile)
        if mismatch:
            continue
        results.append(match_scholarship(row, criteria, profile))
    # Application availability is independent from eligibility. Keep closed and
    # uncertain opportunities visible, but rank actionable rounds first so a
    # good academic match never makes an expired award look like a current option.
    application_priority = {
        "open": 0,
        "upcoming": 1,
        "unknown": 2,
        "closed": 3,
        "shortlisted_only": 4,
        "discontinued": 5,
    }
    verification_priority = {
        "verified": 0,
        "unverified": 1,
        "candidate": 2,
        "rejected": 3,
    }
    match_priority = {"likely_eligible": 0, "needs_more_information": 1, "not_eligible": 2}
    return sorted(results, key=lambda x: (
        application_priority.get(str(x.get("application_status") or "unknown").casefold(), 2),
        match_priority.get(x.get("match_status"), 3),
        verification_priority.get(str(x.get("verification_status") or "unverified").casefold(), 4),
        x.get("deadline_date") is None,
        x.get("deadline_date") or "9999-12-31",
        str(x.get("title") or "").casefold(),
    ))
