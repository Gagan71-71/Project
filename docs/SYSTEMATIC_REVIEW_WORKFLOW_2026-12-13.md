# Systematic-review workflow (P2), 2026-12-13

Status: engineering feature. It is validated only on **synthetic engineering data**. The tests check workflow integrity: accounting, provenance, reviewer independence and fail-closed behaviour. They do **not** show that a real review built with these tools is of good quality.

Code: `src/sycophancy_search/systematic_review.py`. This extends the existing module. The legacy functions `validate_protocol`, `adjudicate_screening`, `prisma_flow`, `validate_extraction_rows` and `deduplicate_records` keep their names and output keys, because `app.py` and `research_intelligence_workflows.py` use them.
Tests: `tests/test_systematic_review_workflow.py` (251 synthetic cases). `tests/test_systematic_review.py` is unchanged and still passes.

## 1. Research basis

| Requirement | Source | What we took from it |
|---|---|---|
| PRISMA 2020 flow stages | Page MJ et al. *The PRISMA 2020 statement*. BMJ 2021;372:n71, doi:10.1136/bmj.n71. We used the official flow-diagram template ("new systematic reviews, databases and registers only"), e.g. https://pressbooks.nebraska.edu/app/uploads/sites/299/2022/08/prisma-flow-diagram-template.docx | Boxes: records identified (per database/register) → records removed before screening (duplicates) → records screened → records excluded → reports sought for retrieval → reports not retrieved → reports assessed for eligibility → reports excluded *with reason counts* → studies included in review **and** reports of included studies. Studies and reports are counted separately. |
| Dual independent screening; documented decisions; reasons; study is the unit | Cochrane MECIR conduct standards C39–C42: https://www.cochrane.org/authors/handbooks-and-manuals/mecir-manual/standards-conduct-new-cochrane-intervention-reviews-c1-c75/performing-review-c24-c75/selecting-studies-include-review-c39-c42 (content retrieved from a localized mirror of this page) | C39: at least two people independently decide eligibility, with a disagreement process defined in advance. Dual title/abstract screening is ideal but not mandatory. C41: document decisions for **all** records identified, in enough detail for a flow diagram, with at least one explicit reason per excluded study. C42: collate multiple reports so the study is the unit. |
| Deduplication practice | McKeown S, Mir ZM. *Considerations for conducting systematic reviews: evaluating the performance of different methods for de-duplicating references*. Syst Rev 2021;10:38, doi:10.1186/s13643-021-01583-y (https://pmc.ncbi.nlm.nih.gov/articles/PMC7827976/) | Automated deduplication tools differ in both missed duplicates and false merges, so the conservative choice is to auto-merge only exact identifiers and send uncertain pairs to a human. We cite this paper for that design principle only and do not reproduce its numbers. |
| Gap being closed | `docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md` (P2, systematic-review row); Elicit systematic-review documentation listed there | Protocol, dedup log, dual review, exclusion-reason audit, PRISMA flow, reproducible export. |
| Protocol amendments | PRISMA 2020 checklist items 24a–c (registration, protocol, amendments) in Page et al. 2021 (recalled from the checklist, not re-fetched in this session) | Changes to a registered protocol must be reported as amendments, not made silently. Here, every change is a versioned, rationale-bearing amendment in a hash chain. |

## 2. Design

The design is the smallest change that fits the existing architecture: pure functions, deterministic dict outputs, and `SystematicReviewError` (a `ValueError`) whenever the alternative would be silently dropping or corrupting a record. Existing primitives are reused rather than copied:

- `scientific_assurance.validate_claim_provenance` validates every extraction cell (DOI, exact quote, source hash, page, section, character span).
- `scientific_assurance.adjudicate_reviewer_labels` computes the screening agreement (Cohen's κ / pairwise κ).
- `scientific_assurance.build_reproducibility_manifest` / `verify_reproducibility_manifest` build and check the export run manifest.
- `scientific_assurance._canonical_doi` and `_safe_metadata` handle DOI normalisation and strip credential-like keys from the export.
- `dataset_provenance._timestamp` validates timezone-aware timestamps.

| Stage | API | Key rules |
|---|---|---|
| Protocol | `register_protocol`, `amend_protocol`, `verify_protocol_record`, `protocol_exclusion_reasons` | Registration requires all `REQUIRED_PROTOCOL_FIELDS` and freezes v1 with a SHA-256 of canonical JSON. An amendment needs a rationale, an actor, a non-backdated tz-aware timestamp and an actual change, and it is appended as vN with a chained `entry_sha256`. Verification recomputes every content and metadata hash, the chain links, the active pointer and `protocol_id`. A silent edit is reported as `protocol_edited_after_freeze`. Inputs are never mutated. |
| Deduplication | `deduplicate_records`, `apply_duplicate_decisions` | Auto-merge only on (0) byte-identical record content, (1) exact normalised DOI (URL/`doi:` prefixes, case, `%2F`, trailing punctuation), with no conflicting title, or (2) exact normalised title plus equal year (or both missing), with no DOI conflict. Transitive closure never joins two different DOIs. These pairs are **flagged** with `pending_human_decision` and not merged: near-duplicate titles (difflib ratio ≥ 0.90, same numeric tokens, not two different DOIs), same title with a different year, a missing year or a different DOI, and same DOI with conflicting titles. Every input index gets a `dedup_log` row. Only registered **human** reviewers can merge or keep flagged pairs, with a rationale, and each pair can be decided once. Record IDs (`SR-…`) come from member content hashes, so they are order-independent. |
| Screening | `screen_stage(protocol, "title_abstract"/"full_text", eligible_ids, decisions, reviewers, not_retrieved=)` | Reviewers come from a registry: `human`, or `ai` with a declared `model`. A human entry carrying model metadata is rejected. Each record needs ≥ 2 **distinct** primary reviewers (IDs are compared case- and space-insensitively), and at least one must be human. A disagreement, or a full-text exclusion-reason disagreement, needs a **distinct human** adjudicator with a rationale. AI cannot adjudicate. A decision is rejected if its `reviewer_type` contradicts the registry, if it is under a human ID but carries AI provenance keys, if its exclusion reason is not in the active protocol, or if it cites a protocol hash that is not the active version. One invalid decision blocks its record. Records without decisions stay `awaiting_screening`. Not-retrieved reports need a reason. |
| Extraction | `validate_extraction_schema`, `extract_records`, `correct_extraction_cell` | Typed schema (text/number/integer/boolean/category) with its own hash. Each cell needs verified quote/page/section/DOI/source-hash provenance. When offsets are omitted, the quote must occur exactly once. `not_reported` is explicit. Extraction is allowed only for records included at full text. AI-extracted cells are labelled and block release until a human confirms or corrects them. Corrections are append-only and keep the before-value and its hashes. |
| PRISMA 2020 | `build_prisma_2020_flow(dedup, ta, ft)` | Builds a per-input-record ledger in which every identified record has exactly one state. Counts are derived from the ledger, never typed in. Screening sets must equal the dedup set and the TA inclusions exactly, and both stages must use the same protocol hash, otherwise the call raises. Pending work, unresolved duplicate pairs and a missing full-text stage are reported as `blockers`, and the counts still reconcile. A complete flow is also checked by the legacy `prisma_flow` arithmetic. Studies are collated with `study_id`. |
| Export | `export_systematic_review(...)` | Produces canonical JSON plus six CSVs (dedup log, uncertain duplicates, screening decisions, extraction, PRISMA ledger, PRISMA counts), per-file SHA-256 hashes and a reproducibility manifest that self-verifies. CSV formula injection (`= + - @`) is neutralised and credential-like keys are stripped. Export refuses: a tampered protocol, screening under a superseded protocol, unreconciled counts, and extraction that does not cover exactly the included records. |

## 3. Synthetic validation coverage (251 cases, all synthetic engineering data)

| Test type | Cases | Examples |
|---|---:|---|
| Unit | 23 | registration, amendment, dual agreement, third-reviewer adjudication, correction trail |
| Edge / boundary | 16 | empty search, all excluded at TA, single record, identifier-less records, not-reported cells, multi-report study |
| Adversarial | 89 | DOI variants (8), near-duplicate titles, transitive DOI conflict, protocol edited after freeze (5+), same reviewer as both primaries (4 spellings), AI posing as human (5), AI adjudicator, exclusion reason not in protocol, quote not in source / page / section / DOI / hash mismatch (9), CSV formula injection (4), credential stripping |
| Property / invariant | 28 | dedup accounting always reconciles (12 random seeds), the PRISMA ledger accounts for every record and counts reconcile (15 seeds) |
| Determinism | 17 | dedup order independence (12 permutations), byte-identical export across runs, export independent of input order, schema hash stability |
| Integration | 8 | end-to-end pipeline, legacy `validate_protocol`/`prisma_flow`/`create_review_audit`, app-facing dedup keys, κ via `adjudicate_reviewer_labels`, manifest via `build_reproducibility_manifest` |
| Failure mode (fails closed) | 70 | malformed input, registry errors, screening configuration errors, a screening set that omits a record, stage protocol mismatch, refused exports, re-deciding a duplicate pair |

## 4. Gaps found during validation → root cause → fix → regression test

| # | Symptom | Root cause | Fix | Regression test |
|---|---|---|---|---|
| 1 | The end-to-end synthetic pipeline never reached `complete`: 15 spurious near-duplicate flags across 6 distinct records | Character-level similarity was dominated by shared template text ("Synthetic trial number N of intervention M"), and the check ignored identifiers. Numbered series (Part 1/Part 2, Phase 2/Phase 3) look like typos to difflib. | Near-duplicate flags now require identical numeric tokens, and pairs with two **different** DOIs are skipped (they are distinct publications; same-study reports are collated with `study_id`) | `test_regression_numbered_series_titles_not_flagged_as_near_duplicates`, `test_regression_near_duplicate_titles_with_distinct_dois_not_flagged` |
| 2 | Two byte-identical records with no DOI or title got the **same** `record_id` and were not merged | Identity keys used only DOI/title, but record IDs were derived from content hashes, so identical identifier-less rows collided | New rule 0 merges byte-identical records (`identical_record_content`), plus a defensive uniqueness check on IDs | `test_regression_identical_identifier_less_records_get_unique_ids_and_merge` |
| 3 | Re-applying a duplicate decision crashed with `KeyError` | The merged-away record was no longer in the retained set, and decisions were not append-only | Pairs that have already been decided are rejected with an explicit error | `test_regression_redeciding_a_duplicate_pair_is_rejected_not_crashing` |
| 4 | Records containing sets, NaN or arbitrary objects were accepted, and their identity hash fell back to `repr()` | `repr` of a set depends on `PYTHONHASHSEED`, so record IDs and dedup outcomes could differ between processes | Non-JSON records are rejected up front, so the hash is always over canonical JSON | `test_regression_non_json_record_values_rejected_for_reproducible_ids` |
| 5 | Near-duplicate detection took about 8 s for 3,000 numbered titles (quadratic in shared-token pairs) | Pairs were compared per record rather than per distinct title, with no cheap upper bounds | Compare distinct normalised titles only, block by numeric signature plus token, and use the exact length and character-multiset upper bounds before difflib. 3,000 numbered titles now take about 0.1 s. | `test_regression_numbered_titles_scale_without_quadratic_blowup` |
| 6 | Integer or empty record IDs passed to screening produced every decision as "not eligible", with confusing output | `str(record_id)` comparisons were made against non-string eligibility IDs | Screening requires non-empty string IDs (those assigned by dedup) | `test_regression_non_string_record_ids_rejected` |
| 7 | Credential-like keys in imported metadata (`api_key`, `access_token`) would appear in `review.json` | The export serialised the raw retained records | The export payload passes through `_safe_metadata` | `test_regression_export_strips_credential_like_metadata` |
| 8 | (Design check) Applying a human duplicate merge **after** screening could leave a stale screen | The screening set no longer matches the dedup set | Already fails closed in `build_prisma_2020_flow`; regression test added | `test_regression_human_merge_after_screening_invalidates_screening` |

Specification clarification found by tests: two records with the same DOI and title but different years are **merged**, because an exact DOI is the strongest identifier and online-first and print years often differ. The year discrepancy is recorded in the duplicate's `notes` (`test_same_doi_different_year_merges_with_audited_note`). Same title with different years and **no** DOI is flagged, not merged.

## 5. Limitations (honest)

- **Synthetic validation only.** Passing tests show the workflow enforces its rules. They do not show that screening decisions, deduplication recall/precision or extracted values are correct for any real review. No real corpus was used.
- **Hash chain, not signatures.** Someone with write access can rebuild a fully consistent forged chain. Detection then relies on anchoring the `protocol_id`/`active_sha256` externally (e.g. PROSPERO/OSF registration, a git commit or a timestamping service).
- **The reviewer registry is a trust boundary.** If an AI is registered as `human` with no model metadata, it cannot be detected. Decisions or registry entries that carry AI provenance keys or a contradictory `reviewer_type` are rejected.
- **Near-duplicate detection** uses difflib on normalised titles with a fixed 0.90 threshold. Recall and precision on real bibliographic exports have not been measured. It does not compare authors, journal or pages. Its worst case is still quadratic in distinct titles that share tokens and numeric signatures (about 10 s for 5k random-vocabulary titles that share common words).
- **Protocol amendments invalidate screening under the old version** (decisions must cite the active hash). This is conservative, but it forces re-screening after any amendment, even a non-eligibility one such as `search_date`.
- Only the "databases and registers" PRISMA 2020 template is covered. "Other sources" (citation searching, websites) and the updated-review template are not modelled, and neither are records excluded by automation tools before screening.
- The study-level collation (`study_id`) is caller-supplied and not verified.
- The `app.py` UI still calls the legacy functions and does not expose protocol registration, the human duplicate decisions, `screen_stage` or the export.

## Defect fixes 2026-12-13

### DEFECT-15 (medium): export leaked credential values

* **Root cause.** The export relied on `scientific_assurance._safe_metadata`,
  which removed keys matching `api.?key|token|password|secret|authorization|credential`
  and never looked at values. `passwd` and `aws_access_key_id` were not in the
  list. Credentials carried *inside* values (URL userinfo, `?access_token=`)
  were never examined, and the URL of a DOI-less record also became the
  manifest `identity`. Two redactors existed (this one and the model-diagnostics
  one) with different coverage, and neither was a superset of the other.
* **Fix.** `_safe_metadata` now delegates to the shared helper
  `secret_redaction.redact_secrets`, which is also used by model diagnostics.
  Secret-named keys are dropped (case/separator-insensitive: `passwd`,
  `Client-Secret`, `aws_access_key_id`, `session_token`, `cookie`, ...), and
  every string at any depth is scrubbed of secret-shaped substrings. Only the
  secret substring is replaced, so titles such as "Token-level secret sharing"
  and DOIs are kept. `build_reproducibility_manifest` scrubs `identity`, `doi`
  and `title`, and the CSV writer (`_csv_safe`) scrubs every cell.
* **Tests.** The four `test_defect15_sr_export_leaks_credentials` cases pass
  normally (strict xfail removed). The new file adds 7 export cases (nested
  keys, header values, a URL that becomes the manifest identity), a check that
  legitimate titles/DOIs/URLs survive, and a manifest self-verification check.

### DEFECT-16 (medium): PRISMA trusted hand-edited screening statuses

* **Root cause.** `build_prisma_2020_flow` and `export_systematic_review` read
  each screening row's `status` as given. Screening output is plain JSON, and
  the only integrity binding was on the protocol (hash chain). The rule that
  turns decisions into a status existed only inline in `screen_stage`, so
  nothing downstream could recompute it. Setting every `status` to `"include"`
  in a stage with zero decisions produced a complete, reconciled PRISMA flow
  and a `complete` export.
* **Fix.** The dual-review resolution rule is factored into
  `_resolve_screening_status`, used by `screen_stage` and by the new public
  `verify_screening_stage(stage)`. The verifier re-derives every row's status,
  `final_decision`, `exclusion_reason`, `resolved_by` and `adjudicator_id`
  from its recorded `decisions`. It also checks the stage `counts`, that rows
  cover exactly `eligible_record_ids`, and that `not_retrieved` appears only on
  full text, with a reason and no decisions. `build_prisma_2020_flow` (each
  stage, right after its coverage checks) and `export_systematic_review` (before
  PRISMA) raise `SystematicReviewError` on any mismatch. The error names the
  record, the stored status and the derived status.
* **Tests.** `test_defect16_forged_screening_status_yields_complete_prisma_export`
  now passes normally (strict xfail removed). The new file adds 13 cases:
  * forged includes with zero decisions, including forged counts;
  * a single reviewer, an unresolved conflict and AI-only primaries forged to
    include;
  * a status that contradicts unanimous decisions;
  * invalid decision values, tampering with counts only, `not_retrieved` forged
    on title/abstract, and an edited exclusion reason;
  * valid flows that must still be complete (including adjudication, exclusions
    and not-retrieved) and an honest in-progress flow.
* **Remaining limitation.** The verifier checks that statuses follow from the
  recorded decisions. It cannot detect forged decision rows (e.g. two
  fabricated human reviewers appended to a row), because the reviewer registry
  is not embedded in the stage output. Detecting that needs a signed or
  externally anchored decision log, the same trust boundary as the protocol
  hash chain.
