import asyncio
import copy
import math
import secrets
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse

from app.config import settings
from app.currency import CurrencyRateUnavailable, build_conversion, get_currency_snapshot
from app.discovery_snapshot import (
    DEFAULT_SNAPSHOT_PATH,
    load_prebuilt_discovery_snapshot,
)
from app.data_quality import summarize_catalogue_quality
from app.discovery_changes import DEFAULT_CHANGE_HISTORY_PATH, load_change_history
from app.germany_guide import get_germany_guide
from app.live_discovery import (
    _deduplicate_live_records,
    clear_last_discovery_report,
    discover_live_scholarships,
    get_last_discovery_report,
)
from app.matching import match_profile_to_scholarships
from app.source_catalog import GERMANY_SOURCES
from app.verification import (
    DEFAULT_VERIFICATION_REVIEW_PATH,
    apply_verification_reviews,
    build_review_queue,
    load_review_ledger,
)


MAX_MATCH_REQUEST_BYTES = 16 * 1024
SNAPSHOT_MAX_AGE_SECONDS = 24 * 60 * 60

# Keep this allowlist strictly in sync with PROFILE_ALLOWED_FIELDS in
# app/static/index.html. Unsupported fields are rejected at the API boundary.
ALLOWED_PROFILE_FIELDS = frozenset({
    "nationality", "residence_country", "dual_national", "age",
    "regular_government_employee", "public_university_faculty",
    "approved_rd_researcher", "receiving_other_scholarship", "has_phd",
    "target_study_level", "current_education_level", "academic_percentage", "cgpa",
    "education_field", "domicile_region", "years_of_education", "latest_degree_division",
    "hat_score", "hat_category", "gre_score", "university_qs_rank", "admission_confirmed",
    "german_language_level", "professional_experience_years", "professional_experience_after_degree_years",
    "months_in_germany", "residence_duration_exception", "first_semester_timing", "german_residence_permit", "currently_enrolled_in_germany",
    "months_remaining_in_program", "remaining_semesters_in_program", "current_semester_in_program", "standard_programme_semesters", "apprenticeship_year", "apprenticeship_second_year_stage", "recognized_apprenticeship", "has_training_contract",
    "current_university_name", "currently_enrolled_at_current_university",
    "applied_to_current_university",
    "doctoral_admission_confirmed", "doctoral_project_final_phase",
    "test_score_type",
})


class MatchRequestSizeLimitMiddleware:
    """Bound applicant JSON payloads before FastAPI parses them."""

    def __init__(self, app, max_bytes: int = MAX_MATCH_REQUEST_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != "/api/match"
        ):
            await self.app(scope, receive, send)
            return

        content_length = next(
            (value for key, value in scope.get("headers", []) if key.lower() == b"content-length"),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await self._reject(send)
                    return
            except ValueError:
                await self._reject(send)
                return

        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunks.extend(message.get("body", b""))
            if len(chunks) > self.max_bytes:
                await self._reject(send)
                return
            if not message.get("more_body", False):
                break

        body = bytes(chunks)
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(self, send):
        body = b'{"detail":"Matching request is too large."}'
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        })
        await send({"type": "http.response.body", "body": body})


app = FastAPI(
    title=settings.app_name,
    description="Germany-focused scholarship discovery from official-source snapshots and preliminary eligibility matching.",
    version="0.7.0",
)
app.add_middleware(MatchRequestSizeLimitMiddleware)


@app.middleware("http")
async def cache_public_scholarship_reads(request, call_next):
    """Cache public GET data at the edge without ever caching applicant profiles."""
    response = await call_next(request)
    path = request.url.path
    is_scholarship_read = path == "/api/scholarships" or path.startswith("/api/scholarships/")
    is_discovery_status = path == "/api/discovery-status"
    is_discovery_changes = path == "/api/discovery-changes"
    is_source_registry = path == "/api/sources"
    is_germany_guide = path == "/api/germany-guide"
    is_currency_rates = path == "/api/currency-rates"
    is_verification_review_queue = path == "/api/verification/review-queue"
    if request.method == "GET" and response.status_code == 200:
        if is_verification_review_queue:
            response.headers["Cache-Control"] = "no-store"
        elif is_currency_rates:
            # Rates are public and update daily; edge caching reduces repeat source fetches.
            response.headers["Cache-Control"] = "public, s-maxage=1800, stale-while-revalidate=3600"
        elif is_scholarship_read or is_discovery_status or is_discovery_changes:
            # Keep the live catalogue fresh while allowing Vercel's edge cache to
            # absorb repeat visits instead of invoking a serverless function each time.
            response.headers["Cache-Control"] = "public, s-maxage=60, stale-while-revalidate=300"
        elif is_source_registry or is_germany_guide:
            # Curated reference content changes only with a code deployment.
            response.headers["Cache-Control"] = "public, s-maxage=3600, stale-while-revalidate=86400"
    # Applicant-specific matching responses contain profile-derived information.
    # Explicitly prevent browser, proxy, and CDN storage of both request results
    # and any future cacheable POST response.
    if request.method == "POST" and path == "/api/match":
        response.headers["Cache-Control"] = "no-store"

    # Baseline browser protections apply to API errors and the static application
    # as well as successful JSON responses. The CSP deliberately avoids a
    # restrictive script/style policy because the current UI uses inline assets.
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'; object-src 'none'"
    )
    return response

STATIC_DIR = Path(__file__).resolve().parent / "static"


@app.get("/", include_in_schema=False)
def scholarship_home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/verification-workbench", include_in_schema=False)
def verification_workbench() -> FileResponse:
    """Serve the read-only maintainer workspace; reviews are exported locally."""
    return FileResponse(STATIC_DIR / "verification_workbench.html")


@app.get("/api/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Health check without requiring a scholarship database."""
    return {"status": "ok", "discovery": "prebuilt_snapshot_with_live_fallback", "scholarship_storage": "disabled"}


@app.get("/api/currency-rates", tags=["currency"])
async def currency_rates(
    amount: float = Query(default=1, ge=0, le=1_000_000_000),
    from_currency: str = Query(default="PKR", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$"),
    to_currency: str = Query(default="EUR", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$"),
) -> dict:
    """Return one indicative conversion; provider rate tables remain server-side."""
    try:
        snapshot = await get_currency_snapshot()
        return build_conversion(snapshot, amount, from_currency, to_currency)
    except CurrencyRateUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Exchange rates are temporarily unavailable. Please try again later.",
            headers={"Retry-After": "300"},
        ) from exc


@app.get("/api/germany-guide", tags=["guide"])
def germany_guide() -> dict:
    """Return concise, official-source-linked Germany preparation guidance."""
    return get_germany_guide()


@app.get("/api/sources", tags=["sources"])
def list_sources() -> list[dict]:
    """Return the static official German source registry."""
    return [
        {
            "id": index,
            "name": source["name"],
            "official_url": source["official_url"],
            "source_type": source["source_type"],
            "country": source["country"],
            "is_active": True,
        }
        for index, source in enumerate(GERMANY_SOURCES, start=1)
    ]


# Reuse a recent official-source scan across list, detail, and matching requests.
# This is a short-lived process cache only: scholarship records are never written
# to a database. Full discovery is prebuilt by a scheduled job; user requests
# read that snapshot immediately instead of running a 101-page crawl.
DISCOVERY_SNAPSHOT_PATH = DEFAULT_SNAPSHOT_PATH
_DISCOVERY_CACHE_TTL_SECONDS = 60
_discovery_cache_rows: list[dict] | None = None
_discovery_cache_report: dict = {
    "partial": True,
    "status": "unknown",
    "total_sources": len(GERMANY_SOURCES),
    "completed_sources": 0,
    "failed_sources": [],
    "timed_out_sources": [],
    "sources_with_unavailable_pages": [],
    "pages_attempted": 0,
    "pages_succeeded": 0,
    "pages_unavailable": 0,
    "pages_cancelled": 0,
}
_DISCOVERY_STALE_MAX_AGE_SECONDS = 300
_DISCOVERY_STALE_RETRY_SECONDS = 15
_discovery_cache_success_at = 0.0
_discovery_cache_expires_at = 0.0
_discovery_cache_empty_retry_until = 0.0
_discovery_cache_lock = asyncio.Lock()


def _stale_discovery_snapshot() -> list[dict] | None:
    """Serve and cache a very recent last-good scan conservatively during an outage."""
    global _discovery_cache_rows, _discovery_cache_report, _discovery_cache_expires_at
    if _discovery_cache_rows is None or _discovery_cache_success_at <= 0:
        return None
    if _discovery_cache_report.get("snapshot_source") == "prebuilt":
        # A process-cache timeout is not evidence that the committed source snapshot
        # is stale. Re-evaluate its absolute generation time instead.
        rows, report = _apply_snapshot_freshness(
            _discovery_cache_rows,
            _discovery_cache_report,
        )
        _discovery_cache_rows = copy.deepcopy(rows)
        _discovery_cache_report = report
        _discovery_cache_expires_at = monotonic() + _DISCOVERY_STALE_RETRY_SECONDS
        return copy.deepcopy(rows)
    age = monotonic() - _discovery_cache_success_at
    if age < 0 or age > _DISCOVERY_STALE_MAX_AGE_SECONDS:
        return None

    rows = copy.deepcopy(_discovery_cache_rows)
    for row in rows:
        # A stale scan cannot support a current "open" or "upcoming" claim.
        if row.get("application_status") in {"open", "upcoming"}:
            row["application_status"] = "unknown"
        row["is_stale"] = True
        row["stale_age_seconds"] = int(age)

    report = copy.deepcopy(_discovery_cache_report)
    reported_age = (
        report.get("snapshot_age_seconds")
        if report.get("snapshot_stale")
        else int(age)
    )
    report.update({
        "partial": True,
        "status": "stale",
        "stale": True,
        "stale_age_seconds": reported_age,
    })
    # Cache the downgraded snapshot too. Otherwise requests arriving during
    # the short retry window would hit the original fresh rows and could briefly
    # see an expired "open"/"upcoming" claim after the first stale response.
    _discovery_cache_rows = copy.deepcopy(rows)
    _discovery_cache_report = report
    _discovery_cache_expires_at = monotonic() + _DISCOVERY_STALE_RETRY_SECONDS
    return rows


def _snapshot_age_seconds(report: dict, now: datetime | None = None) -> int | None:
    """Return a non-negative UTC age for a snapshot, or None for an invalid timestamp."""
    raw_timestamp = report.get("scan_completed_at") or report.get("generated_at")
    if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
        return None
    try:
        snapshot_time = datetime.fromisoformat(raw_timestamp.strip().replace("Z", "+00:00"))
        if snapshot_time.tzinfo is None:
            snapshot_time = snapshot_time.replace(tzinfo=timezone.utc)
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        age = (
            current_time.astimezone(timezone.utc)
            - snapshot_time.astimezone(timezone.utc)
        ).total_seconds()
    except (OverflowError, TypeError, ValueError):
        return None
    if age < 0:
        return None
    return int(age)


def _apply_snapshot_freshness(
    rows: list[dict],
    report: dict,
    now: datetime | None = None,
) -> tuple[list[dict], dict]:
    """Downgrade time-sensitive application claims when a snapshot is old or undated."""
    rows = copy.deepcopy(rows)
    report = copy.deepcopy(report)
    generated_at = report.get("scan_completed_at") or report.get("generated_at")
    age_seconds = _snapshot_age_seconds(report, now=now)
    stale = age_seconds is None or age_seconds > SNAPSHOT_MAX_AGE_SECONDS

    report["snapshot_generated_at"] = generated_at if isinstance(generated_at, str) else None
    report["snapshot_age_seconds"] = age_seconds
    report["snapshot_max_age_seconds"] = SNAPSHOT_MAX_AGE_SECONDS
    report["snapshot_stale"] = stale

    if stale:
        report["status"] = "stale"
        report["partial"] = True
        report["stale"] = True
        report["stale_age_seconds"] = age_seconds
        report["snapshot_stale_reason"] = (
            "missing_or_invalid_timestamp" if age_seconds is None else "snapshot_overdue"
        )
        for row in rows:
            row["is_stale"] = True
            row["source_scan_stale"] = True
            if age_seconds is not None:
                row["stale_age_seconds"] = age_seconds
                row["source_scan_age_seconds"] = age_seconds
            if row.get("application_status") in {"open", "upcoming"}:
                row["application_status"] = "unknown"
    else:
        report["status"] = "partial" if report.get("partial") else "complete"
        report["stale"] = False
        report.pop("stale_age_seconds", None)
        report.pop("snapshot_stale_reason", None)

    return rows, report


def _load_prebuilt_snapshot_into_cache() -> list[dict] | None:
    """Load the scheduled snapshot into the process cache when no fresher one exists."""
    global _discovery_cache_rows, _discovery_cache_report, _discovery_cache_expires_at
    global _discovery_cache_success_at, _discovery_cache_empty_retry_until

    loaded = load_prebuilt_discovery_snapshot(DISCOVERY_SNAPSHOT_PATH)
    if loaded is None:
        return None
    rows, report = loaded
    rows = _deduplicate_live_records(rows)
    rows, report = _apply_snapshot_freshness(rows, report)
    ledger, ledger_error = load_review_ledger(DEFAULT_VERIFICATION_REVIEW_PATH)
    rows = apply_verification_reviews(rows, ledger)
    if ledger_error:
        report["verification_review_ledger_error"] = ledger_error
    else:
        report.pop("verification_review_ledger_error", None)
    report["snapshot_source"] = "prebuilt"
    _discovery_cache_rows = copy.deepcopy(rows)
    _discovery_cache_report = report
    _discovery_cache_success_at = monotonic()
    _discovery_cache_expires_at = _discovery_cache_success_at + _DISCOVERY_CACHE_TTL_SECONDS
    _discovery_cache_empty_retry_until = 0.0
    return copy.deepcopy(rows)


async def _live_results() -> list[dict]:
    global _discovery_cache_rows, _discovery_cache_report, _discovery_cache_expires_at
    global _discovery_cache_success_at, _discovery_cache_empty_retry_until

    now = monotonic()
    if _discovery_cache_rows is not None and now < _discovery_cache_expires_at:
        return copy.deepcopy(_discovery_cache_rows)
    if _discovery_cache_rows is None and now < _discovery_cache_empty_retry_until:
        return []

    # Single-flight refresh: concurrent visitors share one provider scan instead
    # of launching dozens of duplicate requests to official websites.
    async with _discovery_cache_lock:
        now = monotonic()
        if _discovery_cache_rows is not None and now < _discovery_cache_expires_at:
            return copy.deepcopy(_discovery_cache_rows)
        if _discovery_cache_rows is None and now < _discovery_cache_empty_retry_until:
            return []
        # The prebuilt snapshot is the normal path. It is read immediately from
        # disk and cached in process memory, with no network crawl in the request.
        prebuilt_rows = _load_prebuilt_snapshot_into_cache()
        if prebuilt_rows is not None:
            return prebuilt_rows
        try:
            clear_last_discovery_report()
            rows = _deduplicate_live_records(await discover_live_scholarships())
        except TimeoutError as exc:
            stale_rows = _stale_discovery_snapshot()
            if stale_rows is not None:
                return stale_rows
            raise HTTPException(
                status_code=504,
                detail="Official-source discovery took too long. Please try again.",
            ) from exc
        except Exception as exc:
            stale_rows = _stale_discovery_snapshot()
            if stale_rows is not None:
                return stale_rows
            raise HTTPException(
                status_code=502,
                detail="Live discovery could not reach the official sources. Please try again.",
            ) from exc

        report = get_last_discovery_report()
        if report:
            report["status"] = "partial" if report.get("partial") else "complete"
        else:
            report = {
                "partial": True,
                "status": "unknown",
                "total_sources": len(GERMANY_SOURCES),
                "completed_sources": 0,
                "failed_sources": [],
                "timed_out_sources": [],
                "sources_with_unavailable_pages": [],
                "pages_attempted": 0,
                "pages_succeeded": 0,
                "pages_unavailable": 0,
                "pages_cancelled": 0,
            }

        # A partial scan must not silently replace a recent complete snapshot
        # with a smaller subset; otherwise repeat requests on different warm
        # or cold instances can swing between very different catalogues.
        if rows and report.get("partial"):
            stale_rows = _stale_discovery_snapshot()
            if stale_rows is not None:
                return stale_rows

        # An empty partial/unknown scrape is not a successful empty catalogue.
        # Keep the last-good rows and downgrade them to stale when possible;
        # otherwise use a short negative-cache window without storing [] as data.
        if not rows and (report.get("partial") or report.get("status") == "unknown"):
            stale_rows = _stale_discovery_snapshot()
            if stale_rows is not None:
                return stale_rows
            _discovery_cache_rows = None
            _discovery_cache_success_at = 0.0
            _discovery_cache_expires_at = 0.0
            _discovery_cache_empty_retry_until = monotonic() + _DISCOVERY_STALE_RETRY_SECONDS
            report.update({"partial": True, "status": "partial_empty", "stale": False})
            _discovery_cache_report = copy.deepcopy(report)
            return []

        ledger, ledger_error = load_review_ledger(DEFAULT_VERIFICATION_REVIEW_PATH)
        rows = apply_verification_reviews(rows, ledger)
        if ledger_error:
            report["verification_review_ledger_error"] = ledger_error
        else:
            report.pop("verification_review_ledger_error", None)
        _discovery_cache_rows = copy.deepcopy(rows)
        _discovery_cache_success_at = monotonic()
        _discovery_cache_empty_retry_until = 0.0
        _discovery_cache_report = copy.deepcopy(report)
        # A partial result with no prior snapshot is still usable, but it is
        # held only briefly so a later request can recover full coverage.
        cache_ttl = (
            min(_DISCOVERY_CACHE_TTL_SECONDS, _DISCOVERY_STALE_RETRY_SECONDS)
            if report.get("partial")
            else _DISCOVERY_CACHE_TTL_SECONDS
        )
        _discovery_cache_expires_at = monotonic() + cache_ttl
        return copy.deepcopy(_discovery_cache_rows)


def _snapshot_for_match() -> list[dict]:
    """Read only the cached or prebuilt source snapshot; never scan here."""
    now = monotonic()
    if _discovery_cache_rows is not None and now < _discovery_cache_expires_at:
        return [row for row in copy.deepcopy(_discovery_cache_rows) if row.get("review_status") != "rejected"]
    if _discovery_cache_rows is not None:
        stale_rows = _stale_discovery_snapshot()
        if stale_rows is not None:
            return [row for row in stale_rows if row.get("review_status") != "rejected"]
    prebuilt_rows = _load_prebuilt_snapshot_into_cache()
    if prebuilt_rows is not None:
        return [row for row in prebuilt_rows if row.get("review_status") != "rejected"]
    raise HTTPException(
        status_code=503,
        detail=(
            "The live scholarship catalogue is still loading. "
            "Wait for the scholarship list to load, then try matching again."
        ),
        headers={"Retry-After": "15"},
    )


@app.get("/api/discovery-status", tags=["scholarships"])
async def discovery_status() -> dict:
    """Expose snapshot age and official-source coverage for the latest catalogue data."""
    rows = await _live_results()
    payload = copy.deepcopy(_discovery_cache_report)
    payload["data_quality"] = summarize_catalogue_quality(rows)
    return payload

@app.get("/api/discovery-changes", tags=["scholarships"])
def discovery_changes(limit: int = Query(default=10, ge=1, le=30)) -> dict:
    """Return recent public scholarship source changes; no applicant data is stored."""
    history = load_change_history(DEFAULT_CHANGE_HISTORY_PATH)
    return {"updated_at": history.get("updated_at"), "events": history.get("events", [])[:limit]}


@app.get("/api/verification/review-queue", tags=["verification"])
async def verification_review_queue() -> dict:
    """Return a maintainer review queue; this route cannot approve or alter records."""
    rows = await _live_results()
    ledger, ledger_error = load_review_ledger(DEFAULT_VERIFICATION_REVIEW_PATH)
    queue = build_review_queue(rows, ledger)
    queue["ledger_error"] = ledger_error
    return queue


@app.get("/api/scholarships", tags=["scholarships"])
async def list_scholarships(
    country: str | None = Query(default=None, min_length=2, max_length=100),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    """Return opportunities from the latest official-source snapshot or live fallback."""
    if status not in (None, "all", "unverified", "verified", "expired", "candidate", "rejected"):
        raise HTTPException(status_code=422, detail="Unsupported scholarship status")
    rows = await _live_results()
    rows = [row for row in rows if row.get("review_status") != "rejected"]
    if country and country.strip().casefold() not in {"germany", "de"}:
        return []
    if status not in (None, "all"):
        rows = [row for row in rows if row["status"] == status]
    return rows[offset:offset + limit]


@app.get("/api/scholarships/{scholarship_id}", tags=["scholarships"])
async def get_scholarship(scholarship_id: int) -> dict:
    """Resolve an opportunity from the current in-process catalogue snapshot."""
    rows = await _live_results()
    for row in rows:
        if row["id"] == scholarship_id and row.get("review_status") != "rejected":
            return row
    raise HTTPException(status_code=404, detail="This opportunity was not found in the current live source scan.")


@app.post("/api/match", tags=["matching"])
async def match_profile(profile: dict) -> dict:
    """Match the submitted profile against recently fetched official-source criteria."""
    unknown_fields = set(profile) - ALLOWED_PROFILE_FIELDS
    if unknown_fields:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported profile fields: {', '.join(sorted(unknown_fields))}",
        )
    # Text profile fields are intentionally small and typed. This prevents
    # malformed JSON values or oversized strings from flowing into matching
    # explanations and the browser UI.
    text_field_limits = {
        "nationality": 80,
        "residence_country": 80,
        "target_study_level": 32,
        "current_education_level": 32,
        "education_field": 120,
        "domicile_region": 100,
        "latest_degree_division": 40,
        "hat_category": 12,
        "german_language_level": 24,
        "residence_duration_exception": 80,
        "first_semester_timing": 80,
        "german_residence_permit": 80,
        "current_university_name": 140,
        "test_score_type": 8,
        "apprenticeship_second_year_stage": 24,
    }
    for field, maximum in text_field_limits.items():
        value = profile.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"{field} must be text.")
        if len(value) > maximum:
            raise HTTPException(
                status_code=422,
                detail=f"{field} must be {maximum} characters or fewer.",
            )

    # Reject malformed scalar types at the API boundary instead of silently
    # treating objects, arrays, booleans, or non-finite numbers as answers.
    boolean_fields = {
        "dual_national", "regular_government_employee", "public_university_faculty",
        "approved_rd_researcher", "receiving_other_scholarship", "has_phd",
        "admission_confirmed", "currently_enrolled_in_germany",
        "recognized_apprenticeship",
        "has_training_contract", "currently_enrolled_at_current_university",
        "applied_to_current_university", "doctoral_admission_confirmed",
        "doctoral_project_final_phase",
    }
    for field in boolean_fields:
        value = profile.get(field)
        if value is not None and not isinstance(value, bool):
            raise HTTPException(status_code=422, detail=f"{field} must be a boolean.")

    numeric_fields = {
        "age", "academic_percentage", "cgpa", "years_of_education",
        "hat_score", "gre_score", "university_qs_rank",
        "professional_experience_years", "professional_experience_after_degree_years", "months_in_germany",
        "months_remaining_in_program", "remaining_semesters_in_program",
        "current_semester_in_program", "standard_programme_semesters",
        "apprenticeship_year",
    }
    for field in numeric_fields:
        value = profile.get(field)
        if value is None or value == "":
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise HTTPException(status_code=422, detail=f"{field} must be a number.")
        try:
            numeric_value = float(value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"{field} must be a valid number.") from exc
        if not math.isfinite(numeric_value):
            raise HTTPException(status_code=422, detail=f"{field} must be a finite number.")

    # Mirror the input controls' actual domains at the API boundary. Browser
    # min/max attributes are helpful UX, not a security or data-quality check.
    numeric_ranges = {
        "age": (13, 100),
        "academic_percentage": (0, 100),
        "cgpa": (0, 4),
        "years_of_education": (0, 30),
        "hat_score": (0, 100),
        "gre_score": (0, 340),
        "university_qs_rank": (1, 2000),
        "professional_experience_years": (0, 60),
        "professional_experience_after_degree_years": (0, 60),
        "months_in_germany": (0, 1200),
        "months_remaining_in_program": (0, 120),
        "remaining_semesters_in_program": (0, 30),
        "current_semester_in_program": (1, 30),
        "standard_programme_semesters": (1, 30),
    }
    for field, (minimum, maximum) in numeric_ranges.items():
        value = profile.get(field)
        if value is None or value == "":
            continue
        numeric_value = float(value)
        if not minimum <= numeric_value <= maximum:
            raise HTTPException(
                status_code=422,
                detail=f"{field} must be between {minimum} and {maximum}.",
            )

    required_fields = {
        "nationality": "nationality",
        "current_education_level": "highest education completed",
        "target_study_level": "next study level",
    }
    # Validate every select-backed profile field against the same finite set
    # of choices presented by the UI. Optional empty values remain unanswered.
    allowed_profile_values = {
        "current_education_level": {
            "below_matric", "matric", "intermediate", "bachelors",
            "masters", "phd", "vocational_training",
        },
        "target_study_level": {
            "matric", "intermediate", "bachelors", "master", "phd",
            "vocational_training",
        },
        "test_score_type": {"gre", "hat"},
        "hat_category": {"HAT-I", "HAT-II", "HAT-III", "HAT-IV"},
        "latest_degree_division": {"first", "second", "third", "other", "1st", "2nd", "3rd", "gpa", "cgpa", "percentage", "unknown"},
        "german_language_level": {"NONE", "A1", "A2", "B1", "B2", "C1", "C2"},
        "residence_duration_exception": {"prior_study", "study_preparation", "none"},
        "german_residence_permit": {"study", "other", "none"},
        "first_semester_timing": {
            "not_started", "at_beginning", "after_beginning", "later_semester",
        },
        "apprenticeship_second_year_stage": {"beginning", "later"},
        "domicile_region": {
            "Punjab", "Sindh", "Khyber Pakhtunkhwa", "Balochistan",
            "Islamabad Capital Territory", "Azad Jammu and Kashmir", "Gilgit-Baltistan",
        },
    }
    for field, allowed_values in allowed_profile_values.items():
        value = profile.get(field)
        if value is not None and value != "" and value not in allowed_values:
            descriptions = {
                "current_education_level": "current education level",
                "target_study_level": "target study level",
                "test_score_type": "test type",
                "hat_category": "HAT category",
                "latest_degree_division": "degree division",
                "german_language_level": "German language level",
                "residence_duration_exception": "residence exception",
                "german_residence_permit": "residence permit purpose",
                "first_semester_timing": "semester start stage",
                "apprenticeship_second_year_stage": "apprenticeship stage",
                "domicile_region": "domicile region",
            }
            raise HTTPException(
                status_code=422,
                detail=f"{field} is not a supported {descriptions[field]}.",
            )

    # These fields represent counts or whole-number scores. Reject fractions
    # instead of letting an invalid value silently pass a dropdown/range check.
    integer_fields = {
        "age", "hat_score", "gre_score", "university_qs_rank",
        "years_of_education", "months_in_germany",
        "months_remaining_in_program", "remaining_semesters_in_program",
        "current_semester_in_program", "standard_programme_semesters",
        "apprenticeship_year",
    }
    for field in integer_fields:
        value = profile.get(field)
        if value is None or value == "":
            continue
        try:
            if not float(value).is_integer():
                raise HTTPException(status_code=422, detail=f"{field} must be a whole number.")
        except (OverflowError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"{field} must be a valid whole number.") from exc
    if profile.get("apprenticeship_year") not in (None, ""):
        if not 1 <= float(profile["apprenticeship_year"]) <= 4:
            raise HTTPException(
                status_code=422,
                detail="apprenticeship_year must be between 1 and 4.",
            )

    missing_fields = [
        label for field, label in required_fields.items()
        if not isinstance(profile.get(field), str) or not profile[field].strip()
    ]
    if missing_fields:
        raise HTTPException(
            status_code=422,
            detail="Please provide the required profile details: " + ", ".join(missing_fields),
        )

    scholarships = _snapshot_for_match()
    criteria_by_id = {row["id"]: row.get("criteria", []) for row in scholarships}
    results = match_profile_to_scholarships(scholarships, criteria_by_id, profile)
    visible_results = [item for item in results if item["match_status"] != "not_eligible"]
    source_scan_stale = any(row.get("is_stale") for row in scholarships)
    snapshot_report = _discovery_cache_report if isinstance(_discovery_cache_report, dict) else {}
    snapshot_age_seconds = snapshot_report.get("snapshot_age_seconds")
    snapshot_generated_at = (
        snapshot_report.get("snapshot_generated_at")
        or snapshot_report.get("generated_at")
        or snapshot_report.get("scan_completed_at")
    )
    snapshot_stale = bool(snapshot_report.get("snapshot_stale")) or source_scan_stale
    if snapshot_stale and snapshot_age_seconds is not None:
        notice = (
            "The latest official-source snapshot is overdue for refresh (about "
            f"{int(snapshot_age_seconds) // 3600} hours old). Open and upcoming rounds were "
            "downgraded to unknown. Recheck each provider's current application status before acting."
        )
    elif snapshot_stale:
        notice = (
            "The latest official-source snapshot has no trustworthy timestamp. This match uses the "
            "last successful scan; open and upcoming rounds were downgraded to unknown. Recheck each "
            "provider's current application status."
        )
    else:
        notice = (
            "Preliminary matching against the latest official-source data. Unknown or unsupported "
            "requirements are not assumed satisfied. Application availability is shown separately "
            "from eligibility. Newly discovered records are not independently verified by ScholarPath. "
            "Confirm the current round, deadline and requirements directly with the official provider."
        )
    return {
        "total": len(results),
        "source_scan_stale": source_scan_stale,
        "snapshot_stale": snapshot_stale,
        "snapshot_generated_at": snapshot_generated_at,
        "snapshot_age_seconds": snapshot_age_seconds,
        "likely_eligible": sum(item["match_status"] == "likely_eligible" for item in results),
        "needs_more_information": sum(item["match_status"] == "needs_more_information" for item in results),
        "not_eligible": sum(item["match_status"] == "not_eligible" for item in results),
        "open_opportunities": sum(item.get("application_status") == "open" for item in visible_results),
        "upcoming_opportunities": sum(item.get("application_status") == "upcoming" for item in visible_results),
        "closed_opportunities": sum(item.get("application_status") == "closed" for item in visible_results),
        "unknown_application_status": sum(item.get("application_status") == "unknown" for item in visible_results),
        "shortlisted_only_opportunities": sum(item.get("application_status") == "shortlisted_only" for item in visible_results),
        "discontinued_opportunities": sum(item.get("application_status") == "discontinued" for item in visible_results),
        "results": visible_results,
        "notice": notice,
    }


@app.get("/api/cron/discover", tags=["discovery"])
async def scheduled_discovery(authorization: str | None = Header(default=None)) -> dict:
    """Legacy endpoint disabled: scheduled jobs must not create stored scholarships."""
    if not settings.cron_secret:
        raise HTTPException(status_code=410, detail="Scheduled database discovery has been retired.")
    expected = f"Bearer {settings.cron_secret}"
    if not authorization or not secrets.compare_digest(authorization, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")
    raise HTTPException(
        status_code=410,
        detail="Scholarships are discovered live when students search; no records are stored.",
    )
