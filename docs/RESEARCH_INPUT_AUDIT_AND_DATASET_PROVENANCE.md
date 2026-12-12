# Research input audit and dataset provenance integration

**Integration branch:** `feature/evidence-integrity-appraisal-v1-2026-12-11`  
**Audit date:** 2026-12-12  
**Scope:** Evidence Integrity research archive, reference pipeline, causal-engine dossier and dataset-level lineage.

## 1. Source assets located

The following files were found in the user's ChatGPT Library and inspected. Their original authoring platform is not established by the available file metadata; they are not labelled "Gemini-authored" in this audit without independent origin evidence.

| Asset | Inspected content | SHA-256 / status |
|---|---|---|
| `evidence_integrity_complete_report.pdf` | Evidence Integrity failure modes, 100-row synthetic benchmark claims, proposed weighting formula, paywall triage, attribution gate, map-reduce and multimodal routing | `1d026177003dae5a1f580d37650dab4889304872dbd13836a28ad80e1f850b28` |
| `evidence_integrity_pipeline.py` | Python reference implementation for scoring, Crossref/OpenAlex metadata, GBDT attribution, map-reduce cards, modality routing and synthetic tests | `52bbd1928be7af89f58da40bd505d0b2b1cfdbeb9ae2d8d6b8d4d626c74e7f95` |
| `evidence_integrity_conversation_export.md` | Conversation and benchmark archive describing requested capabilities and claimed iterations | Library source inspected; no raw-byte hash recorded |
| `causal_relationship.pdf` | V6 causal GraphRAG dossier and claimed 700-test history | Text inspected; raw bytes unavailable for hashing |
| `causal relationship-v2.pdf` | V7 dossier, MOAT-01–12, persistence, PDF/OCR, LLM guard and estimator claims | Text inspected; raw bytes unavailable for hashing |
| `hybrid_causal_engine_v7.py` | Standalone V7 reference source | Text snippets inspected; raw bytes unavailable for hashing |

These are research inputs, not verified software releases. Test counts and accuracy values stated inside the documents are historical claims from those documents; they are not accepted as Formidable CI evidence or independent scientific validation.

## 2. Audit findings and disposition

### Evidence Integrity reference implementation

The reference pipeline is not imported wholesale. Specific issues found in the inspected source:

1. **Circular synthetic target:** the synthetic `true_quality` target is constructed from substantially the same design-tier, sample-size, FWCI, p-value and retraction inputs used by `evidence_weight`. A high rank correlation therefore measures agreement with its own constructed formula, not agreement with expert scientific appraisal. The repository review independently recorded Spearman 0.9964378851 for the supplied 100-row target/weight comparison. This is not a scientific validity result.
2. **H-index:** generated in the synthetic data but not used in the proposed scoring formula. It remains author-career context, not study-level internal validity.
3. **FWCI and sample size:** bibliometric attention and sample-size context must remain separate from risk-of-bias/appraisal judgements. They must not be universal quality multipliers.
4. **P-value threshold:** a single p-value in a narrow interval around .05 cannot diagnose p-hacking. The current repository profile treats proximity as a cautious review flag, not a quality penalty.
5. **Paywall metadata:** the reference implementation assigns the first author to a field named `owner`, defaults license to "All Rights Reserved", and changes that field to an OA availability string when a mirror is found. Author, publisher/rights-holder, license and OA availability are different concepts and must be represented separately. Missing data must remain unknown, not be fabricated.
6. **Retrieval and API controls:** the inspected reference code has no coordinated global request limiter across Crossref/OpenAlex calls and uses a generic default mailto identity. Provider-specific terms, rate limits, source timestamps and retrieval outcomes need explicit recording.
7. **Attribution classifier:** the synthetic label is derived directly from generated lexical/entity/secondary-citation features. Perfect held-out metrics on that synthetic construction would not establish real-world primary-source attribution accuracy.
8. **Map-reduce synthesis:** the shown method creates per-document cards; it does not implement or validate a semantic reducer. It cannot substantiate the reported end-to-end synthesis accuracy.
9. **Multimodal routing:** the classifier routes numeric labels to handler names, but the shown code does not execute or validate those specialist extractors end-to-end. Routing accuracy is not extraction accuracy.

### Causal V7 reference dossier

The V7 dossier and source are retained as research references, not adopted as a production causal engine. The visible source includes a default embedding implementation based on Python's built-in `hash()`, which is process-randomized and unsuitable as a reproducible persisted embedding basis without a stable hash strategy. It also contains heuristic magnitude/polarity rules and simplified estimator routines. These require independent mathematical and domain validation before any component is promoted into the existing causal pipeline.

### Existing Formidable implementation retained

The current branch already contains stronger deterministic controls that remain the integration foundation:

- DOI-bound uploaded-PDF claim provenance, exact quote, source hash, page, section and character offsets.
- Multi-hop evidence attribution requiring connected claims, reviewed evidence and exact source spans.
- Structured semantic synthesis consistency checks with explicit reviewer-annotation requirements.
- Non-scalar Evidence Integrity profiles that preserve sample-size, effect precision, bibliometric context and domain-level appraisal separately.
- Reproducibility manifests, DOI-held-out splits, reviewer adjudication and scientific-acceptance gates.

These controls validate supplied source/annotation consistency. They do not prove semantic truth, external reviewer identity, licensing, or scientific accuracy.

## 3. Dataset-level provenance implementation added

New module: `src/sycophancy_search/dataset_provenance.py`

New tests: `tests/test_dataset_provenance.py`

The module adds a deterministic manifest and verifier for:

- Original source URI, provider, retrieval method and timezone-aware retrieval timestamp.
- Original filename, media type, byte size, SHA-256, access scope and explicit license-status field.
- Ordered transformation events with input/output hashes, code revision, parameter hash and record counts.
- Per-record source IDs, source locators, source-record hashes, transformed-record hashes and transformation-event references.
- Final dataset hash and content-addressed manifest hash.
- Secret-like metadata key removal and rejection of credential-bearing source URLs.
- Fail-closed validation for disconnected lineage, duplicate IDs, malformed hashes, invalid timestamps, missing source references and unreconciled record counts.

The manifest records supplied assertions. It cannot prove that a source is authentic, that the recorded license is legally correct, or that an operator disclosed every transformation. Source authenticity and licensing remain separate review tasks.

## 4. Integration boundaries

- Do not replace the existing scientific-assurance, DOI provenance, evidence-chain or causal Gatekeeper paths.
- Do not import the legacy universal evidence-weight formula.
- Do not treat synthetic benchmarks as expert labels.
- Do not claim a dataset is "verified" solely because its manifest hash matches.
- Do not silently infer missing licenses, owners, authors, retrieval dates, source versions or excluded-row reasons.
- Do not scrape or retrieve paywalled full text without lawful access and provider-specific authorization.
- Do not change the successful Tailscale/Squid/ACL/OIDC infrastructure baseline.

## 5. Validation state

The cumulative PR #57 exact-head CI at `b5adfcbbc8998b9a8e1c02c0ea1b54753c4ec858` passed its then-current matrix (run `48882224696`). That run predates this dataset-provenance addition.

The new module and tests have been committed to the PR #57 branch. A fresh exact-head CI run is required. No test pass is claimed for these new files until that run completes and its logs are inspected.

## 6. Next research gates

1. Run the new dataset-provenance tests and full regression on the updated exact head.
2. Add dataset manifest creation/verification to the appropriate dataset import/export workflow; do not create a disconnected demo-only path.
3. Trace row-level exclusions and transformations in the actual corpus/retrieval pipeline.
4. Record immutable retrieval snapshots for OpenAlex, Crossref and Semantic Scholar with provider, query, timestamp, response hash, paging and rate-limit outcomes.
5. Establish controlled, DOI-held-out, expert-labelled evaluations for appraisal, primary-source attribution and semantic synthesis.
6. Evaluate PDF tables, charts, OCR and multi-column extraction against independently labelled source regions, including rotated/low-DPI/scanned cases.
7. Validate any V7 causal-engine component independently before considering selective adoption.

**Release boundary:** implementation work is underway; dataset provenance is not yet complete or scientifically accepted.
