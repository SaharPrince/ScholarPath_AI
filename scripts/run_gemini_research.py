"""Run the optional Gemini scholarship researcher and save a JSON report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from app.gemini_research import (
    DEFAULT_MODEL,
    DEFAULT_QUERY,
    GeminiResearchError,
    render_research_report_html,
    research_with_gemini,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Research scholarship candidates with Gemini + Google Search. "
            "Output is a review-only report, never a production catalogue import."
        )
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Research question.")
    parser.add_argument(
        "--model",
        default=None,
        help=f"Gemini model (default: GEMINI_RESEARCH_MODEL or {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Path for the JSON research report.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        report = research_with_gemini(args.query, model=args.model)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        html_output = args.output.with_suffix(".html")
        html_output.write_text(
            render_research_report_html(report),
            encoding="utf-8",
        )
    except (GeminiResearchError, OSError, ValueError) as exc:
        print(f"Gemini research failed: {exc}", file=sys.stderr)
        return 1

    candidates = report["candidates"]
    cited = sum(
        bool(candidate["programme_url_matches_grounding"])
        for candidate in candidates
    )
    print(f"Research JSON saved: {args.output}")
    print(f"Research HTML saved: {html_output}")
    print(f"Candidate programmes: {len(candidates)}")
    print(f"Programme URLs present in grounding citations: {cited}")
    print("All candidates still require independent official-source review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
