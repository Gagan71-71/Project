# Neuro-Symbolic Scientific Evidence Intelligence Engine

Status: architecture baseline for isolated implementation branch  
Branch: `feature/neurosymbolic-evidence-engine`  
Decision status: architecture selected; model winners remain benchmark-gated. No model is declared scientifically superior before held-out evaluation.

## 1. Objective

Build one integrated pipeline for scientific discovery, claim validation, causal adjudication, contradiction detection, and evidence synthesis. It must preserve source provenance and abstain when evidence is insufficient.

Core distinction:

- Retrieval relevance is not claim support.
- Passage-level entailment is not causal identification.
- Different study results are not necessarily contradictions.
- A missing passage is not evidence that a result does not exist.
- Model confidence is not a substitute for source verification or methodological appraisal.

## 2. Target architecture

```text
Research question
  |
  v
Question compiler and scope specification
  |-- question decomposition
  |-- population / exposure / intervention / comparator / outcome / time
  |-- study-design and evidence requirements
  |
  v
Multi-channel scholarly retrieval
  |-- BM25 lexical retrieval
  |-- dense embedding retrieval
  |-- provider / DOI / citation expansion
  |-- deduplication and provenance capture
  |
  v
Candidate paper and passage pool
  |
  v
Question-aware passage extraction
  |-- document structure and passage segmentation
  |-- passage-to-question mapping
  |-- claim / population / outcome / design extraction
  |-- exact quote and locator capture
  |
  v
Passage reranking (relevance only)
  |
  +----------------------+-----------------------+
  |                      |                       |
  v                      v                       v
Scientific NLI      Causal design and       Study metadata /
support relation    proposition analysis    methods appraisal
  |                      |                       |
  +----------------------+-----------------------+
                         |
                         v
             Contextual adjudicator (LLM)
                         |
                         v
             Deterministic evidence gatekeeper
             |-- exact quote and locator check
             |-- source / DOI / hash validation
             |-- schema and scope validation
             |-- study and cohort identity checks
             |-- causal overclaim veto
                         |
                         v
             Cross-study comparison engine
             |-- comparable estimands?
             |-- heterogeneity vs contradiction
             |-- cohort overlap / duplicate reports
             |-- direction, magnitude, uncertainty
                         |
                         v
             Evidence synthesis and coverage monitor
             |-- supported / partially supported
             |-- contradicted / mixed
             |-- insufficient evidence
             |-- not searched / not found / not assessed
                         |
                         v
             Auditable research workspace and exports
```

## 3. Component contracts

### 3.1 Question compiler

Produce a versioned `ResearchQuestionSpec` with:
- original question and normalized question;
- answerable subquestions;
- target population and setting;
- exposure/intervention and comparator;
- outcome(s), timeframe, and estimand where applicable;
- accepted study designs and evidence requirements;
- inclusion/exclusion criteria;
- causal intent: `causal`, `associational`, `descriptive`, `exploratory`, or `theoretical`.

Do not force causal framing on non-causal questions.

### 3.2 Retrieval

Run lexical, dense, and citation/provider retrieval in parallel. Fuse rankings using a transparent rank-fusion method (initially reciprocal-rank fusion). Keep retrieval channel, query, provider, timestamp, DOI, title, and raw provider identifiers.

Passage and paper relevance must be reported separately. Similarity scores are not probabilities and must not be called support scores.

### 3.3 Question-aware passage extraction

Extract structured evidence units from abstracts and full text, preserving access level. Every evidence unit must contain:
- stable evidence ID and paper ID;
- exact quotation;
- page/section/paragraph or other available locator;
- source hash and source field;
- access level: `METADATA_ONLY`, `ABSTRACT_ONLY`, or `FULL_TEXT`;
- proposition and the question/subquestion it addresses;
- population, exposure/intervention, comparator, outcome, timeframe;
- study design and reported result, when explicitly available;
- extraction model/version and validation status.

The question generated for a passage is an indexing aid, not an evidence label or ground-truth answer.

### 3.4 Claim and evidence relation

Use the closed relation set:
- `SUPPORTS`
- `CONTRADICTS`
- `NEUTRAL`
- `INSUFFICIENT`

Return the relation for a specific proposition and evidence unit, plus exact quote, scope alignment, negation, hedge, direction, and reason codes. Do not infer support from topical similarity.

### 3.5 Causal adjudication

Classify the evidence type without upgrading it:
- randomized/interventional evidence;
- quasi-experimental or natural-experiment evidence;
- observational causal estimate;
- observational association;
- mechanistic evidence;
- hypothesis/speculation;
- unclear/insufficient.

Assess causal direction, exposure/intervention, comparator, outcome, temporality, confounding, reverse causality, mediation, selection, measurement, uncertainty, and design limitations. A causal claim is not accepted merely because the authors use causal language.

### 3.6 Deterministic evidence gatekeeper

The gatekeeper is authoritative for provenance and structural validity. LLMs cannot override it.

Reject or quarantine records with:
- quotation mismatch;
- missing or invalid evidence/paper ID;
- source/DOI mismatch;
- unsupported locator;
- invalid schema;
- scope mismatch that changes the proposition;
- unverified source hash;
- unsupported causal upgrade;
- duplicated study/cohort counted as independent.

A valid quote establishes traceability, not scientific truth.

### 3.7 Cross-study adjudication

Compare population, intervention/exposure, comparator, outcome, timeframe, design, measurement, estimand, and cohort identity. Classify:
- comparable and directionally consistent;
- comparable and genuinely conflicting;
- heterogeneous but not contradictory;
- not comparable;
- possible duplicate/cohort overlap;
- insufficient information.

Do not infer independent cohorts when identity is unknown.

### 3.8 Coverage state

Use explicit states:
- `NOT_SEARCHED`: the category was not queried or evaluated;
- `NOT_FOUND`: search was run but no candidate was found;
- `NOT_ASSESSED`: candidate exists but adjudication is incomplete;
- `ASSESSED_FOUND`: evidence was found and evaluated;
- `ASSESSED_NONE`: evaluated candidates did not establish the evidence type.

Track direct causal evidence, associations, mechanisms, null findings, contradictions, reverse causality, confounding, and evidence gaps separately.

## 4. Free/open model strategy

All model weights must have a license and redistribution/use status recorded before inclusion. Models are replaceable through adapters; do not hard-code one model into scientific logic.

### Initial candidate matrix

| Role | Candidate baseline | Alternatives to benchmark | Use |
|---|---|---|---|
| Dense retrieval | Existing `all-MiniLM-L6-v2` | `nomic-embed-text-v1.5`, `BAAI/bge-m3` | Candidate recall |
| Lexical retrieval | BM25 implementation | Existing lexical path / rank fusion | Exact terms and rare terminology |
| Reranking | Existing `cross-encoder/ms-marco-MiniLM-L-6-v2` | `BAAI/bge-reranker-v2-m3` | Passage relevance only |
| Scientific NLI | `cross-encoder/nli-deberta-v3-base` | SciFact-trained NLI baseline and biomedical NLI candidates after license/availability review | Support / contradiction / neutral candidate |
| Contextual adjudication | Local `qwen3:4b` via Ollama | `qwen3:8b` or other locally runnable open-weight instruct model | Structured context-sensitive reasoning |
| Extraction | Same local instruct model behind strict JSON schema | A larger local model if hardware permits | Passage and claim extraction |

This is a candidate matrix, not a claim that one checkpoint is the best scientific model. Benchmark the existing repository models against alternatives on the same locked datasets. Keep the current MiniLM stack as the reproducible baseline. Prefer the smallest model that meets quality and safety thresholds on held-out data.

### Runtime policy

- Default to local inference through the existing OpenAI-compatible/Ollama adapter.
- No paid API is required for the core pipeline.
- Use deterministic Python validators for IDs, quotes, source hashes, scope fields, and policy checks.
- Run NLI and contextual adjudication in parallel where possible; adjudicator receives only evidence-bound inputs.
- Record model name, immutable model revision/digest, quantization, prompt version, decoding settings, and hardware/runtime.
- If a model is unavailable, return an explicit degraded/abstain status; never silently substitute a different model or score.

## 5. Skewed-data integration

Use the user's skewed causal dataset in two distinct tracks:

1. Natural-distribution track: preserve the original prevalence and report real-corpus performance.
2. Stress-test track: intentionally probe minority causal directions, rare designs, underrepresented populations, null findings, contradictory evidence, lexical mismatch, and class imbalance.

Do not duplicate minority cases and report the resulting balanced set as natural-corpus performance. Report per-class precision/recall/F1, macro metrics, calibration, and worst-slice performance. Track retrieval recall separately from adjudication accuracy.

## 6. Benchmark and acceptance gates

### Evaluation tracks

- Published labels: benchmark datasets with independently published labels.
- Constructed gold set: expert-authored/adjudicated cases with documented rationales.
- Synthetic adversarial set: stress tests, clearly labelled synthetic.
- LLM-judged set: supplementary only; never merge into published-label metrics.

Split by DOI/paper and, where possible, by cohort to prevent leakage. Lock test data before tuning.

### Metrics

- Retrieval: Recall@10/20, Precision@5/10, nDCG@10, duplicate precision/recall.
- Claim validation: support/contradiction/neutral/insufficient macro-F1 and per-class metrics.
- Causal: direction accuracy, causal-overclaim rate, design classification, confounding/reverse-causality detection.
- Synthesis: contradiction-vs-heterogeneity accuracy, cohort-overlap detection, scope alignment.
- Integrity: exact quote/locator validity, DOI/source match, provenance completeness.
- Calibration: Brier score/ECE where valid labels and probability outputs exist.
- Abstention: selective risk and coverage; accuracy must be reported alongside abstention rate.

### Safety gates before promotion

- Zero fabricated citations, quotations, or source identifiers in the locked safety set.
- Zero unsupported causal upgrades in the adversarial causal safety slice.
- At least 95% valid quote/locator attribution.
- At least 90% causal direction accuracy on decided cases.
- At least 85% contradiction-versus-heterogeneity accuracy.
- No critical regression against the existing baseline.
- Report confidence intervals and per-slice results; thresholds are promotion gates, not expected or achieved results.

No model/architecture winner is declared until the same locked evaluation is run across all candidates.

## 7. Implementation sequence

1. **M0 — Contracts and baseline:** freeze schemas, fixtures, current pipeline behavior, and reproducible baseline metrics.
2. **M1 — Retrieval:** add/verify BM25+dense fusion, passage reranking, and query/paper/passage provenance.
3. **M2 — Evidence extraction:** implement evidence-unit contract, question-aware extraction, exact quote and locator validation.
4. **M3 — Claim/NLI validation:** add relation classifier adapter, structured adjudication, deterministic validation and abstention.
5. **M4 — Causal adjudication:** add design-aware causal typing, direction/scope checks, causal-overclaim vetoes.
6. **M5 — Cross-study synthesis:** integrate estimand comparability, contradiction/heterogeneity, and cohort overlap.
7. **M6 — Skew and benchmark suite:** add natural-distribution and stress-test tracks, DOI-held-out evaluation, and model comparisons.
8. **M7 — Workspace integration:** surface evidence maps, coverage states, uncertainty, review decisions, and exports.

Every milestone requires unit, contract, integration, regression, and adversarial tests. Do not merge or deploy until acceptance gates pass and explicit approval is given.

## 8. Required non-goals

- No single opaque score that conflates relevance, support, causality, and study quality.
- No majority-vote consensus as a substitute for evidence.
- No causal inference from wording alone.
- No automatic contradiction label from opposite signs without scope/estimand comparability.
- No fabricated methods, effect sizes, confidence intervals, or limitations.
- No model-generated quotation or locator accepted without source verification.
- No benchmark claim based only on synthetic or LLM-generated labels.
