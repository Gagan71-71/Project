# Competitive benchmark programme (P4): harness design and validation

Date: 2026-12-13. Branch `feature/competitive-benchmark-2026-12-13`.
Source requirement: `docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md` (P4, "Important implementation boundaries" item 5, "Release principle").

**Status: harness only. No competitor outputs have been collected and no comparative result exists.** Every system used in the tests is a declared synthetic system. Synthetic results are software checks. They are not evidence about any product.

## 1. Research basis

| Practice | What we adopted | Source |
|---|---|---|
| Paired significance testing over topics in IR | We resample **questions** (topics) with replacement. All systems share the same resamples, so differences are paired. Bootstrap, randomisation and t-tests largely agree on IR data, so a percentile bootstrap is an accepted choice. | Smucker, Allan & Carterette, *A Comparison of Statistical Significance Tests for IR Evaluation*, CIKM 2007 ([PDF](https://ciir-publications.cs.umass.edu/getpdf.php?id=744), [page](https://uwaterloo.ca/data-systems-group/node/4915)); Urbano, Lima & Hanjalic, *Statistical Significance Testing in IR: Type I, II and III errors*, SIGIR 2019 ([arXiv 1905.11096](https://arxiv.org/pdf/1905.11096)) |
| Bootstrap over topics for evaluation metrics | Percentile CIs from B resamples (default 2000) with a fixed seed. A difference counts only when the paired 95% CI excludes zero. | Sakai, *Evaluating evaluation metrics based on the bootstrap*, SIGIR 2006 ([doi:10.1145/1148170.1148261](https://ir.webis.de/anthology/2006.sigirconf_conference-2006.69)) |
| Incomplete judgments | Unjudged units are **excluded** from denominators and reported as coverage. They are never counted as wrong. This matches the condensed-list policy already in `benchmark/score_large_corpus_adjudication.py` (Sakai 2007). | Sakai 2007, as cited in the existing scorer |
| Human relevance assessment and assessor disagreement | Assessors disagree a lot, yet relative system comparisons are fairly stable. We therefore require ≥2 independent reviewers, adjudication of disagreements and reported agreement. LLM judges are not accepted as gold. | Voorhees, *Variations in relevance judgments and the measurement of retrieval effectiveness* ([NIST](https://nist.gov/publications/variations-relevance-judgments-and-measurement-retrieval-effectiveness)); Soboroff, *Don't Use LLMs to Make Relevance Judgments*, 2024 ([arXiv 2409.15133](https://arxiv.org/html/2409.15133v2)) |
| Chance-corrected agreement | Cohen's kappa is reported as the mean over reviewer pairs (reusing `scientific_assurance.adjudicate_reviewer_labels`). Fleiss' kappa covers multiple raters. The gate uses Fleiss' kappa with a default floor of 0.4 ("moderate" on the Landis & Koch scale), and configuration can raise that floor but not lower it below 0.2. | Cohen 1960; Fleiss, *Measuring nominal scale agreement among many raters*, Psychol. Bull. 1971 ([record](https://swov.nl/en/publicatie/measuring-nominal-scale-agreement-among-many-raters); worked example reproduced in tests from [Wikipedia: Fleiss' kappa](https://en.wikipedia.org/wiki/Fleiss%27s_kappa)) |
| Abstention-aware QA scoring | Every answered-or-abstained question is graded *correct*, *partially correct*, *incorrect* or *abstained*. These four rates partition the questions. We also report `correct_given_attempted`. An abstention is neither correct nor wrong. | Wei et al., *Measuring short-form factuality in LLMs (SimpleQA)*, 2024 ([arXiv 2411.04368](https://arxiv.org/html/2411.04368v1), [OpenAI](https://openai.com/index/introducing-simpleqa/)) |
| Blinding | Reviewers see allow-listed fields under opaque output IDs. Item order is shuffled per reviewer. System identity is held only in a separate sealed key that is committed to by hash. This follows TREC-style pooled assessment, where judges see pooled documents rather than per-system runs. Pool depth and incompleteness limits are discussed by Zobel. | Voorhees (above); Zobel, *How reliable are the results of large-scale IR experiments?* SIGIR 1998 ([PDF](https://www.cs.cornell.edu/courses/cs574/2002fa/assignments.org/zobel-sigir98.pdf)) |

## 2. Design

The shared logic is in `src/sycophancy_search/competitive_benchmark.py`. The CLI is `benchmark/competitive_benchmark_programme.py`. Neither adds a runtime dependency.

1. **Freeze** (`freeze_question_set`). Each question has `question_id`, `text`, `topic`, `time_cutoff` (ISO date, not after the freeze) and `corpus_constraints`. Every record is canonical-JSON SHA-256 hashed, along with the set and the whole manifest. `verify_question_manifest` detects manifest tampering, a backdated `frozen_at_utc`, edited questions and changes to set membership.
2. **Blinded intake** (`register_outputs`). The intake fails closed on the **whole batch** if any submission is invalid, because dropping bad rows one at a time would allow selective collection. Each submission must:
   - be collected strictly after the freeze and no later than registration, with timezone-aware timestamps;
   - include `question_text_as_asked`, identical to the frozen text;
   - set `abstained` explicitly, and record an empty answer as an abstention;
   - carry a collection record (competitor: date, `product_version`, `plan`, `collection_method`).

   Synthetic systems must be declared `system_kind: "synthetic"` with `synthetic_disclosure: true`.

   Output IDs are HMAC-SHA256(secret salt, system and question) and are sorted by ID, so neither the IDs nor their order carry system information. Declared aliases of **all** systems are redacted from answers and from citation titles, DOIs and statements. Matching is confusable-folded and robust to separators. Metadata and URLs are dropped. Citations whose `year` falls after the question cutoff are flagged.

   The result is two files. `intake.json` is the blinded side. `sealed_key.json` holds identity, collection records and redaction counts, and the intake commits to its hash.
3. **Reviewer packets** (`build_reviewer_packets`). Each of the ≥2 distinct reviewers gets their own packet: an allow-list of question, answer, citations and the units to label, shuffled with a per-reviewer seed. `audit_packet_blinding` must pass before a packet is released. It checks for forbidden keys, any alias of any system and opaque system IDs. A packet that fails the audit is refused, never "best-effort" redacted.
4. **Gold labels** (`resolve_gold_labels`). Label dimensions:

   | Dimension | Labels |
   |---|---|
   | relevance | `0` / `1` / `2` |
   | finding_extraction | `correct` / `partially_correct` / `incorrect` |
   | contradiction_detection | `correct` / `missed_contradiction` / `false_contradiction` / `not_applicable` |
   | missing_key_evidence | `none_missing` / `some_missing` / `key_missing` |
   | citation_correctness (per citation) | `exists_and_supports` / `exists_not_supporting` / `does_not_exist` / `unverifiable` |

   The following are rejected outright (`ValueError`): malformed labels, unknown units, and one reviewer labelling a unit twice (including case or whitespace variants of the same ID).

   These labels are excluded and reported: labels not tied to a blinded packet issued to that reviewer, labels from reviewers or adjudicators listed as exposed to system identity, and labels on abstained items.

   Reconciliation reuses `adjudicate_reviewer_labels`. A unit needs two distinct reviewers who agree, or an independent attested third adjudicator. Everything else stays unresolved.
5. **Scoring** (`score_programme`). For each system it reports:
   - the 10 metrics with percentile bootstrap CIs over questions;
   - per-topic slices with their own CIs;
   - paired differences on the primary metric (default `correct_rate`; direction-aware for lower-is-better metrics);
   - failure examples (incorrect finding, missing key evidence, contradiction errors, fabricated citation);
   - counts: abstained, attempted, unjudged, missing outputs, post-cutoff citations, redactions;
   - gold coverage per dimension and agreement per dimension.

   Scoring re-verifies the manifest, the intake hash, the sealed-key commitment and synthetic labelling, and that the gold labels were resolved against this intake.
6. **Ranking gate** (`evaluate_ranking_gate`). A ranking claim is emitted only if every check passes:
   - ≥ `min_questions` questions (default 30, floor 10);
   - ≥2 systems;
   - every system answered or abstained on every question;
   - gold coverage ≥ `min_gold_coverage` for every system and dimension (default 0.9, floor 0.8);
   - Fleiss' kappa defined and ≥ `min_kappa` for every labelled dimension;
   - ≥ `min_reviewers_per_unit` primary reviewers on every resolved unit;
   - reviewer independence and conflict-of-interest attestations;
   - **no synthetic systems**.

   Otherwise the report says `insufficient evidence for a ranking claim (failed: …)`. Thresholds can be raised but not lowered below their floors. When the gate passes, systems are put into tiers, and a new tier starts only where the paired CI separates neighbouring systems.
7. **Synthetic labelling everywhere.** The intake, every packet, the report JSON (`evidence_class`, `synthetic_notice`) and the Markdown report (banner at top and bottom) all carry the synthetic notice. Every system name and failure example is suffixed `[SYNTHETIC]`. Packets state only that synthetic systems are present, never which items they produced.

## 3. Running it with real competitor outputs

Use a work directory **outside** `benchmark/` and `data/`, because those trees are pinned by `FIXTURE_MANIFEST.json`.

```bash
B=benchmark/competitive_benchmark_programme.py; W=~/p4_run
# 1. Freeze BEFORE anyone queries any system. Commit/archive manifest.json (e.g. git commit) so the freeze time is externally evidenced.
python $B freeze --questions questions.jsonl --output $W/manifest.json
# 2. Collect manually: for each system x question record collected_at_utc (with offset), product_version, plan,
#    collection_method, question_text_as_asked (verbatim), abstained, answer_text, citations[{doi,title,statement,year}].
#    systems.json lists system_label, system_kind (this_workspace|competitor|synthetic) and identifying aliases
#    (product names, domains, branded feature names). Prefer specific aliases ("consensus.app", "Consensus Meter")
#    over common words, because every match is redacted.
python $B intake --manifest $W/manifest.json --systems systems.json --submissions outputs.jsonl \
                 --out-dir $W --sealed-key /secure/location/sealed_key.json      # random salt if --salt omitted
# 3. One packet per reviewer; send each reviewer ONLY their own packet_<id>.json. Never share the sealed key.
python $B packets --manifest $W/manifest.json --intake $W/intake.json --sealed-key /secure/location/sealed_key.json \
                  --reviewers alice,bob,carol --seed 20261213 --out-dir $W/packets
# 4. Reviewers return labels (CSV/JSONL: unit_id, dimension, label, reviewer_id, packet_sha256,
#    qualified_expert, independence_attested, conflict_of_interest_declared). Disagreements go to an independent
#    adjudicator: adjudications.json {"<unit_id>::<dimension>": {reviewer_id, label, attestations...}}.
#    List anyone who saw system identity in unblinded.json.
python $B score --manifest $W/manifest.json --intake $W/intake.json --sealed-key /secure/location/sealed_key.json \
                --packet-registry $W/packets/packet_registry.json --labels labels.csv \
                --adjudications adjudications.json --unblinded-reviewers unblinded.json \
                --seed 20261213 --out-dir $W/scored
```

Every step refuses to overwrite existing files and exits with `REFUSED: …` on any integrity violation.

## 4. Synthetic validation coverage

`tests/test_competitive_benchmark_programme.py` contains **189 parametrised cases**. All of them pass.

| Test type | Cases | Examples |
|---|---:|---|
| Unit | 45 | timezone-aware parsing, reviewer-ID normalisation, alias matching (spaced, punctuated, zero-width), question validation, threshold floors |
| Edge/boundary | 11 | one question, all abstain, ties (CI = [0,0]), zero gold labels, single system, no citations, missing output, unadjudicated disagreement |
| Adversarial | 61 | identity leaked in answer/metadata/URL/citation title, packet tampering, outputs before freeze or after registration, question edited/added/removed after freeze, backdated freeze, same reviewer twice, adjudicator = original reviewer, unissued/foreign/unblinded packets, exposed reviewers, fabricated citations, post-cutoff citations, undeclared synthetic, competitor without version/plan, weak salt |
| Property/invariant | 19 | blinding round-trips through the sealed key; metrics invariant to system relabelling/ID permutation; every CI contains its point estimate and stays in [0,1]; output-ID order carries no system order |
| Statistical correctness | 16 | Fleiss' kappa vs the published 14-rater example (κ = 0.2099); Cohen's κ = 0.4 hand case through the pipeline; Scott's π equivalence; hand-computed rates and partition; type-7 quantiles; exact bootstrap for {0,1}; paired-difference direction for higher/lower-is-better |
| Determinism | 5 | identical reports for one seed; only intervals change with a new seed; per-reviewer packet order; salt-dependent IDs; byte-identical reports across processes with different `PYTHONHASHSEED` |
| Integration | 7 | thresholds met but synthetic, so still no ranking; gate passes only when all checks hold; attestations; Markdown and packet labelling; topic slices; full CLI freeze → intake → packets → CSV labels → score |
| Failure modes (fail closed) | 15 | overwrite refusal, CLI `REFUSED`, mismatched key/registry/manifest, malformed labels and adjudications, bad reps/metric/thresholds, single-reviewer packets, single-reviewer labels |
| Gap regressions | 10 | see §5 |

## 5. Gaps found by the suite: symptom, root cause, fix, regression test

| # | Symptom | Root cause | Fix | Regression test |
|---|---|---|---|---|
| G1 | An output whose submission omitted `question_text_as_asked` was accepted, so a reworded question could slip through. | The asked-text check ran only when the optional field was present. | The field is now mandatory and must match the frozen text after whitespace normalisation. | `test_gap_question_text_as_asked_is_mandatory` |
| G2 | Editing `sealed_key.json` to change synthetic systems to `competitor` produced **"Ranking claim permitted"** with `evidence_class: real_collected_outputs`, confirmed by direct reproduction. Relabelling a system or reassigning an output also went undetected. | The sealed key was bound to the intake by intake hash only. Nothing bound the key's own contents, and identity and kind lived only in the key. | At registration the intake now stores `sealed_key_commitment`, the SHA-256 of the key body including a salt-derived secret nonce, so it cannot be guessed. Scoring re-verifies the commitment and checks that `contains_synthetic_systems` agrees with the key. | `test_gap_tampered_sealed_key_cannot_unlock_ranking[0-2]` |
| G3 | Homoglyph or fullwidth spellings of a system name (Cyrillic А/і/ѕ, fullwidth Ｓｉｍ) were neither redacted nor flagged by the packet audit. | Alias matching was ASCII-only. NFKC folding alone would not catch cross-script look-alikes. | A length-preserving `fold_confusables` (NFKC/NFKD single-char folding plus a Cyrillic/Greek look-alike table) is applied before matching. Matches are spliced out of the original text, and the audit scans folded text. | `test_gap_homoglyph_and_fullwidth_identity_leaks_are_redacted[0-3]` |
| G4 | Gold labels resolved for one intake could be scored against another. Metrics came out silently empty instead of the run failing. | The gold-result dict carried no binding to its intake. | `resolve_gold_labels` records `intake_sha256`, and `score_programme` refuses a mismatch. | `test_gap_gold_resolved_for_another_intake_is_refused` |
| G5 | Raising `min_reviewers_per_unit` to 3 was accepted but ignored, so the gate passed with 2 reviewers. | The threshold was validated but no gate check consumed it. | Gold resolution reports `min_primary_reviewers_per_resolved_unit`. The gate gains `min_reviewers_per_unit_met`, and that input has no default, so a missing value fails the check. | `test_gap_min_reviewers_threshold_is_enforced_not_just_validated` |

Three test-authoring errors were also corrected. None of them was a harness defect:

- The Fleiss chance-agreement expectation had used the rounded published value. The exact value is 4170/19600 = 0.21276, and κ = 0.2099 matched in both cases.
- Two paired-comparison tests assumed pair order by name. Pair order follows opaque IDs by design, which is part of the invariance to system permutation.
- A tamper case for G2 could be a no-op.

## 6. Honest limitations

- **No real results.** The harness has not been run on real competitor outputs. Nothing here supports any claim about how Formidable compares with any product.
- **Freeze time is self-declared.** Hashing detects later edits but cannot prove *when* the freeze happened. Archive or commit the manifest, for example in git or with a third party, before collection.
- **Blinding covers identity strings only.** Writing style, length, formatting and citation count can still reveal a system to an experienced reviewer. Alias redaction depends on the declared aliases. Common-word aliases over-redact, and undeclared brand phrases are not caught. The confusable table covers common Latin look-alikes, not the whole Unicode confusables list.
- **Abstention semantics.** Whether an output counts as an abstention is decided by the human collector. Abstained items get no labels, so a system cannot be penalised for missing key evidence on questions it declined.
- **Agreement.** Fleiss' kappa uses only units with the modal number of raters. Kappa is undefined, and the gate fails closed, when every label in a dimension falls in one category.
- **Statistics.** The tests use percentile bootstrap CIs over questions, with no multiplicity correction across metrics or topic slices. Topic slices with few questions have wide or degenerate CIs and are descriptive only. Tiering compares neighbouring systems only.
- **Corpus constraints** are frozen and shown to reviewers, but the only automatic check is the time cutoff, and only for citations with a `year`.
- **Operational.** `--salt` on the command line can end up in shell history, so prefer the random default. The sealed key must be stored where reviewers cannot reach it, and the harness cannot enforce that.

## 7. Shared files

No shared files were edited. No `FIXTURE_MANIFEST.json` entries are needed, because the harness adds only `.py`/`.md` files and all test fixtures are generated in memory or in `tmp_path`. Two follow-ups are suggested for the integrator: a `GAP_REGISTER.md` entry marking the P4 *harness* as built, with the competitive evaluation itself still open pending real collection and reviewers, and an optional README pointer to this document.
