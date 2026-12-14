# ScholarPath AI

ScholarPath AI helps students discover Germany-focused scholarship opportunities from official sources and understand the requirements published by each provider.

## Product scope

The product is deliberately limited to two jobs:

1. Discover individual scholarship opportunities from official German scholarship providers, foundations, universities, and government sources.
2. Compare a student's profile with the opportunity's published eligibility requirements and explain what is met, not met, or still unknown.

## Live-only scholarship data

**Scholarship opportunities are not stored in a database.**

- When the shared edge cache expires, a scholarship request fetches current pages from the configured official sources.
- Public scholarship list/detail responses are edge-cached for 60 seconds, with stale-while-revalidate for up to 5 minutes to reduce repeat serverless invocations.
- Each serverless instance also shares one in-memory source scan for 60 seconds; concurrent requests wait for the same scan instead of launching duplicate provider requests.
- The static source registry is edge-cached for one hour because it changes only with a code deployment.
- Results and extracted criteria are assembled in memory; no scholarship result is written to a database.
- Each extracted opportunity includes a `last_checked_at` timestamp for when its source page was fetched; this timestamp is not independent verification.
- `GET /api/discovery-status` reports source checks, timeouts, unavailable pages, and whether the latest scan was partial. The website warns students when coverage is incomplete; an incomplete scan is never presented as a complete catalogue.
- The source registry is configuration in `app/source_catalog.py`; it is not a stored scholarship catalogue.
- A URL-derived identifier refers to a result within a response. It is not a database record.
- Applicant-specific `POST /api/match` responses are never placed in a shared public cache.

After the cache windows expire, the next request fetches the sources again. Results can change when a provider updates a page, blocks automated requests, or publishes a new application cycle.

## Official-source and evidence rules

- The source registry contains curated official German provider, foundation, government, and university pages.
- Broad directories and provider indexes are not treated as individual scholarships.
- When a source links to a specific programme or eligibility page, discovery follows same-host official links where possible.
- Each extracted requirement retains the official URL that supports it.
- Generic directory descriptions, incomplete statements, and application instructions are not presented as applicant eligibility rules.
- Explicit requirements are distinguished from preferences such as “priority is given to”.
- Missing facts remain unknown. The application never invents deadlines, funding amounts, providers, nationality rules, or eligibility thresholds.
- An official source is evidence of what that provider published; it does not automatically prove that an application cycle is currently open or that the opportunity has been independently verified.

Some providers restrict automated requests or return HTTP 403. Those sources may be temporarily unavailable; the application must not fill the gap with guessed scholarship data.

## Eligibility matching

The matcher evaluates only criteria supported by the official source:

- **Pass:** the supplied profile satisfies the published condition.
- **Fail:** the supplied profile conflicts with a mandatory condition.
- **Unknown / more information needed:** the source or profile does not provide enough information to decide.

Unknown must never be treated as eligible. Master's and PhD conditions are distinguished from undergraduate study so a Bachelor's applicant is not shown a graduate-only award as a match.

## Language

The website interface is intentionally English-only. It does not call a translation provider, send page content to a translation service, or store a language preference. Scholarship providers may publish source material in other languages; the original official source link is always available so applicants can review the provider's own wording.


## Trust and application status

These are separate concepts:

- `status` is the verification state. Newly discovered records remain `unverified`.
- `application_status` describes the application cycle when the source provides enough evidence: `open`, `upcoming`, `closed`, `discontinued`, `shortlisted_only`, or `unknown`.

A reachable page, an official provider name, or a future deadline alone does not prove that applications are open.

## API

- `GET /api/health` — live-discovery service health.
- `GET /api/sources` — configured official source registry.
- `GET /api/discovery-status` — coverage metadata for the latest scan, including completed, failed, and timed-out sources.
- `GET /api/scholarships` — fetch current opportunities from official sources; supports the available status filter.
- `GET /api/scholarships/{id}` — resolve a result by its URL-derived identifier using fresh source data.
- `POST /api/match` — match a student profile against freshly discovered criteria.
- `GET /api/cron/discover` — retired legacy database-discovery route; returns HTTP 410.

The scholarship list and detail endpoints do not read from a persisted scholarship catalogue.

## Run locally

1. Use Python 3.11 or newer.
2. Create and activate a virtual environment.
3. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Start the API:

   ```bash
   uvicorn app.main:app --reload
   ```

5. Open `http://127.0.0.1:8000`.

## Optional Gemini research workflow

Gemini is an optional research assistant for finding potential scholarship programmes. It is deliberately kept outside the student-facing live discovery and matching request path.

Install the optional research dependencies:

```bash
python -m pip install -r requirements-research.txt
```

Set an API key in your local environment. The Google Gen AI SDK accepts `GEMINI_API_KEY` or `GOOGLE_API_KEY`; do not paste keys into source files, commit them, or add them to public issue comments. For a research run:

```bash
python scripts/run_gemini_research.py --output research_reports/germany-scholarships.json
```

The command writes both a JSON data report and a local HTML research report. The HTML report displays the Search Suggestions and cited source links returned by Gemini. You can change the research question with `--query` and select a different supported model with `--model` or `GEMINI_RESEARCH_MODEL`. The default query searches for current individual German scholarship programmes that may be relevant to Pakistani students.

The researcher makes two Gemini API calls: first it uses Google Search grounding and captures URL citations; then it converts the cited research into a validated JSON structure without invoking another search tool. The report preserves Google Search query/suggestion metadata and clearly marks every result as a research lead. Google API access, model availability, grounding availability, and charges depend on the Google project/account configuration; check the current Google AI pricing and terms before running it.

**Research is not verification.** A URL matching a Gemini citation does not prove that it is an official provider page, that the page is current, or that Gemini interpreted it correctly. No Gemini result is imported automatically, saved as a scholarship, or used by the matcher. A developer must open the provider's official page, confirm every relevant fact and the current application cycle, and only then make a separately reviewed catalogue change with regression tests. Missing or conflicting facts remain unresolved.

## Tests

Run the complete test suite:

```bash
python -m unittest discover -s tests -v
```

The tests cover extraction, evidence retention, directory-page filtering, official-source constraints, partial-discovery reporting, adaptive eligibility matching, and desktop/mobile browser interactions. The manual-only GitHub Actions live-source workflow independently checks configured official pages with longer request timeouts.

To run the live-source verification manually, open **Actions → ScholarPath tests → Run workflow**, select `feature/germany-scholarship-catalogue`, and start the workflow. The read-only live check verifies configured official programme pages and reports access restrictions separately; it does not write scholarship data.

## Deployment and review

Changes are developed on `feature/germany-scholarship-catalogue` and reviewed through pull request #16. Preview deployments are for testing. Production is not changed until the pull request is explicitly approved and merged.
