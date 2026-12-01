import asyncio
import ipaddress
import logging
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup

from app.database import get_connection


DISCOVERY_TERMS = (
    "scholarship",
    "financial aid",
    "fellowship",
    "grant",
    "funding",
    "studentship",
)
MAX_RESPONSE_BYTES = 2_000_000
MAX_LINKS_PER_SOURCE = 400
USER_AGENT = "ScholarPathAI/0.1 (+official scholarship source indexer)"
logger = logging.getLogger(__name__)


@dataclass
class SourceResult:
    source_id: int
    source_name: str
    status: str
    candidates_found: int = 0
    message: str | None = None


def _daad_database_page_urls(source_url: str) -> list[str]:
    """Return the 17 result pages exposed by the DAAD Pakistan database."""
    parsed = urlparse(source_url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if "scholarship-database" not in parsed.path:
        return [source_url]
    pages = []
    for page_number in range(1, 18):
        page_query = dict(query)
        page_query["pg"] = [str(page_number)]
        pages.append(urlunparse(parsed._replace(query=urlencode(page_query, doseq=True))))
    return pages


def _normalized_host(url: str) -> str | None:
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
            return normalized_host
        return None
    except (UnicodeError, ValueError):
        return None


def _link_label(anchor) -> str:
    """Read visible and accessible labels, including image-only links."""
    labels = [
        anchor.get_text(" ", strip=True),
        anchor.get("aria-label", ""),
        anchor.get("title", ""),
    ]
    for image in anchor.find_all("img"):
        labels.extend((image.get("alt", ""), image.get("title", "")))

    for label in labels:
        cleaned = " ".join(str(label).split())
        if cleaned:
            return cleaned
    return ""


def _candidate_links(html: str, page_url: str, allowed_host: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True, limit=MAX_LINKS_PER_SOURCE):
        href = str(anchor.get("href", "")).strip()
        title = _link_label(anchor)
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute_url = urljoin(page_url, href)
        parsed = urlparse(absolute_url)
        host = _normalized_host(absolute_url)
        if host != allowed_host or parsed.fragment:
            continue
        path_lower = parsed.path.lower()
        title_lower = title.casefold()

        # Ignore site navigation, authentication, archives, contact pages and
        # downloadable reference documents. These are not individual opportunity
        # pages and otherwise inflate the review queue.
        excluded_path_markers = (
            "/_layouts/15/authenticate.aspx",
            "/contactus.aspx",
            "/inactive-scholarships",
            "/archive",
            "/documents/",
        )
        excluded_extensions = (
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
        )
        if any(marker in path_lower for marker in excluded_path_markers):
            continue
        if path_lower.endswith(excluded_extensions):
            continue
        if title_lower in {"sign in", "log in", "login", "contact us"}:
            continue

        # HEC's shared root index is linked from several category pages.
        # Keep named programme subpages such as /IDPS/Pages/default.aspx,
        # but do not rediscover the generic /scholarshipsgrants/Pages/default.aspx.
        if path_lower.rstrip("/") == "/english/scholarshipsgrants/pages/default.aspx":
            continue

        row = anchor.find_parent(["tr", "article", "li"])
        context = row.get_text(" ", strip=True) if row else ""
        searchable = f"{title} {context} {parsed.path}".lower()
        is_daad_detail = "detail_to_show=" in parsed.query
        if not is_daad_detail and not any(term in searchable for term in DISCOVERY_TERMS):
            continue
        # DAAD stores the selected programme ID in the query string; preserve it.
        clean_url = parsed._replace(fragment="").geturl() if is_daad_detail else parsed._replace(query="", fragment="").geturl()
        if clean_url == page_url:
            continue
        fallback = parsed.path.rsplit("/", 1)[-1] or "Scholarship information"
        found.setdefault(clean_url, title or fallback)
    return list(found.items())


async def _fetch_source(client: httpx.AsyncClient, source: dict) -> SourceResult:
    """Crawl a small, same-host set of official index/detail pages.

    Linked pages remain candidates only; the evidence-based extractor decides
    whether each page represents a real, specific opportunity.
    """
    source_url = source["official_url"]
    allowed_host = _normalized_host(source_url)
    if not allowed_host:
        return SourceResult(source["id"], source["name"], "skipped", message="Source URL must use HTTPS on the standard port.")

    # Keep the crawl bounded for serverless execution while looking beyond
    # the first navigation page. Only scholarship-related same-host links are
    # followed, and each URL is fetched at most once per run.
    is_daad_database = "scholarship-database" in source_url
    max_pages = 18 if is_daad_database else 8
    max_depth = 2
    queue: list[tuple[str, int]] = (
        [(url, 0) for url in _daad_database_page_urls(source_url)]
        if is_daad_database else [(source_url, 0)]
    )
    visited: set[str] = set()
    discovered: dict[str, str] = {}
    first_page_error: str | None = None
    successful_pages = 0

    while queue and len(visited) < max_pages:
        page_url, depth = queue.pop(0)
        if page_url in visited:
            continue
        visited.add(page_url)
        try:
            async with client.stream("GET", page_url) as response:
                if response.status_code != 200:
                    if depth == 0:
                        first_page_error = f"HTTP {response.status_code}"
                    continue
                final_host = _normalized_host(str(response.url))
                if final_host != allowed_host:
                    if depth == 0:
                        first_page_error = "Cross-domain redirect was not followed."
                    continue
                content_type = response.headers.get("content-type", "").lower()
                if "text/html" not in content_type:
                    if depth == 0:
                        first_page_error = "Source did not return HTML."
                    continue
                length = response.headers.get("content-length")
                if length and length.isdigit() and int(length) > MAX_RESPONSE_BYTES:
                    if depth == 0:
                        first_page_error = "Source page exceeds the size limit."
                    continue
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        chunks = []
                        break
                    chunks.append(chunk)
                if not chunks:
                    if depth == 0:
                        first_page_error = "Source page exceeded the size limit while downloading."
                    continue
                html = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                successful_pages += 1
        except httpx.TimeoutException:
            if depth == 0:
                first_page_error = "Source request timed out."
            continue
        except httpx.HTTPError as exc:
            if depth == 0:
                first_page_error = f"HTTP request failed: {type(exc).__name__}"
            continue

        links = _candidate_links(html, page_url, allowed_host)
        for url, title in links:
            discovered.setdefault(url, title)
            if depth < max_depth and url not in visited and all(url != queued for queued, _ in queue):
                queue.append((url, depth + 1))

    if successful_pages == 0:
        return SourceResult(
            source["id"], source["name"], "failed",
            message=first_page_error or "No official HTML pages could be read.",
        )

    with get_connection() as connection:
        inserted = 0
        for url, title in discovered.items():
            cursor = connection.execute(
                """INSERT INTO discovery_candidates
                   (source_id, title, candidate_url, status)
                   VALUES (?, ?, ?, 'candidate')
                   ON CONFLICT(source_id, candidate_url) DO NOTHING""",
                (source["id"], title[:300], url),
            )
            if cursor.rowcount > 0:
                inserted += cursor.rowcount
    return SourceResult(
        source["id"], source["name"], "completed",
        candidates_found=inserted,
        message=(f"Read {successful_pages} official pages; some linked pages were unavailable."
                 if successful_pages < len(visited) else None),
    )


async def _safe_fetch_source(client: httpx.AsyncClient, source: dict) -> SourceResult:
    """Keep one malformed or unavailable source from aborting the full discovery run."""
    try:
        return await _fetch_source(client, source)
    except Exception as exc:
        logger.exception(
            "Unexpected discovery failure for source_id=%s name=%s",
            source.get("id"),
            source.get("name"),
        )
        return SourceResult(
            source["id"],
            source["name"],
            "failed",
            message=f"Unexpected discovery error: {type(exc).__name__}",
        )


async def discover_from_active_sources() -> list[SourceResult]:
    """Index scholarship-related links on configured official source pages.

    This produces review candidates only. It does not create scholarship records
    or verify authenticity, eligibility, deadlines, or whether applications are open.
    """
    with get_connection() as connection:
        sources = [dict(row) for row in connection.execute(
            "SELECT id, name, official_url FROM sources WHERE is_active = 1 ORDER BY id"
        ).fetchall()]

    timeout = httpx.Timeout(12.0, connect=5.0)
    limits = httpx.Limits(max_connections=3, max_keepalive_connections=2)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    results: list[SourceResult] = []
    async with httpx.AsyncClient(
        timeout=timeout,
        limits=limits,
        headers=headers,
        follow_redirects=False,
    ) as client:
        # Run a small bounded batch concurrently so serverless scheduled
        # invocations finish within their execution window.
        results = await asyncio.gather(
            *(_safe_fetch_source(client, source) for source in sources)
        )
    return list(results)
