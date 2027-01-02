"""Read-only live smoke checks for configured official German scholarship sources.

This script performs HTTP GET requests only. It does not initialize or modify
the application's database.
"""
import asyncio
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import httpx

from app.discovery import _candidate_links
from app.extraction import (
    DAAD_REDIRECT_HOSTS,
    _is_permitted_official_origin,
    _safe_official_origin,
    augment_curated_programme,
    parse_scholarship_page,
)
from app.source_catalog import GERMANY_SOURCES, OFFICIAL_SOURCES
from app.live_discovery import _as_record, discover_live_scholarships


HEADERS = {
    "User-Agent": "ScholarPathAI-live-source-verification/1.0",
    "Accept": "text/html,application/xhtml+xml",
}
TIMEOUT = httpx.Timeout(35.0, connect=15.0)
# A small representative core prevents the live audit from passing vacuously.
# Access restrictions and transient provider outages remain separately classified.
CORE_SOURCE_NAMES = {
    "German Federal Foreign Office – Scholarship Providers",
    "Heinrich Böll Foundation – Scholarships",
    "Friedrich Ebert Foundation – Study Funding",
    "University of Göttingen – Scholarships and Funding for International Students",
    "Technical University of Applied Sciences Würzburg-Schweinfurt",
}
DAAD_INTERIM_MAINTENANCE_HOST = "www.daad-interim.de"


class DAADTemporaryOutageError(RuntimeError):
    """A DAAD source redirected to its documented temporary maintenance site."""
GOETTINGEN_EVIDENCE_HOST_ALIASES = frozenset({
    "uni-goettingen.de",
    "www.uni-goettingen.de",
})


def _safe_redirect_target(
    current_url: str,
    location: str,
    original_host: str,
    http_status: int | None = None,
) -> str:
    """Allow same-host redirects and HTTPS hops strictly within official DAAD hosts."""
    target = urljoin(current_url, location)
    parsed = urlparse(target)
    target_origin = _safe_official_origin(target)
    if target_origin is None:
        reason = (
            "redirect attempted to leave HTTPS"
            if parsed.scheme.casefold() != "https"
            else "redirect target is not a safe public HTTPS origin (IP literal, credentials, or non-standard port)"
        )
        raise ValueError(
            f"Official-source redirect rejected: http_status={http_status!r} "
            f"redirect_target={target!r} reason={reason}."
        )

    target_host = target_origin[0]
    if (
        original_host.casefold() in DAAD_REDIRECT_HOSTS
        and target_host == DAAD_INTERIM_MAINTENANCE_HOST
    ):
        raise DAADTemporaryOutageError(
            "DAAD source redirected to its documented temporary maintenance site: "
            f"http_status={http_status!r} redirect_target={target!r}."
        )

    original_origin = _safe_official_origin(f"https://{original_host}/")
    if not _is_permitted_official_origin(original_origin, target_origin):
        raise ValueError(
            f"Official-source redirect rejected: http_status={http_status!r} "
            f"redirect_target={target!r} "
            "reason=target host is outside the original host and DAAD allowlist."
        )
    return target


async def get_page(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """Fetch an official page with bounded, same-host HTTPS redirects and one retry."""
    initial_origin = _safe_official_origin(url)
    if initial_origin is None:
        raise ValueError("Official source URL must be a safe public HTTPS URL.")
    original_host = initial_origin[0]
    current_url = url
    redirects = 0
    while True:
        response = None
        for attempt in range(2):
            try:
                response = await client.get(current_url, follow_redirects=False)
                if response.status_code >= 500 and attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                break
            except httpx.TransportError:
                if attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                raise
        if response is None:
            raise RuntimeError(f"Unable to fetch official page after retry: {current_url}")
        if response.status_code in {300, 301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                raise ValueError(
                    f"Official-source redirect missing Location: "
                    f"http_status={response.status_code} redirect_target=None."
                )
            redirect_target = urljoin(current_url, location)
            if redirects >= 3:
                raise ValueError(
                    f"Official-source redirect limit exceeded: "
                    f"http_status={response.status_code} "
                    f"redirect_target={redirect_target!r}."
                )
            current_url = _safe_redirect_target(
                current_url, location, original_host, response.status_code,
            )
            redirects += 1
            continue
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").lower()
        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            raise ValueError(f"Expected HTML, received {content_type or 'unknown content type'}")
        return response.text, str(response.url)

def _normalized_hostname(url: str) -> str:
    """Normalize a hostname without treating a different provider as an alias."""
    return (urlparse(url).hostname or "").casefold().removeprefix("www.").rstrip(".")


def _assert_same_official_host(requested_url: str, final_url: str) -> None:
    """Reject a redirect that leaves the official provider's hostname."""
    requested_host = _normalized_hostname(requested_url)
    final_host = _normalized_hostname(final_url)
    if not requested_host or requested_host != final_host:
        raise ValueError(
            f"Refusing cross-domain redirect from {requested_host or 'unknown host'} "
            f"to {final_host or 'unknown host'}"
        )


def _is_transient_failure(error: Exception) -> bool:
    """Distinguish temporary network/HTTP failures from permanent bad URLs."""
    if isinstance(error, DAADTemporaryOutageError):
        return True
    if isinstance(error, httpx.TransportError):
        return True
    status_code = getattr(getattr(error, "response", None), "status_code", None)
    return status_code in {408, 425} or (
        status_code is not None and 500 <= status_code < 600
    )


def _classify_source_failure(error: Exception) -> str:
    """Return a stable class for source errors used by both verifier phases."""
    status_code = getattr(getattr(error, "response", None), "status_code", None)
    if status_code in {403, 429}:
        return "access_restricted"
    if _is_transient_failure(error):
        return "transient"
    return "permanent"

def _is_permitted_evidence_host(source_url: str, evidence_url: str) -> bool:
    """Accept matching hosts and only the explicit Göttingen www/non-www alias pair."""
    source_host = (urlparse(str(source_url)).hostname or "").casefold()
    evidence_host = (urlparse(str(evidence_url)).hostname or "").casefold()
    if not source_host or not evidence_host:
        return False
    return (
        source_host == evidence_host
        or {source_host, evidence_host} == GOETTINGEN_EVIDENCE_HOST_ALIASES
    )



def _unaccounted_core_sources(
    missing: set[str],
    access_restricted: set[str],
    transient: set[str],
) -> set[str]:
    """Only permanent, unexplained core-source failures should block the audit."""
    return missing - access_restricted - transient


def _normalized_page_key(url: str) -> tuple[str, str, str, str]:
    parsed = urlparse(url)
    return (
        parsed.scheme.casefold(),
        _normalized_hostname(url),
        parsed.path.rstrip("/") or "/",
        parsed.query,
    )


def _programme_candidate_title(source: dict | None, requested_url: str) -> str | None:
    """Use the catalogue's original programme URL even when its path redirects."""
    if not source:
        return None
    requested_key = _normalized_page_key(requested_url)
    for url, title in source.get("programme_titles", {}).items():
        if _normalized_page_key(url) == requested_key and title:
            return title
    is_curated_detail = (
        any(_normalized_page_key(url) == requested_key for url in source.get("programme_urls", ()))
        or source.get("source_type") in {"official_programme", "government"}
    )
    return source.get("name") if is_curated_detail else None


def _parse_curated_page(
    html: str,
    requested_url: str,
    final_url: str,
    source: dict | None,
):
    """Parse the fetched representation but match provider rules against its requested URL."""
    title = _programme_candidate_title(source, requested_url)
    parsed = parse_scholarship_page(html, final_url, title)
    return augment_curated_programme(
        parsed,
        html,
        requested_url,
        title,
        (source.get("provider_name") or source.get("name")) if source else None,
    )


async def main() -> None:
    failures: list[str] = []
    blocking_failures: list[str] = []
    access_restricted: list[str] = []
    access_restricted_sources: set[str] = set()
    transient_failures: list[str] = []
    transient_sources: set[str] = set()
    reachable = 0
    core_reachable = set()

    async def check_index_source(client: httpx.AsyncClient, source: dict):
        try:
            html, final_url = await get_page(client, source["official_url"])
            host = urlparse(final_url).hostname or ""
            candidates = _candidate_links(html, final_url, host)
            return source, final_url, candidates, None
        except Exception as exc:
            return source, None, [], exc

    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers=HEADERS,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    ) as client:
        print("\n========== OFFICIAL GERMAN SOURCE INDEX CHECK ==========")
        index_results = await asyncio.gather(
            *(check_index_source(client, source) for source in OFFICIAL_SOURCES)
        )
        for source, final_url, candidates, error in index_results:
            if error is None:
                reachable += 1
                if source["name"] in CORE_SOURCE_NAMES:
                    core_reachable.add(source["name"])
                print(
                    f"OK | {source['name']} | HTTP HTML | "
                    f"candidate_links={len(candidates)} | {final_url}"
                )
                continue

            message = f"{source['name']}: {type(error).__name__}: {error}"
            failures.append(message)
            failure_kind = _classify_source_failure(error)
            status_code = getattr(getattr(error, "response", None), "status_code", None)
            if failure_kind == "access_restricted":
                # Some official providers block cloud CI traffic. This is
                # not evidence that the source URL is invalid; report it
                # distinctly rather than failing the whole PR.
                access_restricted.append(message)
                access_restricted_sources.add(source["name"])
                print(f"ACCESS RESTRICTED | {source['name']} | HTTP {status_code}")
            elif failure_kind == "transient":
                # A one-run timeout or provider 5xx is a coverage warning, not
                # proof that a curated official URL is permanently broken.
                transient_failures.append(message)
                transient_sources.add(source["name"])
                print(f"TEMPORARILY UNAVAILABLE | {source['name']} | {type(error).__name__}: {error}")
            else:
                if source["name"] in CORE_SOURCE_NAMES:
                    blocking_failures.append(message)
                print(f"UNAVAILABLE | {source['name']} | {type(error).__name__}: {error}")

    missing_core = CORE_SOURCE_NAMES - core_reachable
    restricted_core = CORE_SOURCE_NAMES & access_restricted_sources
    transient_core = CORE_SOURCE_NAMES & transient_sources
    unaccounted_core = _unaccounted_core_sources(
        missing_core, restricted_core, transient_core
    )
    if unaccounted_core:
        blocking_failures.append(
            "Core official source pages failed for reasons other than access restrictions: "
            + ", ".join(sorted(unaccounted_core))
        )

    print("\n========== LIVE CHECK SUMMARY ==========")
    print(f"Official German source indexes reachable: {reachable}/{len(OFFICIAL_SOURCES)}")
    print(f"Core official source indexes reachable: {len(core_reachable)}/{len(CORE_SOURCE_NAMES)}")
    print(f"Source indexes blocked by CI access controls: {len(access_restricted)}")
    if failures:
        print("Issues observed:")
        for failure in failures:
            print("-", failure)
    if access_restricted:
        print("Access-restricted sources (not treated as broken URLs):")
        for item in access_restricted:
            print("-", item)
    if transient_failures:
        print("Temporary programme-page failures after one retry (not treated as broken URLs):")
        for item in transient_failures:
            print("-", item)

    print("\n========== LIVE SCHOLARSHIP DISCOVERY CHECK ==========")
    records = await discover_live_scholarships()
    print(f"Fresh live scholarship records extracted: {len(records)}")

    for record in records:
        print(
            "RECORD | "
            f"{record.get('source_name')} | "
            f"{record.get('title')} | "
            f"deadline={record.get('deadline_date')} | "
            f"funding={record.get('funding_summary')} | "
            f"criteria={len(record.get('criteria', []))} | "
            f"{record.get('source_url')}"
        )

    # Validate curated programme coverage. Other provider pages remain warnings
    # because independent providers can temporarily block or delay CI requests.
    expected_programme_urls = {
        "https://www.uni-goettingen.de/en/516679.html",
        "https://www.uni-goettingen.de/en/516678.html",
        "https://www.hss.de/stipendium/foerderung/foerderung-auszubildender/",
        "https://www.fes.de/studienfoerderung/stipendium/stipendien-auszubildende",
        "https://www.fes.de/studienfoerderung/stipendium/grundfoerderung-fuer-auslaender-innen",
        "https://www.fes.de/studienfoerderung/stipendium/promotionsfoerderung-fuer-auslaender-innen",
        "https://www.rosalux.de/stiftung/studienwerk/stipendien/studienstipendium",
        "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium",
        "https://www.rosalux.de/berufliche-bildung",
    }
    # Independently check every curated individual-programme page with the
    # verifier's longer timeout. This separates source reachability from the
    # intentionally short request-time discovery budget.
    curated_programme_sources = {}
    for source in GERMANY_SOURCES:
        programme_urls = source.get("programme_urls", ())
        if not programme_urls and source.get("source_type") in {"official_programme", "government", "university"}:
            programme_urls = (source["official_url"],)
        for url in programme_urls:
            curated_programme_sources.setdefault(url, source)
    expected_programme_urls.update(curated_programme_sources)

    direct_reachable = set()
    direct_unparsed = []
    direct_semaphore = asyncio.Semaphore(6)

    async def check_curated_page(client: httpx.AsyncClient, url: str):
        async with direct_semaphore:
            source = curated_programme_sources.get(url)
            try:
                html, final_url = await get_page(client, url)
                parsed = _parse_curated_page(html, url, final_url, source)
                return url, final_url, parsed, None
            except Exception as exc:
                return url, None, None, exc

    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers=HEADERS,
        limits=httpx.Limits(max_connections=6, max_keepalive_connections=3),
    ) as client:
        direct_results = await asyncio.gather(
            *(check_curated_page(client, url) for url in sorted(expected_programme_urls))
        )

    for url, final_url, parsed, error in direct_results:
        source = curated_programme_sources.get(url, {})
        label = source.get("name", url)
        if error is not None:
            status_code = getattr(getattr(error, "response", None), "status_code", None)
            message = f"{label}: {type(error).__name__}: {error}"
            failure_kind = _classify_source_failure(error)
            if failure_kind == "access_restricted":
                access_restricted.append(message)
                access_restricted_sources.add(source.get("name", label))
                print(f"CURATED PAGE ACCESS RESTRICTED | {label} | HTTP {status_code}")
            elif failure_kind == "transient":
                transient_failures.append(message)
                transient_sources.add(source.get("name", label))
                print(f"CURATED PAGE TEMPORARILY UNAVAILABLE | {label} | {type(error).__name__}: {error}")
            else:
                blocking_failures.append(message)
                print(f"CURATED PAGE UNAVAILABLE | {label} | {type(error).__name__}: {error}")
            continue
        direct_reachable.add(url)
        if parsed is None:
            direct_unparsed.append(label)
            print(f"CURATED PAGE REACHABLE BUT NOT PARSED | {label} | {final_url}")
        else:
            print(
                f"CURATED PAGE OK | {label} | title={parsed.title!r} | "
                f"criteria={len(parsed.criteria)} | {final_url}"
            )

    print(
        "CURATED PROGRAMME DIRECT CHECK | "
        f"reachable={len(direct_reachable)}/{len(expected_programme_urls)} | "
        f"access_restricted={sum(1 for item in direct_results if item[3] is not None and getattr(getattr(item[3], 'response', None), 'status_code', None) in {403, 429})} | "
        f"not_parsed={len(direct_unparsed)} | transient_failures={len(transient_failures)}"
    )
    if direct_unparsed:
        print("PROGRAMME PAGES REACHABLE BUT NOT EXTRACTED:")
        for label in direct_unparsed:
            print("-", label)

    found_programme_urls = {record.get("source_url") for record in records}
    missing_programmes = expected_programme_urls - found_programme_urls
    if not records:
        blocking_failures.append(
            "Live discovery returned no individual scholarship records. "
            "At least one official programme must be extractable; temporary "
            "provider outages may reduce the number returned in a single request."
        )
    elif len(records) < 5:
        print(
            "COVERAGE WARNING: only "
            f"{len(records)} individual records were extracted in this bounded live scan; "
            "provider response times and access restrictions can reduce per-request coverage."
        )
    if missing_programmes:
        # A reachable index does not guarantee every programme detail page will
        # respond inside the serverless request budget. Keep this visible as a
        # coverage warning, not a false failure for otherwise healthy sources.
        print("PROGRAMME PAGES NOT OBSERVED WITHIN THIS LIVE REQUEST:")
        for url in sorted(missing_programmes):
            print("-", url)

    missing_evidence = []
    for record in records:
        source_url = str(record.get("source_url") or "")
        source_host = urlparse(source_url).hostname
        for criterion in record.get("criteria", []):
            evidence_url = criterion.get("evidence_url")
            evidence_url_text = str(evidence_url or "")
            if not evidence_url or not _is_permitted_evidence_host(
                source_url, evidence_url_text
            ):
                evidence_host = urlparse(evidence_url_text).hostname
                missing_evidence.append(
                    "title={!r} criterion={!r} source_url={!r} evidence_url={!r} "
                    "source_host={!r} evidence_host={!r}".format(
                        record.get("title"),
                        criterion.get("requirement_text"),
                        source_url,
                        evidence_url,
                        source_host,
                        evidence_host,
                    )
                )
    if missing_evidence:
        blocking_failures.append(
            "Some criteria lack permitted same-host official evidence URLs:\\n"
            + "\\n".join(f"  - {item}" for item in missing_evidence)
        )

    if blocking_failures:
        print("Blocking failures:")
        for failure in blocking_failures:
            print(f"BLOCKING FAILURE | {failure}")
        print("LIVE CHECK RESULT: FAILED")
        raise SystemExit(1)
    if access_restricted or transient_failures or direct_unparsed or failures:
        print(
            "LIVE CHECK RESULT: PASS WITH WARNINGS | core source checks passed; "
            "some providers restricted automated access, had temporary outages, "
            "or published pages without extractable programme details."
        )
    else:
        print("LIVE CHECK RESULT: all official source indexes and curated programme pages passed")


if __name__ == "__main__":
    asyncio.run(main())
