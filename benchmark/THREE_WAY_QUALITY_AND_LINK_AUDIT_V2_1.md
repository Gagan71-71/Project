# Sycophancy AI Research Engine v2.1 — Three-way quality and link audit

**Run date:** 2026-11-23  
**Version:** 2.1.0  
**Datasets:** Engine export (57), Consensus export (50), Scopus export (133)

## Executive summary

The v2.1 build adds strict relevance screening, title/version deduplication, DOI registry verification, and mandatory reachable-landing-page checks for newly fetched papers. The same strict screen and BM25-based ranker were applied to all three supplied exports.

| Dataset | Records | Mean common relevance score /100 | Model-labelled direct | Adjacent | Irrelevant | DOI present | URL present | Abstract/key takeaway present |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Engine v2.1 export | 57 | 65.54 | 54 (94.7%) | 0 | 3 | 56 | 57 | 43 abstracts |
| Consensus export | 50 | 60.89 | 46 (92.0%) | 2 | 2 | 0 | 0 | 45 key takeaways |
| Scopus export | 133 | 25.75 | 35 (26.3%) | 3 | 95 | 125 | 133 | 0 |

**Important:** The common relevance score is an explainable model score, not a probability and not a human-validated accuracy measure. Metadata richness differs materially: the Engine has abstracts, Consensus has short takeaways, and the supplied Scopus file has titles and bibliographic metadata only. Scores must therefore be interpreted with those limitations.

## 1. Relevance and ranking benchmark

### Label provenance and evaluation status

The supplied Consensus and Scopus labels came from prior title/takeaway or title-only screening; they were not independently blinded and adjudicated. The Engine export had no human labels. These source labels are retained for traceability only and are not a valid gold set. All P@K, Recall@K, nDCG and model-versus-legacy-label agreement values formerly shown in this section are withdrawn. No retrieval-quality, scientific-accuracy or expert-agreement claims are made.

The benchmark runner now emits relevance metrics only when an independent gold CSV and checksum-bound manifest pass structural checks for at least two independent annotators, blinding to platform/rank/model scores, completed adjudication, a versioned protocol and valid unique 0/1/2 labels. These checks do not authenticate human identities or prove that the process occurred. No qualifying dataset is present in this repository.

The direct/adjacent/irrelevant counts in the executive-summary table are outputs of the strict model screen, not human labels.

## 2. Duplicate audit

- **Engine:** 5 excess exact-title duplicates were found (10 rows across 5 duplicate groups). DOI-only deduplication did not catch these because the records carried different DOI identifiers. v2.1 now collapses normalized exact-title versions within a one-year publication window and preserves alternate DOI values.
- **Consensus:** no exact-title duplicates detected in the 50 supplied titles.
- **Scopus:** no exact-title duplicates or duplicate DOI values detected in the 133-record export.

See `engine_duplicate_title_groups.csv` for all five groups. These are title/version clusters, not a determination that each DOI is invalid.

## 3. DOI and URL audit

| Dataset | DOI supplied | URL supplied | HTTP checks completed in this build environment | Invalid links confirmed |
|---|---:|---:|---:|---:|
| Engine | 56 | 57 | 0 | 0 confirmed |
| Consensus | 0 | 0 | 0 | 0 confirmed |
| Scopus | 125 | 133 | 0 | 0 confirmed |

The Python execution environment could not resolve external DNS for Crossref or other scholarly APIs. Consequently, **190 supplied URLs remain untested by an HTTP request** and 50 Consensus titles have no DOI/URL in the export to validate. No link has been marked invalid merely because the network was unavailable. The exact per-record state is in `three_way_link_inventory.csv` and `three_way_link_validation.csv`.

A separate web-indexed spot check found publisher, proceedings, repository or bibliographic records for the following examples:
- Engine: SycEval (arXiv), Towards Understanding Sycophancy (Anthropic), Programmed to Please (Springer), AI Sycophancy and Decisions (CESifo), and the Bayesian-Latent Model (TechRxiv).
- Consensus: ELEPHANT (Microsoft Research and ICLR proceedings) and Programmed to Please (Springer).
- Scopus: Progressive Disambiguation (PubMed), Invisible Saboteurs (DBLP/ACM DOI record and preprint), and Towards Understanding Sycophancy (ICLR proceedings).

This spot check is not a full HTTP validation of every export URL. Some publisher sites block automated crawlers; crawler denial is not classified as an invalid DOI.

### v2.1 retrieval acceptance rule

A newly fetched record is retained only if:
1. Its DOI is confirmed in Crossref or DataCite, or its OpenAlex record ID resolves and the title matches.
2. The registered title is sufficiently similar to the candidate title.
3. A DOI/publisher landing URL returns a reachable HTTP response.

Rejected records and reasons are written to `verification_audit` in `run.json`. Network failures are reported as unverified/rejected, not silently treated as valid. This is a conservative rule and can exclude a legitimate paper if its publisher blocks automated requests.

## 4. New v2.1 improvements

- Strict direct / adjacent / irrelevant screen with visible evidence and confidence fields.
- BM25 retrieval score combined with strict relevance evidence.
- Normalized-title publication-version deduplication, with alternate DOI preservation.
- Crossref and DataCite DOI metadata verification.
- DOI title-match check to catch mismatched or fabricated DOI/title combinations.
- Landing-page HTTP reachability requirement before a newly fetched record is retained.
- Full verification audit and provider errors in the run JSON.
- Descriptive three-way common-ranker summary with metadata coverage and duplicate counts; relevance metrics require independently adjudicated gold labels.

## 5. Validation results

- Unit tests: **25 passed**.
- Stress test: **100 synthetic corpora × 100 papers = 10,000 records scored; 0 failures**.
- Python compilation: passed.
- Live scholarly API / per-record HTTP checks: **not executable in this environment due DNS/network restrictions**.
- The optional embedding, cross-encoder and LLM verifier are not part of this benchmark run. Their availability does not establish relevance accuracy; strict-screen outputs remain unvalidated model predictions.

## 6. Re-run live link validation on a network-enabled machine

From the project root:

```bash
python benchmark/three_way_benchmark.py \
  --engine /path/to/sycophancy_ai_results.csv \
  --consensus "/path/to/Sycophancy in Large Language Models - 22 Nov 2026.csv" \
  --scopus /path/to/Scopus_133_results_title_screened.csv \
  --verify-links
```

The script writes `three_way_link_validation.csv` with registry status, title match, DOI resolver status, provided-link status, HTTP code and final URL. Only statuses returned by an actual request are called reachable or unreachable.

## 7. Recommended next validation gate

Create a blinded, human-adjudicated gold set of at least 100 papers stratified across direct, adjacent and irrelevant categories, including ambiguous AI ethics, social sycophancy, robotics and human-behavior papers. Use it to estimate precision, recall, false-positive rate, false-negative rate, macro-F1 and inter-rater agreement. Keep this set separate from all ranking/rule tuning.
