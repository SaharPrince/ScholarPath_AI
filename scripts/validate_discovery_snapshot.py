#!/usr/bin/env python3
"""Validate catalogue snapshot completeness before a refresh PR is opened."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.data_quality import audit_discovery_snapshot
from app.discovery_snapshot import DEFAULT_SNAPSHOT_PATH


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Could not read snapshot: {exc}", file=sys.stderr)
        return 2

    errors, quality = audit_discovery_snapshot(payload)
    report = payload.get("report", {}) if isinstance(payload, dict) else {}
    print(json.dumps({
        "valid": not errors,
        "generated_at": payload.get("generated_at") if isinstance(payload, dict) else None,
        "source_scan": {
            "completed_sources": report.get("completed_sources"),
            "total_sources": report.get("total_sources"),
            "pages_succeeded": report.get("pages_succeeded"),
            "pages_attempted": report.get("pages_attempted"),
            "status": report.get("status"),
        },
        "data_quality": quality,
        "errors": errors,
    }, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
