# Independent Research Workspace — Product and Research Gap Assessment

**Assessment date:** 24 November 2026  
**Basis:** Current packaged source, its build notes, validation reports, benchmark artifacts and external product documentation. This is an engineering/product assessment, not proof of market superiority.

## Executive assessment

The strongest product thesis is an auditable research workflow that links retrieval, evidence interpretation, citation integrity, iterative discovery and persistent research paths. The differentiator is the proposed combination and traceability across stages—not a claim that any individual capability is unprecedented.

The current build is a research prototype. Its retrieval and ranking stack, PRI recommendations and IASR evidence/question alignment have substantial implementation. However, several components remain heuristic or dependent on external services, and live comparative retrieval quality has not been established with a blinded common benchmark.

## What is present in the current source

| Capability | Implementation evidence | Maturity / boundary |
|---|---|---|
| Multi-provider scholarly retrieval | Provider adapters and engine modules | Implemented; live provider uptime, rate limits and coverage vary |
| Hybrid lexical ranking | BM25-style corpus scoring, phrase/title boosts and domain evidence | Implemented; lexical relevance remains a fallback and semantic lift needs measured proof |
| Optional semantic/cross-encoder ranking | Optional model loading and capability flags in engine docs | Optional; not assumed active in every run |
| Strict relevance screening | Direct / adjacent / irrelevant classification | Implemented; topic-specific rules need broad validation (blinded LLM panel, `LLM_JUDGED`) |
| Citation expansion | OpenAlex references and citing works | Implemented; citation expansion is a discovery signal, not proof of relevance |
| Integrity/provenance | DOI metadata verification, duplicate handling, audit ledger | Implemented; registry coverage is not exhaustive |
| PRI | Corpus-profile-based direction recommendations and branch searches | Implemented as deterministic heuristic; not validated autonomous literature synthesis |
| IASR | Evidence/passage extraction, standardized questions and concept alignment | Implemented as extractive/lexical workflow; semantic validity and human agreement not established |
| Saved Papers + Research Map | Persistent saved-paper library, nested nodes, PRI import, history and exports | Implemented in package; verify full UI flow on local runtime |
| Citation-context extraction | Supporting/contrasting/mentioning candidate language from supplied full text | Heuristic candidates, not a validated Scite-equivalent classifier |
| Claim–evidence adjudication | Strict evidence-ID contract and optional LLM adapter | Safe abstention without model; model-backed accuracy not independently validated |
| Retraction/correction signals | Crossref/OpenAlex DOI metadata lookup | Partial coverage; not exhaustive retraction surveillance |
| Full-text processing | Local PDF text extraction and passage retrieval | Depends on lawful local text/PDF access; OCR for scans not bundled |
| Autonomous QA | Regression, focused tests, compilation, synthetic format/metadata checks | Offline QA; does not prove research quality or live connectivity |

## Strongest differentiators to develop

1. **PRI as iterative, user-steerable research exploration.** Users can save a paper, branch into a question, create nested branches, return to an earlier branch and continue. The map preserves exploration history rather than flattening every search into a new query. This is a compelling workflow differentiator if branch lineage, rationale and evidence provenance remain intact.
2. **IASR as an evidence-to-question bridge.** Converting extracted research segments into standardized questions and aligning them to the research intent creates a useful intermediate representation between raw retrieval and a user's research question. It needs a validated rubric and independent labels.
3. **Integrity as a first-class retrieval stage.** Separating topical relevance from DOI/metadata authenticity, endpoint reachability and access state is a sound architecture. Keep these dimensions distinct; a valid DOI does not mean the paper supports a claim.
4. **One provenance chain across discovery and interpretation.** If each recommendation, question, evidence passage and claim retains source IDs and branch ancestry, this can create a useful audit trail across the whole research journey.
5. **Research-path memory.** Persistent maps let a researcher revisit how an idea developed, not merely which papers were saved. This becomes more valuable when exports, comparisons and collaborative review are reliable.

None of these should be called revolutionary or unique until a feature-by-feature competitor audit and user study show a meaningful difference in workflow or outcomes.

## Where established tools are ahead

| Competitor | Publicly documented strength | Our current gap |
|---|---|---|
| Elicit | Research agent, semantic/keyword search, systematic review workflows, screening, structured extraction with source quotes, PRISMA-oriented process, large paper corpus | We lack a comparably mature reproducible systematic-review pipeline, large-scale screening controls, robust table/figure extraction, and validated sentence-level evidence extraction at scale. [Elicit](https://elicit.com/solutions/systematic-review) |
| Consensus | Hybrid semantic + BM25 search, multi-step research agent, citation chaining, quality signals, analysis of methods/results, library, citation graph and retraction exclusion from AI analyses | Our PRI/map concept is promising, but we do not yet match demonstrated scale, citation chasing, high-precision reranking, paper-level synthesis or retraction exclusion guarantees. [Consensus](https://help.consensus.app/en/articles/9922673-how-consensus-works) |
| Scite | Large Smart Citation corpus and a trained classifier that labels citing statements as supporting, contrasting or mentioning | Our current citation-context labels are heuristic candidates from supplied text; Scite has a much more mature corpus and trained classification system. [Scite](https://scite.ai/features) |
| Semantic Scholar | Large scholarly index, paper/author graph and established discovery infrastructure | Our provider aggregation does not equal a proprietary, normalized scholarly index or equivalent citation graph coverage. |

## Claims we can responsibly make today

- The system implements multi-provider research retrieval with transparent lexical/domain ranking and optional semantic components.
- It has a deterministic PRI recommendation layer that can launch independent research branches.
- It has an IASR workflow for extractive evidence/question alignment.
- It has DOI/metadata integrity checks, conservative endpoint validation and persistent research mapping.
- It has an offline test suite and synthetic stress tests.

## Claims we must not make yet

- “Better than Consensus/Elicit/Scite” or “more accurate than Google Scholar”.
- “Finds all relevant papers” or “proves a research gap”.
- “Citation-context intelligence is equivalent to Scite”.
- “All citations are authentic” or “all retractions are detected”.
- “Claim–evidence verdicts are scientifically reliable” without human-calibrated validation.
- “Autonomous systematic review” or “PRISMA compliant” without protocol-level reproducibility, documented screening decisions and audit trails.

## Critical research and engineering gaps, prioritized

### P0 — Establish whether retrieval is genuinely competitive
- Build a 100-topic benchmark spanning STEM, medicine, social science, business, humanities and interdisciplinary topics.
- Freeze query text, search date, provider configuration, iteration budget and top-k for every system.
- Compare our engine, Consensus, Elicit, Semantic Scholar and Scopus where licensed exports permit; do not automate restricted services against their terms.
- Blind titles/abstracts and obtain two independent human relevance labels (0 irrelevant, 1 adjacent, 2 direct), then adjudicate disagreements.
- Report candidate exposure, screening yield and final reranking separately. Include P@5/10/20/50, nDCG@k, MRR, pool-relative recall, unique relevant yield, duplicate rate and metadata integrity.

### P0 — Validate IASR and PRI
- PRI: evaluate whether recommendations produce useful, non-redundant, evidence-grounded directions; measure expert usefulness, novelty, traceability and branch yield.
- IASR: measure evidence-segment extraction precision/recall, question fidelity, intent alignment and human agreement; test negation, causal direction, population, outcome and method mismatches.
- Include adversarial paraphrases, ambiguous queries and cross-disciplinary terminology.

### P1 — Make evidence analysis defensible
- Claim-level evidence records with exact passage, page/section, source version, quote offsets and evidence ID.
- Multi-evidence adjudication with supported / partial / contradicted / unsupported / insufficient outcomes and calibrated abstention.
- Separate citation-context rhetoric from claim support; one citing sentence can mention a paper without supporting the cited claim.
- Add human review and adjudication logs for high-impact outputs.

### P1 — Strengthen integrity and access
- Reconcile conflicting registry metadata rather than trusting only the first registry hit.
- Add publisher correction/retraction feeds and Crossref/OpenAlex status reconciliation; clearly report coverage.
- Test DOI landing destination identity, redirects, soft-404 pages, login walls, raw JSON and browser rendering.
- Record legal access/licence state separately from URL reachability.

### P2 — Operational maturity
- Provider quotas, retries with backoff, caching, circuit breakers and run-level provenance.
- Versioned datasets, immutable benchmark manifests, reproducible environment and artifact checksums.
- Background job queue, cancellation, progress, resumability and run history.
- Human approval before source changes, release or deployment.

## Recommended acceptance gates

1. No “competitive” claim until a blinded common-pool benchmark is complete and confidence intervals are reported.
2. No PRI quality claim until blinded LLM-panel ratings (`LLM_JUDGED`) establish usefulness and non-redundancy across multiple disciplines.
3. No IASR semantic-accuracy claim until it beats lexical baselines on paraphrase and adversarial tests with published or blinded LLM-panel labels, reported separately.
4. No claim-support reliability claim until evidence spans are adjudicated (published annotations or blinded LLM panel, reported separately) and model calibration/abstention are measured.
5. No “retraction-safe” claim until coverage is measured against a known retraction/correction test set.
6. No production-ready label until browser, live provider, security, persistence/recovery and end-to-end workflow tests pass.

## External product references reviewed

- Elicit systematic review workflow: https://elicit.com/solutions/systematic-review
- Consensus search methodology: https://help.consensus.app/en/articles/9922673-how-consensus-works
- Scite features and Smart Citations: https://scite.ai/features

Competitor feature descriptions are vendor-published claims. This assessment compares documented workflows, not independently measured accuracy.
