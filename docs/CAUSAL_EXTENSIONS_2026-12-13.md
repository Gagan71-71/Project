# Causal analysis extensions: temporal direction, mediation, moderation, feedback loops (2026-12-13)

Branch `feature/causal-extensions-2026-12-13`. Module: `src/sycophancy_search/causal_structure.py`.
Tests: `tests/test_causal_structure.py` (215 synthetic cases).

**Scope.** These are claim-level checks. They represent, extract and validate causal *claims
made in literature* in Formidable's evidence graph. They do **not** estimate causal effects,
identify estimands, run mediation or interaction models, or discover causal structure from
data. A "supported at claim level" result means the quoted, Gatekeeper-reviewed claims are
consistent with the structural requirements below. It does not mean the causal claim is true.

## 1. Research basis

| Topic | Source | What we took from it |
|---|---|---|
| Temporality | Hill AB. *The environment and disease: association or causation?* Proc R Soc Med 1965;58:295–300. | Temporality is one of the nine viewpoints. The cause must come before the effect. |
| Temporality as the only necessary criterion | Rothman KJ, Greenland S. *Causation and causal inference in epidemiology.* Am J Public Health 2005;95 Suppl 1:S144–50. Summarised in [HealthKnowledge: Association and causation](https://www.healthknowledge.org.uk/public-health-textbook/research-methods/1a-epidemiology/association-causation). | Temporality is necessary but not sufficient. A design that shows temporal order allows a directional claim to be made, but it does not prove the claim. |
| Cross-sectional designs | Savitz DA, Wellenius GA. *Can cross-sectional studies contribute to causal inference? It depends.* Am J Epidemiol 2023;192(4):514–516 ([link](https://academic.oup.com/aje/article/192/4/514/6539984)). | When exposure and outcome are measured at the same time, temporal order is unclear and reverse causation is a risk. Exceptions exist when the exposure is fixed (e.g. germline traits) or measured historically. We therefore allow a cross-sectional claim to be directional **only** with a quoted, unhedged, non-negated statement that the exposure came first. |
| Evidence grading of observational designs | Balshem H, et al. *GRADE guidelines: 3. Rating the quality of evidence.* J Clin Epidemiol 2011;64:401–406. | Randomized evidence starts high and observational evidence starts low. Design labels set the starting point for appraisal; they are not the final judgement. Formidable's existing `study_appraisal.py` routes tools (RoB 2 / ROBINS-I) but does not grade. This module also uses design only to decide whether temporal order can be supported. |
| Mediation, classic | Baron RM, Kenny DA. *The moderator–mediator variable distinction…* J Pers Soc Psychol 1986;51:1173–1182. | Mediation (X→M→Y, a mechanism) and moderation (Z changes the X–Y relation) are different relation types. |
| Mediation, modern critique | VanderWeele TJ. *Mediation analysis: a practitioner's guide.* Annu Rev Public Health 2016;37:17–32 ([link](https://annualreviews.org/doi/pdf/10.1146/annurev-publhealth-032315-021402)). Maxwell SE, Cole DA. *Bias in cross-sectional analyses of longitudinal mediation.* Psychol Methods 2007;12:23–44. | Mediation needs temporal ordering X before M before Y and no-unmeasured-confounding assumptions for X–Y, M–Y and X–M, including no exposure-induced M–Y confounding. Showing "X→M" and "M→Y" separately is not a mediation analysis. Cross-sectional mediation estimates can be badly biased. |
| Moderation / effect modification | VanderWeele TJ. *On the distinction between interaction and effect modification.* Epidemiology 2009;20:863–871 ([PubMed 19806059](https://pubmed.ncbi.nlm.nih.gov/19806059/)). | Effect modification (the effect of X differs across strata of Z) is distinct from causal interaction and depends on scale. A confounder is a variable adjusted for, not a modifier. |
| Feedback loops and DAGs | Hernán MA, Robins JM. *Causal Inference: What If.* (DAG chapters). Feedback is usually handled by time-indexing variables (X_t → Y_{t+1} → X_{t+2}); a DAG cannot hold a cycle. | A cycle in a *claim* graph is a real finding (reciprocal or feedback claims, often from different time scales or papers). It must be reported, not "fixed" by deleting edges. DAG-only consumers must refuse it or work on an explicit condensation. |

## 2. Design

The design reuses the existing pieces: the `causal_graph` edge schema, `_reviewed_claim` (Gatekeeper
eligibility: hedging/negation/reverse flags), `classify_relationship_text` (hedge/negation
lexicon) and the `CAUSAL_RELATIONSHIPS` / `NON_CAUSAL_RELATIONSHIPS` types. No new runtime
dependencies. No existing reason codes changed.

**Graph edges (`causal_graph.build_causal_graph`)** gained two fields that are copied verbatim:
`study_design` (per-claim, else a paper-level `study_design=` kwarg, else `"unknown"`) and
`temporal_evidence` (an optional `{exact_quote, evidence_id}`). `adjudicate_causal_propositions`
passes the quote-validated Global Anchor study design and attaches `causal_structure`.
`engine.run_search` attaches `causal_structure` for the merged multi-paper graph, which is
where cross-paper feedback loops and reverse pairs show up.

**Temporal direction.** `classify_temporal_design` maps design labels to temporal classes:
`experimental_precedence`, `longitudinal_precedence`, `retrospective_precedence`
(case-control, with a caveat), `genetic_instrument_precedence` (Mendelian randomization, with a
caveat), `simultaneous_measurement` (cross-sectional, prevalence, ecological),
`not_primary_design` (reviews, case series…), `conflicting_design_metadata` and `unknown`.
Only the first four support temporal order. `assess_edge_temporal_support` applies this to
causal edges only; association and other non-directional edges are `non_directional_claim`.
`assess_directional_claim(graph, cause, effect)` returns forward claims, reverse claims and
explicit `reverse_direction` edges separately. If only cross-sectional or unknown-design claims
exist, it returns `direction_claimed_without_temporal_support`. If forward and reverse claims
coexist, it returns `conflicting_direction_claims` and does not decide between them.
`detect_direction_conflicts` lists every reciprocal pair.

**Mediation** (`validate_mediation_claim`) needs an explicit structural record
`{claim_kind: "mediation", exposure, mediator, outcome, exact_quote, evidence_id, source_sha256, gatekeeper_*}`.
- *Rejected* if any of these holds: provenance or Gatekeeper eligibility is missing; the
  entities are not distinct; the quote does not name the mediator; the mediation language is
  absent, hedged in the same clause, or negated/null.
- *Incomplete* if either leg (X→M, M→Y) is missing, non-causal only, or reversed only, or has
  no temporally supported edge.
- Otherwise *supported at claim level*.

The analysis never creates mediation records from graph paths. Two edges alone produce no
mediation output (test `test_adversarial_two_edges_never_composed_into_mediation`).

**Moderation** (`validate_moderation_claim`) works the same way for `{claim_kind: "moderation", exposure, moderator, outcome…}`.
- The effect-modification language must be tied to the named moderator.
- Mentioning the moderator as an adjustment variable or confounder gives
  `moderator_text_describes_confounding_adjustment`.
- An X→Y base relation is required. `moderated_relationship_class` follows the base edge, so a
  moderated association stays `non_causal`.
- Caveats are added for an overall-null base relation and for a moderator that also sits on a
  claimed X→Z→Y path.

**Cycles.** `detect_feedback_structures` runs an iterative Tarjan SCC over the selected
relationship types (causal by default). This makes detection of every cyclic component
complete. It also enumerates elementary cycles within a bound (`max_cycles`,
`max_cycle_length`, plus an expansion budget), with a `truncated` flag. Structures are labelled
`self_loop`, `two_cycle_reciprocal_claims` or `feedback_loop`, with status
`reported_feedback_structure_not_resolved`. `condense_causal_graph` builds the SCC condensation
and accounts for every considered edge exactly once (internal or inter-component); excluded
relationship types are listed by id. `causal_topological_order(on_cycle="refuse")` raises
`CyclicCausalGraphError` with the report attached; `on_cycle="condense"` orders the explicit
condensation. Existing `find_causal_paths` already avoids revisiting nodes and is unchanged.

**Report.** `analyze_causal_structure(graph, structural_claims=…, source_texts=…)` combines
temporal assessments, direction conflicts, feedback, condensation, mediation/moderation
results, rejected structural claims and `edge_accounting` (`edges_dropped` is computed).
Invalid graphs raise `ValueError`. The output does not depend on edge or claim order: inputs
are sorted canonically. Exact duplicate records are idempotent. Conflicting records with the
same `claim_id` are both rejected.

## 3. Test coverage (all fixtures are labelled synthetic engineering data)

| Test type | Cases | Examples |
|---|---:|---|
| Unit | 77 | design→temporal class (24), edge temporal support (10), cross-sectional precedence evidence (5), mediation language (15), moderation language (15), positive mediation/moderation paths |
| Edge / boundary | 28 | self-loop, 2-cycle, cycles of length 3–20, cycle longer than enumeration bound, disconnected graphs, disjoint cycles, figure-eight, parallel cross-paper edges, empty graph, association-only cycles, invalid bounds, DAG refuse/condense |
| Adversarial | 40 | cross-sectional/unknown claiming direction, reverse-direction queries, coexisting reverse claims, fabricated mediation from two edges, hedged/negated mediation, missing/reversed/non-causal/cross-sectional legs, non-distinct entities, confounder-as-moderator, hedged/negated moderation, moderated association not upgraded |
| Property / invariant | 30 | 15 seeded random graphs: no edge dropped, SCC-reported edges equal brute-force reachability, elementary cycles equal brute-force permutation search; 10 order-invariance shuffles; 5 acyclic ⇔ valid topological order |
| Determinism | 2 | repeated runs byte-identical JSON; duplicate structural records idempotent |
| Failure modes | 12 | invalid graphs raise; malformed or unknown structural claims; conflicting duplicate IDs; missing hash/quote/ID/review |
| Integration | 3 | merge keeps per-edge design and finds a cross-paper cycle; `adjudicate_causal_propositions` attaches `causal_structure` using the anchor design; existing path search on cyclic graphs |
| Regression (gaps below) | 23 | one test per gap |
| **Total** | **215** | |

## 4. Gaps found during validation → root cause → fix

| # | Symptom | Root cause | Fix | Regression test |
|---|---|---|---|---|
| 1 | Fabricated mediation ("x increased m, and m increased y") was *supported* when the mediator entity was named "mediator m" | The lexical classifier scanned the whole quote, so entity labels containing relation words (e.g. "inflammatory mediators", "drug interaction score") satisfied the guardrail | Entity labels are masked (word-boundary) before classification | `test_regression_entity_label_vocabulary_does_not_satisfy_guardrail`, `test_regression_entity_masking_respects_word_boundaries` |
| 2 | "Sex may moderate the effect" was classified `no_moderation_language`, and "did not moderate" was not negation | Bare "moderate" was excluded on purpose (adjective use: "moderate exercise"), so verb uses were lost | Verbal "moderate" counts only after a modal/negation/infinitive marker; "did not moderate" added to the negation lexicon | `test_regression_bare_moderate_verb_vs_adjective` |
| 3 | "cohort study (cross–sectional analysis)" with an en dash was classed `longitudinal_precedence`, so direction was wrongly supported | Design normalisation folded only ASCII `-`/`_`; Unicode dashes hid the blocking "cross sectional" term | Unicode dash class (U+2010–2015, U+2212, soft hyphen, full-width) normalised before matching | `test_regression_unicode_dashes_do_not_hide_cross_sectional` |
| 4 | "nonrandomized trial" was `unknown`, "quasi-randomized trial" was `experimental`, and "randomized controlled trial" was downgraded after a first fix | The randomized pattern used a lookbehind only for "non " with a space; adding "controlled trial" to the longitudinal pattern then collided with RCT | Lookbehinds added for `not`/`quasi`; one-word `nonrandomized` handled; `controlled trial` counts as longitudinal only when not preceded by randomized/randomised | `test_regression_non_randomized_spellings` |
| 5 | Temporal evidence "Exposure was **not** measured before outcome" granted direction to a cross-sectional claim | The precedence lexicon matched "before", and the reused relationship-negation lexicon covers only causal predicates | Explicit negated-precedence pattern rejects the evidence | `test_regression_negated_precedence_evidence_rejected` |
| 6 | "The effect was partially mediated by m, although residual confounding may exist" was rejected as hedged | Hedge detection was quote-wide, so a caveat in a separate contrastive clause counted as a hedge. This conflicted with the existing policy not to reject cautious-but-meaningful findings | Hedge detection is scoped to clauses that carry the mediation/moderation terms (split on `.;:` and although/but/however/whereas/while/yet). Negation stays quote-wide (fail closed) | `test_regression_caveat_clause_is_not_a_hedge_on_mediation` |
| 7 | "The effect … was mediated by inflammation" validated a record whose mediator was a different node | Nothing tied the quoted mediation statement to the record's mediator entity | Hard requirement `mediation_quote_does_not_name_mediator` | `test_regression_mediation_quote_must_name_the_mediator` |
| 8 | "Sex was adjusted for in all models" with moderator "sex" was not detected as confounding adjustment | Adjustment patterns covered only active order ("adjusted for … sex") and "sex … confounder" | Passive-voice pattern ("sex … adjusted/controlled/accounted for") | `test_regression_passive_voice_adjustment_is_confounding_not_moderation` |

## 5. Honest limitations

- **This is not causal inference.** Claim-level consistency checks do not estimate effects,
  test identification assumptions (no unmeasured confounding, positivity, consistency,
  cross-world independence for natural effects), or replace a mediation/interaction analysis.
- Temporal class comes from *reported design labels*. A mislabelled or vague design is taken as
  given or fails closed as `unknown`. A precedence-supporting design is necessary but not
  sufficient for direction. Exposure windows, lag and time-varying confounding are not assessed.
- The mediation/moderation guardrails are lexical. They are conservative. They can over-reject:
  e.g. "stronger among women" with moderator "sex" is `moderation_language_not_tied_to_moderator`.
  They can also miss paraphrases. LLM extraction of structural records is not yet wired:
  `analyze_causal_structure` validates records the caller supplies, and the extraction prompt
  is unchanged. Structural records still require `model_adjudicated_not_expert_validated`
  Gatekeeper status.
- Feedback structures are reported, not modelled. There is no time-unrolling, equilibrium or
  dynamic-systems analysis. Elementary-cycle listing is bounded and flags truncation; SCC
  membership is complete.
- Entity identity is still exact normalised-label matching. Cycles or mediation legs split
  across synonyms are not detected.
- All 215 tests use synthetic engineering fixtures. They validate software behaviour only, not
  scientific accuracy. DOI-held-out real-paper validation and expert adjudication are still
  outstanding.

## Defect fixes 2026-12-13

Fixes for DEFECT-3 to DEFECT-7 from `docs/INDEPENDENT_REVIEW_2026-12-13.md`. All changes are in
`src/sycophancy_search/causal_structure.py`. The five strict-xfail pins in
`tests/test_product_strength_cross_feature.py` (12 parametrised cases) now pass normally.
Regression cases are in `tests/test_causal_structure_defect_fixes.py` (109 cases, each defect covered
in both directions). Existing reason codes are unchanged; two codes are new (listed below).

### DEFECT-3: null or non-significant mediation was accepted (high)

- **Root cause.** Negation was a fixed phrase list (`did not mediate`, `no significant mediation`,
  ...). An adverb between negator and verb ("did not *significantly* mediate") or a contraction
  broke the match. Significance-based null reporting ("the indirect effect was non-significant",
  "CI included zero", "p = 0.32", "ruled out") was not modelled at all. A null result in a
  contrastive clause ("..., but this was not statistically significant") fell into the clause
  that the hedge logic deliberately treats as a caveat.
- **Fix.**
  - `_MEDIATION_NEGATION` now accepts one or two significance adverbs and `n't` contractions.
  - New `_significance_null_for` detects significance-null markers: non-significant,
    insignificant, not (statistically) significant, did not reach significance, not different
    from zero, CI included zero/1/the null, ruled out, null finding, and p >= 0.05.
  - A marker counts only when it is attributed to the mediation language. Attribution means one of:
    - the nearest preceding effect reference in its clause is a mediation term;
    - a mediation term directly follows the marker ("ruled out mediation");
    - the marker sits in an anaphoric contrastive clause ("but this ...") after a clause that
      carries mediation language.
  - A marker attached to another effect does not count. "The direct/total/natural direct effect
    became non-significant" is evidence *for* full mediation. "Reverse causation was ruled out"
    is about something else.
  - The result feeds the existing `negated_or_null_mediation` label and reason code
    `mediation_language_negated_or_null`.
- **Tests.** 13 null/negated paraphrases are rejected. 11 near-misses still pass, including
  "significantly mediated", "the direct effect became non-significant ... full mediation",
  "natural direct effect non-significant", "not fully mediated ... indirect effect significant",
  and "reverse causation was ruled out, and ... mediated by M".

### DEFECT-4: non-significant interaction was accepted as moderation (medium)

- **Root cause.** This is the same design gap as DEFECT-3. `_MODERATION_NEGATION` covered "no
  significant interaction" but not a p for interaction >= 0.05, "the interaction was
  non-significant" in a "but" clause, or an adverb in "did not significantly modify".
- **Fix.**
  - The same adverb and contraction handling is added to `_MODERATION_NEGATION`.
  - The same attributed significance-null check is applied. A non-significant
    `p for interaction/heterogeneity/effect modification` is itself the moderation test, so it
    always counts.
  - Subgroup-scoped nulls ("non-significant in/among men") are not treated as null moderation.
    A null effect in one subgroup is the usual way effect modification is reported.
  - Main-effect and overall-association nulls are not treated as null moderation either.
  - The subject pattern in `_moderator_in_modification` now also accepts "significantly" and
    "strongly" ("Sex significantly moderated ..."). Previously these were over-rejected as untied.
- **Tests.** 11 null paraphrases are rejected (including `P-value for interaction = 0.12` and
  `p for heterogeneity = 0.35`). 10 significant or subgroup near-misses still pass.

### DEFECT-5: mediation statement was not tied to the record's mediator (medium)

- **Root cause.** The gap-7 check only required the mediator label to occur somewhere in the
  quote. That said nothing about which variable the mediation language described. A short label
  could also match an incidental mention.
- **Fix.** New `_mediator_in_mediation` mirrors `_moderator_in_modification`.
  - Exposure and outcome labels are masked first, and the mediator gets its own role token.
  - The mediator must then be one of these, in the same clause:
    - the object of the mediation phrase ("mediated (partly) by / through / via M", "indirect
      effect ... via M", "mediating role of M", "proportion mediated by M");
    - or its subject ("M mediated", "M acted as a (partial) mediator").
  - Object matches containing a negator (`not`, `rather than`, `instead of`, `independent of`,
    `other than`, ...) or a comma do not count.
  - A named-but-untied mediator gets the new hard reason `mediation_statement_not_tied_to_mediator`.
  - The existing `mediation_quote_does_not_name_mediator` is unchanged for quotes that never
    name the mediator.
- **Tests.** 11 untied variants are rejected ("mediated by income, not by M", "rather than",
  "instead of", "independent of M", mediator named in another sentence). 11 tied phrasings still
  pass. There is also a short-label (`"m"`) case in both directions and a check that the old
  reason code is kept.

### DEFECT-6: structural quotes were never checked against supplied sources (medium)

- **Root cause.**
  - The module assumed "already quote-validated" input. `_record_provenance_ok` checks only that
    a quote, an id and a hash are present.
  - `analyze_causal_structure` accepted `source_texts` but used it only for edge temporal
    evidence. It did not even pass `source_texts` to the structural validators.
- **Fix.**
  - New `_structural_quote_source_check` reuses the proposition pipeline's exact-quotation
    check, `causal_propositions.validate_source_span`.
  - It runs in both `validate_mediation_claim` and `validate_moderation_claim`, and
    `analyze_causal_structure` now passes `source_texts` through.
  - When the record's `evidence_id` is present in `source_texts` and the quote is not found
    exactly (or the source is not a string), the claim gets the new hard reason
    `structural_quote_not_found_in_source`.
  - When sources are supplied without that id, the claim gets the new soft reason
    `structural_quote_unverified` and the status is `*_claim_incomplete`, never supported.
  - With no `source_texts` at all, behaviour is unchanged: the caller-verified contract.
- **Tests.**
  - 9 fabricated or near-miss sources are rejected: absent, empty, case-changed,
    one-word-changed, truncated, whitespace-changed, non-string, and two moderation sources.
  - Missing id → unverified/incomplete.
  - 4 present-quote cases still pass.
  - The no-sources contract and the direct-validator path are also covered.

### DEFECT-7: design labels without temporal information were classed longitudinal (medium)

- **Root cause.**
  - The longitudinal pattern matched `follow up` without negation handling, so "no follow-up"
    counted.
  - It listed bare `non randomized` / `not randomized`. These say only that allocation was not
    random; they say nothing about measurement order.
  - Single-occasion surveys had no class.
- **Fix (fail closed).**
  - Negated temporal terms (`no|not|non|without|lack of|absence of ...` + `follow-up`,
    `longitudinal`, `prospective`, `cohort`, `panel`, `repeated measures`) are removed before
    matching. "No loss to follow-up" and similar attrition phrasing are explicitly *not*
    negations.
  - `non-randomised` counts only with `trial|intervention|controlled|allocation|assignment|experiment`.
  - `not randomized` counts only next to an allocation context (participants, patients, groups,
    arms, trial, intervention, treatment, assigned ...). This keeps the existing
    "participants were not randomized" case. "Observational (not randomized)" and
    "non-randomised survey" become `unknown`.
  - `single/one-time/one-off survey|questionnaire|wave|visit|assessment|measurement|interview`
    is classed `simultaneous_measurement`. Bare "survey" stays `unknown`.
- **Tests.** 12 temporally empty or negated labels give no temporal support. 11 real designs keep
  their class: prospective cohort, "no loss to follow-up", non-randomised controlled trial,
  "patients were not randomized to treatment", case-control without follow-up, RCT,
  longitudinal panel survey. Two end-to-end direction checks are also included.
