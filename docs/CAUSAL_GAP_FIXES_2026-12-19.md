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
