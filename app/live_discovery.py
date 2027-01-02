import re
"""Request-time scholarship discovery from official German provider pages.

No opportunity, candidate, extraction, or eligibility data is written to a database.
Only the curated source registry is persistent (as application code).
"""
import asyncio
import hashlib
import logging
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

import httpx

from app.discovery import _candidate_links, _daad_database_page_urls, _normalized_host
from app.extraction import (
    MAX_RESPONSE_BYTES,
    USER_AGENT,
    DAAD_REDIRECT_HOSTS,
    _is_permitted_official_origin,
    _safe_official_origin,
    extract_criteria_from_html,
    _is_mandatory_criterion,
    _parse_deadline_date,
    _classify_application_status,
    augment_curated_programme,
    parse_scholarship_page,
    _augment_villigst_doctoral_faq,
    _clean_title_text,
    _is_generic_title,
)
from app.source_catalog import GERMANY_SOURCES


MAX_CANDIDATES_PER_SOURCE = 3
MAX_LIVE_RESULTS = 100
# Keep each source request short enough to return partial results within
# common serverless execution limits. Slow sources must not block all others.
REQUEST_TIMEOUT = httpx.Timeout(8.0, connect=2.5)
DISCOVERY_BUDGET_SECONDS = 25.0
MAX_REDIRECTS = 3
MAX_FAILURE_DIAGNOSTICS = 100
MAX_FETCH_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 0.25
_REDIRECT_STATUSES = frozenset({300, 301, 302, 303, 307, 308})
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

MAX_DAAD_INDEX_PAGES = 4
# Start each configured provider's first page promptly, but avoid flooding
# providers that own several configured programmes. The per-host cap protects
# those sites from bursts while the global cap keeps the full scan bounded.
MAX_CONCURRENT_REQUESTS = 48
MAX_CONCURRENT_REQUESTS_PER_HOST = 2
MAX_KEEPALIVE_CONNECTIONS = 24
DISCOVERY_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,de;q=0.8",
}
logger = logging.getLogger(__name__)
LAST_DISCOVERY_REPORT: dict = {}


def get_last_discovery_report() -> dict:
    """Return a copy of metadata describing the most recent bounded live scan."""
    return dict(LAST_DISCOVERY_REPORT)


def clear_last_discovery_report() -> None:
    """Clear stale metadata before starting a new scan."""
    global LAST_DISCOVERY_REPORT
    LAST_DISCOVERY_REPORT = {}

def _page_failure(
    url: str,
    error_category: str,
    message: str,
    http_status: int | None = None,
    redirect_target: str | None = None,
) -> dict:
    """Build a compact failure result for the scanner and API report."""
    return {
        "url": url[:2048],
        "error_category": error_category,
        "http_status": http_status,
        "redirect_target": redirect_target[:2048] if redirect_target else None,
        "message": message,
    }


def _failure_reason_label(failure: dict) -> str:
    """Give an explicit, stable label for an unavailable source or page."""
    status = failure.get("http_status")
    category = str(failure.get("error_category") or "").casefold()
    if status in {401, 403, 451}:
        return "blocked"
    if status == 429:
        return "rate_limited"
    if status in {404, 410}:
        return "not_found"
    if category == "request_timeout":
        return "timed_out"
    if category == "cancelled":
        return "cancelled"
    if category in {
        "https_downgrade", "cross_origin_redirect", "unsafe_redirect_target",
        "invalid_origin", "too_many_redirects", "redirect_missing_location",
        "redirect_origin_mismatch",
    }:
        return "redirect_rejected"
    if category == "non_html_response":
        return "unsupported_response"
    if category == "response_too_large":
        return "response_too_large"
    if status in {None, 500, 502, 503, 504}:
        return "temporarily_unavailable"
    return "unavailable"


def _failure_summary(failure: dict) -> str:
    """Format a short reason string for logs and record-level provenance."""
    reason = _failure_reason_label(failure)
    message = failure.get("message") or failure.get("error_category") or "Page request failed"
    return (
        f"{reason}: {message} "
        f"[http_status={failure.get('http_status')!r}; "
        f"redirect_target={failure.get('redirect_target') or 'none'}]"
    )




async def _fetch_discovery_page(
    client: httpx.AsyncClient,
    url: str,
    allowed_source_url: str | None = None,
) -> tuple[str | None, dict | None]:
    """Fetch HTML with bounded same-host or allowlisted DAAD HTTPS redirects."""
    allowed_origin = _safe_official_origin(allowed_source_url) if allowed_source_url else _safe_official_origin(url)
    request_origin = _safe_official_origin(url)
    if not _is_permitted_official_origin(allowed_origin, request_origin):
        return None, _page_failure(
            url, "invalid_origin", "Page URL is outside its configured public HTTPS origin.",
        )

    current_url = url
    redirects_followed = 0
    attempts = 0
    while True:
        try:
            async with client.stream("GET", current_url) as response:
                status = response.status_code
                if status in _REDIRECT_STATUSES:
                    location = response.headers.get("location", "").strip()
                    if not location:
                        return None, _page_failure(
                            url, "redirect_missing_location",
                            "Redirect response did not include a Location header.",
                            http_status=status,
                        )
                    target = urljoin(str(response.url), location)
                    target_origin = _safe_official_origin(target)
                    if target_origin is None:
                        scheme = urlparse(target).scheme.casefold()
                        category = "https_downgrade" if scheme != "https" else "unsafe_redirect_target"
                        message = (
                            "Redirect attempted to leave HTTPS."
                            if category == "https_downgrade"
                            else "Redirect target uses an IP literal, credentials, or a non-standard port."
                        )
                        return None, _page_failure(
                            url, category, message, http_status=status, redirect_target=target,
                        )
                    if not _is_permitted_official_origin(allowed_origin, target_origin):
                        return None, _page_failure(
                            url, "cross_origin_redirect",
                            "Redirect target is not on the configured official host.",
                            http_status=status, redirect_target=target,
                        )
                    if redirects_followed >= MAX_REDIRECTS:
                        return None, _page_failure(
                            url, "too_many_redirects",
                            f"Page exceeded the {MAX_REDIRECTS}-redirect limit.",
                            http_status=status, redirect_target=target,
                        )
                    current_url = target
                    redirects_followed += 1
                    attempts = 0
                    continue

                if status in _RETRYABLE_STATUSES and attempts + 1 < MAX_FETCH_ATTEMPTS:
                    attempts += 1
                    await asyncio.sleep(RETRY_DELAY_SECONDS)
                    continue
                if status != 200:
                    return None, _page_failure(
                        url, "http_error", f"HTTP {status}", http_status=status,
                    )
                if not _is_permitted_official_origin(allowed_origin, _safe_official_origin(str(response.url))):
                    return None, _page_failure(
                        url, "redirect_origin_mismatch",
                        "Final response origin did not match the configured official host.",
                        http_status=status,
                    )
                if "text/html" not in response.headers.get("content-type", "").lower():
                    return None, _page_failure(
                        url, "non_html_response", "Page did not return HTML.", http_status=status,
                    )
                length = response.headers.get("content-length")
                if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
                    return None, _page_failure(
                        url, "response_too_large", "Page exceeds the response size limit.",
                        http_status=status,
                    )
                chunks = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        return None, _page_failure(
                            url, "response_too_large", "Page exceeded the response size limit.",
                            http_status=status,
                        )
                    chunks.append(chunk)
                body = b"".join(chunks)
                try:
                    decoded = body.decode(response.encoding or "utf-8", errors="replace")
                except LookupError:
                    decoded = body.decode("utf-8", errors="replace")
                return decoded, None
        except httpx.TimeoutException:
            if attempts + 1 < MAX_FETCH_ATTEMPTS:
                attempts += 1
                await asyncio.sleep(RETRY_DELAY_SECONDS)
                continue
            return None, _page_failure(url, "request_timeout", "Request timed out.")
        except httpx.HTTPError as exc:
            if attempts + 1 < MAX_FETCH_ATTEMPTS and isinstance(exc, httpx.TransportError):
                attempts += 1
                await asyncio.sleep(RETRY_DELAY_SECONDS)
                continue
            return None, _page_failure(
                url, "transport_error", f"HTTP request failed: {type(exc).__name__}",
            )


GOETTINGEN_PRIORITY_SOURCE_NAMES = frozenset({
    "University of Göttingen – Academic Degree Bursaries for International Students",
    "University of Göttingen – Emergency Grants for Students in Financial Difficulty",
})


PRIORITY_SOURCE_NAMES = frozenset({
    "Heinrich Böll Foundation – Scholarships",
    "Technical University of Applied Sciences Würzburg-Schweinfurt",
    "University of Göttingen – Academic Degree Bursaries for International Students",
    "University of Göttingen – Emergency Grants for Students in Financial Difficulty",
})


def _priority_sources(sources: tuple[dict, ...] | list[dict]) -> list[dict]:
    """Put specifically curated Göttingen programmes first in the bounded live scan."""
    selected = [
        source for source in sources
        if source.get("programme_urls") or source["name"] in PRIORITY_SOURCE_NAMES
    ]
    return sorted(
        selected,
        key=lambda source: (
            source["name"] not in GOETTINGEN_PRIORITY_SOURCE_NAMES,
            source["name"] not in PRIORITY_SOURCE_NAMES,
            source["name"].casefold(),
        ),
    )



_GENERIC_SOURCE_TITLE_MARKERS = (
    "welcome",
    "scholarship department",
    "scholarships & funding",
    "scholarships and funding",
    "funding opportunities from other organisations",
    "scholarships by target group",
    "scholarship providers",
    "scholarship database",
    "daad scholarships - an overview",
    "scholarships – an overview",
    "scholarships - an overview",
    "overview of scholarships",
    "overview of funding opportunities",
    "funding programs for science and research",
    "funding programmes for science and research",
    "most important domestic scholarship programmes",
    "domestic scholarship programmes",
    "scholarship programmes by target group",
    "scholarship programmes for pakistan",
    "scholarships and other funding for international students",
    "study funding",
    "funding opportunities",
    "applying for a scholarship",
    "how to apply",
    "application process",
    "application procedure",
    "home - scholarship and culture",
)


def _is_generic_source_title(record: dict) -> bool:
    """Identify broad provider/index titles, regardless of how the page was discovered."""
    raw_title = _clean_title_text(str(record.get("title") or ""))
    title = " ".join(raw_title.casefold().split())
    if not title or _is_generic_title(raw_title):
        return True
    return any(marker in title for marker in _GENERIC_SOURCE_TITLE_MARKERS)


def _has_actionable_eligibility(record: dict) -> bool:
    """Only promote pages that publish at least one real applicant condition."""
    return any(
        isinstance(item, dict)
        and str(item.get("requirement_text") or "").strip()
        and item.get("criterion_type") not in {"selection_process", "target_audience"}
        for item in record.get("criteria", [])
    )


def _record_unavailable_page(record: dict, url: str, reason: str | None) -> None:
    """Keep secondary-page failures as detail-only provenance on the record."""
    metadata = record.setdefault("source_metadata", {})
    pages = metadata.setdefault("unavailable_pages", [])
    entry = {"url": str(url or "")[:2048], "reason": str(reason or "unavailable")[:300]}
    if entry not in pages and len(pages) < 10:
        pages.append(entry)


def _promote_actionable_records(results: dict[str, dict], records_with_html) -> None:
    """Add records after both their main and linked eligibility pages are processed."""
    for record, _page_html in records_with_html:
        if _has_actionable_eligibility(record):
            results[record["source_url"]] = record


def _is_promotable_source_page(record: dict, source: dict) -> bool:
    """Prevent broad indexes and provider directories from becoming scholarships."""
    # Indexes and databases are discovery entry points, never individual
    # opportunities. Government and university sources may also publish a
    # specific named scholarship on their own programme pages, so assess the
    # extracted page title instead of rejecting those source types wholesale.
    if (
        source.get("source_type") in {"official_index", "official_database"}
        and record.get("source_url") == source.get("official_url")
    ):
        return False
    return not _is_generic_source_title(record)


def _opportunity_id(url: str) -> int:
    """Stable, non-persistent identifier suitable for browser detail links."""
    return int(hashlib.sha256(url.encode("utf-8")).hexdigest()[:12], 16)



def _should_merge_source_eligibility(record: dict, source_url: str) -> bool:
    """Apply source-level eligibility pages only to the source's own programme."""
    return record.get("source_url") == source_url



def _is_excluded_candidate_url(source: dict, url: str) -> bool:
    """Skip stale index links when a current dedicated programme page is curated."""
    candidate = urlparse(url)
    candidate_host = (candidate.hostname or "").lower().removeprefix("www.").rstrip(".")
    candidate_path = candidate.path.rstrip("/") or "/"
    for excluded_url in source.get("exclude_candidate_urls", ()):
        excluded = urlparse(excluded_url)
        excluded_host = (excluded.hostname or "").lower().removeprefix("www.").rstrip(".")
        excluded_path = excluded.path.rstrip("/") or "/"
        if (
            candidate.scheme == excluded.scheme == "https"
            and candidate_host
            and candidate_host == excluded_host
            and candidate_path == excluded_path
        ):
            return True
    return False


def _source_candidate_title(source: dict, url: str) -> str:
    """Use a specific, source-authored title for a curated programme URL."""
    title = source.get("programme_titles", {}).get(url)
    if not title and url == source.get("official_url"):
        title = source.get("title")
    return str(title or source["name"])


def _source_page_urls(source: dict) -> list[str]:
    """Return root/index pages plus explicitly curated same-host programmes."""
    source_url = source["official_url"]
    source_host = _normalized_host(source_url)
    source_query = parse_qs(urlparse(source_url).query, keep_blank_values=True)
    if "detail" in source_query:
        # A DAAD database detail URL is already the curated programme page;
        # do not expand its detail identifier into multiple result-index pages.
        base_urls = [source_url]
    else:
        base_urls = _daad_database_page_urls(source_url)
        if "scholarship-database" in source_url:
            base_urls = base_urls[:MAX_DAAD_INDEX_PAGES]
    programme_urls = [
        url for url in source.get("programme_urls", ())
        if source_host and _normalized_host(url) == source_host
    ]
    return list(dict.fromkeys([*programme_urls, *base_urls]))


def _eligibility_links(html: str, page_url: str, limit: int = 3) -> list[str]:
    """Find same-site official pages likely to contain programme requirements."""
    soup = BeautifulSoup(html, "html.parser")
    base = urlparse(page_url)
    keywords = (
        "eligibility", "eligible", "requirements", "who can apply",
        "application criteria", "selection criteria", "qualifications",
        "language requirements", "admission requirements",
        "voraussetzungen", "bewerbungsvoraussetzungen", "wen suchen wir",
        "wen-suchen-wir", "wer kann sich bewerben", "scholarship for studies",
    )
    found: list[str] = []
    seen: set[str] = set()
    for link in soup.find_all("a", href=True):
        label = " ".join(link.get_text(" ", strip=True).casefold().split())
        href = link.get("href", "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        target = urljoin(page_url, href)
        searchable_link = f"{label} {href}".casefold()
        if not any(word in searchable_link for word in keywords):
            continue
        parsed = urlparse(target)
        if _normalized_host(target) != _normalized_host(page_url):
            continue
        normalized = parsed._replace(fragment="").geturl()
        if normalized == page_url or normalized in seen:
            continue
        found.append(normalized)
        seen.add(normalized)
        if len(found) >= limit:
            break
    return found


def _merge_linked_criteria(record: dict, criteria: list[tuple[str, str, str]], evidence_url: str) -> None:
    """Attach criteria scraped from a related official page, with its own evidence URL."""
    existing = {item["requirement_text"].casefold() for item in record["criteria"]}
    for kind, label, requirement in criteria:
        key = requirement.casefold()
        if key in existing:
            continue
        index = len(record["criteria"])
        record["criteria"].append({
            "id": f'{record["id"]}-{index}',
            "criterion_type": kind,
            "criterion_label": label,
            "requirement_text": requirement,
            "is_mandatory": _is_mandatory_criterion(kind, requirement),
            "evidence_url": evidence_url,
        })
        existing.add(key)
    if criteria:
        record["evidence"].append({
            "field_name": "additional_eligibility",
            "evidence_text": f"Additional eligibility details scraped from {evidence_url}",
            "evidence_url": evidence_url,
        })


def _as_record(
    parsed,
    source: dict,
    url: str,
    *,
    today: date | None = None,
) -> dict:
    fields = parsed.fields
    criteria = [
        {
            "id": f"{_opportunity_id(url)}-{index}",
            "criterion_type": kind,
            "criterion_label": label,
            "requirement_text": requirement,
            "is_mandatory": _is_mandatory_criterion(kind, requirement),
            "evidence_url": parsed.criteria_sources.get((kind, label, requirement), url),
        }
        for index, (kind, label, requirement) in enumerate(parsed.criteria)
    ]
    evidence = [
        {
            "field_name": name,
            "evidence_text": value,
            "evidence_url": parsed.evidence_sources.get((name, value), url),
        }
        for name, value in parsed.evidence
    ]
    programme_funding_overrides = source.get("programme_funding_summary_overrides", {})
    programme_funding_override = (
        programme_funding_overrides.get(url)
        if isinstance(programme_funding_overrides, dict)
        else None
    )
    funding_summary_override = str(
        programme_funding_override or source.get("funding_summary_override") or ""
    ).strip()
    funding_summary = funding_summary_override or fields.get("funding_summary")
    if funding_summary_override:
        # A curated correction is allowed only with a separate official evidence
        # URL. Remove the contradicted scraped value so it cannot remain visible
        # as competing evidence beside the corrected summary.
        evidence = [item for item in evidence if item["field_name"] != "funding_summary"]
        evidence.append({
            "field_name": "funding_summary",
            "evidence_text": funding_summary_override,
            "evidence_url": str(
                (
                    source.get("programme_funding_summary_evidence_urls", {}).get(url)
                    if isinstance(source.get("programme_funding_summary_evidence_urls", {}), dict)
                    else None
                )
                or source.get("funding_summary_evidence_url")
                or source["official_url"]
            ),
        })
    application_status = parsed.application_status
    schedule_text = str(fields.get("application_schedule_text") or source.get("application_schedule_text") or "").strip()
    schedule_url = str(source.get("application_schedule_url") or url)
    effective_today = today or datetime.now(timezone.utc).date()
    deadline_date = _parse_deadline_date(
        fields.get("deadline_text"),
        today=effective_today,
    )
    deadline_from_schedule = False
    if schedule_text:
        schedule_deadline_date = _parse_deadline_date(
            schedule_text,
            today=effective_today,
        )
        if schedule_deadline_date:
            schedule_deadline = date.fromisoformat(schedule_deadline_date)
            parsed_deadline = (
                date.fromisoformat(deadline_date)
                if deadline_date
                else None
            )
            # The full recurring schedule may contain an earlier round than
            # a partially extracted deadline_text field. Prefer its next
            # future closing date, but never replace a current date with an
            # older historical schedule value.
            if schedule_deadline >= effective_today and (
                parsed_deadline is None
                or parsed_deadline < effective_today
                or schedule_deadline < parsed_deadline
            ):
                deadline_date = schedule_deadline_date
                deadline_from_schedule = True
    if deadline_from_schedule:
        evidence.append({
            "field_name": "deadline_date",
            "evidence_text": deadline_date,
            "evidence_url": schedule_url,
        })
    if schedule_text:
        evidence = [
            item for item in evidence
            if item["field_name"] != "application_schedule_text"
        ]
        evidence.append({
            "field_name": "application_schedule_text",
            "evidence_text": schedule_text,
            "evidence_url": schedule_url,
        })
    if application_status == "unknown" and schedule_text:
        schedule_status = _classify_application_status(
            schedule_text,
            None,
            today=today,
        )
        if schedule_status in {"open", "upcoming"}:
            application_status = schedule_status
            evidence.append({
                "field_name": "application_status",
                "evidence_text": schedule_text,
                "evidence_url": schedule_url,
            })
    return {
        "id": _opportunity_id(url),
        "title": source.get("programme_titles", {}).get(url) or (source.get("title") if url == source.get("official_url") else None) or parsed.title,
        "provider_name": source.get("provider_name") or (
            source["name"]
            if source.get("source_type") in {"official_programme", "government", "university"}
            else (parsed.provider_name or source["name"])
        ),
        "country": str(source.get("country") or "Germany"),
        "study_destination": fields.get("study_destination") or "Germany",
        "funding_summary": funding_summary,
        "application_url": fields.get("application_url"),
        "deadline_text": fields.get("deadline_text"),
        "deadline_date": deadline_date,
        "application_schedule_text": schedule_text or None,
        "status": "unverified",
        "application_status": application_status,
        "applicant_category": parsed.applicant_category,
        "source_name": source["name"],
        "source_url": url,
        "criteria": criteria,
        "evidence": evidence,
        "last_checked_at": datetime.now(timezone.utc).isoformat(),
    }

def _record_deduplication_key(record: dict) -> tuple:
    """Return source-independent programme identity, excluding scrape/mirror metadata."""
    def normalized(value) -> str:
        cleaned = re.sub(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", str(value or ""))
        return " ".join(cleaned.split()).casefold()

    criteria = tuple(sorted(
        (
            normalized(item.get("criterion_type")),
            normalized(item.get("criterion_label")),
            normalized(item.get("requirement_text")),
            bool(item.get("is_mandatory")),
        )
        for item in (record.get("criteria") or ())
    ))
    # IDs, applicant classification, source URLs, evidence URLs/text,
    # timestamps, source labels, funding wording, and round/deadline status can
    # change without changing the underlying programme. Published eligibility
    # criteria remain in the identity so distinct awards are kept.
    return (
        normalized(record.get("title")),
        normalized(record.get("provider_name")),
        normalized(record.get("country")),
        normalized(record.get("study_destination")),
        criteria,
    )


def _canonical_record_id(record: dict) -> int:
    """Generate the same browser ID for one programme regardless of mirror URL or scrape time."""
    digest = hashlib.sha256(repr(_record_deduplication_key(record)).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _deduplicate_live_records(records: list[dict] | tuple[dict, ...]) -> list[dict]:
    """Collapse mirrored copies and assign source-independent canonical IDs."""
    unique: dict[tuple, dict] = {}
    # Lexical source URL order gives a deterministic canonical provenance URL.
    for record in sorted(records, key=lambda item: str(item.get("source_url") or "").casefold()):
        key = _record_deduplication_key(record)
        existing = unique.get(key)
        if existing is None:
            unique[key] = record
            continue

        # Keep a positive, evidence-derived applicant classification when a
        # duplicate mirror is less informative. The category is metadata, not
        # identity; it must neither split the programme nor erase a better value.
        existing_category = str(existing.get("applicant_category") or "unknown").casefold()
        candidate_category = str(record.get("applicant_category") or "unknown").casefold()
        if existing_category == "unknown" and candidate_category != "unknown":
            unique[key] = {**existing, "applicant_category": record.get("applicant_category")}

    canonical = []
    for key, original in unique.items():
        record = dict(original)
        record["criteria"] = [dict(item) for item in (original.get("criteria") or ())]
        record["evidence"] = [dict(item) for item in (original.get("evidence") or ())]
        record_id = _canonical_record_id(original)
        record["id"] = record_id
        for index, criterion in enumerate(record["criteria"]):
            criterion["id"] = f"{record_id}-{index}"
        canonical.append(record)
    return canonical


def _preserve_existing_record_ids(
    records: list[dict] | tuple[dict, ...],
    previous_records: list[dict] | tuple[dict, ...],
) -> list[dict]:
    """Carry forward published IDs when a record's non-identity metadata changes.

    The current snapshot may have IDs generated by an older identity formula.
    Match using the category-independent programme key, then retain the
    published ID and regenerate criterion IDs under that stable parent ID.
    New programmes continue to use the current canonical ID algorithm.
    """
    previous_by_key: dict[tuple, dict] = {}
    for previous in previous_records:
        previous_by_key.setdefault(_record_deduplication_key(previous), previous)

    preserved: list[dict] = []
    for original in records:
        record = dict(original)
        record["criteria"] = [dict(item) for item in (original.get("criteria") or ())]
        record["evidence"] = [dict(item) for item in (original.get("evidence") or ())]
        previous = previous_by_key.get(_record_deduplication_key(original))
        previous_id = previous.get("id") if previous is not None else None
        if (
            isinstance(previous_id, bool)
            or not isinstance(previous_id, (int, str))
            or previous_id == ""
            or (isinstance(previous_id, int) and previous_id <= 0)
        ):
            record_id = _canonical_record_id(original)
        else:
            record_id = previous_id
        record["id"] = record_id
        for index, criterion in enumerate(record["criteria"]):
            criterion["id"] = f"{record_id}-{index}"
        preserved.append(record)
    return preserved


def _sanitize_and_deduplicate_live_records(
    records: list[dict] | tuple[dict, ...],
    sources: tuple[dict, ...] | list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Quarantine records with broken source/country/provenance and flag provider-copy conflicts."""
    configured_sources = sources if sources is not None else GERMANY_SOURCES
    source_by_name: dict[str, dict] = {}
    ambiguous_source_names: set[str] = set()
    for configured_source in configured_sources:
        source_names = [
            configured_source.get("name"),
            *(configured_source.get("programme_source_names") or {}).values(),
        ]
        for configured_name in source_names:
            normalized_name = " ".join(str(configured_name or "").split()).casefold()
            if not normalized_name:
                continue
            existing = source_by_name.get(normalized_name)
            if existing is not None and existing is not configured_source:
                ambiguous_source_names.add(normalized_name)
            else:
                source_by_name[normalized_name] = configured_source
    accepted: list[dict] = []
    quarantined: list[dict] = []

    for original in records:
        record = dict(original)
        record["criteria"] = [dict(item) for item in (original.get("criteria") or ())]
        record["evidence"] = [dict(item) for item in (original.get("evidence") or ())]
        source_name = " ".join(str(record.get("source_name") or "").split()).casefold()
        source = (
            None if source_name in ambiguous_source_names
            else source_by_name.get(source_name)
        )
        issues: list[str] = []
        if source is None:
            issues.append("unknown_configured_source")
        else:
            expected_country = " ".join(str(source.get("country") or "").split()).casefold()
            record_country = " ".join(str(record.get("country") or "").split()).casefold()
            if expected_country != "germany" or record_country != expected_country:
                issues.append("source_country_mismatch")

            source_origin = _safe_official_origin(str(source.get("official_url") or ""))
            record_origin = _safe_official_origin(str(record.get("source_url") or ""))
            if not _is_permitted_official_origin(source_origin, record_origin):
                issues.append("record_source_outside_configured_origin")

            for evidence_item in [
                *(record.get("evidence") or ()),
                *(record.get("criteria") or ()),
            ]:
                evidence_url = str(evidence_item.get("evidence_url") or "")
                evidence_origin = _safe_official_origin(evidence_url)
                if not _is_permitted_official_origin(source_origin, evidence_origin):
                    issues.append("evidence_outside_configured_origin")
                    break

            curated_programme_provider = (
                source.get("programme_provider_names", {}).get(record.get("source_url"))
            )
            expected_provider = " ".join(
                str(curated_programme_provider or source.get("provider_name") or source.get("name") or "").split()
            ).casefold()
            actual_provider = " ".join(str(record.get("provider_name") or "").split()).casefold()
            curated_provider = source.get("source_type") in {"official_programme", "government", "university"}
            if curated_provider and actual_provider != expected_provider:
                issues.append("provider_attribution_mismatch")

            # For curated programmes, the registry is authoritative. If scraped
            # provider copy contradicts it, do not expose that fragment as a fact.
            provider_evidence = [
                item for item in record["evidence"]
                if str(item.get("field_name") or "").casefold() == "provider_name"
            ]
            if curated_provider and any(
                " ".join(str(item.get("evidence_text") or "").split()).casefold() != expected_provider
                for item in provider_evidence
            ):
                record["evidence"] = [
                    item for item in record["evidence"]
                    if str(item.get("field_name") or "").casefold() != "provider_name"
                ]
                record.setdefault("data_quality_warnings", []).append(
                    "Scraped provider wording conflicted with the curated agency attribution; the registry attribution was retained."
                )
            elif not curated_provider and actual_provider != expected_provider:
                # Directory/index pages can name a third-party provider, but
                # only retain that name when the same official page explicitly
                # supplies a matching provider evidence item.
                has_matching_provider_evidence = any(
                    " ".join(str(item.get("evidence_text") or "").split()).casefold() == actual_provider
                    for item in provider_evidence
                )
                if actual_provider and not has_matching_provider_evidence:
                    record["provider_name"] = source.get("name")
                    record["evidence"] = [
                        item for item in record["evidence"]
                        if str(item.get("field_name") or "").casefold() != "provider_name"
                    ]
                    record.setdefault("data_quality_warnings", []).append(
                        "Uncorroborated scraped provider attribution was replaced with the configured source name."
                    )

        if issues:
            quarantined.append({
                "source_name": record.get("source_name"),
                "source_url": str(record.get("source_url") or "")[:2048],
                "issues": sorted(set(issues)),
            })
            continue
        accepted.append(record)

    return _deduplicate_live_records(accepted), quarantined



async def discover_live_scholarships(
    *,
    request_timeout: httpx.Timeout | None = None,
    budget_seconds: float | None = None,
) -> list[dict]:
    """Fetch current official source pages and extract specific opportunities.

    The scheduled snapshot builder can pass a longer per-request timeout and a
    larger scan budget because it does not run inside a serverless request.
    """
    effective_timeout = request_timeout or REQUEST_TIMEOUT
    effective_budget = DISCOVERY_BUDGET_SECONDS if budget_seconds is None else budget_seconds
    # Every source gets at least one concurrent first-page slot so a slow
    # prefix of the registry cannot starve later providers. Additional pages
    # remain bounded by the per-host semaphore.
    effective_concurrency = max(MAX_CONCURRENT_REQUESTS, len(GERMANY_SOURCES))
    semaphore = asyncio.Semaphore(effective_concurrency)
    request_limits = httpx.Limits(
        max_connections=effective_concurrency,
        max_keepalive_connections=min(MAX_KEEPALIVE_CONNECTIONS, effective_concurrency),
    )
    host_semaphores: dict[str, asyncio.Semaphore] = {}
    results: dict[str, dict] = {}
    successful_pages = 0
    pages_attempted = 0
    pages_unavailable = 0
    pages_cancelled = 0
    failure_diagnostics: list[dict] = []
    source_issues: list[dict] = []
    blocked_sources: set[str] = set()
    rate_limited_sources: set[str] = set()
    source_completed: list[str] = []
    source_failed: list[str] = []
    source_timed_out: list[str] = []
    sources_with_unavailable_pages: set[str] = set()
    scan_started_at = datetime.now(timezone.utc).isoformat()

    async with httpx.AsyncClient(
        timeout=effective_timeout,
        limits=request_limits,
        headers=DISCOVERY_HEADERS,
        # Redirects are handled manually by _fetch_discovery_page for each safe hop.
        follow_redirects=False,
    ) as client:

        def record_failure(url: str, failure: dict, source_name: str | None = None) -> None:
            reason = _failure_reason_label(failure)
            name = source_name or "Unknown source"
            if reason == "blocked":
                blocked_sources.add(name)
            elif reason == "rate_limited":
                rate_limited_sources.add(name)
            if len(source_issues) < MAX_FAILURE_DIAGNOSTICS:
                source_issues.append({
                    "source_name": name,
                    "url": url[:2048],
                    "reason": reason,
                    "http_status": failure.get("http_status"),
                    "message": str(failure.get("message") or "")[:200],
                })
            if len(failure_diagnostics) >= MAX_FAILURE_DIAGNOSTICS:
                return
            failure_diagnostics.append({
                "url": url[:2048],
                "error_category": str(failure.get("error_category") or "unknown_error"),
                "http_status": failure.get("http_status"),
                "redirect_target": failure.get("redirect_target"),
            })

        async def fetch(
            url: str,
            source_name: str,
            allowed_source_url: str | None = None,
        ):
            nonlocal pages_attempted, successful_pages, pages_unavailable, pages_cancelled
            normalized_host = _normalized_host(url) or url
            host_key = normalized_host.removeprefix("www.")
            host_semaphore = host_semaphores.setdefault(
                host_key,
                asyncio.Semaphore(MAX_CONCURRENT_REQUESTS_PER_HOST),
            )
            # Acquire the host slot first so same-provider waiters do not occupy
            # global slots needed by unrelated providers.
            async with host_semaphore:
                async with semaphore:
                    pages_attempted += 1
                    try:
                        html, failure = await _fetch_discovery_page(
                            client, url, allowed_source_url=allowed_source_url or url,
                        )
                    except asyncio.CancelledError:
                        pages_cancelled += 1
                        sources_with_unavailable_pages.add(source_name)
                        record_failure(url, _page_failure(
                            url, "cancelled", "Page request was cancelled by the scan budget.",
                        ), source_name)
                        raise
                    if failure:
                        record_failure(url, failure, source_name)
                    if html:
                        successful_pages += 1
                    else:
                        pages_unavailable += 1
                        sources_with_unavailable_pages.add(source_name)
                    return html, _failure_summary(failure) if failure else None

        async def inspect_page(source: dict, url: str, candidate_title: str | None = None):
            html, error = await fetch(url, source["name"], source["official_url"])
            if not html:
                logger.warning(
                    "Official source page unavailable: source=%s url=%s error=%s",
                    source["name"],
                    url,
                    error or "no response body",
                )
                return None, [], None
            programme_title = source.get("programme_titles", {}).get(url) or candidate_title
            programme_provider = source.get("programme_provider_names", {}).get(url) or source.get("provider_name") or source.get("name")
            programme_source_name = source.get("programme_source_names", {}).get(url) or source["name"]
            parsed = parse_scholarship_page(html, url, programme_title)
            parsed = augment_curated_programme(
                parsed,
                html,
                url,
                programme_title,
                programme_provider,
            )
            programme_followups = source.get("programme_eligibility_urls", {}).get(url, ())
            if parsed and isinstance(programme_followups, str):
                programme_followups = (programme_followups,)
            if parsed:
                for followup_url in programme_followups:
                    followup_html, followup_error = await fetch(followup_url, source["name"])
                    if followup_html:
                        parsed = _augment_villigst_doctoral_faq(parsed, followup_html, followup_url)
                    else:
                        logger.warning(
                            "Curated programme follow-up unavailable: source=%s url=%s error=%s",
                            source["name"], followup_url, followup_error or "no response body",
                        )
            host = _normalized_host(url)
            links = _candidate_links(html, url, host) if host else []
            record_source = source
            if programme_source_name != source["name"] or programme_provider != source.get("provider_name"):
                record_source = {**source, "name": programme_source_name, "provider_name": programme_provider}
            return (_as_record(parsed, record_source, url) if parsed else None), links, html

        async def inspect_source(source: dict):
            source_url = source["official_url"]
            index_urls = _source_page_urls(source)
            eligibility_urls = list(source.get("eligibility_urls", ()))

            async def fetch_eligibility_pages():
                return await asyncio.gather(
                    *(fetch(url, source["name"], url) for url in eligibility_urls),
                    return_exceptions=True,
                )

            async def enrich_records(records_with_html):
                # Batch secondary requirements fetches. Awaiting them inside the
                # index-page completion loop let one slow provider delay every
                # other completed programme in a serverless request.
                requests = []
                for record, page_html in records_with_html:
                    if page_html and not record["criteria"]:
                        requests.extend(
                            (record, url)
                            for url in _eligibility_links(page_html, record["source_url"])
                        )
                if not requests:
                    return
                pages = await asyncio.gather(
                    *(fetch(url, record["source_name"], record["source_url"]) for record, url in requests),
                    return_exceptions=True,
                )
                for (record, requirements_url), page_result in zip(requests, pages):
                    if isinstance(page_result, Exception):
                        logger.warning(
                            "Linked eligibility fetch failed: source=%s url=%s error=%s",
                            record["source_name"],
                            requirements_url,
                            page_result,
                        )
                        _record_unavailable_page(record, requirements_url, f"fetch_error: {type(page_result).__name__}")
                        continue
                    requirements_html, error = page_result
                    if requirements_html:
                        extracted = extract_criteria_from_html(requirements_html, requirements_url)
                        _merge_linked_criteria(record, extracted, requirements_url)
                    else:
                        logger.warning(
                            "Linked eligibility page unavailable: source=%s url=%s error=%s",
                            record["source_name"],
                            requirements_url,
                            error or "no response body",
                        )
                        _record_unavailable_page(record, requirements_url, error or "unavailable")

            eligibility_task = asyncio.create_task(fetch_eligibility_pages())
            index_tasks = [
                asyncio.create_task(
                    inspect_page(source, url, _source_candidate_title(source, url))
                )
                for url in index_urls
            ]
            candidate_urls: dict[str, str] = {}
            root_records: list[tuple[dict, str | None]] = []
            programme_records: list[tuple[dict, str | None]] = []
            detail_task: asyncio.Task | None = None

            async def inspect_details(detail_items: list[tuple[str, str]]) -> None:
                if not detail_items:
                    return
                details = await asyncio.gather(
                    *(inspect_page(source, url, title) for url, title in detail_items),
                    return_exceptions=True,
                )
                detail_records = []
                for item in details:
                    if isinstance(item, Exception):
                        logger.warning(
                            "Official programme detail fetch failed: source=%s error=%s",
                            source["name"],
                            item,
                        )
                        continue
                    record, _links, detail_html = item
                    if record and not _is_generic_source_title(record):
                        detail_records.append((record, detail_html))
                        if _has_actionable_eligibility(record):
                            results[record["source_url"]] = record
                await enrich_records(detail_records)
                for record, _detail_html in detail_records:
                    if _has_actionable_eligibility(record):
                        results[record["source_url"]] = record

            try:
                # Consume index pages as soon as each one completes. A slow root
                # page must not hide faster curated programme pages when the
                # overall serverless discovery budget expires.
                for completed in asyncio.as_completed(index_tasks):
                    try:
                        item = await completed
                    except Exception:
                        logger.exception("Official index page task failed: source=%s", source["name"])
                        continue
                    record, links, page_html = item
                    if record and _is_promotable_source_page(record, source):
                        if _should_merge_source_eligibility(record, source_url):
                            # Source-level eligibility belongs only to the root
                            # programme. Enrich it after the parallel fetch ends,
                            # without blocking direct programme records.
                            root_records.append((record, page_html))
                        else:
                            programme_records.append((record, page_html))
                            if _has_actionable_eligibility(record):
                                results[record["source_url"]] = record
                    for url, title in links:
                        candidate_urls.setdefault(url, title)

                # Candidate detail pages and curated eligibility pages are
                # independent requests. Start both phases together rather than
                # waiting for one network round trip before starting the next.
                detail_limit = 1 if source.get("programme_urls") else MAX_CANDIDATES_PER_SOURCE
                detail_items = [
                    (url, title) for url, title in candidate_urls.items()
                    if not _is_excluded_candidate_url(source, url)
                ][:detail_limit]
                if detail_items:
                    detail_task = asyncio.create_task(inspect_details(detail_items))

                eligibility_results, _ = await asyncio.gather(
                    eligibility_task,
                    enrich_records(programme_records),
                )
                _promote_actionable_records(results, programme_records)
                eligibility_pages: dict[str, str] = {}
                eligibility_failures: dict[str, str] = {}
                for url, page_result in zip(eligibility_urls, eligibility_results):
                    if isinstance(page_result, Exception):
                        logger.warning(
                            "Curated eligibility page fetch failed: source=%s url=%s error=%s",
                            source["name"],
                            url,
                            page_result,
                        )
                        eligibility_failures[url] = f"fetch_error: {type(page_result).__name__}"
                        continue
                    requirements_html, error = page_result
                    if requirements_html:
                        eligibility_pages[url] = requirements_html
                    else:
                        logger.warning(
                            "Curated eligibility page unavailable: source=%s url=%s error=%s",
                            source["name"],
                            url,
                            error or "no response body",
                        )
                        eligibility_failures[url] = error or "unavailable"

                root_followups = []
                for record, page_html in root_records:
                    for requirements_url, requirements_html in eligibility_pages.items():
                        extracted = extract_criteria_from_html(requirements_html, requirements_url)
                        _merge_linked_criteria(record, extracted, requirements_url)
                    for requirements_url, reason in eligibility_failures.items():
                        _record_unavailable_page(record, requirements_url, reason)
                    if page_html and not record["criteria"]:
                        root_followups.append((record, page_html))
                    if _has_actionable_eligibility(record):
                        results[record["source_url"]] = record
                await enrich_records(root_followups)
                for record, _page_html in root_followups:
                    if _has_actionable_eligibility(record):
                        results[record["source_url"]] = record

                if detail_task is not None:
                    await detail_task
            finally:
                child_tasks = [*index_tasks, eligibility_task]
                if detail_task is not None:
                    child_tasks.append(detail_task)
                pending_tasks = [task for task in child_tasks if not task.done()]
                for task in pending_tasks:
                    task.cancel()
                if pending_tasks:
                    await asyncio.gather(*pending_tasks, return_exceptions=True)


        async def run_source_group(sources: list[dict], timeout: float) -> None:
            if not sources:
                return
            if timeout <= 0:
                source_timed_out.extend(source["name"] for source in sources)
                return
            task_sources = {
                asyncio.create_task(inspect_source(dict(source))): source["name"]
                for source in sources
            }
            tasks = list(task_sources)
            done, pending = await asyncio.wait(
                tasks,
                timeout=timeout,
                return_when=asyncio.ALL_COMPLETED,
            )
            for task in pending:
                source_timed_out.append(task_sources[task])
                # Do not await cancellation cleanup here: nested HTTP requests may
                # otherwise keep the public API blocked well beyond the discovery
                # budget. Cancel them and return the opportunities collected so far.
                task.cancel()
            for task in done:
                source_name = task_sources[task]
                if task.cancelled():
                    source_timed_out.append(source_name)
                    continue
                try:
                    task.result()
                except Exception:
                    source_failed.append(source_name)
                    logger.exception("Official source scan failed")
                else:
                    source_completed.append(source_name)

        # Prioritize curated individual programme pages and the main
        # scholarship foundations. Their named awards are more actionable than
        # broad indexes, while the remaining providers still receive a bounded
        # portion of the same live request budget.
        priority_sources = _priority_sources(GERMANY_SOURCES)
        secondary_sources = [
            source for source in GERMANY_SOURCES
            if source not in priority_sources
        ]
        loop = asyncio.get_running_loop()
        # Scan both groups inside the same bounded request window. Running
        # the secondary group only after the priority budget expired left it
        # almost no time on slow providers and made results depend on ordering.
        await asyncio.gather(
            run_source_group(priority_sources, effective_budget),
            run_source_group(secondary_sources, effective_budget),
        )
        # An empty result set is still a valid discovery outcome when source
        # requests completed or timed out. Preserve the coverage report so the
        # API can distinguish "no awards found" from "partial/unavailable scan".

    ordered, quarantined_records = _sanitize_and_deduplicate_live_records(
        list(results.values()), GERMANY_SOURCES
    )
    ordered = sorted(
        ordered,
        key=lambda item: (
            item["application_status"] == "closed",
            item["deadline_date"] is None,
            item["deadline_date"] or "9999-12-31",
            item["title"].casefold(),
        ),
    )
    global LAST_DISCOVERY_REPORT
    total_sources = len(GERMANY_SOURCES)
    completed_names = sorted(set(source_completed))
    timed_out_names = sorted(set(source_timed_out))
    failed_names = sorted(set(source_failed) - set(timed_out_names))
    unavailable_names = sorted(
        sources_with_unavailable_pages - set(timed_out_names) - set(failed_names)
    )
    partial = bool(
        len(completed_names) < total_sources
        or failed_names
        or timed_out_names
        or unavailable_names
        or pages_cancelled
    )
    LAST_DISCOVERY_REPORT = {
        "scan_started_at": scan_started_at,
        "scan_completed_at": datetime.now(timezone.utc).isoformat(),
        "partial": partial,
        "total_sources": total_sources,
        "completed_sources": len(completed_names),
        "failed_sources": failed_names,
        "timed_out_sources": timed_out_names,
        "sources_with_unavailable_pages": unavailable_names,
        "blocked_sources": sorted(blocked_sources),
        "rate_limited_sources": sorted(rate_limited_sources),
        "source_issues": source_issues[:MAX_FAILURE_DIAGNOSTICS],
        "pages_attempted": pages_attempted,
        "pages_succeeded": successful_pages,
        "pages_unavailable": pages_unavailable,
        "pages_cancelled": pages_cancelled,
        "failure_diagnostics": failure_diagnostics,
        "deduplicated_records": max(0, len(results) - len(ordered) - len(quarantined_records)),
        "quarantined_records": len(quarantined_records),
        "quarantine_diagnostics": quarantined_records[:MAX_FAILURE_DIAGNOSTICS],
    }
    return ordered[:MAX_LIVE_RESULTS]
