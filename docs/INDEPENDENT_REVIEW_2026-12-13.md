# Independent cross-feature review, 2026-12-13

Reviewer: independent QA (did not build any of the reviewed features).
Branch: `review/cross-feature-2026-12-13`, based on the integration branch at 107c7fa.
Scope: the five features merged on 2026-12-13:

1. model-load diagnostics
2. representation/skew audit
3. causal extensions
4. competitive benchmark harness
5. systematic-review workflow

Tests: `tests/test_product_strength_cross_feature.py` has 163 cases. All fixtures are synthetic engineering data. Of these, 125 pass and 38 are `xfail(strict=True)`. Each xfail pins one of the 16 defects below and will flip to a strict failure once its defect is fixed.

No feature source file was modified.

## How the features were exercised together

The tests chain the features the way the product runs them:

1. `engine.run_search`, with these substitutions:
   - `search_all` patched to return synthetic records.
   - `_load_semantic_model` and `_load_cross_encoder_model` patched to fakes that work, fail to load, fail at inference, return NaN, or return short output.
   - A fake LLM client that drives the real `extract_causal_propositions`, the Gatekeeper and `adjudicate_causal_propositions`.
2. `model_diagnostics`, `causal_graph` and `causal_structure` read from the result.
3. `representation_audit` run over the same papers.
4. `systematic_review`: dedup, then dual title/abstract (TA) and full-text (FT) screening, then PRISMA 2020, then export.
5. `competitive_benchmark`: freeze, intake of answers built from the run's `top_results`, packets, gold labels, scoring and the gate.

| Test type | Cases |
|---|---:|
| Integration chain (engine → diagnostics/causal → audit → SR → CB) | 45 |
| Cross-module consistency invariants | 7 |
| Determinism (repeat runs, input order, seeds) | 15 |
| Failure propagation | 20 |
| Secrets/paths in exported artifacts | 14 |
| Scale smoke (2,000 records/edges; 40 questions × 3 systems) | 4 |
| Adversarial: claims that held | 20 |
| Adversarial: defects (strict xfail) | 38 |
| **Total** | **163** |

Full CI-equivalent suite (non-root, umask 022) on the review commit: see "Suite result" at the end.

## Defects

Severity scale:
- **critical**: silently corrupts results under normal use.
- **high**: a stated guarantee is broken under realistic input.
- **medium**: a guarantee is broken under plausible input, or with limited impact.
- **low**: an edge case or a hardening gap.

### DEFECT-1: engine merges papers whose DOIs differ only in punctuation (high)

- **Feature:** engine (record identity used before all five features). The silent loss propagates into every downstream count: audit denominators and PRISMA "identified".
- **Reproduction:** two synthetic records with DOIs `10.1002/14651858.CD001.pub2` and `10.1002/14651858.CD001pub2`, or `10.1234/5678` and `10.12345/678`, with different titles. `run_search` returns one paper. `systematic_review.deduplicate_records` on the same input keeps two.
  - Test: `test_defect1_engine_merges_distinct_dois` (3 cases).
- **Root cause:** `engine.py:13-15`. `identity()` uses `text.normalize(doi).replace(" ", "")`. `normalize` (`text.py:32-36`) turns `.` and `/` into spaces, and the spaces are then deleted. Distinct DOIs therefore collapse to one key, and `merge_records` drops the second record.
  - The record is never counted. It is neither identified nor shown as a removed duplicate, so it is invisible to PRISMA.
- **Fix:** key DOIs with the same canonicaliser the systematic-review module uses (`scientific_assurance._canonical_doi`, plus the `_dedup_doi` prefix and percent-decoding handling), without deleting punctuation. Add a regression test with the pairs above.

### DEFECT-2: model-error sanitiser misses common credential spellings (high)

- **Feature:** model-load diagnostics.
- **Reproduction:** a model load raises `OSError` with one of these messages:
  - `"...?access_token=SECRETVAL123"`
  - `"HUGGING_FACE_HUB_TOKEN=SECRETVAL123"`
  - `"OPENAI_API_KEY=SECRETVAL123"`
  - `"client_secret=SECRETVAL123"`
  - `"Authorization: Basic SECRETVAL123"`

  `run.json` (the `model_diagnostics.*.failures[].message` field) then contains the secret.
  - Test: `test_defect2_secret_in_model_error_reaches_saved_run` (5 cases).
- **Root cause:** `model_diagnostics.py:50`. The key/value pattern starts with `\b(token|api[_-]?key|secret|...)`. With an underscore-joined prefix (`access_token`, `HUB_TOKEN`, `OPENAI_API_KEY`, `client_secret`), there is no word boundary before the keyword, so nothing matches.
  - For `Authorization: Basic X`, the value group consumes only `Basic`. The credential that follows is kept.
  - The design doc claims "`token=`, `api_key=`, `password:` and similar values" are removed. `HUGGING_FACE_HUB_TOKEN` is the environment variable most likely to appear in a Hugging Face load error.
- **Fix:**
  - Replace the leading `\b` with `(?<![A-Za-z0-9])` or a lookbehind that allows `_`/`-`. Match `\w*(?:token|api[_-]?key|secret|password|passwd|access[_-]?key)\w*`.
  - For `authorization`, redact the rest of the header value (scheme plus credential).
  - Consider redacting bare JWTs (`eyJ…\.…\.…`) as well.

### DEFECT-3: null or negated mediation is accepted as "supported at claim level" (high)

- **Feature:** causal extensions (mediation).
- **Reproduction:** in a graph with valid X→M and M→Y cohort legs, each of these quotes validates as `mediation_supported_at_claim_level`:
  - "Mediator m did not significantly mediate the effect of exposure x on outcome y."
  - "The indirect effect of exposure x on outcome y via mediator m was non-significant."
  - "Mediation … by mediator m was ruled out."
  - "Mediator m mediated the effect …, but this was not statistically significant."
  - Test: `test_defect3_null_mediation_is_supported` (4 cases).
- **Root cause:** `causal_structure.py:547-551`. `_MEDIATION_NEGATION` matches only fixed phrasings (`did not mediate`, `no significant mediation`, `not mediated`, …). It allows no intervening adverb ("did not *significantly* mediate"). It also has no significance-based null terms (non-significant indirect effect, "not statistically significant", "ruled out").
  - `classify_relationship_text`'s null signal does not fire on these quotes either.
  - The doc's design rule "Rejected if … the mediation language is … negated/null" therefore fails open for the most common way null mediation is reported.
- **Fix:**
  - Allow `(?:\w+\s+){0,2}` between the negator and `mediat\w*`.
  - Add null markers scoped to the mediation clause: `non-?significant`, `not (statistically )?significant`, `ruled out`, `p\s*[=>]\s*0\.[1-9]`.
  - Fail closed whenever such a marker co-occurs with mediation terms in the same clause.

### DEFECT-4: a non-significant interaction is accepted as supported moderation (medium)

- **Feature:** causal extensions (moderation).
- **Reproduction:** each of these validates as `moderation_supported_at_claim_level`:
  - "The effect of exposure x on outcome y was modified by sex (p for interaction = 0.40, not significant)."
  - "Sex moderated the effect…, but the interaction was non-significant (p = 0.4)."
  - Test: `test_defect4_null_moderation_is_supported` (2 cases).
- **Root cause:** `causal_structure.py:561-566`. `_MODERATION_NEGATION` covers "no significant interaction" but not "interaction … non-significant" or "not significant" after the claim.
  - The clause-scoped hedge logic (`_hedged_in_clauses_with`) deliberately ignores contrastive clauses, so "but … non-significant" is treated as a caveat rather than a null result.
- **Fix:** the same approach as DEFECT-3. Treat significance-null markers anywhere in the quote as negation of effect modification. The current caveat exemption should apply to hedges only, never to null results.

### DEFECT-5: mediation statement not tied to the record's mediator (medium)

- **Feature:** causal extensions (gap 7 fix).
- **Reproduction:** the record has mediator "mediator m". The quote is "Exposure x increased mediator m. The effect of exposure x on outcome y was mediated by sleep quality." The record is supported.
  - The same happens for "…mediated by income, not by mediator m".
  - Test: `test_defect5_mediation_statement_not_tied_to_mediator` (2 cases).
- **Root cause:** `causal_structure.py:747-751`. The check only requires that the mediator name occurs somewhere in the quote. It does not require the mediation language to be about that mediator.
  - The doc's gap-7 fix claims to tie "the quoted mediation statement to the record's mediator entity".
- **Fix:** mirror `_moderator_in_modification`. Require the mediator within a short window after `mediated by|through|via` (or before `mediated`) in the same clause, and reject `not by <mediator>`.

### DEFECT-6: structural-claim quotes are never verified against supplied sources (medium)

- **Feature:** causal extensions.
- **Reproduction:** call `analyze_causal_structure(graph, structural_claims=[rec], source_texts={"ev-src": "…never discusses mediation."})`, where `rec` cites `evidence_id="ev-src"` with a mediation quote absent from that source. The result is `mediation_supported_at_claim_level`.
  - Test: `test_defect6_fabricated_mediation_quote_passes_with_sources_supplied`.
- **Root cause:**
  - `causal_structure.py:678-681`: `_record_provenance_ok` checks only that a quote, an id and a 64-hex hash are present.
  - `validate_mediation_claim` and `validate_moderation_claim` ignore `source_texts`, which is used only for edge temporal evidence (`_verified_quote`, line 154).
  - The module docstring says the functions operate on "already quote-validated" input. However, `analyze_causal_structure` accepts the sources and `adjudicate_causal_propositions` passes them in. A fabricated structural record therefore passes even when the evidence needed to reject it is present.
- **Fix:**
  - When `source_texts` is supplied and contains the record's `evidence_id`, require `exact_quote in source_texts[evidence_id]`. Otherwise add the hard reason `structural_quote_not_found_in_source`.
  - When `source_texts` lacks the id, report `structural_quote_unverified` (soft).

### DEFECT-7: design labels with no temporal information are classed as longitudinal (medium)

- **Feature:** causal extensions (temporal direction).
- **Reproduction:** `classify_temporal_design` returns `longitudinal_precedence` with `supports_temporal_order=True` for:
  - "single survey, no follow-up"
  - "non-randomised survey"
  - "observational (not randomized)"
  - Test: `test_defect7_design_without_temporal_information_supports_direction` (3 cases).
- **Root cause:** `causal_structure.py:65-68`.
  - The longitudinal pattern contains `\bfollow(?:ed)? up\b` with no negation handling, so "no follow-up" matches.
  - It also contains `\bnon ?randomi[sz]ed\b` and `\bnot randomi[sz]ed\b` as free-standing terms. "Non-randomised" says only that assignment was not random. It says nothing about measurement order.
  - "survey" is not in the simultaneous-measurement pattern (only "prevalence survey").
- **Fix:**
  - Treat `no|without|lack of` + `follow-up` as blocking.
  - Count `non-randomised` only with `trial|intervention|controlled` (as gap 4 intended for "nonrandomized trial").
  - Add `survey|questionnaire` (without a longitudinal term) to the simultaneous class, or leave such labels `unknown`.

### DEFECT-8: country code "NA" (Namibia) disappears into "not reported" (medium)

- **Feature:** representation audit.
- **Reproduction:** 3 of 9 engine papers with `country: "NA"` give `geography.missing == 3` and no Namibia stratum.
  - Test: `test_defect8_namibia_country_code_is_counted_as_missing`.
- **Root cause:**
  - `representation_audit.py:36`: `"na"` is a generic missing token.
  - `normalize_category` (line 251) lets a dimension's alias table override missing tokens, but the geography table (lines 95-109) has no Namibia entry.
  - The audit's purpose is to surface under-representation, for example of African samples (the WEIRD critique it cites). Here it silently removes those samples, and the missing count inflates instead.
- **Fix:** add `"Namibia": ("na", "nam")` to the geography aliases. More generally, treat bare `NA` in `geography` as a reported value, or as ambiguous (`invalid value`) rather than missing, and say so in the limitations.

### DEFECT-9: unaliased null or negative wording triggers `no_null_or_negative_findings_reported` (medium)

- **Feature:** representation audit (publication-bias signal).
- **Reproduction:** 30 records `positive` and 10 records `"null result"`, `"no association"` or `"negative result"`. The signal list contains `no_null_or_negative_findings_reported`.
  - Test: `test_defect9_null_wording_lost_from_publication_bias_signal` (3 cases).
- **Root cause:**
  - `representation_audit.py:126-131`: the alias table lacks these common phrasings, so each becomes its own category.
  - `finding_direction_signal` (lines 655-664) counts only the canonical keys `negative` and `null`, then asserts that none exist even though unclassified categories are present.
  - This is the same class of failure as gap 1 (null findings swallowed). The fix covered only the literal token "null".
- **Fix:**
  - Extend the aliases ("null result(s)/finding(s)", "no association", "negative result(s)/finding(s)", "no significant effect").
  - Emit `no_null_or_negative_findings_reported` only when every reported category is a known canonical label. Otherwise emit `unclassified_finding_directions_present`.

### DEFECT-10: audit duplicate identity disagrees with systematic-review dedup (low)

- **Feature:** representation audit, checked against systematic review.
- **Reproduction:** `audit_representation(..., deduplicate=True)` and `deduplicate_records` disagree on four pairs:
  - **Trailing-dot DOI** (`10.5555/xyz.` vs `https://doi.org/10.5555/XYZ`): SR finds 1 record, the audit finds 2.
  - **`%2F`-encoded DOI:** SR 1, audit 2.
  - **DOI record vs a DOI-less twin with the same title and year:** SR 1, audit 2.
  - **Same title, different year, no DOI:** SR keeps 2 and flags the pair for a human, the audit collapses it to 1.
  - Test: `test_defect10_audit_dedup_disagrees_with_sr_dedup` (4 cases).
- **Root cause:** `representation_audit.py:339-354`. `_identity` has its own DOI normalisation (lower-case plus prefix strip only) and uses title-only identity regardless of year. A record count reported by the audit can therefore differ from the PRISMA "records screened" for the same corpus.
- **Fix:** reuse `systematic_review._dedup_doi`. Collapse only what SR auto-merges. Report SR's `uncertain_duplicates` as such rather than collapsing them.

### DEFECT-11: a system aliased "Formidable" can never pass the packet blinding audit (high)

- **Feature:** competitive benchmark.
- **Reproduction:** declare the workspace system as `{"system_label": "Formidable", "system_kind": "this_workspace"}`. `build_reviewer_packets` always raises `packet … refused: identity leak ['system_alias_present']`, even when no answer mentions it.
  - Test: `test_defect11_product_named_formidable_can_never_be_benchmarked`.
- **Root cause:**
  - `competitive_benchmark.py:45`: `SCHEMA_VERSION = "formidable-competitive-benchmark-v1"` is written into every packet.
  - `audit_packet_blinding` (line 461) scans the whole packet JSON, including the harness's own metadata.
  - The product therefore cannot be declared under its own name. The workaround, omitting "Formidable" from the aliases, leaves real mentions of the product in answers unredacted.
- **Fix:** scan only reviewer-visible content fields (`items[*].answer_text`, `citations`, `question_text`, `corpus_constraints`). Alternatively, make the schema string product-neutral, or exclude known harness keys (`schema_version`, `artifact`, `instructions`) from the alias scan, keeping the forbidden-key walk.

### DEFECT-12: post-cutoff citation check ignores string and float years (medium)

- **Feature:** competitive benchmark.
- **Reproduction:** a citation with `"year": "2027"` or `2027.0` against a 2026-06-30 cutoff gives `post_cutoff_citation_indices == []`.
  - Test: `test_defect12_post_cutoff_citation_with_non_int_year_not_flagged` (2 cases).
- **Root cause:** `competitive_benchmark.py:382` accepts only `int`. Years from JSONL or CSV collection, or from records produced by the engine's providers, are often strings. The check silently passes them.
- **Fix:** parse `int(str(year)[:4])` when it matches `^\d{4}`. Record unparseable years as `citation_year_unverifiable`, never as within the cutoff.

### DEFECT-13: compound spellings of an alias leak identity (low)

- **Feature:** competitive benchmark (blinding).
- **Reproduction:** with system "Workspace Engine", an answer containing "WorkspaceEngineGPT" is neither redacted nor flagged, and the packet is released.
  - Test: `test_defect13_compound_alias_leaks_into_packet`.
- **Root cause:** `competitive_benchmark.py:160`. The alias pattern requires a non-alphanumeric character on both sides, which protects words like "elicited". Camel-case or suffixed brand compounds ("PoweredByX", "XGPT", "X2") therefore pass.
- **Fix:** in the packet audit (not the redaction), also flag case-insensitive substring hits of aliases with at least 6 alphanumeric characters, and fail closed for human review.

### DEFECT-14: a degraded-model run is indistinguishable after intake (medium)

- **Feature:** competitive benchmark × model-load diagnostics.
- **Reproduction:**
  1. Run the engine twice: once with models working and once with the embedder failing (`model_diagnostics.degraded == True`).
  2. Pass `{"metadata": {"model_ranking_degraded": <bool>}}` with each `this_workspace` submission.
  3. Compare the sealed-key output records (excluding the answer hash). They are identical.
  - Test: `test_defect14_degraded_engine_run_indistinguishable_after_intake`.
- **Root cause:** `competitive_benchmark.py:390-392`.
  - The sealed key keeps only `product_version`, `plan`, `collection_method` and `collector`, plus the key names of `metadata`. Values are discarded.
  - No collection field is required for run health. A benchmark of a silently degraded workspace run is therefore recorded as an ordinary run of the product.
- **Fix:**
  - For `this_workspace`, require a `run_health` collection field (for example `model_ranking_degraded`, `semantic_ranking_status`, `reranker_status`) and store it in the sealed key.
  - Surface it per system in the report.
  - Consider making `model_ranking_degraded=True` a ranking-gate failure.

### DEFECT-15: systematic-review export leaks credential values (medium)

- **Feature:** systematic review (export).
- **Reproduction:** the following appear verbatim in `review.json`:
  - a record carrying `passwd`
  - a record carrying `aws_access_key_id`
  - a record whose `url` is `https://alice:SECRET@…`
  - a record whose `url` ends `…?access_token=SECRET`

  When the record has no DOI, the URL also becomes the manifest `identity` (`scientific_assurance.py:90`).
  - Test: `test_defect15_sr_export_leaks_credentials` (4 cases).
- **Root cause:**
  - `systematic_review.py:1167` uses `scientific_assurance._safe_metadata`. Its key pattern (`scientific_assurance.py:56`, `api.?key|token|password|secret|authorization|credential`) misses `passwd` and `access_key`.
  - It never inspects values.
  - The model-diagnostics module has a value sanitiser, but the export does not use it.
- **Fix:**
  - Share one secret-detection helper: the key list from `model_diagnostics._REDACTIONS`, plus a value scrub for URL userinfo and credential query parameters.
  - Apply it to the export payload and to the `papers` handed to `build_reproducibility_manifest`.

### DEFECT-16: PRISMA trusts screening status without re-deriving it from decisions (medium)

- **Feature:** systematic review (PRISMA and export).
- **Reproduction:**
  1. Run `screen_stage` for both stages with **no decisions**, so every record is `awaiting_screening`.
  2. Edit each row's `status` to `"include"`.
  3. `build_prisma_2020_flow` reports `complete: True` and `reconciled: True`, and `export_systematic_review` returns `status: "complete"`, with 4 included studies and zero recorded decisions.
  - Test: `test_defect16_forged_screening_status_yields_complete_prisma_export`.
- **Root cause:**
  - `systematic_review.py:1003-1012` reads `ta_rows[rid]["status"]` and `ft_rows[...]["status"]` as given.
  - The export (lines 1118-1123) checks the protocol hash and the eligibility sets, but not that each status follows from that row's `decisions` under the dual-review rule. The stage's own `counts` (which still say `pending: 4`) are not cross-checked either.
  - The protocol has a hash chain, but screening results have no integrity binding. This is the same class of gap the benchmark author fixed for the sealed key (G2).
- **Fix:**
  - In `build_prisma_2020_flow` and the export, recompute each record's status from its `decisions` (reuse the `screen_stage` resolution logic) and refuse on any mismatch.
  - Alternatively, have `screen_stage` emit a content hash over `records` and verify it.

## Observations (not filed as defects of the five features)

- **O-1 (performance, pre-existing):** `universal_intelligence.diversify_rank` re-tokenises candidate text inside an `n × top_k` loop. 2,000 records take about 10 s at `top_k=10`, about 44 s at `top_k=50`, and would take roughly 90 s at the default `top_k=100`. The scale test uses `top_k=10` for this reason.
- **O-2:** When every causal extraction fails, `causal_structure` is `None`, the same as when extraction was not requested. The two cases are distinguishable only through `capability_status` (`causal_extraction_requested`, `causal_extraction_processed`) and `errors`.
  - This is verified by `test_failure_causal_extraction_outage_is_visible_downstream`.
  - A consumer that reads only `causal_structure` cannot tell the difference.
  - Suggestion: emit `{"status": "extraction_failed", ...}`.
- **O-3:** PRISMA `identified` computed from engine output counts post-merge papers. Provider-level duplicates removed inside `engine.merge_records` never reach `duplicates_removed`. The engine reports them in `retrieval_counts.provider_records_before_merge`, but nothing in the systematic-review workflow consumes that count. A PRISMA diagram built from a Formidable run therefore under-reports "records identified" and "duplicates removed".
- **O-4:** The ranking gate's `no_synthetic_systems` check relies on the collector declaring `system_kind`. Synthetic outputs declared as `competitor` with a `product_version` and `plan` cannot be detected. This is the stated trust boundary, not a code defect.
- **O-5:** Redaction formats that `sanitize_text` does not cover (bare JWTs, `glpat-`, `xoxb-`, `sk_live_`) are covered by the doc's limitation ("cannot guarantee…"). They are not pinned as defects. DEFECT-2 covers only spellings within the doc's claimed coverage.

## Claims tried and not broken

| Claim | Tests |
|---|---|
| A model failure (load, inference, NaN, short output, for either model) is reported as `failed`, sets `degraded`, survives `save_run`, and never leaves non-zero scores for the failed signal | `test_chain_search_result_carries_model_diagnostics_and_causal_structure[*]`, `test_failure_model_degradation_survives_save_and_reload[*]` |
| Disabled is distinguishable from failed | `test_failure_disabled_is_distinguishable_from_failed[*]` |
| Model failures are not counted as provider errors | `test_held_model_failure_never_added_to_provider_errors` |
| Covered secret formats (hf_, AKIA, URL userinfo, `api_key=`, `token=`, Bearer, POSIX/Windows/home paths, local model path) never reach `run.json` or the CSVs | `test_secrets_model_failure_secret_never_reaches_saved_run_or_csv[*]` |
| Representation denominators reconcile on every dimension and equal the search's paper count; no reweighting is performed | `test_chain_representation_denominators_reconcile_with_search_paper_count[*]`, `test_chain_every_audit_dimension_accounts_for_every_engine_paper[*]`, `test_held_audit_never_reweights[*]` |
| Literal "null"/"Null" findings are counted, not treated as missing | `test_held_null_finding_token_is_not_missing`, `test_invariant_null_findings_survive_engine_to_audit` |
| The same record set is counted identically by the engine, audit, provider coverage, SR dedup and PRISMA (for engine-deduplicated input) | `test_invariant_same_record_counted_identically_across_modules[*]` |
| Provider membership agrees between engine `sources` and audit coverage | `test_invariant_engine_and_audit_agree_on_provider_membership` |
| PRISMA counts reconcile at every box over engine output; the ledger has one row per identified record; exports are order-independent | `test_chain_prisma_over_engine_records_reconciles_and_counts_same_records[*]`, `test_determinism_sr_export_invariant_to_record_order[*]` |
| Pending screening, AI-only screening and protocol amendment after screening all block completion or export | `test_failure_pending_screening_blocks_prisma_and_export_completion`, `test_failure_ai_only_screening_never_counts_as_resolved`, `test_failure_protocol_amendment_after_screening_blocks_export` |
| Common credential keys are stripped and CSV formula injection is neutralised in the SR export | `test_secrets_sr_export_strips_common_credential_keys`, `test_secrets_sr_csv_neutralises_formula_injection_from_search_metadata[*]` |
| Same title with different DOIs is never auto-merged | `test_held_duplicate_title_different_doi_not_auto_merged` |
| Causal edge accounting: no edge dropped; per-paper graphs equal the merged graph; anchor design reaches temporal assessment; cross-paper reciprocal claims are reported as feedback, the DAG consumer refuses, and condensation keeps every edge | `test_chain_causal_edge_accounting_equals_processed_extractions[*]`, `test_chain_anchor_design_reaches_temporal_assessment[*]`, `test_chain_cross_paper_feedback_loop_is_reported_not_resolved` |
| Extraction outages and Gatekeeper failures are visible and never become graph edges | `test_failure_causal_extraction_outage_is_visible_downstream`, `test_failure_partial_causal_outage_counts_reconcile`, `test_failure_gatekeeper_failure_keeps_claims_out_of_graph` |
| Two edges are never composed into mediation; plainly negated or hedged mediation is rejected; cross-sectional or unknown designs give no direction | `test_held_two_edges_alone_never_yield_mediation`, `test_held_mediation_negated_or_hedged_rejected[*]`, `test_held_cross_sectional_or_unknown_design_cannot_support_direction[*]` |
| Corrupt graphs fail closed | `test_failure_corrupt_causal_graph_fails_closed[*]` |
| CB blinding: run output with spaced, zero-width or domain aliases is redacted; packets contain no identity, kind, collection record or salt; the ranking gate refuses with synthetic systems or a missing output; editing the sealed key is detected; thresholds cannot go below their floors; one bad submission refuses the whole intake | `test_chain_engine_answer_mentioning_own_identity_is_redacted_before_review[*]`, `test_secrets_competitive_salt_and_identity_absent_from_blinded_artifacts`, `test_chain_competitive_intake_of_engine_output_is_blinded_and_gate_refuses`, `test_failure_missing_competitor_output_fails_gate`, `test_held_ranking_gate_cannot_be_unlocked_by_editing_sealed_key`, `test_held_thresholds_cannot_be_lowered_below_floor[*]`, `test_failure_one_bad_submission_refuses_whole_intake` |
| Determinism: repeated full-product runs are byte-identical; input order does not change the audit, SR record IDs or the causal structure; CB scoring is reproducible for a seed | `test_determinism_*` |
| Scale: 2,000 records through engine + audit; 2,000 records through audit + SR + PRISMA; 2,000-edge causal analysis; 40 questions × 3 systems CB | `test_scale_*` |

## Per-feature assessment

- **Model-load diagnostics: sound, with one material gap.**
  - The core guarantee holds in every failure mode tried, through `run.json` and across disabled and failed states. A failed model never looks like a clean run inside the engine.
  - The sanitiser misses snake_case credential keys and Basic auth (DEFECT-2, high).
  - Degradation is lost once a run leaves the engine for the benchmark (DEFECT-14).
- **Representation audit: arithmetic and determinism are solid; semantic coverage is weaker than the doc implies.**
  - Denominators, Wilson intervals and order invariance held everywhere.
  - Two of its headline purposes fail open on realistic data: surfacing null findings (DEFECT-9) and surfacing under-represented geographies (DEFECT-8, "NA").
  - Its duplicate notion diverges from SR (DEFECT-10).
- **Causal extensions: structure and accounting are strong; the lexical guardrails are the weak point.**
  - Edge accounting, SCC and feedback reporting, order invariance and cross-paper merge all held at 2,000 edges.
  - The mediation and moderation gates accept null or non-significant findings (DEFECT-3 high, DEFECT-4) and loosely tied mediators (DEFECT-5).
  - They never check quotes against sources they were given (DEFECT-6).
  - Design classification grants temporal order to labels with no temporal content (DEFECT-7).
  - "Supported at claim level" should not be relied on until DEFECT-3, DEFECT-5 and DEFECT-6 are fixed.
- **Competitive benchmark: the integrity chain (freeze, commitment, gate) is the most robust part of the release.**
  - The tamper and gate attacks tried did not succeed.
  - In practice, the harness cannot currently benchmark the product under its own name (DEFECT-11, high).
  - Its blinding audit has a compound-name gap (DEFECT-13).
  - It mis-handles string years (DEFECT-12) and discards run health (DEFECT-14).
- **Systematic-review workflow: dedup and PRISMA arithmetic are rigorous and order-independent; integrity stops at the protocol.**
  - Screening results are trusted as given (DEFECT-16), so a complete export can be produced with no decisions.
  - The secret stripping is key-name-only and incomplete (DEFECT-15).

## Suite result

`/home/claude/runtests.sh <review-commit> ci-review` (non-root, umask 022): **2233 passed, 31 skipped, 38 xfailed** (1 warning, 33 subtests passed). That is 2,108 previously, plus the 125 passing cases added here; the 38 xfails are the pinned defects. Measured on d316dc0; this follow-up commit changes only this line.

## Resolution status (2026-12-13)

All 16 defects are fixed on `integration/formidable-roadmap-2026-12-13`. Each
strict-xfail test now passes as an ordinary test with its assertions unchanged.
Regression tests were added for every defect class.

| Defects | Fix branch | Commit |
|---|---|---|
| 1 | integration (engine DOI identity) | 57e7e11 |
| 2, 15, 16 | fix/defects-review-secrets-2026-12-13 (shared `secret_redaction.py`; PRISMA status re-derivation) | 0e54434 |
| 3–7 | fix/defects-causal-2026-12-13 | bfd7a77 |
| 8–10 | fix/defects-representation-2026-12-13 | 976e18a |
| 11–14 | fix/defects-benchmark-2026-12-13 | d8b18ca |

Still open (not defects in the shipped guarantees, but recorded limits):
- Fabricated decision rows from invented reviewers can't be detected without a
  signed or externally anchored reviewer log.
- `dataset_provenance`, `providers` and `link_validation` still use their own
  redaction patterns; they should move to `secret_redaction.py`.
- Fused alias spellings with no case or digit step (e.g. "workspaceenginegpt")
  are not redacted.
- Observations O-1 to O-4 are unchanged.
