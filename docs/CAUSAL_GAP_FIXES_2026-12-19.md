# Causal engine gap fixes (2026-12-19)

Branch `causal/gap-fixes`, stacked on draft PR #246 (`causal/evidence-gaps`, which already contains #245 and main
at 17186b2). Draft only; a person merges. Gagan asked for these after the gap review of the same day (items 2, 3,
10, 11 and 12 of that list). Real-question test rounds are on hold at his request, so **none of these fixes has
been tested on real questions yet**; only unit tests ran.

## What changed

| Gap | Change | Where |
|---|---|---|
| 2 App, API and MCP ran the old extractor | New `causal_engine_service.answer_causal_question`: question -> proposition (Claude, fails closed) -> widened terms -> PubMed pool -> pipeline with guardrails and the G16 verifier on by default -> appraisal with a PubMed lookup by NCT number. Wired in as REST `POST /v1/causal/answer` (permission `evidence.run`, counted as expensive), MCP tool `answer_causal_question`, and a "Causal question" panel on the New Research page. The old extractor is unchanged. | `causal_engine_service.py`, `api_server.py`, `mcp_server.py`, `app.py`, `access_control/roles.py` |
| 3 Search too narrow | Pool: each widened query (100 records) plus one PubMed query limited to randomised trials that names an exposure and an outcome term (200). Candidates: tier A (names exposure and outcome) before B (one) before C (neither), BM25 within a tier, 60 kept (was 40), and every tier-A randomised trial kept past the cut up to 90. Rerank in batches of 40 (the size every earlier test used). The adjudicated top grows from 5 to up to 8 when more distinct trials are full randomised matches. | `select_candidates`, `rerank`, `build_pool` |
| 10 Observational never "supported" | GRADE rate-up (rule R6b): with no usable randomised evidence, two or more independent observational studies with verified significant results in one direction, none against, each with a large ratio (<= 0.5 or >= 2, interval on the same side) or a dose-response sentence, can carry Claude's SUPPORTED or REFUTED. Strength capped at mild, certainty at low, source `observational_rated_up`. The floor still never raises a verdict Claude did not propose. | `observational_rate_up`, `adjudicate` |
| 11 #246 checks unreliable | Registry: PubMed lookup by NCT number; RESULT references dated before the trial started ignored; retracted reports give `published_retracted`, not missing; off-question trials left out; trials with posted results count whatever their status; publication bias "not assessed" without the NCT lookup. Patient fit: one-clause ranges ("eGFR >= 20 and < 45"), registry eligibility text for ages, abstract limits only from eligibility sentences, "indirect" when the patient is outside every trial whose limits were found. Timeline: rule-verified direct statements of fully matched papers only, ratio readings first; "reversal" only for significant results both ways; "not_confirmed" and "new_harm_signal"/"new_benefit_signal" named separately. Certainty at most low when the floor held back the model or the verdict was rated up. Cards: number falls back to the rule reading; roles "for the claim", "against the claim", "no clear difference". Null readings within 0.05 of a threshold marked borderline. Superseded needs comparable patients (age, kidney-function limits, care setting). | `evidence_appraisal.py`, `evidence_quality.py` |
| 12 Small bugs | "P = .65" no longer trips G10 and is read as 0.65. Formidable's reader is run against the outcome and comparator words the paper uses (synonyms from the widened terms). Off-question papers no longer fill the top when a duplicate report is set aside (the finerenone case). Not done: wiring a transformer into Formidable's reader (needs a model download and its own test). | `llm_guardrails.py`, `formidable_readings`, `rerank` |

## Validation

- New tests: `tests/test_causal_gap_fixes.py`, 17 tests, all pass. Three existing appraisal tests were updated to
  the new contracts the gaps test called for (role labels, "not confirmed" instead of "reversal", publication bias
  "not assessed" without an NCT search); each change carries a comment naming the fix.
- Full suite in this container, excluding `tests/access`, `tests/e2e` and 13 modules that cannot import here
  (`filelock` and other packages not installed): 18 failed, 5570 passed on this branch; 18 failed, 5553 passed on
  #246's head. The same 18 tests fail on both.
- Not run: real-question tests (on hold), the live PubMed search, Claude Code calls through the service, the app in
  a browser, the access tests.

## Known effects to check later

- Prompts are larger (60 to 90 candidates, batched), so recorded Claude answers from earlier tests no longer replay.
- The rate-up rule can let a strong observational answer through where the old rule abstained; it is capped at low
  certainty and needs Claude's own SUPPORTED/REFUTED.
- A big null trial still does not count against SUPPORTED (gap 1 of the review); not in this change.

## Second round (same evening): every remaining gap and every provider

Gagan asked to fix everything left on the review list, include every provider named so far, test on real
questions and merge.

| Gap | Change | Where |
|---|---|---|
| 1 Big no-effect trials ignored | Rule R14: a randomised no-clear-difference result blocks SUPPORTED/REFUTED when its interval rules out every supporting estimate and it carries at least as much information (as many participants as the supporting trials together, or a narrower interval when sizes are unknown). Also blocks an observational rate-up. LIMIT-2 vs ISIS-4 now abstains. | `null_outweighs`, `adjudicate` |
| 5 No harms | The service names up to two usual harm outcomes (Claude, search only) and runs the same engine on the first one ("does X increase H?"), shown beside the benefit verdict, never mixed into it. | `answer_causal_question(harms=1)` |
| 6 No absolute numbers | Event rates from the cited sentence ("0.41% vs 2.98% per year", "257 of 5128 vs 203 of 5123"): risk with and without, difference per 100, number needed to treat or harm; withheld when the rates point the other way from the reading. | `absolute_effect`, cards, summary |
| 7 Timing and dose | R4b: when the proposition states a window or dose, a paper that only enrols past the window (0-6 h, 3-5 h against "within 4.5 hours") or only gives another dose (1.1 mg/kg against 0.9) is not a full match. The proposition parser now keeps `time_window` and `dose`. | `scope_problem`, `rerank` |
| 8 Reviews dropped | Systematic reviews and meta-analyses in the pool that name the exposure and outcome are read as a cross-check (their pooled ratio against the verdict), never counted as evidence. A disagreeing review makes inconsistency serious in the certainty rating. | `select_reviews`, `review_check`, `certainty` |
| 9 Bias | Cochrane RoB 2 domains from the abstract's words (randomisation and concealment, blinding and deviations, missing data and analysis set, outcome measurement, selective reporting), plus a stopped-early note. A domain the abstract does not mention is "not reported", never "low". When half or more of the trials carrying the verdict are high risk, certainty goes down one level. | `risk_of_bias`, `certainty` |
| Transformer in Formidable's reader | `run(matcher=...)` passes the embedding + NLI matcher to Formidable's reader; the service uses `best_available_matcher()` when sentence-transformers is installed and the rule reader alone otherwise. | `formidable_readings`, service |
| Providers | The service searches PubMed, Europe PMC (including medRxiv and bioRxiv preprints, marked as not peer reviewed), OpenAlex, Semantic Scholar, Crossref and arXiv through the app's provider layer, joins records by PMID, DOI or title, runs the randomised-trial query on PubMed, adds ChEMBL drug synonyms to the search terms and fetches registered trials from ClinicalTrials.gov API v2 for the registry check. All hosts are already on the egress allowlist; no allowlist change. | `causal_engine_service.py`, `evidence_quality.integrity` |

Tests: 26 tests in `tests/test_causal_gap_fixes.py` pass; the suite here has the same 18 failures as #246's head.

## Third round: tested on four real questions

Reference answers were written first by a separate agent that never saw either engine's output
(2026-12-19 21:44 UTC). Papers came from PubMed and trial records from ClinicalTrials.gov through the
connectors, because this container cannot reach the providers directly. A blind judge compared the
two engines without knowing which was which.

| Question | Reference | main (before) | this branch |
|---|---|---|---|
| IV magnesium, death after a heart attack | not enough evidence | SUPPORTED (overclaim from LIMIT-2) | not enough evidence: MAGIC outweighs LIMIT-2 (R14) |
| Dexamethasone, 28-day death in COVID on oxygen or a ventilator | SUPPORTED | abstained | SUPPORTED, moderate (RECOVERY oxygen and ventilator groups) |
| Tranexamic acid within 3 h, death due to bleeding | SUPPORTED | abstained | abstained (still a miss) |
| Vitamin E, major heart events | not enough evidence | right | right |

Branch 3 of 4, main 1 of 4. No question got worse. The dexamethasone result needed one of the fixes
below, which were written after the first test run, so it is not a fair held-out result.

Fixes made after the first test run (post hoc):
- The second-Claude check now counts a group inside the asked population or time window as the same
  population, and may take the outcome from the previous sentence or title.
- A PubMed "Randomized Controlled Trial" type sets the design, so background words like "observational
  studies suggest" no longer mark a trial as observational.
- Sample size reads "14,641 male physicians" (up to three words between the number and the noun).
- Section headings (OBJECTIVES, MAIN OUTCOMES, NIHR and others) are no longer read as trial names.
- Time windows need treatment-timing words, and a measurement time ("a second scan 24-48 hours later")
  is not a treatment window.
- The review check needs the pooled sentence to name the exposure and the outcome, and turns a survival
  ratio around on a mortality question.
- Absolute numbers come only from verified, direct, full-match statements about the asked outcome, read
  middle-dot decimals, give no number needed to treat for a no-difference result, and show each pair of
  rates once.
- Risk of bias is "low" only when blinding and measurement are low and at most one domain goes
  unreported; otherwise "not enough reported".
- Certainty says what it is about ("the reading that the effect is not clear").
- The registry check says "not assessed" when the NCT lookups fail, instead of rating bias.

Still a miss: tranexamic acid. The trial-wide result covers treatment up to 8 hours, so it is correctly
not taken as a within-3-hours result, but the within-1-hour and 1-to-3-hour groups are read as
subgroups (indirect), so nothing direct remains. Fixing that needs a rule for time strata that sit
inside the asked window; it was not tuned on this test.

Harms (first named harm per question): hypotension, hyperglycaemia and vascular occlusive events came
out not enough evidence, which fits the references. Vitamin E and haemorrhagic stroke: Claude read
SUPPORTED from PHS II (HR 1.74, 1.04 to 2.91); the floor kept it at not enough evidence, which the
reference allows.

Not testable here: the live multi-provider search, ChEMBL synonyms, the transformer matcher (not
installed) and the access tests (`filelock` not installed).
