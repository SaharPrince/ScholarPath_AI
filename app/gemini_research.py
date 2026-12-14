"""Optional Gemini researcher for discovering scholarship candidates.

Research output is an internal lead list only. It is never imported into the
live catalogue or used for eligibility matching without independent review.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
import html as html_lib
import json
import os
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError


DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_QUERY = (
    "Find current individual scholarship programmes in Germany that Pakistani "
    "students may be eligible to apply for. Include undergraduate, master's, "
    "doctoral, and recognised vocational-training opportunities where they exist. "
    "Prioritise official provider pages and current application-cycle information."
)
FACT_TYPES = (
    "eligibility", "nationality", "study_level", "funding", "deadline",
    "application_status", "application_process", "other",
)


class GeminiResearchError(RuntimeError):
    """Raised when Gemini cannot produce a grounded, valid research report."""


class ResearchFact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact_type: Literal[
        "eligibility", "nationality", "study_level", "funding", "deadline",
        "application_status", "application_process", "other",
    ]
    statement: str
    source_url: str
    supporting_excerpt: str


class ScholarshipCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    programme_name: str
    provider_name: str
    official_programme_url: str
    application_url: str
    study_levels: list[str]
    applicant_scope: str
    facts: list[ResearchFact]
    unresolved_questions: list[str]


class ResearchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    research_summary: str
    candidates: list[ScholarshipCandidate]
    research_gaps: list[str]


RESEARCH_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "research_summary": {"type": "string"},
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "programme_name": {"type": "string"},
                    "provider_name": {"type": "string"},
                    "official_programme_url": {"type": "string"},
                    "application_url": {"type": "string"},
                    "study_levels": {"type": "array", "items": {"type": "string"}},
                    "applicant_scope": {"type": "string"},
                    "facts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "fact_type": {"type": "string", "enum": list(FACT_TYPES)},
                                "statement": {"type": "string"},
                                "source_url": {"type": "string"},
                                "supporting_excerpt": {"type": "string"},
                            },
                            "required": [
                                "fact_type", "statement", "source_url",
                                "supporting_excerpt",
                            ],
                        },
                    },
                    "unresolved_questions": {
                        "type": "array", "items": {"type": "string"},
                    },
                },
                "required": [
                    "programme_name", "provider_name", "official_programme_url",
                    "application_url", "study_levels", "applicant_scope", "facts",
                    "unresolved_questions",
                ],
            },
        },
        "research_gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["research_summary", "candidates", "research_gaps"],
}


def _read(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _mapping(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump()
            return dumped if isinstance(dumped, Mapping) else None
        except Exception:
            return None
    return None


def _walk_mappings(value: Any):
    current = _mapping(value)
    if current is not None:
        yield current
        for child in current.values():
            yield from _walk_mappings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _walk_mappings(child)


def _safe_https_url(value: str) -> bool:
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
    )


def _extract_interaction_text(interaction: Any) -> str:
    output_text = _read(interaction, "output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()
    fragments: list[str] = []
    for node in _walk_mappings(_read(interaction, "steps", [])):
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            fragments.append(node["text"])
    return "\n".join(fragments).strip()


def _extract_grounding(
    interaction: Any,
) -> tuple[list[dict[str, str]], list[str], list[str], list[dict[str, Any]]]:
    sources: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    search_queries: list[str] = []
    suggestions_html: list[str] = []
    seen_suggestions: set[str] = set()
    citation_occurrences: list[dict[str, Any]] = []
    steps = _read(interaction, "steps", []) or []

    for step in steps:
        step_type = str(_read(step, "type", "") or "").casefold()
        for block in _read(step, "content", []) or []:
            for annotation in _read(block, "annotations", []) or []:
                annotation_type = str(_read(annotation, "type", "") or "").casefold()
                if annotation_type != "url_citation":
                    continue
                url = str(_read(annotation, "url", "") or "").strip()
                if not _safe_https_url(url):
                    continue
                title = str(_read(annotation, "title", "") or "").strip()
                citation_occurrences.append({
                    "title": title or (urlsplit(url).hostname or url),
                    "url": url,
                    "start_index": _read(annotation, "start_index"),
                    "end_index": _read(annotation, "end_index"),
                })
                if url not in seen_urls:
                    sources.append({
                        "title": title or (urlsplit(url).hostname or url),
                        "url": url,
                    })
                    seen_urls.add(url)
        if step_type == "google_search_call":
            arguments = _read(step, "arguments", {}) or {}
            queries = _read(arguments, "queries", []) or []
            search_queries.extend(
                str(query).strip() for query in queries if str(query).strip()
            )

    for node in _walk_mappings(steps):
        queries = node.get("web_search_queries")
        if isinstance(queries, list):
            search_queries.extend(
                str(query).strip() for query in queries if str(query).strip()
            )
        for key in ("search_suggestions", "rendered_content"):
            suggestion = node.get(key)
            if isinstance(suggestion, str) and suggestion.strip():
                if suggestion not in seen_suggestions:
                    suggestions_html.append(suggestion)
                    seen_suggestions.add(suggestion)

    return (
        sources,
        list(dict.fromkeys(search_queries)),
        suggestions_html,
        citation_occurrences,
    )


def _word_limited(value: str, limit: int) -> tuple[str, bool]:
    words = value.strip().split()
    if len(words) <= limit:
        return value.strip(), False
    return " ".join(words[:limit]), True


def _build_research_prompt(query: str) -> str:
    return f"""
Research task (current date: {date.today().isoformat()}):
{query}

Use Google Search now. Look for individual, named scholarship programmes rather
than treating general directories as scholarship awards. Prioritise official
university, foundation, government, or scholarship-provider websites. Distinguish
student, doctoral, apprenticeship, and other routes when their rules differ.

Report only facts supported by sources you found. Distinguish current application
status from a future deadline, and a recurring deadline from a confirmed current
cycle date. Do not infer that Pakistani nationality alone satisfies residence,
enrolment, language, degree, or other conditions. Keep unknown details explicitly
unknown. Do not invent funding amounts, dates, eligibility rules, or programme URLs.

Give a concise research narrative with inline source citations. Cite an actual
official programme page where possible, not only a search-result page or directory.
Do not reproduce long source passages.
""".strip()


def _build_structuring_prompt(
    query: str,
    research_text: str,
    sources: list[dict[str, str]],
) -> str:
    sources_json = json.dumps(sources, ensure_ascii=False, indent=2)
    return f"""
Convert the following already-grounded research into the required JSON schema.
This is a structuring step, not a new research step.

Original research task:
{query}

Grounded research text:
{research_text}

URLs cited by the Google Search step (use these exact URLs for source_url):
{sources_json}

Rules:
- Include only specific, individually named scholarship opportunities.
- Do not turn general directories or databases into individual awards.
- Use an empty string when an exact official programme URL or application URL was
  not found. Never construct or guess a URL.
- Every fact must cite one exact URL from the supplied cited-URL list. Omit a fact
  when none of those URLs supports it.
- Keep facts concise and separate eligibility, nationality, study level, funding,
  deadline, application status, and application-process details.
- Preserve contradictions and uncertainties in unresolved_questions/research_gaps.
- Do not infer eligibility from nationality, location, language, degree level, or
  any other unstated condition.
- A search result, citation, or model summary is not independent verification.
- supporting_excerpt must be no more than 25 words.
- Do not include personal applicant data or speculate about a student's profile.
Return only the schema-conforming JSON object.
""".strip()


def _build_client():
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise GeminiResearchError(
            "Gemini API key is not configured. Set GEMINI_API_KEY in your local "
            "environment; do not commit it to the repository."
        )
    try:
        from google import genai
    except ImportError as exc:
        raise GeminiResearchError(
            "Gemini SDK is missing. Install the optional research dependency "
            "with pip install -e .[research]."
        ) from exc
    return genai.Client(api_key=api_key)


def research_with_gemini(
    query: str = DEFAULT_QUERY,
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Run grounded discovery and separate schema extraction.

    Google Search grounding and JSON structuring are separate API calls. The
    first returns source annotations; the second converts only that material
    into a schema that is validated locally.
    """
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("Research query must not be empty.")
    selected_model = model or os.getenv("GEMINI_RESEARCH_MODEL", DEFAULT_MODEL)
    owns_client = client is None
    active_client = client if client is not None else _build_client()

    try:
        try:
            grounded = active_client.interactions.create(
                model=selected_model,
                input=_build_research_prompt(clean_query),
                tools=[{"type": "google_search"}],
            )
        except Exception as exc:
            raise GeminiResearchError(
                f"Gemini grounded-search request failed ({type(exc).__name__}). "
                "Check API access, billing, model availability, and usage limits."
            ) from exc

        research_text = _extract_interaction_text(grounded)
        sources, search_queries, suggestions_html, citation_occurrences = _extract_grounding(grounded)
        if not research_text:
            raise GeminiResearchError("Gemini returned no usable research text.")
        if not sources:
            raise GeminiResearchError(
                "Gemini returned no URL citations. The research was not accepted "
                "because its claims could not be tied to grounded search sources."
            )

        try:
            structured = active_client.interactions.create(
                model=selected_model,
                input=_build_structuring_prompt(clean_query, research_text, sources),
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": RESEARCH_OUTPUT_SCHEMA,
                },
            )
        except Exception as exc:
            raise GeminiResearchError(
                f"Gemini structuring request failed ({type(exc).__name__})."
            ) from exc

        structured_text = _extract_interaction_text(structured)
        if not structured_text:
            raise GeminiResearchError("Gemini returned no structured research output.")
        try:
            payload = ResearchPayload.model_validate_json(structured_text)
        except (ValidationError, ValueError) as exc:
            raise GeminiResearchError(
                "Gemini's structured output did not pass local schema validation."
            ) from exc

        cited_urls = {source["url"] for source in sources}
        words_used_by_url: dict[str, int] = {}
        excerpt_words_by_url: dict[str, int] = {}
        candidates: list[dict[str, Any]] = []

        for candidate in payload.candidates:
            candidate_data = candidate.model_dump()
            programme_url = candidate.official_programme_url.strip()
            application_url = candidate.application_url.strip()
            candidate_data["programme_url_matches_grounding"] = (
                bool(programme_url) and programme_url in cited_urls
                and _safe_https_url(programme_url)
            )
            candidate_data["application_url_matches_grounding"] = (
                bool(application_url) and application_url in cited_urls
                and _safe_https_url(application_url)
            )

            candidate_facts = []
            for fact in candidate.facts:
                item = fact.model_dump()
                source_url = fact.source_url.strip()
                item["source_url_matches_grounding"] = (
                    source_url in cited_urls and _safe_https_url(source_url)
                )

                statement_budget = max(0, 200 - words_used_by_url.get(source_url, 0))
                item["statement"], statement_truncated = _word_limited(
                    item["statement"], statement_budget
                )
                item["statement_truncated_for_source_limit"] = statement_truncated
                words_used_by_url[source_url] = (
                    words_used_by_url.get(source_url, 0)
                    + len(item["statement"].split())
                )

                excerpt_budget = max(0, 25 - excerpt_words_by_url.get(source_url, 0))
                item["supporting_excerpt"], excerpt_truncated = _word_limited(
                    item["supporting_excerpt"], excerpt_budget
                )
                item["excerpt_truncated_for_source_limit"] = excerpt_truncated
                excerpt_words_by_url[source_url] = (
                    excerpt_words_by_url.get(source_url, 0)
                    + len(item["supporting_excerpt"].split())
                )
                candidate_facts.append(item)

            candidate_data["facts"] = candidate_facts
            candidate_data["manual_review_required"] = True
            candidates.append(candidate_data)

        return {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "model": selected_model,
            "query": clean_query,
            "research_status": "candidate_research_only",
            "automatic_catalogue_import": False,
            "grounded_research_text": research_text,
            "grounding_citations": citation_occurrences,
            "research_summary": payload.research_summary,
            "candidates": candidates,
            "research_gaps": payload.research_gaps,
            "grounded_sources": sources,
            "google_search_queries": search_queries,
            "google_search_suggestions_html": suggestions_html,
            "notice": (
                "Research leads only. Citation matches confirm that Gemini attached "
                "a URL to the claim; they do not prove that the page is official, "
                "current, complete, or correctly interpreted. Verify the provider's "
                "page independently before adding any programme to ScholarPath."
            ),
        }
    finally:
        if owns_client:
            close = getattr(active_client, "close", None)
            if callable(close):
                close()



def render_research_report_html(report: Mapping[str, Any]) -> str:
    """Render a local report with Google's supplied suggestions and source links."""
    research_text = str(report.get("grounded_research_text") or "")
    sources = report.get("grounded_sources") or []
    citations = report.get("grounding_citations") or []
    suggestions = report.get("google_search_suggestions_html") or []

    source_numbers = {
        source["url"]: index
        for index, source in enumerate(sources, start=1)
        if isinstance(source, Mapping) and source.get("url")
    }
    valid_ranges = []
    for citation in citations:
        if not isinstance(citation, Mapping):
            continue
        start = citation.get("start_index")
        end = citation.get("end_index")
        url = citation.get("url")
        if (
            isinstance(start, int)
            and isinstance(end, int)
            and 0 <= start < end <= len(research_text)
            and url in source_numbers
        ):
            valid_ranges.append((start, end, url))

    rendered_parts: list[str] = []
    cursor = 0
    for start, end, url in sorted(valid_ranges):
        if start < cursor:
            continue
        rendered_parts.append(html_lib.escape(research_text[cursor:end]))
        number = source_numbers[url]
        safe_url = html_lib.escape(url, quote=True)
        rendered_parts.append(
            f'<a class="inline-citation" href="{safe_url}" '
            f'target="_blank" rel="noopener noreferrer">[{number}]</a>'
        )
        cursor = end
    rendered_parts.append(html_lib.escape(research_text[cursor:]))
    grounded_markup = "".join(rendered_parts)

    source_items = []
    for index, source in enumerate(sources, start=1):
        if not isinstance(source, Mapping):
            continue
        url = str(source.get("url") or "")
        title = html_lib.escape(str(source.get("title") or url))
        safe_url = html_lib.escape(url, quote=True)
        source_items.append(
            f'<li><a href="{safe_url}" target="_blank" '
            f'rel="noopener noreferrer">[{index}] {title}</a></li>'
        )

    # Google's Search Suggestion markup is inserted unchanged, as supplied.
    suggestion_markup = "".join(
        suggestion for suggestion in suggestions if isinstance(suggestion, str)
    )
    suggestion_section = ""
    if suggestion_markup:
        suggestion_section = (
            '<section class="search-suggestions" aria-label="Google Search Suggestions">'
            f"{suggestion_markup}</section>"
        )

    title = html_lib.escape(str(report.get("query") or "ScholarPath research"))
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ScholarPath Gemini research report</title>
  <style>
    body {{ margin: 0; padding: 2rem 1rem; color: #202124; font: 16px/1.6 Arial, sans-serif; }}
    main {{ width: 100%; max-width: 960px; margin: 0 auto; }}
    h1 {{ font-size: 1.35rem; }}
    .grounded-response, .search-suggestions {{ width: 100%; box-sizing: border-box; }}
    .grounded-response {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
    .inline-citation {{ margin-left: .2rem; font-size: .9em; }}
    .search-suggestions {{ margin-top: 1rem; }}
    .sources {{ margin-top: 1.5rem; }}
    .notice {{ margin-top: 1.5rem; padding-top: 1rem; border-top: 1px solid #ddd; }}
  </style>
</head>
<body>
  <main>
    <h1>Gemini research — {title}</h1>
    <section class="grounded-response" aria-label="Grounded research">
      {grounded_markup}
    </section>
    {suggestion_section}
    <section class="sources" aria-label="Grounding sources">
      <h2>Sources</h2>
      <ol>{"".join(source_items)}</ol>
    </section>
    <p class="notice">Research leads only. Every programme and claim requires independent
    review against the current official provider page before it can enter ScholarPath.</p>
  </main>
</body>
</html>
"""
