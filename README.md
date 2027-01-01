# ScholarPath AI

ScholarPath AI helps students discover Germany-focused scholarship opportunities from official sources and understand the requirements published by each provider.

## Product scope

The product is deliberately limited to two jobs:

1. Discover individual scholarship opportunities from official German scholarship providers, foundations, universities, and government sources.
2. Compare a student's profile with the opportunity's published eligibility requirements and explain what is met, not met, or still unknown.

## Official-source discovery snapshots

Scholarship opportunities are served from a versioned JSON snapshot in `data/discovery_snapshot.json`; they are not stored in the relational scholarship database.

- The application loads the committed snapshot into process memory and uses it for catalogue, detail, discovery-status, and matching requests. A normal visitor request does not crawl every configured provider page.
- The repository includes a GitHub Actions workflow that refreshes the snapshot after relevant discovery-code, dependency, snapshot, or workflow pushes to `working`. Its 12-hour schedule and manual-dispatch triggers are also defined, but **GitHub only runs scheduled/manual-dispatch workflow definitions that exist on the repository's default branch**. Because this workflow currently exists only on `working`, push-based refresh is active while scheduled and manual runs remain inactive until it is added to the default branch.
- The refresh job commits the JSON snapshot only when it changes. Its bot-authenticated push does not recursively start another workflow run.
- Each snapshot records its generation time, configured source coverage, pages attempted, pages succeeded, unavailable pages, and partial/complete status. The website displays the snapshot timestamp and coverage limitations.
- A snapshot older than 24 hours, missing a trustworthy timestamp, or dated in the future is treated as stale. Open and upcoming rounds are downgraded to `unknown` while stale; closed records remain closed. Verification status is never promoted by age or reachability.
- Public catalogue GET responses may be edge-cached briefly. The process cache reuses the loaded snapshot to avoid repeated file reads. Applicant-specific `POST /api/match` responses use `Cache-Control: no-store` and are not written to the scholarship database.
- If no valid prebuilt snapshot is available, the application can use its bounded live-discovery fallback for catalogue reads. Matching does not start a scrape; it returns HTTP 503 until catalogue data are available.
- A URL-derived identifier refers to a result within a response. It is not a database record.

A snapshot is not real-time data. Providers may change deadlines or eligibility wording between refreshes, and some sites block automated access. Confirm each opportunity's current round, deadline, and requirements directly with the official provider.

## Official-source and evidence rules

- The source registry contains curated official German provider, foundation, government, and university pages.
- Broad directories and provider indexes are not treated as individual scholarships.
- When a source links to a specific programme or eligibility page, discovery follows same-host official links where possible.
- Each extracted requirement retains the official URL that supports it.
- Generic directory descriptions, incomplete statements, and application instructions are not presented as applicant eligibility rules.
- Explicit requirements are distinguished from preferences such as “priority is given to”.
- Missing facts remain unknown. The application never invents deadlines, funding amounts, providers, nationality rules, or eligibility thresholds.
- Age criteria with multiple thresholds for different applicant categories are left as unknown unless the published wording can be safely interpreted; the matcher never assumes the smallest threshold applies to everyone.
- Explicit combined applicant groups (for example, Master’s and PhD applicants) are matched as a group. Multiple or upper-bound marks/CGPA rules and unparsed ranges remain unknown rather than being reduced to the first numeric threshold.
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


## Student planning tools

- The Germany preparation guide provides concise practical guidance with links to official sources. Its checklist progress is stored in the visitor's browser only; it is not sent to the API.
- The currency converter uses ExchangeRate-API Open Access to show indicative daily conversions, with PKR as its reference base. It displays the provider attribution and update time, and falls back to the last successful in-memory snapshot when a refresh fails.
- Currency values are estimates for planning, not bank, card, remittance, or tuition-payment quotes. Banks and transfer services may apply different rates and fees.
- The eligibility form shows only the required starter questions and age initially. School marks, university CGPA, subject, language, experience, and admission details are progressively revealed when relevant. Other specialist questions are asked adaptively only when a published criterion needs a missing answer; GRE/HEC-HAT alternatives ask which test the applicant wants to use before requesting that score.
- Personal, political, religious, health, disability, refugee-status, family-care, gender, ethnicity, caste, and financial-need conditions are left for applicants to review privately with the provider rather than being collected by the matcher.

## Application security and privacy

- Applicant profile fields are validated and bounded before matching; unsupported fields are rejected. The matching endpoint rejects request bodies larger than 16 KiB before JSON profile parsing.
- Applicant-specific matching responses use `Cache-Control: no-store`.
- Catalogue source, application, and criterion-evidence URLs are revalidated before being included in match responses: only absolute public HTTPS destinations on the default port are exposed; credentials, IP literals, localhost and reserved local DNS suffixes (`.localhost`, `.local`, `.internal`), single-label hosts, control characters, whitespace, backslashes, and oversized URLs are rejected.
- The browser applies the same external-link policy before rendering links, including source notes and application portals. The backend remains authoritative and sanitizes URLs before sending them to the client.
- Numeric profile inputs are validated against the same bounded ranges as the form controls; unsupported choices, invalid whole-number fields, non-finite values, and out-of-range measurements are rejected with HTTP 422 rather than silently compared.
- Live page fetches are restricted to the configured official source origin; linked eligibility pages must remain on that origin, while separately curated pages are explicitly allowlisted. Fetches reject credentials, nonstandard ports, non-HTML responses, oversized bodies, and cross-origin redirects.
- Baseline browser headers restrict framing, object embedding, referrers, device permissions, and resource origins. Inline scripts and styles remain allowed because the current single-page interface uses them.
- Matching is performed in memory. The application does not write applicant profiles or match results to its scholarship database.
- Sensitive eligibility criteria are detected in English and supported German wording (including financial need, religious/church affiliation, political affiliation, gender identity, and family-care circumstances) and are left for private provider review rather than applicant disclosure.
- Official-page extraction falls back to UTF-8 replacement decoding when a provider advertises an unsupported charset, so one malformed charset label does not abort the discovery scan.

## Trust and application status

These are separate concepts:

- `status` is the verification state. Newly discovered records remain `unverified`; the interface never describes an unverified record as verified.
- `application_status` describes the application cycle when the source provides enough evidence: `open`, `upcoming`, `closed`, `discontinued`, `shortlisted_only`, or `unknown`.

A reachable page, an official provider name, or a future deadline alone does not prove that applications are open.

Matching results keep eligibility and application availability separate. Current rounds are ranked before upcoming, unknown, closed, shortlisted-only, and discontinued rounds; closed opportunities remain visible but are clearly labelled. Within an application-status group, criterion fit is ranked before source-verification state and deadline. The interface says that published criteria appear to fit rather than presenting an unverified live extraction as a confirmed eligibility decision.

## API

- `GET /api/health` — application health and the configured snapshot/live-fallback discovery mode.
- `GET /api/sources` — configured official source registry.
- `GET /api/germany-guide` — concise Germany preparation guidance and official links.
- `GET /api/currency-rates` — one indicative currency conversion; accepts `amount`, `from_currency`, and `to_currency` query parameters.
- `GET /api/discovery-status` — coverage metadata for the latest scan, including completed, failed, and timed-out sources.
- `GET /api/scholarships` — return opportunities from the latest official-source snapshot (or bounded live fallback); supports the available status filter.
- `GET /api/scholarships/{id}` — resolve a result by its URL-derived identifier using fresh source data.
- `POST /api/match` — match a student profile against the cached live-source snapshot; it does not start a new scrape.
- `GET /api/cron/discover` — retired legacy database-discovery route; returns HTTP 410.

The scholarship list and detail endpoints do not read from a persisted scholarship catalogue.

## Run locally

1. Use Python 3.12 or newer, matching the deployment and CI runtime.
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

## Tests

Run the complete test suite:

```bash
python -m unittest discover -s tests -v
```

The tests cover extraction, evidence retention, directory-page filtering, official-source constraints, partial-discovery reporting, adaptive eligibility matching, and desktop/mobile browser interactions. The manual-only GitHub Actions live-source workflow independently checks configured official pages with longer request timeouts.

To run the live-source verification manually, open **Actions → ScholarPath tests → Run workflow**, select the reviewed feature branch, leave **Also run the complete test suite** unchecked if the PR test suite has already passed, and start the workflow. The read-only live check verifies configured official programme pages and reports access restrictions separately; it does not write scholarship data. Enable that input only when you intentionally want to rerun the complete suite.

## Deployment and review

- Vercel serves the FastAPI application through the explicit `app.main:app` entrypoint in `pyproject.toml`; the root `index.py` re-exports the same application for the Python runtime.
- `.python-version` pins the deployment runtime to Python 3.12, matching the GitHub Actions test environment.
- The root page is served by the FastAPI application from `app/static/index.html`; API routes remain under `/api/*`.
- Vercel installs the dependencies declared in `pyproject.toml` (kept aligned with `requirements.txt` for local development and CI).
- Use preview deployments for validation after the consolidated branch has passed the full suite. Production is not changed until the pull request is explicitly approved and merged.

Changes are prepared on an isolated hardening branch and consolidated into `feature/germany-scholarship-catalogue` for review through pull request #16. No production deployment or merge is part of the implementation-only phase.

## Official-source catalogue update — 3 December 2026

- Added the Technical University of Applied Sciences Würzburg-Schweinfurt's DAAD STIBET I scholarship as a separate official programme, with a curated display title and provider identity.
- The university states that applicants must have completed at least their third semester at THWS. Its selection criteria also mention academic performance, social engagement, financial need and expected completion within one year. Financial-need and personal-circumstance details remain outside ScholarPath's applicant profile; they are not collected or inferred.

## DAAD EPOS programme addition — 3 December 2026

- Added DAAD's Development-Related Postgraduate Courses (EPOS) database detail as a separate official programme source, rather than treating the broader DAAD scholarship database as an award.
- DAAD's current detail page links the 2027/2028 postgraduate course list and states that application deadlines and submission procedures are course-specific; applicants apply directly to the selected course provider, not to DAAD as a central application destination.
- The published baseline includes a related Bachelor's degree, strong academic results, and at least two years of relevant professional experience after the first degree. Language requirements depend on the selected course.
- The matcher now parses written-number thresholds such as “two years” and asks separately for experience completed after the first university degree. Total career experience is not used as a substitute for post-degree experience.
- The current DAAD database country selector includes Pakistan as a country of residence/application. The linked eligible-country PDF currently surfaced by the overview is labelled for 2024–2025, so ScholarPath does not treat that older list as proof of nationality eligibility for the 2027/2028 course cycle. Course-specific and country eligibility must be checked on the current official programme details.

## University of Würzburg STIBET I source split — 3 December 2026

- The international-student funding page contains two distinct DAAD STIBET I schemes: a Study Completion Grant and an Equal Opportunities Scholarship. ScholarPath addresses their separate official section anchors as separate programme URLs so their criteria are not mixed.
- The Study Completion Grant has Master/state-examination study-stage and completion-window conditions; the Equal Opportunities Scholarship has a separate 2026/2027 cycle and applicant circumstances.
- Financial need, disability, chronic illness, refugee status and family-care circumstances are not collected or inferred by the matcher. They remain private provider-review matters; unknown is never treated as eligible.
