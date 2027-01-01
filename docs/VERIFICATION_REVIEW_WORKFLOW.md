# Scholarship verification review workflow

## Purpose

The discovery crawler finds candidate scholarships and extracts facts from configured provider pages. A successful fetch, official domain, or extracted eligibility condition is not an independent review.

New records remain unverified and review-pending. Discovery cannot create a verified review. The public GET /api/verification/review-queue endpoint is read-only; there is no public approval endpoint.

## Required review checks

A maintainer reviews each opportunity against current official provider pages:

1. Opportunity identity: confirm this is one specific award, not a directory or generic funding page.
2. Provider identity: confirm the organisation that actually administers the award.
3. Eligibility: verify applicant group, study level, academic conditions, nationality or residence, language and exclusions. Keep sensitive circumstances out of student profile collection.
4. Funding: confirm amount, currency, duration, benefits and conditions. Record not_published where the provider does not publish an amount.
5. Application cycle: confirm the current cycle, opening and closing dates, recurring rule, or explicitly note that the current cycle is not published. Never infer a year.
6. Application route: confirm the official portal, nomination/contact route, required documents and selection process.

Each check needs at least one evidence excerpt from an official URL already attached to the record: source_url, application_url, field evidence URL or criterion evidence URL. To introduce a new official page, first add it to the source/evidence record; the validator will not accept arbitrary URLs.

## Maintainer commands

Print review counts and queue entries:

    python scripts/manage_verification_reviews.py queue

Create a blank review template bound to the current source-data fingerprint:

    python scripts/manage_verification_reviews.py template 220929035778491 --reviewer "Reviewer name" --output /tmp/review-220929035778491.json

Complete the JSON file. Each of the six checks needs an outcome:
- confirmed: the provider explicitly supports the fact.
- not_published: the provider page was checked and does not publish the information; include an explanation and excerpt.
- not_applicable: the check genuinely does not apply; include an explanation and excerpt.
- conflict: sources disagree; the review cannot be verified until the conflict is resolved.

Each evidence item must contain:
- source_url: an approved official URL already attached to the record;
- excerpt: a short exact excerpt sufficient to locate and substantiate the claim;
- checked_at: an ISO-8601 timestamp with timezone.

Validate before changing the ledger:

    python scripts/manage_verification_reviews.py validate --review-file /tmp/review-220929035778491.json

Append the validated decision to the committed ledger:

    python scripts/manage_verification_reviews.py apply --review-file /tmp/review-220929035778491.json

The CLI writes only data/verification_reviews.json. It does not alter the discovery snapshot. Commit ledger changes through a reviewed pull request. Never put applicant data, private notes, or personal circumstances in a review entry.

## Promotion and expiry rules

A record is marked verified only when the reviewer and timezone-aware timestamp are present, all six checks are complete, identity/provider/eligibility are confirmed, every check has official evidence, no unresolved conflict exists, the evidence URLs belong to the record, the source-data fingerprint still matches, and the review is no more than 30 days old.

A rejected or needs_update decision requires a reason and evidence. If any source-backed field changes (title, provider, funding, eligibility, deadline, application state or evidence), the fingerprint changes and the old approval becomes needs_recheck. Reviews older than 30 days also lose verified status.

## Safety boundaries

- The ledger is reviewed through Git; there is no public write route or browser approval control.
- A missing or malformed ledger keeps every record unverified.
- A recurring schedule can be reviewed as a rule without inventing a specific application year.
- A blocked or unavailable provider page is a review gap, not a reason to guess.
- An official source proves what the provider published; it does not alone prove that all extracted details were interpreted correctly.
