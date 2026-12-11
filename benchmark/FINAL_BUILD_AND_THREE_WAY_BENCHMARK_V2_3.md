# Final build and benchmark — Sycophancy in AI Research Engine v2.3

**Build:** 2.3.0  
**Scope:** prior v2.2 research discovery engine + paper licence/reuse summary integration from user-supplied Trident licence triage bundle.

## 1. What changed

- Added per-paper `licence_summary` to search results and CSV/JSON exports.
- Added licence summary to the Streamlit paper detail view.
- Missing licence evidence is `UNKNOWN_HOLD`; no permission is inferred from open-access status, downloadability, DOI, or reachable URL.
- When held, the summary supplies author names, any email explicitly present in metadata, and a contact route through the publisher/repository page if no email is present. No email is invented.
- Every summary contains a disclaimer that this is an automated risk screen, not legal advice or permission.
- Added frozen-pool three-way licence audit.

## 2. Three-way discovery benchmark

| Platform | Records | Model direct | Model adjacent | Model irrelevant | Model direct % | Abstract/takeaway coverage | DOI coverage | URL coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Engine v2.2 frozen export | 57 | 54 | 0 | 3 | 94.7% | 43/57 | 56/57 | 57/57 |
| Consensus | 50 | 46 | 2 | 2 | 92.0% | 45/50 | 50/50 | 50/50 |
| Scopus | 133 | 35 | 3 | 95 | 26.3% | 0/133 | 125/133 | 133/133 |

The common relevance scores average 65.54 for Engine, 61.73 for Consensus and 25.75 for Scopus. These are model scores, **not probabilities or accuracy**. All direct/adjacent/irrelevant counts in this table are strict-model outputs, not human judgements. Consensus and Scopus legacy screening labels are retained only for provenance; they are not independent gold. Historical ranking and agreement metrics have been withdrawn. The benchmark runner now withholds relevance metrics unless an independent blind/adjudicated gold CSV and checksum-bound manifest pass validation. No qualifying gold set is present in this repository. The common-model rerank is descriptive candidate-pool ordering, not a controlled comparison of native retrieval systems.

### Relevance-evaluation status

No valid independent blind/adjudicated ground-truth dataset is available for these three candidate pools. The prior Consensus and Scopus labels were screening judgements, not independent held-out gold labels. All P@K, Recall@K, nDCG and model-versus-label agreement values formerly reported for these pools are withdrawn and must not be cited as retrieval quality, scientific accuracy or expert agreement.

## 3. Licence audit results

| Pool | Records | Explicit licence in export | UNKNOWN_HOLD | Author contact fallback |
|---|---:|---:|---:|---:|
| Engine | 57 | 0 | 57 | 57 |
| Consensus | 50 | 0 | 50 | 50 |
| Scopus | 133 | 0 | 133 | 133 |
| **Total** | **240** | **0** | **240** | **240** |

Interpretation: the frozen CSV exports did not carry an explicit paper reuse licence field. `UNKNOWN_HOLD` means **licence evidence is absent from the export**, not that the work is definitively unlicensed. The UI directs the researcher to contact the corresponding author via the paper landing page when no author email is present. The licence audit is in `three_way_paper_licence_audit.csv`.

## 4. Integrity verification status

The v2.2 identifier/landing-page integrity inventory was re-run. It inventories 240 rows (50 Consensus, 57 Engine, 133 Scopus), but live registry and HTTP verification remains disabled/not run in this environment. Results show `not_tested` for all 240 records. No record is claimed verified or fake on the basis of this inventory.

## 5. Validation

- Project test suite: **35 passed**.
- Python compileall: passed.
- Upstream Trident self-test from supplied bundle: **104/104 passed**.
- Three-way benchmark: completed, 240 records.
- Three-way licence audit: completed, 240 records.
- Identifier integrity inventory: completed, 240 records; live checks not run.
- 100 × 100 synthetic stress test: **10,000 records scored, 0 failures**.

## 6. Important limitations

1. The supplied Trident bundle documents unresolved N10 (high) and N11 (medium) in its v0.2.3 validation. The upstream README says the final fix round was not run. The integrated module is advisory/experimental and is not legal clearance. See `src/sycophancy_search/licensing/TRIDENT_ADAPTATION_NOTES.md`.
2. Licence checks only use explicit licence fields/text present in metadata. They do not crawl publisher full text or legal pages. A paper may have a licence not represented in the export.
3. Author contact uses only supplied author metadata and paper landing-page URL. It does not scrape email addresses or invent contact details.
4. Live identifier verification has not been run, so registry authenticity remains unconfirmed in this benchmark.
5. No platform has a valid independent blind/adjudicated gold set in this benchmark. Model-screen shares and legacy source labels are descriptive only; ranking-quality and expert-agreement metrics are withheld.

## 7. Reproducible commands

```bash
python -m pytest -q
python -m compileall -q src tests app.py
python benchmark/three_way_benchmark.py
python benchmark/integrity_benchmark.py
python benchmark/paper_licence_benchmark.py
python tests/stress_test_100x100.py
```
