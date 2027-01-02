"""Catalogue completeness reporting and conservative snapshot publication gates."""
from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
from typing import Any
from urllib.parse import urlsplit

MINIMUM_RECORDS = 20
MINIMUM_FIELD_COVERAGE = {
    "funding": 0.55,
    "deadline_or_schedule": 0.40,
    "identified_applicant_group": 0.20,
}


def _meaningful(value: Any) -> bool:
    if not isinstance(value, str):
        return value is not None
    normalized = " ".join(value.split()).casefold()
    return bool(normalized) and normalized not in {
        "not stated", "not stated by the provider", "unknown", "n/a", "not available",
    }


def _safe_official_url(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    if any(ord(char) < 32 or char.isspace() or char == "\\" for char in value):
        return False
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname, parsed.port
        if parsed.scheme.casefold() != "https" or not host:
            return False
        if parsed.username is not None or parsed.password is not None or port not in (None, 443):
            return False
        normalized = host.encode("idna").decode("ascii").casefold().rstrip(".")
        try:
            ipaddress.ip_address(normalized)
            return False
        except ValueError:
            pass
        return (
            "." in normalized
            and normalized != "localhost"
            and not normalized.endswith((".localhost", ".local", ".internal"))
        )
    except (UnicodeError, ValueError):
        return False


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (OverflowError, TypeError, ValueError):
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def summarize_catalogue_quality(records: list[dict] | None) -> dict:
    """Describe extracted-field coverage without treating missing facts as failures."""
    rows = [row for row in (records or []) if isinstance(row, dict)]
    total = len(rows)

    def count(predicate) -> int:
        return sum(1 for row in rows if predicate(row))

    def metric(value: int) -> dict:
        return {
            "count": value,
            "total": total,
            "percentage": round((value / total) * 100, 1) if total else 0.0,
        }

    funding = count(lambda row: _meaningful(row.get("funding_summary")))
    deadline = count(lambda row: any(
        _meaningful(row.get(field))
        for field in ("deadline_text", "deadline_date", "application_schedule_text")
    ))
    portal = count(lambda row: _meaningful(row.get("application_url")))
    applicant_group = count(
        lambda row: str(row.get("applicant_category") or "").strip().casefold()
        not in {"", "unknown", "not stated", "n/a"}
    )
    criteria = [
        item for row in rows
        for item in (row.get("criteria") if isinstance(row.get("criteria"), list) else [])
        if isinstance(item, dict)
    ]
    evidenced_criteria = sum(1 for item in criteria if _safe_official_url(item.get("evidence_url")))
    verification = {}
    for row in rows:
        state = str(row.get("status") or "unknown")
        verification[state] = verification.get(state, 0) + 1

    return {
        "record_count": total,
        "funding": metric(funding),
        "deadline_or_schedule": metric(deadline),
        "application_portal": metric(portal),
        "identified_applicant_group": metric(applicant_group),
        "criteria": {
            "count": len(criteria),
            "with_official_evidence": evidenced_criteria,
            "evidence_coverage_percentage": round(
                (evidenced_criteria / len(criteria)) * 100, 1
            ) if criteria else 0.0,
        },
        "verification_status": verification,
    }


def audit_discovery_snapshot(payload: Any) -> tuple[list[str], dict]:
    """Reject incomplete or structurally weak snapshots before they are proposed for publication.

    Missing optional provider facts are surfaced as coverage metrics. They are not
    filled with assumptions, and only conservative minimum coverage floors block
    a refresh.
    """
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["snapshot_root_must_be_object"], summarize_catalogue_quality([])

    report = payload.get("report")
    records = payload.get("scholarships")
    if not isinstance(report, dict):
        errors.append("snapshot_report_missing")
        report = {}
    if not isinstance(records, list):
        errors.append("snapshot_scholarships_must_be_list")
        records = []

    if report.get("partial") is not False or report.get("status") != "complete":
        errors.append("snapshot_scan_must_be_complete")
    try:
        attempted = int(report.get("pages_attempted") or 0)
        succeeded = int(report.get("pages_succeeded") or 0)
        total_sources = int(report.get("total_sources") or 0)
        completed_sources = int(report.get("completed_sources") or 0)
        cancelled = int(report.get("pages_cancelled") or 0)
    except (TypeError, ValueError, OverflowError):
        attempted = succeeded = total_sources = completed_sources = 0
        cancelled = 1
        errors.append("snapshot_coverage_counts_invalid")
    if attempted <= 0 or succeeded <= 0 or succeeded > attempted:
        errors.append("snapshot_page_coverage_invalid")
    elif succeeded / attempted < 0.95:
        errors.append("snapshot_page_coverage_below_95_percent")
    if total_sources <= 0 or completed_sources != total_sources:
        errors.append("snapshot_source_coverage_incomplete")
    if cancelled:
        errors.append("snapshot_has_cancelled_pages")

    for field in (
        "failed_sources", "timed_out_sources", "sources_with_unavailable_pages",
        "blocked_sources", "rate_limited_sources", "source_issues",
    ):
        if report.get(field):
            errors.append("snapshot_has_" + field)

    if len(records) < MINIMUM_RECORDS:
        errors.append("snapshot_has_too_few_individual_opportunities")

    seen_sources: set[str] = set()
    for index, row in enumerate(records):
        prefix = f"scholarships[{index}]"
        if not isinstance(row, dict):
            errors.append(prefix + "_must_be_object")
            continue
        for field in ("title", "provider_name", "source_name"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                errors.append(prefix + "_missing_" + field)
        source_url = row.get("source_url")
        if not _safe_official_url(source_url):
            errors.append(prefix + "_invalid_official_source_url")
        else:
            parsed = urlsplit(source_url)
            identity = (parsed.hostname or "").casefold() + (parsed.path.rstrip("/") or "/") + "?" + parsed.query + "#" + parsed.fragment
            if identity in seen_sources:
                errors.append("duplicate_scholarship_source_url")
            seen_sources.add(identity)
        if not _valid_timestamp(row.get("last_checked_at")):
            errors.append(prefix + "_invalid_last_checked_at")

        criteria = row.get("criteria")
        if not isinstance(criteria, list) or not criteria:
            errors.append(prefix + "_missing_structured_criteria")
        else:
            for criterion_index, criterion in enumerate(criteria):
                if not isinstance(criterion, dict):
                    errors.append(prefix + f"_criteria_{criterion_index}_invalid")
                    continue
                if not str(criterion.get("requirement_text") or "").strip():
                    errors.append(prefix + f"_criteria_{criterion_index}_missing_text")
                if not _safe_official_url(criterion.get("evidence_url")):
                    errors.append(prefix + f"_criteria_{criterion_index}_missing_official_evidence")

        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(prefix + "_missing_field_evidence")
        else:
            for evidence_index, item in enumerate(evidence):
                if not isinstance(item, dict) or not _safe_official_url(item.get("evidence_url")):
                    errors.append(prefix + f"_evidence_{evidence_index}_invalid_official_url")

    quality = summarize_catalogue_quality(records)
    for field, minimum in MINIMUM_FIELD_COVERAGE.items():
        observed = quality[field]["percentage"] / 100
        if quality["record_count"] and observed < minimum:
            errors.append(f"{field}_coverage_below_{round(minimum * 100)}_percent")

    generated_at = payload.get("generated_at")
    if not _valid_timestamp(generated_at):
        errors.append("snapshot_generated_at_invalid")
    else:
        timestamp = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()
        if age < -300:
            errors.append("snapshot_generated_at_in_future")

    return sorted(set(errors)), quality
