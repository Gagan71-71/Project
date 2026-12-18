# Independent scientific adjudication dataset kit

This directory contains the operational dataset workflow for Formidable's scientific-assurance benchmark. It prepares a DOI-held-out evaluation set, exports blind review packets, validates reviewer attestations and disagreement resolution, checks source provenance, and computes metrics through the existing `scientific_assurance` policy.

**This kit does not contain real scientific cases or reviewer labels.** The templates are empty by design. Only source-grounded records and genuine independent human reviews can populate the dataset.

> Evaluation policy (2026-12-17): this human-review kit is optional and not a required gate for the current programme. Comparative evaluation uses the blinded LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. LLM-panel labels must never be entered here as human reviews.

## Required separation

1. **Freeze before evaluation.** Collect candidate case metadata and DOI values in `cases.jsonl`. Run `freeze` before model evaluation or prompt/policy tuning. Archive the generated split manifest and do not regenerate it after seeing results.
2. **Blind review.** Export the test packet. Give each reviewer a separate copy. Packets omit model predictions, confidence and system identity. Reviewers must not see one another's labels or the model output.
3. **Independent labels.** Two qualified reviewers label each case independently. Each records qualification basis, independence attestation, conflict-of-interest disclosure, rationale and confidence. Confidence must have a consistent interpretation.
4. **Third reviewer.** Disagreements require a distinct, qualified, independent third reviewer. A bare adjudicated label is rejected.
5. **Evidence grounding.** Each case must point to an evidence record with matching DOI, exact quotation, SHA-256, page/section and character offsets. Source evidence must be retained with the dataset.
6. **Held-out scoring.** Evaluate only cases whose DOI belongs to the frozen test split. Supply the actual model-run start timestamp; it must be later than the split freeze timestamp.

Reviewer declarations are auditable attestations, not external identity or credential verification. The research owner must independently verify reviewer qualifications and conflict declarations outside this tool.

## Input files

### `cases.jsonl`

One JSON object per claim-level case. Required fields:

- `case_id`: unique stable case identifier.
- `doi`: canonical DOI (all cases from one DOI remain in one split).
- `dataset_type`: `real_adjudicated` only for genuine source-grounded human-review cases.
- `research_question`, `claim_text`: blinded reviewer context.
- `predicted_label`: system prediction, not shown in the blind packet.
- `confidence`: calibrated-probability-like model confidence in [0,1], with documented semantics. The evaluation command also records model ID, model-config hash, exact prompt hash, code revision and random seed.
- `evidence_id`, `exact_quote`, `source_sha256`, `page`, `section`, `char_start`, `char_end`.
- `full_text_available`, `analysis_scope`.

### `evidence.jsonl`

One source record per evidence ID with `evidence_id`, `doi`, `text`, `source_sha256`, `page`, and `section`. The exact quote and offsets must match the supplied source text.

### `reviews.csv`

Use `reviews.template.csv`. One row per reviewer per case. Allowed labels:

`direct_causal`, `empirical_effect`, `causal_effect_estimate`, `association`, `association_correlation`, `null_no_effect`, `hypothesis_speculation`, `reverse_direction`, `insufficient_or_ambiguous`.

The qualification, independence and COI fields must be explicit true/false values. `conflict_of_interest_declared` records that a declaration was completed; `conflict_details` is its content and must be exactly `none` (or `no conflict`, `no conflicts`, `none declared`) for an unconflicted reviewer. Any other text is treated as a disclosed conflict and the evaluation stops so the case can be reassigned; the text itself is never printed. Do not use one reviewer ID for two different people or share review files before submission.

### `adjudications.csv`

Use `adjudications.template.csv`. Required only for disagreements. The third reviewer must have an ID distinct from both primary reviewers and must provide the same attestations.

## Commands

From the repository root:

```bash
# 1. Freeze DOI groups before model evaluation. Do not overwrite the manifest.
python benchmark/prepare_scientific_adjudication_dataset.py freeze \
  --cases data/scientific_assurance/cases.jsonl \
  --evidence data/scientific_assurance/evidence.jsonl \
  --output data/scientific_assurance/doi_split_manifest.json

# 2. Export a blind packet containing test-split source context, not predictions.
python benchmark/prepare_scientific_adjudication_dataset.py packet \
  --cases data/scientific_assurance/cases.jsonl \
  --evidence data/scientific_assurance/evidence.jsonl \
  --split-manifest data/scientific_assurance/doi_split_manifest.json \
  --output data/scientific_assurance/reviewer_packet.csv

# 3. After two independent reviews and third-reviewer adjudication, evaluate.
python benchmark/prepare_scientific_adjudication_dataset.py evaluate \
  --cases data/scientific_assurance/cases.jsonl \
  --evidence data/scientific_assurance/evidence.jsonl \
  --reviews data/scientific_assurance/reviews.csv \
  --adjudications data/scientific_assurance/adjudications.csv \
  --split-manifest data/scientific_assurance/doi_split_manifest.json \
  --model-run-started-at 2026-12-12T12:00:00Z \
  --model-id YOUR_MODEL_ID \
  --model-config configs/evaluation-model.yaml \
  --prompt-file prompts/scientific-evaluation.txt \
  --research-question "Causal claim classification on held-out DOI cases" \
  --code-revision FULL_GIT_COMMIT_SHA \
  --random-seed 20261212 \
  --output artifacts/scientific_assurance_evaluation
```

Replace the example timestamp with the recorded start time of the actual model run. It is not a free-form claim: retain run metadata and logs.

## Outputs and acceptance

- `reviewer_adjudication.json`: reviewer agreement, resolved labels and unresolved disagreements.
- `heldout_adjudicated_cases.jsonl`: test-only cases with adjudicated labels.
- `scientific_evaluation.json`: per-class metrics, confusion matrix, false causal-upgrade rate, grounding and calibration.
- `dataset_manifest.json`: input SHA-256 hashes, model/prompt/config hashes, code revision and acceptance status.
- `reproducibility_manifest.json`: content-addressed model, prompt, software, paper and evidence provenance.

Scientific acceptance eligibility remains false unless all existing gates pass: real-adjudicated test cases, frozen DOI test membership, two qualified independent reviewers with COI declarations, reviewer agreement, exact evidence provenance, and complete confidence values. This is still not external verification of credentials or proof of corpus-wide accuracy.

## Governance

- Keep reviewer identity/contact data outside the public repository; use pseudonymous reviewer IDs in the dataset.
- Store the signed/controlled reviewer attestation records in an access-controlled location. Do not commit personal information or confidential source PDFs.
- Preserve the frozen split manifest and source snapshots. Any change to case membership requires a new dataset version and new frozen split.
- Report unresolved cases and coverage; never silently drop disagreements or count unjudged cases as negative.
- Do not tune against the test set. Use train/development DOIs for development and reserve test DOIs for one final evaluation.
