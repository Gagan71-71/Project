# Research-to-Release operating policy

## Evidence standards
- Search at least two independent scholarly metadata providers when available.
- Keep provider provenance, retrieval time, DOI, title, year and URL per record.
- Deduplicate DOI first, normalized title second; preserve provider-level records in raw evidence.
- Never treat provider absence as proof that a paper does not exist.
- Never treat an HTTP 200 response as proof that a URL points to the intended work.
- Separate metadata verification, destination identity, browser readability and claim-evidence support.
- Report provider errors, rate limits and partial coverage explicitly.
- Research synthesis must cite source identifiers/URLs and distinguish evidence from hypotheses.

## Build standards
- Create a frozen baseline before changing ranking or retrieval.
- Work in an isolated copy or branch.
- Add a regression test for every fixed defect.
- Run the full test suite, targeted tests, benchmark suite and static compilation.
- Compare against the frozen baseline using the same topics, providers, budgets and ranking cutoff.
- Do not claim improvement from software test pass rates.
- Require a minimum human-labelled test set for relevance claims.
- Keep a change log, environment manifest, random seeds, raw outputs and SHA-256 artifact manifest.

## Publication standards
- Default publication is a local release candidate.
- Public publication, production deployment, merges and external account actions are disabled by default.
- Release only when all required gates pass. Otherwise publish a blocked report with failure evidence.
