#!/usr/bin/env python3
"""Create, validate, list and append human scholarship verification decisions."""
from __future__ import annotations
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.discovery_snapshot import DEFAULT_SNAPSHOT_PATH, load_prebuilt_discovery_snapshot
from app.verification import (
    DEFAULT_VERIFICATION_REVIEW_PATH,
    build_review_queue,
    build_review_template,
    load_review_ledger,
    validate_review_entry,
)


def _load_record(snapshot_path: Path, scholarship_id: int) -> dict:
    loaded = load_prebuilt_discovery_snapshot(snapshot_path)
    if loaded is None:
        raise ValueError("Could not load a valid discovery snapshot: " + str(snapshot_path))
    records, _report = loaded
    for record in records:
        try:
            if int(record.get("id")) == scholarship_id:
                return record
        except (TypeError, ValueError):
            continue
    raise ValueError("Scholarship ID is not in the current snapshot: " + str(scholarship_id))


def _read_review(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Could not read review file: " + str(exc)) from exc
    if not isinstance(value, dict):
        raise ValueError("Review file must contain one JSON object.")
    return value


def _write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    descriptor, temp_name = tempfile.mkstemp(
        prefix="." + path.name + ".",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_VERIFICATION_REVIEW_PATH)
    commands = parser.add_subparsers(dest="command", required=True)

    queue_parser = commands.add_parser("queue", help="Print review counts and pending records.")
    queue_parser.add_argument("--json", action="store_true", help="Print the complete queue JSON.")

    template_parser = commands.add_parser("template", help="Create a blank review template.")
    template_parser.add_argument("scholarship_id", type=int)
    template_parser.add_argument("--reviewer", default="")
    template_parser.add_argument("--output", type=Path, required=True)

    for command_name, help_text in (
        ("validate", "Validate a completed review without writing it."),
        ("apply", "Append a validated decision to the review ledger."),
    ):
        subparser = commands.add_parser(command_name, help=help_text)
        subparser.add_argument("--review-file", type=Path, required=True)

    args = parser.parse_args()
    ledger, ledger_error = load_review_ledger(args.ledger)
    if ledger_error:
        print("Review ledger warning: " + ledger_error, file=sys.stderr)

    if args.command == "queue":
        loaded = load_prebuilt_discovery_snapshot(args.snapshot)
        if loaded is None:
            print("Could not load a valid discovery snapshot.", file=sys.stderr)
            return 2
        records, _report = loaded
        queue = build_review_queue(records, ledger)
        if args.json:
            print(json.dumps(queue, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(queue["counts"], indent=2))
            for item in queue["items"]:
                print(
                    str(item["scholarship_id"]) + "\t"
                    + str(item["review_status"]) + "\t"
                    + str(item["provider_name"]) + "\t"
                    + str(item["title"])
                )
        return 0

    if args.command == "template":
        try:
            record = _load_record(args.snapshot, args.scholarship_id)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        template = build_review_template(record, reviewer=args.reviewer)
        _write_atomic(args.output, template)
        print(json.dumps({
            "created": True,
            "scholarship_id": record["id"],
            "output": str(args.output),
        }, indent=2))
        return 0

    if ledger_error:
        print("Refusing to modify an unreadable or invalid ledger.", file=sys.stderr)
        return 2

    try:
        review = _read_review(args.review_file)
        record = _load_record(args.snapshot, int(review.get("scholarship_id", -1)))
    except (TypeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    errors = validate_review_entry(record, review)
    if errors:
        print(json.dumps({"valid": False, "errors": errors}, indent=2), file=sys.stderr)
        return 2

    if args.command == "validate":
        print(json.dumps({"valid": True, "scholarship_id": record["id"]}, indent=2))
        return 0

    reviews = list(ledger.get("reviews", []))
    reviews.append(review)
    _write_atomic(args.ledger, {"schema_version": 1, "reviews": reviews})
    print(json.dumps({
        "applied": True,
        "scholarship_id": record["id"],
        "decision": review["decision"],
        "ledger": str(args.ledger),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
