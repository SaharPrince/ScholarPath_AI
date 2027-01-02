"""Build the scheduled live-discovery snapshot.

This CLI runs the complete official-source scan outside serverless request
limits, then writes the normalized records and coverage report to JSON.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

# Allow running as ``python scripts/build_discovery_snapshot.py`` from the repo root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.discovery_snapshot import (  # noqa: E402
    DEFAULT_SNAPSHOT_PATH,
    load_prebuilt_discovery_snapshot,
    write_snapshot,
)
from app.discovery_changes import (
    DEFAULT_CHANGE_HISTORY_PATH,
    build_change_history,
    load_change_history,
    write_change_history,
)
from app.live_discovery import (  # noqa: E402
    _deduplicate_live_records,
    _preserve_existing_record_ids,
    clear_last_discovery_report,
    discover_live_scholarships,
    get_last_discovery_report,
    GERMANY_SOURCES,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run full official-source discovery once and write a JSON snapshot.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=f"Snapshot file path (default: {DEFAULT_SNAPSHOT_PATH})",
    )
    parser.add_argument(
        "--changes-output",
        type=Path,
        default=DEFAULT_CHANGE_HISTORY_PATH,
        help=f"Change-history file path (default: {DEFAULT_CHANGE_HISTORY_PATH})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-request timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--connect-timeout",
        type=float,
        default=10.0,
        help="Per-request connection timeout in seconds (default: 10)",
    )
    parser.add_argument(
        "--budget",
        type=float,
        default=600.0,
        help="Total scan budget in seconds (default: 600)",
    )
    return parser.parse_args(argv)


def _rejection_reason(records: list[dict], report: dict, output: Path) -> str | None:
    """Protect a valid snapshot from an empty or badly shrunk partial scan."""
    partial = bool(report.get("partial"))
    if not records and partial:
        return "Refusing to write an empty partial snapshot."
    existing = load_prebuilt_discovery_snapshot(output)
    if existing is None:
        return None
    previous_records, previous_report = existing
    if partial and previous_records:
        attempted = int(report.get("pages_attempted") or 0)
        succeeded = int(report.get("pages_succeeded") or 0)
        coverage = succeeded / attempted if attempted > 0 else 0.0
        previous_attempted = int(previous_report.get("pages_attempted") or 0)
        previous_succeeded = int(previous_report.get("pages_succeeded") or 0)
        previous_coverage = (
            previous_succeeded / previous_attempted
            if previous_attempted > 0 else 0.0
        )
        previous_is_complete = (
            previous_report.get("status") == "complete"
            or previous_report.get("partial") is False
        )
        configured_source_names = set()
        for configured_source in GERMANY_SOURCES:
            configured_names = [
                configured_source.get("name"),
                *(configured_source.get("programme_source_names") or {}).values(),
            ]
            configured_source_names.update(
                " ".join(str(name or "").split()).casefold()
                for name in configured_names
                if str(name or "").strip()
            )
        intentionally_removed_records = sum(
            1
            for previous_record in previous_records
            if (
                " ".join(str(previous_record.get("source_name") or "").split()).casefold()
                and " ".join(str(previous_record.get("source_name") or "").split()).casefold()
                not in configured_source_names
            )
        )
        expected_previous_records = len(previous_records) - intentionally_removed_records
        if previous_is_complete and (
            coverage < 0.95 or len(records) < expected_previous_records
        ):
            return (
                "Refusing to replace a complete snapshot of "
                f"{len(previous_records)} records (including "
                f"{intentionally_removed_records} records from removed source entries) "
                f"with a partial scan of {len(records)} records at {coverage:.1%} page coverage."
            )
        if not previous_is_complete and (
            coverage < previous_coverage and len(records) <= len(previous_records)
        ):
            return (
                "Refusing to replace a partial snapshot of "
                f"{len(previous_records)} records at {previous_coverage:.1%} coverage "
                f"with a weaker partial scan of {len(records)} records "
                f"at {coverage:.1%} coverage."
            )
    return None


async def build_snapshot(args: argparse.Namespace) -> int:
    request_timeout = httpx.Timeout(args.timeout, connect=args.connect_timeout)
    clear_last_discovery_report()
    records = await discover_live_scholarships(
        request_timeout=request_timeout,
        budget_seconds=args.budget,
    )
    records = _deduplicate_live_records(records)
    report = get_last_discovery_report()
    if not report:
        report = {
            "partial": True,
            "status": "unknown",
            "pages_attempted": 0,
            "pages_succeeded": 0,
        }
    report["status"] = "partial" if report.get("partial") else "complete"

    reason = _rejection_reason(records, report, args.output)
    if reason:
        print(reason, file=sys.stderr)
        return 1

    previous_snapshot = load_prebuilt_discovery_snapshot(args.output)
    previous_records = previous_snapshot[0] if previous_snapshot is not None else []
    if previous_records:
        records = _preserve_existing_record_ids(records, previous_records)
    existing_history = load_change_history(args.changes_output)
    next_history = build_change_history(
        previous_records, records, report, existing_history,
        previous_snapshot_available=previous_snapshot is not None,
    )
    if next_history != existing_history:
        write_change_history(args.changes_output, next_history)
    write_snapshot(args.output, records, report)
    print(
        "Wrote snapshot: "
        f"{args.output} | records={len(records)} | "
        f"status={report['status']} | "
        f"sources={report.get('completed_sources', 0)}/{report.get('total_sources', 0)} | "
        f"pages={report.get('pages_succeeded', 0)}/{report.get('pages_attempted', 0)} | "
        f"cancelled={report.get('pages_cancelled', 0)}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    return asyncio.run(build_snapshot(args))


if __name__ == "__main__":
    raise SystemExit(main())
