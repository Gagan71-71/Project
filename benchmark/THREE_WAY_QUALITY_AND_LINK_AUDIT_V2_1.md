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

### Existing human/title-screen labels

- **Scopus:** the supplied manual title-screening file contains 42 direct, 82 adjacent and 9 irrelevant records.
- **Consensus:** the earlier title/takeaway screen contains 49 direct and 1 adjacent record; 5 of the 50 supplied takeaways are blank. This is not full-text adjudication.
- **Engine:** no independent human labels were supplied for the 57-paper export; 14 of its 57 records have no abstract. We do not report precision, recall or nDCG for Engine because that would require a gold set.

### Original export order versus common-model reranking

| Dataset | Ranking | P@10 | P@20 | P@50 | Recall@50 within labelled pool | nDCG@50 |
|---|---|---:|---:|---:|---:|---:|
| Consensus | Original export | 100% | 100% | 98% | 100% | 0.9985 |
| Consensus | Common model rerank | 100% | 100% | 98% | 100% | 1.0000 |
| Scopus | Original export | 30% | 30% | 30% | 35.7% | 0.5529 |
| Scopus | Common model rerank | 100% | 100% | 82% | 97.6% | 0.9872 |

Scopus original-order nDCG@10 = 0.5190 and nDCG@20 = 0.5034. Consensus original-order nDCG@10 = 1.0000 and nDCG@20 = 1.0000.

These are **candidate-pool reranking diagnostics**. The common ranker reorders the same 133 Scopus or 50 Consensus records against labels already assigned to those pools. This is not an independent retrieval test, not a held-out test set, and not proof of superiority over either commercial product. In particular, Scopus titles only were available to the common ranker, while Consensus included key takeaways.

### Agreement of the strict screen with prior labels

| Dataset | Agreement |
|---|---:|
| Consensus | 92.0% |
| Scopus | 35.3% |

The lower Scopus agreement is largely a warning about sparse title-only metadata and the broad adjacent category in the supplied labels. It is not evidence that the human labels are wrong. The strict model is deliberately conservative and should be reviewed against a human-adjudicated sample before being treated as a classifier.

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
- Three-way common-ranker benchmark with P@K, Recall@K, nDCG, metadata coverage and duplicate counts.

## 5. Validation results

- Unit tests: **25 passed**.
- Stress test: **100 synthetic corpora × 100 papers = 10,000 records scored; 0 failures**.
- Python compilation: passed.
- Live scholarly API / per-record HTTP checks: **not executable in this environment due DNS/network restrictions**.
- The optional embedding, cross-encoder and LLM verifier are not part of this benchmark run. Their availability does not alter the strict screening metrics above.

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
