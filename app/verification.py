"""Human-reviewed evidence ledger for scholarship verification.

Discovery can suggest and extract opportunities, but it never independently
verifies them. Only a current, complete maintainer review in the committed
ledger can promote an opportunity to verified.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VERIFICATION_REVIEW_PATH = PROJECT_ROOT / "data" / "verification_reviews.json"
REVIEW_SCHEMA_VERSION = 1
REVIEW_MAX_AGE_DAYS = 30

REQUIRED_REVIEW_CHECKS = (
    ("opportunity_identity", "Specific scholarship identity and scope"),
    ("provider_identity", "Official provider identity"),
    ("eligibility", "Eligibility and applicant group"),
    ("funding", "Funding amount, duration and conditions"),
    ("application_cycle", "Current application cycle and deadline"),
    ("application_route", "Application route, documents and selection process"),
)
_REQUIRED_CONFIRMED_FOR_VERIFICATION = frozenset({
    "opportunity_identity",
    "provider_identity",
    "eligibility",
})
_VALID_OUTCOMES = frozenset({"confirmed", "not_published", "not_applicable", "conflict"})
_VALID_DECISIONS = frozenset({"verified", "rejected", "needs_update"})
_FINGERPRINT_FIELDS = (
    "id", "title", "provider_name", "country", "study_destination",
    "funding_summary", "application_url", "deadline_text", "deadline_date",
    "application_schedule_text", "application_status", "applicant_category", "source_name", "source_url",
    "description", "criteria", "evidence",
)


def empty_review_ledger() -> dict:
    return {"schema_version": REVIEW_SCHEMA_VERSION, "reviews": []}


def _as_utc(value: datetime | None) -> datetime:
    result = value or datetime.now(timezone.utc)
    if result.tzinfo is None or result.utcoffset() is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (OverflowError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _normalise_official_url(value: object) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    if any(ord(character) < 32 or character.isspace() or character == "\\" for character in value):
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
        host = parsed.hostname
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
            not normalized_host
            or normalized_host == "localhost"
            or normalized_host.endswith((".localhost", ".local", ".internal"))
            or "." not in normalized_host
        ):
            return None
        try:
            ipaddress.ip_address(normalized_host.strip("[]"))
        except ValueError:
            pass
        else:
            return None
    except (UnicodeError, ValueError):
        return None
    return urlunsplit(("https", normalized_host, parsed.path or "/", parsed.query, ""))


def scholarship_fingerprint(record: dict) -> str:
    """Hash the source-backed facts, not scan timestamps or the review decision."""
    payload = {key: record.get(key) for key in _FINGERPRINT_FIELDS}
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def approved_evidence_urls(record: dict) -> set[str]:
    """Accept evidence only from URLs already attached to this opportunity."""
    candidates = [record.get("source_url"), record.get("application_url")]
    for item in record.get("evidence") or []:
        if isinstance(item, dict):
            candidates.append(item.get("evidence_url"))
    for item in record.get("criteria") or []:
        if isinstance(item, dict):
            candidates.append(item.get("evidence_url"))
    return {
        normalized
        for value in candidates
        if (normalized := _normalise_official_url(value)) is not None
    }


def validate_review_entry(
    record: dict,
    review: dict,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Return validation errors; verified decisions require a complete evidence pack."""
    errors: list[str] = []
    current_time = _as_utc(now)

    try:
        if int(review.get("scholarship_id")) != int(record.get("id")):
            errors.append("scholarship_id_mismatch")
    except (TypeError, ValueError):
        errors.append("invalid_scholarship_id")

    reviewer = review.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer.strip()) > 120:
        errors.append("reviewer_required")

    decision = review.get("decision")
    if decision not in _VALID_DECISIONS:
        errors.append("unsupported_decision")

    reason = review.get("decision_reason")
    if decision in {"rejected", "needs_update"} and (
        not isinstance(reason, str) or len(reason.strip()) < 12 or len(reason.strip()) > 1000
    ):
        errors.append("decision_reason_required")

    reviewed_at = _parse_utc(review.get("reviewed_at"))
    if reviewed_at is None:
        errors.append("reviewed_at_must_be_timezone_aware")
    elif reviewed_at > current_time:
        errors.append("reviewed_at_is_in_the_future")
    elif decision == "verified" and current_time - reviewed_at > timedelta(days=REVIEW_MAX_AGE_DAYS):
        errors.append("review_expired")

    if review.get("snapshot_fingerprint") != scholarship_fingerprint(record):
        errors.append("source_record_changed")

    checks = review.get("checks")
    if not isinstance(checks, dict):
        errors.append("review_checks_required")
        checks = {}
    allowed_check_ids = {check_id for check_id, _ in REQUIRED_REVIEW_CHECKS}
    for check_id in allowed_check_ids - set(checks):
        errors.append("missing_check:" + check_id)
    for check_id in set(checks) - allowed_check_ids:
        errors.append("unsupported_check:" + str(check_id))

    allowed_urls = approved_evidence_urls(record)
    evidence_total = 0
    for check_id, _label in REQUIRED_REVIEW_CHECKS:
        check = checks.get(check_id)
        if not isinstance(check, dict):
            continue
        outcome = check.get("outcome")
        if outcome not in _VALID_OUTCOMES:
            errors.append("invalid_outcome:" + check_id)
        notes = check.get("notes", "")
        if outcome in {"not_published", "not_applicable", "conflict"} and (
            not isinstance(notes, str) or len(notes.strip()) < 12
        ):
            errors.append("explanation_required:" + check_id)

        evidence = check.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append("evidence_required:" + check_id)
            continue
        if len(evidence) > 10:
            errors.append("too_many_evidence_items:" + check_id)
            continue

        for item in evidence:
            evidence_total += 1
            if not isinstance(item, dict):
                errors.append("invalid_evidence_item:" + check_id)
                continue
            evidence_url = _normalise_official_url(item.get("source_url"))
            if evidence_url is None or evidence_url not in allowed_urls:
                errors.append("unapproved_evidence_url:" + check_id)
            excerpt = item.get("excerpt")
            if not isinstance(excerpt, str) or not 20 <= len(excerpt.strip()) <= 1000:
                errors.append("evidence_excerpt_invalid:" + check_id)
            checked_at = _parse_utc(item.get("checked_at"))
            if checked_at is None:
                errors.append("evidence_checked_at_invalid:" + check_id)
            elif reviewed_at is not None and checked_at > reviewed_at:
                errors.append("evidence_checked_after_review:" + check_id)

        if decision == "verified":
            if check_id in _REQUIRED_CONFIRMED_FOR_VERIFICATION and outcome != "confirmed":
                errors.append("confirmation_required:" + check_id)
            if outcome == "conflict":
                errors.append("unresolved_conflict:" + check_id)

    if decision in {"rejected", "needs_update"} and evidence_total == 0:
        errors.append("decision_evidence_required")
    return sorted(set(errors))


def _latest_reviews(ledger: dict) -> dict[int, dict]:
    latest: dict[int, dict] = {}
    for review in ledger.get("reviews", []):
        if not isinstance(review, dict):
            continue
        try:
            scholarship_id = int(review.get("scholarship_id"))
        except (TypeError, ValueError):
            continue
        latest[scholarship_id] = review
    return latest


def apply_verification_reviews(
    records: list[dict],
    ledger: dict | None,
    *,
    now: datetime | None = None,
) -> list[dict]:
    """Apply only valid current human reviews; extracted status never promotes itself."""
    ledger = ledger if isinstance(ledger, dict) else empty_review_ledger()
    current_time = _as_utc(now)
    latest = _latest_reviews(ledger)
    output: list[dict] = []

    for original in records:
        record = copy.deepcopy(original)
        try:
            scholarship_id = int(record.get("id"))
        except (TypeError, ValueError):
            scholarship_id = -1
        review = latest.get(scholarship_id)
        record["status"] = "unverified"
        record["review_status"] = "pending"
        record.pop("reviewed_at", None)
        record.pop("review_issues", None)
        if review is not None:
            issues = validate_review_entry(record, review, now=current_time)
            if issues:
                record["review_status"] = "needs_recheck"
                record["review_issues"] = issues
            else:
                record["reviewed_at"] = review.get("reviewed_at")
                record["review_status"] = review["decision"]
                if review["decision"] == "verified":
                    record["status"] = "verified"
                elif review["decision"] == "rejected":
                    record["status"] = "rejected"
        output.append(record)
    return output


def build_review_queue(
    records: list[dict],
    ledger: dict | None,
    *,
    now: datetime | None = None,
) -> dict:
    """Build a maintainer-facing queue with missing checks and current evidence hints."""
    ledger = ledger if isinstance(ledger, dict) else empty_review_ledger()
    reviewed_records = apply_verification_reviews(records, ledger, now=now)
    latest = _latest_reviews(ledger)
    items: list[dict] = []

    for record in reviewed_records:
        scholarship_id = int(record.get("id", -1))
        review = latest.get(scholarship_id, {})
        check_values = review.get("checks") if isinstance(review.get("checks"), dict) else {}
        checks = []
        for check_id, label in REQUIRED_REVIEW_CHECKS:
            value = check_values.get(check_id, {})
            evidence = value.get("evidence", []) if isinstance(value, dict) else []
            checks.append({
                "id": check_id,
                "label": label,
                "outcome": value.get("outcome", "pending") if isinstance(value, dict) else "pending",
                "evidence_count": len(evidence) if isinstance(evidence, list) else 0,
            })
        items.append({
            "scholarship_id": scholarship_id,
            "title": record.get("title"),
            "provider_name": record.get("provider_name"),
            "source_name": record.get("source_name"),
            "source_url": record.get("source_url"),
            "application_status": record.get("application_status", "unknown"),
            "verification_status": record.get("status", "unverified"),
            "review_status": record.get("review_status", "pending"),
            "reviewed_at": record.get("reviewed_at"),
            "snapshot_fingerprint": scholarship_fingerprint(record),
            "issues": record.get("review_issues", []),
            "checks": checks,
            "suggested_official_sources": sorted(approved_evidence_urls(record)),
        })

    states = ("pending", "needs_recheck", "needs_update", "verified", "rejected")
    counts = {state: sum(item["review_status"] == state for item in items) for state in states}
    return {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "review_max_age_days": REVIEW_MAX_AGE_DAYS,
        "total": len(items),
        "counts": counts,
        "items": items,
    }


def load_review_ledger(path: str | Path | None = None) -> tuple[dict, str | None]:
    """Load the committed ledger; malformed data safely disables every promotion."""
    target = Path(path) if path is not None else DEFAULT_VERIFICATION_REVIEW_PATH
    if not target.exists():
        return empty_review_ledger(), None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_review_ledger(), "review_ledger_unreadable"
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != REVIEW_SCHEMA_VERSION
        or not isinstance(payload.get("reviews"), list)
        or not all(isinstance(item, dict) for item in payload["reviews"])
    ):
        return empty_review_ledger(), "review_ledger_invalid_schema"
    return payload, None


def build_review_template(
    record: dict,
    *,
    reviewer: str = "",
    now: datetime | None = None,
) -> dict:
    """Create a blank review bound to the exact current source-data fingerprint."""
    current_time = _as_utc(now)
    return {
        "scholarship_id": int(record["id"]),
        "reviewer": reviewer,
        "reviewed_at": current_time.isoformat(),
        "decision": "",
        "decision_reason": "",
        "snapshot_fingerprint": scholarship_fingerprint(record),
        "checks": {
            check_id: {"outcome": "", "notes": "", "evidence": []}
            for check_id, _ in REQUIRED_REVIEW_CHECKS
        },
    }
