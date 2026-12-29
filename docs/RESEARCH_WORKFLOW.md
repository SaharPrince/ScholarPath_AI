# Research workflow and evidence standard

## Purpose

ScholarPath uses a research-first development workflow:

- **Gemini is the research assistant.** It investigates questions across the project, finds relevant sources, compares evidence, and prepares a research report.
- **The developer independently evaluates the report.** Important claims are checked against their original sources, technical recommendations are assessed against the actual codebase, and approved findings are translated into implementation and tests.
- **The project owner sets priorities and approves important product decisions.**

This applies to every research category, not only scholarship discovery. It does not require or authorize a Gemini API integration.

## Research areas

Use the same evidence standard for all of these areas:

| Area | Research questions and preferred evidence |
|---|---|
| Scholarships and funding | Individual awards, eligibility, funding, deadlines, application routes; prefer the scholarship provider's current programme page, official FAQ, application portal, or published regulations. |
| Universities and education | Admission rules, recognised qualifications, degree structures, language requirements, tuition and academic policies; prefer the university and relevant public authority. |
| Immigration and public policy | Visa, residence, work, and government rules; prefer the responsible government authority and current legislation or official guidance. Record the jurisdiction and effective date. |
| Student life and costs | Housing, transport, insurance, food and regional costs; prefer official price lists, public transport authorities, insurers, universities and dated primary data. Use reputable secondary research only when primary data is unavailable. |
| Technical and architecture | APIs, frameworks, databases, model capabilities, compatibility, performance and design alternatives; prefer current official documentation, specifications, release notes, source repositories and reproducible benchmarks. Record the version and date. |
| Security and privacy | Threats, vulnerabilities, mitigations, data handling and compliance; prefer vendor advisories, CVE records, standards bodies, official security documentation and reproducible evidence. Distinguish a theoretical risk from a demonstrated vulnerability. |
| Product and competitor research | Existing platforms, features, limitations, pricing and market positioning; prefer official product pages, terms, changelogs and pricing pages. Clearly label reviews and community reports as secondary evidence. |
| Project planning and implementation | Feasibility, dependencies, alternatives, resource needs, failure modes and test strategies; distinguish verified repository facts from assumptions and proposals. |

## Evidence rules

1. **A model answer is a lead, not a source.** A claim is not verified merely because Gemini reports it or attaches a citation.
2. Prefer the original, authoritative source. Follow citations to the underlying page, specification, regulation, release note or repository rather than relying on a search-result snippet, summary, or another AI answer.
3. Include a direct URL for each material claim. Identify the exact page, section, table, clause, release or repository location that supports it.
4. Record the publication, update, effective or release date when available, and the date the source was checked. Do not present an old page as current without checking for a newer version.
5. Separate confirmed facts, reasonable interpretation, assumptions, recommendations and unknowns.
6. Do not invent a deadline, funding amount, eligibility condition, API capability, benchmark, legal rule, price, source, or citation. Write “not found” or “not confirmed” when evidence is absent.
7. When sources conflict, show both claims and their dates. Prefer the source with the appropriate authority and scope, but do not hide a material unresolved conflict.
8. A source being reachable does not prove that its information is current, complete, or applicable to every user.
9. Use secondary sources for context or discovery when useful, but do not let them override a conflicting primary source without explaining why.
10. Summarise copyrighted material in original wording. Quote only the minimum text needed to identify or assess a claim.

## Research report format

Return research in Markdown using these sections. For a small question, sections may be brief, but evidence and uncertainty must remain visible.

### 1. Question and scope
- Exact question being investigated.
- Country, jurisdiction, product, version, user group or time period that limits the answer.
- Decisions the research is intended to support.

### 2. Findings
- Concise answer first.
- Numbered findings, each with a direct source link.
- State whether each finding is current, historical, proposed or not confirmed.

### 3. Claim and evidence register

| Claim | Evidence and exact location | Direct source URL | Source type | Source date | Checked date | Confidence / limitation |
|---|---|---|---|---|---|---|

Use source types such as primary official, official technical documentation, official repository or release, standard, academic, reputable secondary, or community report. Confidence describes the strength of the evidence, not how certain the model sounds.

### 4. Conflicts and gaps
- Conflicting statements, dates, amounts, versions or requirements.
- Questions that the available sources do not answer.
- Sources that were inaccessible, outdated, ambiguous or only indirectly relevant.

### 5. Alternatives and trade-offs
For technical or product questions, compare realistic approaches, benefits, costs, performance, security, reliability, compatibility, maintenance burden and failure modes. Do not recommend an option solely because it is newer or popular.

### 6. Conclusion and next checks
- What the evidence supports.
- What remains undecided.
- What the developer should independently verify or test before implementation.

## Additional requirements by research type

### Scholarship and eligibility research

- Treat each distinct award or application route as a separate opportunity. Do not merge student, doctoral, apprenticeship, emergency-aid or other routes just because they belong to one provider.
- Capture the official provider, programme name, intended applicant group, study level, nationality or residence conditions, academic conditions, language conditions, funding, application route, deadline and application status only where published.
- Link each individual requirement to the exact official page that supports it.
- Separate mandatory eligibility conditions from preferences, selection criteria, application instructions and post-award obligations.
- Report recurring dates as recurring rules; do not convert them into a future calendar date unless the provider has published that date.
- Do not infer sensitive circumstances such as religion, disability, refugee status, political activity or family finances. Flag private provider review where appropriate.
- A directory, database or provider landing page is a discovery index, not automatically an individual scholarship.

### Technical and security research

- State the exact software, API, platform, version and operating environment considered.
- Prefer documentation for the version actually used by the project. Identify changes between versions when they matter.
- For vulnerability claims, include the affected versions, vendor advisory or CVE reference, severity source and remediation status. Do not extrapolate beyond the evidence.
- For performance claims, include hardware, workload, methodology, baseline, repetitions and measured results. Label estimates as estimates.
- Present implementation suggestions as proposals until they have been checked against the repository and tests.
- Do not present an unsupported compatibility claim as guaranteed. Identify unsupported, undocumented and untested cases separately.

### Legal, policy and regulatory research

- Identify the jurisdiction, responsible authority, applicable date and scope.
- Prefer current legislation, regulations and the responsible public body's official guidance.
- Distinguish binding requirements from guidance, interpretation and common practice.
- Flag uncertainty and material changes; do not turn a secondary summary into a definitive legal conclusion.

### Product and market research

- Distinguish a vendor's published feature or price from independent evidence that it works well.
- Record the product edition, plan, region and date because features and prices can vary.
- Label anecdotal reviews and community reports as such. Do not generalise a few reports into a measured failure rate.

## Privacy and handling

- Research only with public, non-sensitive project information unless a separate, approved data-handling decision exists.
- Never place API keys, passwords, access tokens, private student profiles, personal documents or other confidential information into a research prompt.
- Do not ask Gemini to access private repositories or accounts unless access has been explicitly and safely arranged.
- Research reports are proposals and evidence leads. They do not directly modify source code, application data, GitHub secrets, deployments or production settings.

## Reusable Gemini research prompt

Copy this prompt and replace the bracketed fields for each assignment:

> Act as a rigorous research analyst for the ScholarPath project.
>
> **Research question:** [INSERT THE QUESTION]
>
> **Context and scope:** [INSERT COUNTRY, JURISDICTION, PRODUCT, VERSION, USER GROUP OR TIME PERIOD]
>
> **Decision this research must support:** [INSERT THE DECISION]
>
> Research this question thoroughly. Use current, authoritative sources appropriate to the subject. Prefer primary official sources, original technical documentation, standards, release notes, legislation, vendor advisories and original research. Use secondary sources only for context or where primary evidence is unavailable.
>
> Do not rely on your memory, search-result snippets or another AI summary as evidence. Open the original sources and check that each source actually supports the claim. Give a direct URL and the exact page, section, clause, table, release or repository location for every material finding. Record source dates and the date checked where available.
>
> Separate confirmed facts, interpretations, assumptions, recommendations and unknowns. Identify outdated sources, conflicting evidence, inaccessible pages and gaps. Never invent a number, date, rule, feature, citation or source. If the evidence is insufficient, say so explicitly.
>
> For technical or product decisions, compare realistic alternatives and explain performance, security, reliability, compatibility, maintenance, resource use, cost and failure modes. For legal or scholarship questions, prioritise the relevant authority and identify the jurisdiction or applicant route.
>
> Return the report using the project's Research report format: question and scope; findings; claim and evidence register; conflicts and gaps; alternatives and trade-offs; conclusion and next checks.
>
> Make the report independently auditable. The developer will verify important claims against the original sources before implementation.

## Developer acceptance checklist

Before research is used in code or product decisions, the developer should:

- [ ] Confirm that every important source URL resolves to the intended source.
- [ ] Open primary sources and verify each claim at the cited location.
- [ ] Check recency, version, jurisdiction, scope and application-cycle dates.
- [ ] Resolve or explicitly preserve material contradictions.
- [ ] Keep unknown facts unknown; do not fill gaps with model-generated assumptions.
- [ ] Check technical proposals against the current repository and supported runtime.
- [ ] Add regression tests for implemented behaviour and edge cases.
- [ ] Run the relevant tests and report the exact commit and workflow result.
- [ ] Keep changes on the intended feature branch; do not merge or deploy without approval.

## Project-specific boundary

ScholarPath's student-facing catalogue continues to use its existing official-source discovery and evidence-based extraction pipeline. Gemini research can propose new official sources, identify missing information, and suggest improvements. It does not directly publish scholarship records or override the application's source and matching safeguards.
