# Competitive benchmark programme (P4): harness design and validation

Date: 2026-12-13. Branch `feature/competitive-benchmark-2026-12-13`.
Source requirement: `docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md` (P4, "Important implementation boundaries" item 5, "Release principle").

**Status: harness only. No competitor outputs have been collected and no comparative result exists.** Every system used in the tests is a declared synthetic system. Synthetic results are software checks. They are not evidence about any product.

> Evaluation policy (2026-12-17): the human-reviewer gates below describe the harness as built. Human review is no longer a required gate for the current programme; comparative evaluation uses the blinded LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. LLM-panel labels must not be fed into this harness as human reviewer labels.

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

## 8. Defect fixes 2026-12-13

These fixes address DEFECT-11 to DEFECT-14 from `docs/INDEPENDENT_REVIEW_2026-12-13.md`. The strict xfail markers for those defects in `tests/test_product_strength_cross_feature.py` are removed, and those tests now pass normally. The new regression tests are in `tests/test_competitive_benchmark_defect_fixes.py` (127 cases, testing both directions). Against the pre-fix code, 113 of those cases fail. The 14 that pass are the negative-direction cases, which describe behaviour that was already correct and must stay that way.

### DEFECT-11 (high): the product could not be benchmarked under its own name

- **Why the design allowed it.** The packet audit serialised the *whole* packet and alias-scanned it. That scan included the harness's own metadata, and `SCHEMA_VERSION` was `"formidable-competitive-benchmark-v1"`. Harness vocabulary and reviewer-visible content were treated as the same thing, so a system aliased "Formidable" (or "Relevance", "Statement", …) collided with harness text.
- **Fix.**
  - `SCHEMA_VERSION` is now product-neutral (`competitive-benchmark-v2`).
  - The alias scan runs over a *reviewer-visible projection* of the packet (`_reviewer_visible_projection`), which removes only harness vocabulary:
    - known harness key *names*
    - harness constants whose value equals the harness's own (`schema_version`, `artifact`, `instructions` = `PACKET_INSTRUCTIONS`, `synthetic_notice`, dimension names, allowed-label lists)
    - the `[REDACTED-SYSTEM]` placeholder
  - Everything else stays in the projection, in packet order: answers, citations, question text, topics, corpus constraints (keys and values), reviewer IDs, unknown keys, and any *non-constant* value of a harness key (for example a tampered `schema_version`). So the scan is as strict as before for output content and cross-field or split-character leaks.
  - The forbidden-key walk and the opaque-system-ID scan still cover the whole raw packet.
- **Tests.**
  - The product under its own name gets packets.
  - Harness strings are product-neutral.
  - Product mentions in answers are still redacted.
  - 15 injection sites are still caught, including tampered `schema_version`, `instructions`, `synthetic_notice` and `dimension`, corpus-constraint keys, zero-width spellings and homoglyph spellings.
  - Systems named after harness words (Relevance, Statement, Citations, Dimension, Blinded, Artifact) are benchmarkable.
  - Opaque IDs are caught in harness fields.
  - The forbidden-key walk is unchanged.
  - A question that mentions the product still refuses packets.

### DEFECT-12 (medium): string and float citation years were not checked against the cutoff

- **Why the design allowed it.** The check was `isinstance(year, int)`, and every other type fell through to "not flagged". There was no state for "could not check", so a failure to parse looked the same as a pass.
- **Fix.** `citation_year_status(value, time_cutoff)` accepts:
  - int
  - integral float
  - numeric strings (`"2027"`, `"2027.0"`)
  - ISO dates (`YYYY`, `YYYY-MM`, `YYYY-MM-DD`, with or without a time part)

  It returns `after_cutoff`, `within_cutoff`, `year_not_reported` (missing or blank) or `year_unverifiable` (present but unparseable: bool, non-integral or non-finite float, invalid date, a year outside 1000–2999, or a non-scalar value).

  Full dates are compared with the full cutoff date, and year-month values with the cutoff's year-month. A bare year counts as after the cutoff only when it is greater than the cutoff year, as before.

  The sealed key records `post_cutoff_citation_indices`, `year_unverifiable_citation_indices` and `year_not_reported_citation_indices`. The report counts each of them per system. None of them reaches the intake or the packets.
- **Tests.**
  - 35 classifier cases.
  - Post-cutoff strings, floats and dates are flagged at intake.
  - Valid pre-cutoff years are not flagged.
  - Mixed-year outputs are classified correctly, appear in report counts and stay out of reviewer artefacts.

### DEFECT-13 (low): compound spellings of an alias leaked identity

- **Why the design allowed it.** An alias had to be surrounded by non-alphanumerics. That rule is right for ordinary words ("elicited" must not match "Elicit"), but brand compounds have no such separator.
- **Fix (the rule).** An alias still matches case-insensitively, and only at a boundary on both sides. A boundary is any of:
  - a non-alphanumeric character, or the edge of the text
  - a **camel-case seam** in the text: a lowercase letter followed by an uppercase letter (`PoweredBy|Elicit`, `WorkspaceEngine|GPT`). This test is case-sensitive, scoped with `(?-i:…)`.
  - a **letter-digit seam** in either direction (`Elicit|2`, `v2|Elicit`)

  Ordinary words that only contain an alias have no seam, so they are neither redacted nor flagged. Examples: `elicited`, `ELICITED`, `unelicited`, `elicitation`, `illicit`. Redaction and the packet audit use the same patterns.

  **Documented limit:** a fusion with no case or digit seam is not detected, for example all-lowercase `workspaceenginegpt` or all-caps `SIMSYSAGPT`. The review's alternative was to fail closed on any substring of six or more characters. It was rejected because it would refuse packets over ordinary scientific words when a competitor's name is a common word ("Elicit", "Consensus").
- **Tests.**
  - 10 compound spellings are redacted.
  - 10 ordinary words are left untouched.
  - Ordinary words do not block packets.
  - Compound leaks never reach a packet.
  - The audit catches a compound injected after redaction.
  - Standalone matching is unchanged.

### DEFECT-14 (medium): degraded-model runs could not be told apart after intake

- **Why the design allowed it.** Intake was designed to minimise what survives about a system, to protect blinding. It kept only metadata key names. Run health was never modelled as part of the evidence, so the engine's `model_diagnostics.degraded` signal was dropped at the boundary.
- **Fix.**
  - `run_health_record(submission)` reads a submission's `run_health` object (preferred) and its `metadata`, including a nested engine `model_diagnostics`. It keeps only whitelisted signals:
    - `model_ranking_degraded` and `degraded`, as booleans or boolean strings
    - `semantic_ranking_status` and `reranker_status`, from a fixed vocabulary; anything else becomes `unrecognised`, so no free-form model or vendor strings are carried
  - It derives a `status` of `degraded`, `unverifiable`, `healthy` or `not_reported`.
  - The record is stored per output in the **sealed key only**. It never enters the intake or the packets, because run health could identify the system.
  - Because it is in the sealed body, the existing `sealed_key_commitment` covers it. Editing a run's health, or a system's `degraded_runs_declared`, fails scoring with a commitment mismatch, and this is tested.
  - A system may declare `degraded_runs_declared: true`, which must be a boolean.
  - Scoring reports `run_health` per system (status counts, `flagged`, `blocks_ranking`) at the top level and in each system entry. The Markdown report lists flagged systems.
  - The ranking gate gains a check, `no_undeclared_degraded_runs`. A system with a degraded or unverifiable run, or a this-workspace run with no run health, blocks a ranking unless the system declared it. Declared degraded systems may be ranked but stay flagged.
  - A non-object `run_health` refuses the intake.
  - The CLI `score` summary prints `run_health_flagged`.
- **Tests.**
  - 13 status-derivation cases.
  - Free-form values are dropped.
  - Clean and degraded runs have identical intakes but different sealed keys, and nothing leaks to packets.
  - A malformed `run_health` or declaration is refused.
  - Tampering is detected.
  - Gate unit tests.
  - End-to-end runs on 30 questions with competitor fixtures:
    - healthy runs → ranking permitted
    - an undeclared degraded system → `failed_checks == ["no_undeclared_degraded_runs"]` and no ranking
    - a declared degraded system → ranking permitted, but the system stays flagged
    - this-workspace runs without run health → blocked
    - unverifiable run health → blocked
