# Causal evidence pipeline repair — engineering report

Base: `main` 6bad0aa. Branch: `causal/context-integration`. Contract:
[`CAUSAL_SOURCE_CONTEXT_CONTRACT.md`](CAUSAL_SOURCE_CONTEXT_CONTRACT.md).

Nothing here is scientific validation. Model adjudication stays labelled
`model_adjudicated_not_expert_validated`.

## 1. Root causes (code level)

The smoke report (`/tmp/causal-smoke-report.json`) was on the operator's machine and not
available to this work; causes were traced in code and reproduced with deterministic tests
and an offline-model live retrieval replay.

| Observed | Cause | Where (on 6bad0aa) |
|---|---|---|
| 30 abstracts, 2 papers processed | The extraction budget sliced the top N papers by rank *before* skipping papers without abstracts. Crossref records often have no abstract, so most of each query's slots were empty. A model exception also used up a slot and left only an exception type name. | `engine.run_search` causal block, `causal_order[:causal_extraction_remaining]` then `continue` on `len(abstract) < 40` |
| Pulmonary hypertension and unrelated vascular papers | No topic eligibility. Selection used the generic lexical relevance score only; "hypertension" in "pulmonary arterial hypertension" and "remodeling" in "pulmonary vascular remodeling" scored as matches. | `engine.run_search` → `score_papers` |
| Claims lost before review | Crossref abstracts kept every JATS tag except `<jats:p>`; Europe PMC kept `<h4>`, `<i>`, `<sup>`. The model quotes readable text, so exact-quote validation rejected it (`exact_quote_not_found`). No offset map existed. | `providers.search_crossref`, `_europe_pmc_record` |
| Context Transformer "present" but not used | `scientific_context` had no caller on the causal extraction path (only app, API, claim verification, collection analysis). Extraction and the Gatekeeper received the bare abstract. | `engine` → `causal_ingestion` |
| 2 Gatekeeper reviews pending/failed, cause unknown | Every exception became `pending_or_failed` with only the exception type (`ValueError` for schema, quote and enum problems alike; `ClaudeCodeError` for timeout, non-JSON and exit). | `causal_ingestion.adjudicate_causal_propositions` |
| Tier could be upgraded | The Gatekeeper's tier overwrote the extractor's. | same |
| Usage limit not stopping | `UsageLimitReached` / auth errors were caught as generic failures and every later paper failed too. | `engine` causal block |
| Repeated work | A paper found by several of the six queries was extracted again in each. | `scripts/ops/causal_evidence_run.py` + `engine` |
| Relationship assignment | Edges were assigned to R1–R4 by regex over the model's free-text cause/effect labels, without eligibility or exposure type. | `causal_evidence_run.edges_for` |

## 2. What changed

| File | Change |
|---|---|
| `src/sycophancy_search/causal_context.py` (new) | Contract `causal-source-context-v1` on top of `scientific_context`: markup normalization with char map and hashes; R1–R4 eligibility with non-systemic, pulmonary-vascular, acute-BP, stroke-volume guards; nine design categories and evidence roles; date and retraction checks; paper packet + validator; claim-level transformer reading; tier cap and causal-label guard (lower only); claim → relationship matching; stage telemetry. |
| `src/sycophancy_search/engine.py` | `_run_causal_extraction`: eligibility before budget; ordered by evidence role and eligibility; packet built, validated and passed to extraction and Gatekeeper; failure reasons; stop on usage limit or sign-in failure; shared skip set across queries; `causal_selection`, `causal_context_telemetry`, `causal_stop_reason` in the result. New optional args `causal_question`, `causal_skip_ids`, `causal_relationships`. |
| `src/sycophancy_search/causal_ingestion.py` | `extract_causal_propositions(context=)`; `adjudicate_causal_propositions(context_packet=, record_src=)`: quote/hash/offset checks before the model call, off-target claims rejected without a call, `study_context` in the Gatekeeper payload, `GatekeeperFailure` reasons, outcomes, tier never raised. |
| `src/sycophancy_search/causal_graph.py` | Edges carry `context_packet_id`, `target_relationships`, `relationship_match_status`, `evidence_role`, `design_category`, claim-context classification. |
| `scripts/ops/causal_evidence_run.py` | Passes R1–R4, question and skip set; relationships come from the packet match; only primary/preclinical/synthesis edges count, reviews reported separately; new report sections: dedup and per-provider counts, selection, context telemetry, claims by type, Gatekeeper failures and outcomes, source hashes. |
| `tests/test_causal_context.py` (new) | Normalization, eligibility, design categories, packet contract, guards, Gatekeeper failure taxonomy, end-to-end through `engine.run_search`, patterns found in the live replay. |
| `tests/test_causal_evidence_run.py` | Fixtures changed (see §5); new tests for cohort → association, pulmonary exclusion before any model call, context consumption and source hashes. |

## 3. Tests

- Before (6bad0aa): affected suites 698 passed.
- After: `tests/test_causal_context.py` (all new tests) + affected suites pass; full suite
  `python -m pytest -q`: only the 8 failures that also fail on 6bad0aa in this workspace
  (container, OCR, PyMuPDF environment tests; verified on a clean 6bad0aa worktree).
- `python -m compileall -q app.py api_server.py mcp_server.py src scripts tests`: clean.

## 4. Retrieval relevance and coverage, before and after (live replay, no model)

Live Crossref and Europe PMC, the six queries of `causal_evidence_run.py`,
`--per-provider 25 --extract-per-query 6`, fresh cache. The model was a recording stub that
returns no claims, so no Claude call was made. **Harness note:** the app's `SecureEgress`
DNS validation cannot run in this sandbox, so the measurement harness (not in the
repository) fetched the same provider URLs through the sandbox proxy; the app's provider
parsers, merging, selection and everything downstream ran unchanged. Counts vary a little
between runs because provider ordering varies.

| | Before (main rule) | After |
|---|---|---|
| Records before dedup | Crossref 150, Europe PMC 125 | same |
| Unique papers / with abstract | 237 / 144 | same |
| Papers sent to extraction | 15 | 32 (all eligible; 32 more eligible beyond the budget) |
| Pulmonary hypertension, acute-stroke BP-lowering, no-abstract, future-dated papers sent | yes (no checks) | none |
| Excluded with reasons | none recorded | 173: not relevant 149, no usable abstract 93, non-systemic hypertension 22, acute BP lowering 14, pulmonary vascular remodeling 4, year missing 7, year in future 3 (reasons overlap) |
| Eligible by relationship | not computed | R1 27, R2 20, R3 21, R4 36 |
| Context packets | not built | 32 created, 32 valid, 0 provenance failures; status `CONSUMED_BY_EXTRACTION_ONLY` (the stub returned no claims, so nothing reached the Gatekeeper — correctly not reported as consumed) |

Spot-checking the first replay found four defects that tests had not covered (CTEPH with a
bare "hypertension", acute-stroke BP-lowering wordings, entity-escaped tags, a structured
review classed by the designs it discusses). Each was fixed and has a regression test.

## 5. Contract changes to existing tests

`tests/test_causal_evidence_run.py` fixtures were single sentences (< 120 characters) and
expected a cohort sentence ("sustained hypertension increases the risk of stroke") to
yield `CAUSAL_CLAIMS_FOUND_IN_LITERATURE`. That expectation is the defect the brief names
(association treated as causation). The fixtures now state their design: the causal
cases are a Mendelian randomization study and a rat experiment, which keep their causal
verdicts; a new cohort case asserts `ASSOCIATION_ONLY` with the lowering caveat and tier
cap. No other assertion was changed.

## 6. Controlled live smoke test — not run here (blocked)

Claude Code OAuth and the operator's egress proxy exist only on the operator's machine.
Run on that machine:

```bash
python scripts/ops/causal_evidence_run.py --per-provider 10 --extract-per-query 1 \
    --max-model-calls 15 --output outputs/causal_smoke_context.json
```

At most 6 papers × (1 extraction + 1 per claim) calls, capped at 15; the run pauses with a
resume note at the cap. Cached answers from earlier runs are not reused for these calls
because the payloads now include the context packet (new cache keys). The printed summary
shows selection, context telemetry, Gatekeeper failure reasons, edges per relationship and
model usage.

## 7. Limitations and roadmap (priority order)

1. **Run the live smoke test above** and check the Gatekeeper failure reasons and the
   `CONTEXT_CONSUMED_DOWNSTREAM` status on real model output.
2. Eligibility is lexical. A paper that mentions hypertension only as a covariate can be
   eligible; claim-level relationship matching then rejects off-target claims, but the
   extraction call is spent. A model-based or embedding relevance screen would cut that.
3. Hypertension → cerebral small-vessel disease is not one of the four relationships, so
   papers on it alone are excluded. Add it as R5 if the question needs it.
4. The design guard (causal label from a non-causal design → association) applies only to
   the targeted run, because the generic search's existing tests encode the old contract.
   Extending it is a product decision.
5. Design classification is pattern-based (`inferences` say so). Publication-type metadata
   from PubMed would be more reliable; there is no PubMed adapter.
6. Abstract only. Methods, risk of bias and full-text limitations are unassessed.
7. Normalization is in the causal path only; providers still store raw markup. Moving it
   into the provider adapters would need the original kept alongside.
8. Live retrieval in this sandbox needs the harness above; the app's egress check needs
   public DNS.
