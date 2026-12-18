# Research Acceptance Benchmark — 25-Case Pilot

**Branch:** benchmark/25-case-research-acceptance  
**Status:** pilot protocol; results are not accepted until the live run and blinded LLM-panel adjudication complete. Neither has run.

## Scope and size

Defer the former 100-case-per-facet target. The pilot uses **25 judged cases per facet** across Datasets, Articles, Journals, Patents/IP and Verifiable Primary Sources, plus **25 mixed-facet cases**: 150 cases total. A facet with no live adapter is explicitly marked NOT IMPLEMENTED / NOT RUN; synthetic fixtures do not count as live provider acceptance.

The current live scholarly provider registry has five providers: OpenAlex, Crossref, Semantic Scholar, arXiv and Europe PMC. The pilot must attempt each at least once on a biomedical-paper query. A provider is SKIPPED only with a recorded reason (network/egress unavailable, provider unavailable, rate limit, authentication, no eligible record, or policy/access restriction). A skip is not a pass. Do not spend more than one live call per provider in the smoke phase; the small judged retrieval run can then use bounded requests and existing pacing.

## Primary metrics

Report per facet, per query cohort, per provider where applicable, and aggregate:

- **nDCG@5 and nDCG@10** using blinded LLM-panel labels (0 irrelevant, 1 adjacent, 2 directly relevant; evidence class `LLM_JUDGED`), with at least two non-self judgements per item; disagreements are handled as DISPUTED under the protocol, not averaged away. Report judged@k coverage alongside every ranking metric.
- **Accuracy** for binary acceptance decisions with explicit denominators and class balance. Report precision, recall, F1 and confusion matrix; do not call ranking relevance accuracy.
- **Coverage**: fraction of queries with at least one eligible result; fraction of returned records with sufficient metadata/abstract/evidence to judge; fraction of top-k with panel labels; provider participation and unique-record contribution.
- **Causal evidence (biomedical)**: proposition-level support classification (direct support / partial / no support / contradiction / insufficient evidence), exact quote/locator, study design, population, intervention/exposure, comparator, outcome, direction, effect estimate and uncertainty where reported. Score evidence locator exactness, proposition support accuracy, and abstention. Association must not be promoted to causation.
- **Contradiction evidence (biomedical)**: identify evidence that materially conflicts with a target proposition, preserve population/intervention/outcome/context differences, and distinguish direct contradiction from non-replication, null result, heterogeneous effect and merely different scope. Score contradiction precision/recall, locator accuracy and false-contradiction rate.
- **DOI integrity**: DOI present rate, resolver reachability (HTTP status/final host), Crossref/OpenAlex identity match, normalized DOI exact-match accuracy, and false-positive resolution rate. A reachable DOI is not proof of paper quality or full-text access.
- **Access/licensing**: classify metadata-only, abstract, lawful open full text, institution/login restricted, paywalled, embargoed, unknown and licence unknown separately. Score access-state accuracy, licence-state accuracy, source/URL accuracy, and restricted-routing accuracy. Never infer a reuse licence from free-to-read status or infer full text from a landing page. Keep inaccessible/paywalled content out of the main full-text results; route it to the restricted collection with a lawful access route and explicit uncertainty.

## Five deliberately skewed biomedical search cohorts

Use five fixed, pre-registered searches to expose corpus and ranking sensitivity:

1. **High-volume/common:** broad, high-prevalence biomedical topic with many records.
2. **Rare/long-tail:** uncommon disease or molecular target with sparse records.
3. **Recent/temporal:** narrow biomedical question with a publication-date window.
4. **Mechanistic/causal:** intervention/exposure → biological mechanism → clinical outcome.
5. **Contradictory/negative:** a proposition with known null, negative, conflicting or replication evidence.

Pilot query strings (freeze these verbatim for the first run):

1. `GLP-1 receptor agonists type 2 diabetes cardiovascular outcomes`
2. `Fabry disease migalastat renal cardiac outcomes`
3. `CAR T cell therapy systemic lupus erythematosus clinical trial 2024 2025`
4. `SGLT2 inhibitors NLRP3 inflammasome cardiovascular mechanism randomized trial`
5. `vitamin D supplementation cardiovascular events randomized controlled trial null negative meta-analysis`

These are retrieval probes, not assumed causal conclusions. Each record must be judged against the exact question and preserve population, intervention, comparator, outcome and study-design differences.

Freeze exact query strings, filters, date window and retrieval timestamp in the run manifest. For each cohort report raw results/provider, unique DOI/PMID count, duplicates, missing DOI/abstract rate, year distribution, provider share, top-10 overlap/Jaccard, nDCG@5/@10, precision/recall, coverage, access/licence-state distribution, causal-support and contradiction counts. Compare provider-only pools and the deduplicated merged pool. Report rank movement and metric variance across the five cohorts; do not average away a failed long-tail cohort.

## Provider and source acceptance

Attempt OpenAlex, Crossref, Semantic Scholar, arXiv and Europe PMC at least once. Record called/request count, HTTP status, elapsed time, returned records, cache hit, rate-limit/retry state and sanitized error. Do not expose keys or contact e-mails. Use the application's secure egress transport; preflight-only success is not app-path acceptance. Crossref has no API key; arXiv and Europe PMC do not require one. OpenAlex key/contact and Semantic Scholar key are optional/required according to their current workflow gates; missing credentials must be recorded, not worked around.

## Judgement protocol

Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. Follow `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`: judges are blinded to system identity, no model judges its own output, and every result is labelled `LLM_JUDGED`. Relevance is 0/1/2. Causal support and contradiction are separate evidence labels, each with exact source locators. Access and licence are separate labels with source evidence. Unjudged records remain unjudged—not irrelevant. LLM-panel results are never merged with published-annotation metrics, and they cannot overrule identifier, licence, access, quote-locator or safety checks.

## Hard failures

Reject regardless of aggregate metrics: fabricated/mismatched DOI or PMID; quote absent from cited locator; association presented as causation; missed or invented material contradiction; paywall circumvention or restricted content leakage; unsupported licence/reuse claim; credential leakage; SSRF/private-network access; or treating a skipped provider as passed.

## Current implementation boundary

This pilot protocol does not make the four non-article facets live. The repository's current provider registry is scholarly-paper-oriented. Dataset, journal, patent/IP and primary-source live adapters remain separate implementation gaps. Their 25-case suites must be marked NOT RUN until source adapters and native evidence/access semantics exist. No synthetic test result may be reported as live acceptance.

## Run and reporting

The report must include: commit SHA, exact query strings, provider call ledger, run timestamps, retrieval parameters, dataset hashes, raw and deduplicated result counts, judgement coverage by evidence class, all metrics above with denominators, failure/skip reasons, and limitations. Keep secrets out of artifacts. Routine CI remains mocked/cached; run the live pilot only as a manually triggered milestone.

No merge, deployment, production activation, party branch change, repair enablement, paid subscription or new API purchase is authorized by this benchmark request.
