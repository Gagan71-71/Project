# Causal source-context contract — `causal-source-context-v1`

Code: `src/sycophancy_search/causal_context.py`. Tests: `tests/test_causal_context.py`,
`tests/test_causal_evidence_run.py`.

This contract puts the existing Scientific Context Transformer (`scientific_context.py`,
schema `scientific-context-v1`) on the causal extraction path. It is not a second
transformer: study fields and claim readings come from
`scientific_context.build_context_packet` and `scientific_context.interpret_claim`. The
contract adds source normalization, eligibility, a paper-level packet, validation, guards
and stage telemetry around them.

## Where it runs

```
search_all (Crossref, Europe PMC, ...)            retrieval metadata kept on the record
  -> merge_records (dedup)                         unchanged
  -> engine._run_causal_extraction
       normalize_source_text(abstract)             markup -> text, char_map, both hashes
       classify_eligibility(record, relationships) R1-R4, design category, exclusion reasons
       selection_priority                          ranking uses design role + eligibility   [packet -> ranking]
       build_source_packet + validate_source_packet
       extract_causal_propositions(..., context=extraction_context(packet))              [packet -> extraction]
       adjudicate_causal_propositions(..., context_packet=packet, record_src=...)
           match_claim_relationship (before any model call)                           [packet -> matching]
           claim_context -> scientific_context.build_context_packet/interpret_claim
           gatekeeper payload["study_context"] = gatekeeper_context(packet, reading)  [packet -> gatekeeper]
           cap_evidence_tier / guard_relationship_type (lower only)
       build_causal_graph                          edges carry context_packet_id, target_relationships,
                                                   evidence_role, design_category
  -> scripts/ops/causal_evidence_run.py            per-relationship verdicts from edges' target_relationships,
                                                   selection, context telemetry, source hashes
```

Stages that intentionally do not take a packet: provider retrieval and `merge_records`
(the packet is built from their output) and the generic relevance ranker `score_papers`
(it ranks for the whole search; the causal selection order applies the packet's design and
eligibility on top of its score).

## Scope: targeted run vs generic search

`engine.run_search` also serves the app's generic search. The topic filter, the design
guard on causal labels, the 120-character abstract minimum and the missing-year exclusion
apply only when the caller passes `causal_relationships` (the hypertension → stroke run
does). The generic search keeps its existing contract (40-character minimum; future or
implausible years still excluded; the Gatekeeper still cannot raise the extractor's tier).
Extending the design guard to the generic search is a product decision listed in the
roadmap.

## Packet fields

Every reported field is `{"status": "reported", "value", "origin", "locators": [...]}`; an
absent one is `{"status": "not_reported"}`. A locator is
`{paper_id, field, section, char_start, char_end, quote}` and must satisfy
`text[char_start:char_end] == quote` on the normalized text.

| Key | Content |
|---|---|
| `schema_version`, `transformer_schema_version`, `contract` | `causal-source-context-v1`, `scientific-context-v1`, this file |
| `packet_id`, `paper_id` | `ctx-` + hash of paper id and normalized text; DOI/PMID-based id |
| `source` | doi, pmid, pmcid, providers, title, publication_year, url, venue, publication_type (None when absent) |
| `retrieval` | queries that found it, relevance score and band |
| `text` | evidence_id (`ev-…`), section, normalized_sha256, original_sha256, normalization_version, markup_removed, basis `ABSTRACT_ONLY` |
| `study` | design_category (one of nine), design_signals, design_stated (from the transformer), evidence_role, evidence_tier_cap, causal_label_allowed |
| `population`, `sample_size`, `comparator`, `time_window`, `limitations` | from `scientific_context.build_context_packet` |
| `exposure`, `outcome` | exposure.kind (`hypertension_exposure`, `chronic_bp_lowering_treatment`, `acute_bp_intervention`, `not_reported`); title wording, labelled as not verified |
| `statistical_anchors` | effect estimates with CI and p-value, each with a locator |
| `relationship_relevance` | question, topic_filter, target_relationships, eligible_relationships, per-relationship reasons, concepts |
| `eligibility` | eligible, exclusion_reasons |
| `missing_information` | transformer `missing_context` + `full_text` |
| `inferences` | fields derived by pattern matching, each labelled `inference_not_source_finding` |
| `validation` | status (`valid`, `invalid`, `provenance_failed`), errors, provenance_failures, missing_fields |

Design categories and roles: RCT, Mendelian randomization, observational, primary empirical
→ `primary`; animal/preclinical → `primary_preclinical`; systematic review/meta-analysis →
`synthesis`; narrative/scoping review, guideline/consensus → `secondary`; other →
`unclassified`. Only `primary`, `primary_preclinical` and `synthesis` edges count as
validated edges; the others are reported separately.

## Invariants (enforced and tested)

1. Every claim carries `paper_id`, `evidence_id`, `context_packet_id` and an exact quote.
2. Quotes must be substrings of the normalized text sent to the model; the Gatekeeper
   re-checks the quote, the source hash and the offsets before any model call
   (`evidence_quotation_mismatch`, `source_hash_mismatch`, `source_offset_mismatch`).
3. Normalization keeps a per-character map to the original (`original_span`) and hashes
   both texts. It never invents punctuation: headings become line breaks, superscript and
   subscript digits become Unicode super/subscripts.
4. Packet summaries are never quotes: only locator quotes are evidence.
5. Pattern-derived fields are listed in `inferences`.
6. Missing fields stay `not_reported`.
7. Each packet and claim belongs to one paper; the report never combines papers into a
   mediation chain (mediation needs a quote that states it).
8. Null, negated and contradictory claims are kept and reported (`CONFLICTING_CLAIMS`).
9. Tiers can only go down: the Gatekeeper cannot raise the extractor's tier, and the design
   caps both. In the targeted run a causal label from a design that cannot support it
   becomes an association, with the reason in `caveats`.
10. Each packet carries its schema version and validation status; an incompatible version
    is `invalid` and the paper is skipped with that reason.

## Telemetry

`ContextTelemetry.summary()` counts `entered_transformation`, `packets_created`,
`packets_valid`, `packets_invalid`, `packets_provenance_failed`, `transformation_errors`,
`passed_to_extraction`, `passed_to_gatekeeper`, `passed_to_ranking`,
`passed_to_relationship_matching`, plus missing fields and provenance failures.
`integration_status` is one of `TRANSFORMER_NOT_INVOKED`,
`TRANSFORMER_INVOKED_BUT_FAILED`, `NO_VALID_CONTEXT_PACKET`,
`VALID_PACKETS_NOT_PROPAGATED`, `CONSUMED_BY_EXTRACTION_ONLY`,
`CONTEXT_CONSUMED_DOWNSTREAM`.

Gatekeeper failure reasons: `timeout`, `model_call_failure`, `invalid_structured_response`,
`schema_validation_failure`, `usage_limit_reached`, `model_auth_failure` (the last two stop
the run), the three provenance mismatches, `invalid_claim_record`. Outcomes:
`valid_direct_causal_evidence`, `valid_qualified_association`,
`valid_null_or_contradictory`, `hypothesis_only`, `reverse_direction`,
`insufficient_evidence`; claims matched to no target relationship are
`rejected_relationship_mismatch` and cost no model call.

## Compatibility and cache

Adding `source_context` to the extraction payload and `study_context` to the Gatekeeper
payload changes their cache keys in `ClaudeCodeClient`: answers cached by earlier runs are
not reused for packet-bearing calls. Callers that pass no packet send the same payload as
before.

Model adjudication is not independent expert validation; every result says so.
