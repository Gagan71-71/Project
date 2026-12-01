# Consensus CSV + RIS ingestion — v2.1.1 benchmark addendum

**Source files inspected**
- `Quick summary - 22 Nov 2026.csv`
- `Quick summary - 22 Nov 2026.ris`

## 1. What the new exports add

The CSV contains 50 records and five fields: Paper, Key takeaway, Year, Journal, Authors.
The RIS contains 50 matching records and provides DOI (`DO`) and Consensus paper-page URL (`UR`) for every record, plus RIS type, date, volume and page fields where supplied.

| Field | CSV | RIS | Combined |
|---|---:|---:|---:|
| Records | 50 | 50 | 50 matched |
| Title match | — | — | 50/50 |
| DOI populated | 0 | 50 | 50 |
| Consensus URL populated | 0 | 50 | 50 |
| Unique DOI strings | — | 50 | 50 |
| Unique URLs | — | 50 | 50 |
| Key takeaways populated | 45 | — | 45 |
| Authors populated | 50 | 50 | 50 |

The enriched CSV joins the RIS fields onto the original CSV using normalized exact titles. No unmatched records were silently dropped.

## 2. Updated three-way benchmark

The same strict relevance scorer was rerun with the enriched Consensus records.

| Dataset | Records | Mean common relevance score | Model direct | Model adjacent | Model irrelevant | DOI present | URL present |
|---|---:|---:|---:|---:|---:|---:|---:|
| Engine v2.1 export | 57 | 65.54 | 54 | 0 | 3 | 56 | 57 |
| Consensus enriched export | 50 | 61.73 | 46 | 2 | 2 | 50 | 50 |
| Scopus export | 133 | 25.75 | 35 | 3 | 95 | 125 | 133 |

The Consensus mean score increased from the previous metadata-poor run (60.89) to 61.73 because the enriched metadata is now present in the benchmark record. The score is still generated from title + key takeaway, not DOI or author names; DOI enrichment primarily improves identity and link verification rather than topical relevance.

The prior Consensus and Scopus screening labels were not independently blinded and adjudicated. Historical P@K/Recall@K/nDCG values previously derived from those labels are withdrawn and must not be cited. The labels remain only as legacy provenance; no ranking-quality or expert-agreement metric is reported. The benchmark runner now requires an independent gold CSV and checksum-bound manifest before emitting relevance metrics. No qualifying gold set is present in this repository.

## 3. DOI and URL quality audit

All 50 Consensus RIS DOI fields and all 50 Consensus URL fields are populated and unique. This is a metadata-presence result, **not** an HTTP reachability result. The 50 URLs are Consensus paper pages, not publisher landing pages. DOI resolver checks and publisher-page reachability still need a network-enabled run.

A record-level audit identified one internal identifier conflict:

- **ELEPHANT: Measuring and understanding social sycophancy in LLMs**
- RIS DOI: `10.48550/arxiv.2505.13995`
- RIS volume field: `abs/2510.01395`

The DOI/arXiv identifier `2505.13995` matches the paper title and authors on the arXiv record. The paper also has an official ICLR 2026 proceedings record. The RIS `VL` field's `2510.01395` is inconsistent and should not overwrite the DOI. This is an RIS metadata-field conflict, not evidence that the DOI is fake. Sources: Microsoft Research and official ICLR proceedings; arXiv DOI record. See web citations in the conversation: `turn534860search0`, `turn534860search1`, `turn534860search4`.

## 4. Link validation status

| Dataset | DOI values | URLs | Actual HTTP checks completed in this build |
|---|---:|---:|---:|
| Engine | 56 | 57 | 0 |
| Consensus enriched | 50 | 50 | 0 |
| Scopus | 125 | 133 | 0 |

Outbound DNS/network access is unavailable in the build environment. Therefore no URL is marked valid or invalid based on an attempted HTTP request. The link inventory contains all 240 records with `not_tested_network_blocked` states. The existing `--verify-links` command is ready to run on a network-enabled machine.

## 5. Updated deliverables

- `benchmark/input/consensus_50_enriched.csv` — original CSV plus DOI, Consensus URL, RIS type/date/volume/page fields.
- `benchmark/input/consensus_50_original_csv.csv` — untouched original CSV.
- `benchmark/input/consensus_50_original.ris` — untouched RIS.
- `benchmark/consensus_ris_metadata_audit.csv` — row-level identifier conflict and metadata audit.
- `benchmark/three_way_all_records_scored.csv` — rerun 240-record scored dataset.
- `benchmark/three_way_benchmark_summary.csv` — descriptive rerun summary; relevance metrics are withheld until independent gold and manifest validation.
- `benchmark/three_way_link_inventory.csv` — all three exports with enriched Consensus DOI and URL fields.

## 6. Validation

- Unit tests: **25 passed**.
- Stress test: **10,000 records across 100 synthetic corpora; 0 failures**.
- Python compilation: **passed**.
- Live DOI/URL HTTP checks: **not run; outbound network unavailable**.
