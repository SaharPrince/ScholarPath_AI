"""Track source-backed scholarship changes across completed discovery snapshots."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CHANGE_HISTORY_PATH = PROJECT_ROOT / "data" / "discovery_changes.json"
CHANGE_HISTORY_SCHEMA_VERSION = 1
MAX_CHANGE_EVENTS = 120
CHANGE_RETENTION_DAYS = 180
DUPLICATE_SUPPRESSION_HOURS = 48
MAX_EVENT_VALUE_CHARS = 2400


def _empty_history() -> dict:
    return {"schema_version": CHANGE_HISTORY_SCHEMA_VERSION, "updated_at": None, "events": []}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _norm(value: Any) -> str:
    return _text(value).casefold()


def _canonical_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
            return ""
        host = parsed.hostname.lower().removeprefix("www.").rstrip(".")
        port = parsed.port
        netloc = host if port in (None, 443) else f"{host}:{port}"
        query = sorted(
            (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
        )
        return urlunsplit(("https", netloc, parsed.path.rstrip("/") or "/", urlencode(query, doseq=True), ""))
    except (TypeError, ValueError):
        return ""


def _fallback_identity(record: dict) -> tuple[str, str] | None:
    provider, title = _norm(record.get("provider_name")), _norm(record.get("title"))
    return (provider, title) if provider and title else None


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (OverflowError, TypeError, ValueError):
        return None


def _match_records(previous: list[dict], current: list[dict]) -> tuple[list[tuple[int, int]], set[int]]:
    """Match by unique canonical source URL, then unique provider/title identity."""
    old_urls: dict[str, list[int]] = {}
    new_urls: dict[str, list[int]] = {}
    for index, item in enumerate(previous):
        key = _canonical_url(item.get("source_url"))
        if key:
            old_urls.setdefault(key, []).append(index)
    for index, item in enumerate(current):
        key = _canonical_url(item.get("source_url"))
        if key:
            new_urls.setdefault(key, []).append(index)

    matches: list[tuple[int, int]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()
    for key, old_indexes in old_urls.items():
        new_indexes = new_urls.get(key, [])
        if len(old_indexes) == len(new_indexes) == 1:
            old_index, new_index = old_indexes[0], new_indexes[0]
            matches.append((old_index, new_index))
            used_old.add(old_index)
            used_new.add(new_index)

    old_fallback: dict[tuple[str, str], list[int]] = {}
    new_fallback: dict[tuple[str, str], list[int]] = {}
    for index, item in enumerate(previous):
        if index not in used_old:
            identity = _fallback_identity(item)
            if identity:
                old_fallback.setdefault(identity, []).append(index)
    for index, item in enumerate(current):
        if index not in used_new:
            identity = _fallback_identity(item)
            if identity:
                new_fallback.setdefault(identity, []).append(index)
    for identity, old_indexes in old_fallback.items():
        new_indexes = new_fallback.get(identity, [])
        if len(old_indexes) == len(new_indexes) == 1:
            old_index, new_index = old_indexes[0], new_indexes[0]
            matches.append((old_index, new_index))
            used_old.add(old_index)
            used_new.add(new_index)
    return matches, used_new


def _deadline_display(record: dict) -> str:
    values = []
    for field, label in (
        ("deadline_date", "Date"),
        ("deadline_text", "Deadline"),
        ("application_schedule_text", "Application schedule"),
    ):
        value = _text(record.get(field))
        if value:
            values.append(f"{label}: {value}")
    return "\n".join(values)[:MAX_EVENT_VALUE_CHARS]


def _criteria_map(record: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for item in record.get("criteria", []) if isinstance(record.get("criteria"), list) else []:
        if not isinstance(item, dict):
            continue
        requirement = _text(item.get("requirement_text"))
        if not requirement:
            continue
        kind = _norm(item.get("criterion_type")) or "other"
        result[kind + "|" + _norm(requirement)] = {
            "mandatory": item.get("is_mandatory") is True,
            "requirement_text": requirement,
            "criterion_label": _text(item.get("criterion_label")) or kind.replace("_", " ").title(),
            "evidence_url": _canonical_url(item.get("evidence_url")),
        }
    return result


def _criteria_display(item: dict) -> str:
    required = "Mandatory" if item.get("mandatory") else "Not marked mandatory"
    return f"{required} · {item.get('criterion_label') or 'Requirement'}: {item.get('requirement_text', '')}"[:MAX_EVENT_VALUE_CHARS]


def _signature(identity: str, field: str, before: Any, after: Any) -> str:
    value = json.dumps([identity, field, before, after], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _make_event(
    record: dict, field: str, before: Any, after: Any, detected_at: str,
    *, identity: str, summary: str, priority: str, evidence_url: str = "",
) -> dict:
    signature = _signature(identity, field, before, after)
    event_id = hashlib.sha256(f"{signature}|{detected_at}".encode("utf-8")).hexdigest()[:24]
    source_url = _canonical_url(record.get("source_url"))
    return {
        "event_id": event_id,
        "event_signature": signature,
        "change_type": "newly_detected" if field == "listing" else "updated",
        "field": field,
        "summary": summary,
        "priority": priority,
        "title": _text(record.get("title"))[:260],
        "provider": _text(record.get("provider_name"))[:220],
        "source_url": source_url,
        "evidence_url": _canonical_url(evidence_url) or source_url,
        "previous_value": copy.deepcopy(before),
        "current_value": copy.deepcopy(after),
        "detected_at": detected_at,
    }


def _valid_events(history: dict, now: datetime) -> list[dict]:
    source = history.get("events") if isinstance(history, dict) else []
    if not isinstance(source, list):
        return []
    cutoff = now - timedelta(days=CHANGE_RETENTION_DAYS)
    required = ("event_id", "event_signature", "field", "title", "provider", "detected_at")
    allowed = {"listing", "deadline", "funding", "eligibility", "application_url"}
    events = []
    for event in source:
        if not isinstance(event, dict) or not all(
            isinstance(event.get(key), str) and event[key].strip() for key in required
        ):
            continue
        timestamp = _parse_timestamp(event.get("detected_at"))
        if timestamp is None or timestamp < cutoff or event.get("field") not in allowed:
            continue
        events.append(copy.deepcopy(event))
    return events


def build_change_history(
    previous_records: list[dict],
    current_records: list[dict],
    report: dict,
    existing_history: dict | None = None,
    *,
    previous_snapshot_available: bool = True,
) -> dict:
    """Return bounded public change history; absence is never treated as cancellation."""
    history = existing_history if isinstance(existing_history, dict) else _empty_history()
    report = report if isinstance(report, dict) else {}
    detected = _parse_timestamp(report.get("scan_completed_at") or report.get("generated_at")) or datetime.now(timezone.utc)
    detected_at = detected.isoformat(timespec="seconds").replace("+00:00", "Z")
    events = _valid_events(history, detected)
    known = {event["event_signature"]: _parse_timestamp(event["detected_at"]) for event in events}
    candidates: list[dict] = []
    partial = bool(report.get("partial"))

    if previous_snapshot_available:
        matches, matched_current = _match_records(previous_records or [], current_records or [])
        if not partial:
            for index, current in enumerate(current_records or []):
                if index in matched_current:
                    continue
                identity = _canonical_url(current.get("source_url")) or "|".join(_fallback_identity(current) or ())
                if identity:
                    candidates.append(_make_event(
                        current, "listing", None, "Newly detected in a completed catalogue scan",
                        detected_at, identity=identity, summary="Newly detected in the catalogue",
                        priority="medium",
                    ))

        for old_index, new_index in matches:
            old, current = previous_records[old_index], current_records[new_index]
            identity = (
                _canonical_url(current.get("source_url"))
                or _canonical_url(old.get("source_url"))
                or "|".join(_fallback_identity(current) or ())
            )
            if not identity:
                continue

            old_deadline, new_deadline = _deadline_display(old), _deadline_display(current)
            if _norm(old_deadline) != _norm(new_deadline):
                candidates.append(_make_event(
                    current, "deadline", old_deadline or "Not stated", new_deadline or "Not stated",
                    detected_at, identity=identity, summary="Deadline information changed", priority="high",
                ))

            old_funding, new_funding = _text(old.get("funding_summary")), _text(current.get("funding_summary"))
            if _norm(old_funding) != _norm(new_funding):
                candidates.append(_make_event(
                    current, "funding", old_funding or "Not stated", new_funding or "Not stated",
                    detected_at, identity=identity, summary="Funding information changed", priority="medium",
                ))

            old_url, new_url = _canonical_url(old.get("application_url")), _canonical_url(current.get("application_url"))
            if old_url != new_url:
                candidates.append(_make_event(
                    current, "application_url", old_url or "Not stated", new_url or "Not stated",
                    detected_at, identity=identity, summary="Application link changed", priority="medium",
                ))

            old_criteria, new_criteria = _criteria_map(old), _criteria_map(current)
            changed_old: list[str] = []
            changed_new: list[str] = []
            evidence = ""
            for key in sorted(set(old_criteria) | set(new_criteria)):
                before, after = old_criteria.get(key), new_criteria.get(key)
                if before is None:
                    changed_new.append(_criteria_display(after))
                    evidence = evidence or after.get("evidence_url", "")
                elif after is None:
                    changed_old.append(_criteria_display(before))
                elif before["mandatory"] != after["mandatory"]:
                    changed_old.append(_criteria_display(before))
                    changed_new.append(_criteria_display(after))
                    evidence = evidence or after.get("evidence_url", "")
            if changed_old or changed_new:
                candidates.append(_make_event(
                    current, "eligibility",
                    changed_old or ["No previous structured requirement"],
                    changed_new or ["No corresponding requirement in the new source snapshot"],
                    detected_at, identity=identity, evidence_url=evidence,
                    summary="Eligibility requirements changed", priority="high",
                ))

    suppression_cutoff = detected - timedelta(hours=DUPLICATE_SUPPRESSION_HOURS)
    for event in candidates:
        prior = known.get(event["event_signature"])
        if prior is not None and prior >= suppression_cutoff:
            continue
        events.append(event)
        known[event["event_signature"]] = detected

    events.sort(key=lambda item: _parse_timestamp(item.get("detected_at")) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    events = events[:MAX_CHANGE_EVENTS]
    updated_at = history.get("updated_at")
    if candidates and events:
        updated_at = events[0]["detected_at"]
    if not isinstance(updated_at, str):
        updated_at = events[0]["detected_at"] if events else None
    return {"schema_version": CHANGE_HISTORY_SCHEMA_VERSION, "updated_at": updated_at, "events": events}


def load_change_history(path: str | Path | None = None) -> dict:
    """Load validated change history; missing, malformed, or unknown schemas fail closed."""
    target = Path(path) if path is not None else DEFAULT_CHANGE_HISTORY_PATH
    try:
        with target.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, ValueError):
        return _empty_history()
    if (
        not isinstance(payload, dict)
        or type(payload.get("schema_version")) is not int
        or payload.get("schema_version") != CHANGE_HISTORY_SCHEMA_VERSION
        or not isinstance(payload.get("events"), list)
    ):
        return _empty_history()
    events = _valid_events(payload, datetime.now(timezone.utc))
    events.sort(key=lambda item: _parse_timestamp(item.get("detected_at")) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return {
        "schema_version": CHANGE_HISTORY_SCHEMA_VERSION,
        "updated_at": payload.get("updated_at") if isinstance(payload.get("updated_at"), str) else None,
        "events": events[:MAX_CHANGE_EVENTS],
    }


def write_change_history(path: str | Path, history: dict) -> dict:
    """Atomically write a bounded, validated sidecar file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = build_change_history([], [], {}, history, previous_snapshot_available=False)
    serialized = json.dumps(normalized, ensure_ascii=False, indent=2) + "\n"
    handle, temporary_path = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(serialized)
        os.replace(temporary_path, target)
    except BaseException:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise
    return normalized
