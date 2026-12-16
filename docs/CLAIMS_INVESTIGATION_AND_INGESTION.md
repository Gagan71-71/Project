# Claim checks, investigations, synthesis and PDF ingestion

This page covers roadmap items 3.5 (claim verification CV-01 to CV-10), the M2
investigation journey (section 2.2 steps 1, 6, 7, 8 and gate G8) and 3.8
(document/PDF ingestion). It builds on `docs/CLAIM_VERIFICATION.md` (the checked
claim pipeline and the loopback-only local verifier from PR #185) and
`docs/FAST_PDF_EXTRACTION_AND_OCR.md` (native extraction with OCR fallback).

Everything here runs offline. Tests use mock verifiers and small PDFs generated
during the test run. No model is downloaded or called.

## Claim verification: what each item maps to

| ID | What exists now | Where | Tests |
|---|---|---|---|
| CV-01 | The verifier is a plug-in callable. The audit record stores the model name, model digest, prompt version, `min_confidence`, `top_k`, check-policy version, eligibility policy, and for every verifier call the claim part, evidence id, a digest of the exact passage sent, a digest of the full input, and the raw output or failure kind. | `claim_audit.py` (`RecordingVerifier`, `run_audited_claim_check`) | `tests/claims/test_claim_audit.py::test_cv01_*` |
| CV-02 | Eligibility policy: source type, publication-date window (optionally a required date), provenance (an identifier or document digest plus non-empty text), retraction, access (metadata only / not retrieved / not lawfully accessible are excluded), relevance (shared content words). Ineligible rows are listed with every reason and never reach the verifier. | `claim_eligibility.py`; `verify_claim_checked(..., eligibility=)` | `tests/claims/test_claim_eligibility.py` |
| CV-03 | Numbers, units and confidence intervals (from #185) plus denominators (`12 of 100`), sample sizes (`n = 120`), rate bases (`per 1,000` vs `per 100,000`), absolute vs relative framing, follow-up durations (`at 12 weeks`, `12-week`, days/weeks converted, months/years never converted) and calendar windows (`in 2019`, `between 2010 and 2015`). | `claim_scope_checks.py`, wired into `claim_checks.run_checks` | `tests/claims/test_claim_scope_checks.py` |
| CV-04 | Population and comparator (from #185) plus intervention and outcome substitution: the decisive quote must be about the claim's exposure and outcome. Active, passive and intransitive sentences are handled; a small synonym table (death/mortality, MI/heart attack, hospitalisation/admission) avoids obvious false blocks. Structured `pico` on an evidence row overrides the lexical guess. | `claim_scope_checks.py` | same |
| CV-05 | Causal overstatement against observational/associational evidence (from #185) plus certainty upgrade: an unhedged causal claim resting on a quote that says the effect "may" occur or is "suggested" is capped. | `claim_checks.py`, `claim_scope_checks.py` | same |
| CV-06 | Negation and direction flips (from #185); now also exercised through the verifier pipeline. | `claim_checks.check_polarity` | `test_verifier_support_is_overridden_or_capped` |
| CV-07 | Each claim part carries `disagreement`: supporting sources, contradicting sources, `sources_disagree`, and verifier positions that the deterministic checks overrode (with the restrictions that overrode them). The `conflicting` outcome keeps both sides' references. | `claim_verification._disagreement` | `test_cv07_*` |
| CV-08 | Every evidence reference has the exact quote, identifier, page/section/character locator (from #185) and now `provenance`: document SHA-256, SHA-256 of the checked text, page-text SHA-256 and retrieval/version fields supplied with the row (`retrieval_version`, `retrieved_at`, `source_version`, `index_version`, `extraction_method`, `ingestion_version`). | `claim_checks.evidence_provenance` | `test_cv08_quote_level_provenance_in_references` |
| CV-09 | `unverified` when there is no verifier, the verifier is unavailable, every verifier output is invalid, or no evidence survives eligibility. | `claim_verification.py` | `test_abstains_when_verifier_unavailable_or_missing`, `test_cv09_*` |
| CV-10 | Self-contained audit record (claim input, evidence set as supplied with per-row and set digests, verifier configuration, verifier calls, full output, timestamp). `record_sha256` excludes the timestamp. `verify_audit_record` detects edits; `replay_claim_audit` re-runs on the stored inputs, by default feeding back the recorded verifier outputs (no model needed), and lists differences per claim part. Records are saved to and loaded from the workspace store (`claim_audit` artefacts) and verified on load. | `claim_audit.py` | `test_cv10_*` |

The check policy version is now `formidable-claim-checks-v2` because the new
flags change outcomes. New flags:

| Flag | Strength |
|---|---|
| `denominator_mismatch`, `sample_size_mismatch`, `rate_base_mismatch`, `absolute_relative_mismatch`, `time_window_mismatch`, `intervention_mismatch`, `outcome_mismatch` | blocking |
| `denominator_not_found`, `time_window_not_found`, `intervention_not_found`, `intervention_scope_differs`, `outcome_not_found`, `outcome_scope_differs`, `certainty_upgrade` | capping |

The recommended entry point is `run_audited_claim_check(claim, evidence,
verifier=..., eligibility=EligibilityPolicy(...))`. It applies the default
eligibility policy when none is given. `verify_claim_checked` keeps its old
behaviour unless `eligibility=` is passed.

## Investigation journey (M2 steps 1, 6, 7, 8)

The roadmap text for section 2.2 was not available in the repository. This
work reads the steps as follows:

1. **Ask (step 1):** `investigation.create_investigation(store, project_id,
   question, scope=, settings=)` stores an `investigation` artefact with an id,
   the question, scope, settings and their digest, a timestamp, and an event log
   that starts with `investigation_created`. Credential-named keys and
   secret-shaped values are removed from settings and event data before saving.
2. **Check claims (step 6):** `attach_claim_audit` saves a claim audit record and
   logs `claim_audit_recorded` with its digest and outcome.
3. **Synthesise (step 7):** `investigation_synthesis.build_synthesis(question,
   audit_records, documents=, settings=)`.
4. **Save and compare (step 8):** `attach_synthesis` saves the synthesis and logs
   its content, input and config digests. `compare_syntheses` checks
   repeatability.

The event log is hash-chained (each event stores the previous event's digest).
`verify_investigation_log` detects edited, reordered or removed events, and
`record_event` refuses to append to a log that fails verification. The chain
catches careless or accidental edits. It is not a signature and does not prove
who wrote an event. Every update keeps the previous payload as a store
revision.

### Synthesis sections

| Section | Contents |
|---|---|
| `observed_facts` | Verbatim, verified quotes from sources, with the claim part they bear on and whether they support or contradict it. These show what the sources say; they are not findings. |
| `interpretations` | Automated outcome per claim part where evidence took a position (supported, partially supported, contradicted, conflicting), with reasons and citations. |
| `uncertainty` | Partially supported, insufficient and conflicting parts, with the restrictions that capped them. |
| `contradictory_evidence` | Contradicted or conflicting parts with both sides cited, and verifier positions the checks overrode. |
| `missing_evidence` | Claim parts nobody could check, evidence excluded by eligibility (with reasons and identifiers), snippets kept as context only, document pages with no usable text (with OCR status), and documents that were not ingested. |

Each item has an `item_id` (a digest of its content) and `citations`.

### Repeatability (G8)

`run_metadata` holds `config` and `config_sha256` (settings and per-claim
verifier configuration), `versions` and `versions_sha256` (synthesis schema,
package, check and eligibility policy, ingestion versions), and `inputs` and
`inputs_sha256` (question, claim text and evidence set digests, document and
ingestion-record digests). It also holds the digest of a reproducibility
manifest built with `scientific_assurance.build_reproducibility_manifest`, and
the audit-record digests (kept apart from the inputs because they include
verifier outputs).

`content_sha256` covers the sections only, so timestamps do not affect it.
`compare_syntheses(a, b)` returns one of these verdicts:

* `repeatable`: same inputs, configuration and versions, and identical output.
* `explained_difference`: the output differs, and each cause is listed:
  `inputs_changed`, `configuration_changed`, `versions_changed` (each with the
  changed keys) or `verifier_outputs_changed` (same inputs and configuration
  but different recorded verifier outputs).
* `unexplained_difference`: same frozen inputs, configuration and versions, but
  different output. This fails the gate.

The result also lists which section items appear in only one of the two
syntheses.

## PDF ingestion (3.8)

`document_ingestion.ingest_pdf(bytes_or_path, file_name=, limits=,
ocr_if_needed=)` never raises for a bad document. It returns a record with a
`status`, `reasons`, per-page records and evidence chunks.

### Support matrix

| Input | Behaviour | Evidence produced | Test |
|---|---|---|---|
| Born-digital | Native text per page; `page_kind: born_digital_text`, `ocr_status: not_needed`. | Chunks with page, offsets, page-text digest and document digest. | `test_born_digital_page_provenance_and_chunks` |
| Scanned (image only) | OCR is tried only for sparse pages. Without an OCR engine the page is `image_only_no_text` with `ocr_status: unavailable`; an OCR error is `failed` with the error text; OCR off is `not_attempted`. | None from pages without usable text. OCR text, when produced, is marked `text_origin: ocr_unverified`. | `test_scanned_page_without_ocr_engine_produces_no_evidence`, `test_ocr_failure_is_exposed`, `test_ocr_text_is_marked_unverified`, `test_ocr_not_attempted_when_disabled` |
| Mixed | `document_kind: mixed`; text pages and scanned pages are reported separately (`pages_with_text`, `pages_without_text`). | Only from pages with text. | `test_mixed_document_keeps_native_page_and_flags_scanned_page` |
| Encrypted | `rejected_encrypted`. Never decrypted; no password is tried. | None. | `test_encrypted_pdf_is_refused_not_decrypted` |
| Malformed / truncated / not a PDF | `rejected_malformed` or `rejected_not_pdf` (parser errors are caught and reported). A truncated file that a parser can recover still has every chunk tied to the bytes supplied. | None if refused. | `test_malformed_and_non_pdf_inputs_fail_safely`, `test_truncated_pdf_fails_safely` |
| Very large | `rejected_too_large` (bytes, checked before reading a path) or `rejected_too_many_pages`; pages over `max_page_chars` are not chunked. | None if refused. | `test_too_large_by_bytes_and_by_pages`, `test_page_char_limit_blocks_chunking` |
| Decompression bomb | Before any parser runs, every Flate stream is inflated with a hard output bound, and the output is discarded as it is produced. Refusal happens on the per-stream size, the total size, the compression ratio or the number of streams. | None. | `test_decompression_bomb_refused_before_parsing`, `test_default_limits_refuse_oversized_stream` |
| Tables and figures | Detected tables are counted with their bounding box; captions (`Table 2:`, `Figure 1.`) are located. All are marked `semantic_interpretation: not_performed`, and table cells are `layout_detected_unverified`. | Caption text stays ordinary page text. | `test_tables_and_captions_not_semantically_interpreted` |
| Prompt-injection text | Every page and chunk is `untrusted_source_text: true`. Instruction-like wording and hidden bidirectional or zero-width characters are flagged. The text is kept exactly so its digests still match, and the claim checks block support from such a source. | Chunks are flagged `instruction_like_text`. | `test_prompt_injection_text_is_flagged_and_cannot_support` |

Default limits (`IngestionLimits`): 50 MB, 2,000 pages, 64 MB per inflated
stream, 512 MB total, compression ratio 1,000:1 (checked above 8 MB),
500,000 characters per page.

### Provenance link

The record and every chunk carry the original document's SHA-256, the page
number, the page-text SHA-256 and character offsets (`derived_from`).
`verify_derived_text(original_bytes, record, chunk)` confirms that a chunk is
exactly the stated slice of the stated page of those bytes.
`save_ingested_document` stores the original bytes (content-addressed, via
`WorkspaceStore.save_document`) and the ingestion record, both keyed by the
document digest. Rejected documents keep only their record, so an
investigation can show what could not be used and why.

## Limits and what is not done

* All checks are lexical. Intervention/outcome extraction looks at the first
  effect verb, so unusual phrasing can be missed or blocked. Errors land on
  the conservative side: they block or cap support and never create it.
* **Live verifier: BLOCKED_EXTERNAL.** It needs Ollama running on the owner's
  Mac with a model installed, and `SYCO_LOCAL_VERIFIER_URL` /
  `SYCO_LOCAL_VERIFIER_MODEL` set. Every test uses mock verifiers.
* **Real OCR: not verified in CI.** The Tesseract binary is not installed in
  the test environment, so `test_real_ocr_when_engine_installed` is skipped
  and scanned pages are reported as `unavailable`. OCR success is only
  simulated in tests.
* There is no in-process wall-clock timeout. The byte, page, stream and
  per-page limits bound the work instead.
* Verifier accuracy and calibration against human-adjudicated claims are
  **DEFERRED** (they need reviewer labels). Synthesis items are automated and
  advisory.
