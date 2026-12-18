# Validation 1.8 — Autonomous Validation Edition

**Build date:** 2026-11-25  
**Basis:** Validation 1.7 source archive  
**Release status:** Autonomous offline validation passed; external/production sign-off remains limited.

## 1. What was built

- Deterministic offline validation runner using production `score_papers`, `bm25_scores`, `safe_external_url`, and `summarize_paper_licence` functions.
- 500 controlled research queries and 10,000 generated documents.
- Three-way local retrieval ablation: engine hybrid ranker, BM25-only, and lexical-overlap baseline.
- 10,000 reserved-domain HTTPS URL policy cases and 1,000 malicious/invalid URL cases.
- 1,000 licence policy cases spanning CC BY, CC BY-NC, CC BY-ND, all-rights-reserved, unknown and conflicting declarations.
- 500 prompt-injection strings checked as serialized data, never executed.
- Machine-readable result files and updated Ralph-loop handoff.

## 2. Executed results

| Check | Result | Evidence boundary |
|---|---:|---|
| Full pytest suite | **295 passed** | Source regression + new autonomous tests |
| Validation 1.8 test additions | **4 passed** | New 500-query, URL, licence and injection test groups |
| Python compileall | **PASS** | `src`, `app.py`, `validation_1_7`, `validation_1_8` |
| Controlled retrieval benchmark | **500 queries / 10,000 documents** | Synthetic relevance labels |
| Hybrid engine P@10 / Recall@10 / nDCG@10 / MRR | **0.20 / 1.00 / 1.00 / 1.00** | Synthetic corpus only |
| BM25 P@10 / Recall@10 / nDCG@10 / MRR | **0.20 / 1.00 / 1.00 / 1.00** | Synthetic corpus only |
| Keyword baseline P@10 / Recall@10 / nDCG@10 / MRR | **0.20 / 1.00 / 1.00 / 1.00** | Synthetic corpus only |
| URL safety | **10,000/10,000 valid accepted; 1,000/1,000 unsafe rejected** | Offline parsing; zero network requests |
| Licence policy | **1,000/1,000 passed** | Repeated offline fixtures, not publisher evidence |
| Injection serialization | **500/500 preserved as data** | Does not prove LLM resistance |

The three retrieval baselines tied on this deliberately controlled and highly separable dataset. This is a useful pipeline sanity check, not evidence that the engine outperforms BM25 or keyword search.

## 3. Full autonomous run status

- Autonomous runner overall: **PASS**
- Runtime: **5.29 seconds**
- Individual checks: retrieval_ablation_500_queries.json: PASS, url_safety_10000.json: PASS, licence_policy_1000.json: PASS, prompt_injection_500.json: PASS

## 4. What remains unverified

Validation 1.8 removes the need for external participants for the offline test programme. It cannot replace external evidence:

1. Human-adjudicated relevance: the existing 131-record pool remains unreviewed. Synthetic labels are not a gold standard.

   > Superseded for the current programme (2026-12-17): human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

2. Live DOI and publisher checks: network access was unavailable in the Validation 1.7 execution environment.
3. External OpenAI/Anthropic/Gemini comparison: no provider credentials/model endpoints were configured. Local ranking ablation is not an LLM provider comparison.
4. Interactive browser testing: Streamlit and browser binaries were unavailable in the execution environment.
5. Live 10,000-URL throughput: the available real corpus contains only 235 unique URLs. The 10,000 URL suite is a local parsing/policy test, not a live throughput test.
6. DNS rebinding: the Validation 1.7 security review identified the need for connection-pinned DNS or controlled egress. This remains open.
7. Publisher rights: licence parsing is not legal clearance, and third-party material still needs rights review.

## 5. Release decision

**Autonomous offline software validation: PASS.**  
**Human gold-standard retrieval quality: NOT ESTABLISHED.**  
**Live citation authenticity and publisher licence evidence: NOT ESTABLISHED.**  
**External AI-provider comparison: NOT RUN.**  
**Full interactive browser compatibility: NOT ESTABLISHED.**  
**Production security sign-off: NOT APPROVED.**

Validation 1.8 is an autonomous, reproducible test release. It is not labelled gold-standard or production-approved.
