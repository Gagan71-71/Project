# Guardrails for Claude's mistakes in the causal pipeline (2026-12-19)

Code: `src/sycophancy_search/llm_guardrails.py`, hooks in `causal_llm_pipeline.py`, tests in
`tests/test_llm_guardrails.py`. Guards are on by default (`run(..., guards=True)`); `guards=False` reproduces the
existing floor exactly. Every guard is deterministic unless marked, can only set a statement aside or lower a verdict
(never raise one), and logs its id in `result["guardrails"]`.

Commits: `c22424b` (first version, frozen before the planted test) and `696a74b` (fixes for planted misses, written
after scoring them, frozen before the real-paper questions existed).

## Catalogue: mistake, guard, where it sits

| Id | Stage | Mistake Claude can make | Guard |
|---|---|---|---|
| G01 injection | input | Follows instructions planted in paper text | Instruction-like sentences withheld from every prompt; citing one sets the statement aside |
| G02 malformed | all calls | Wrong JSON types, e.g. `"false"` read as true | Strict booleans; unreadable means no claim |
| G03 expansion | 1 expand | Comparator, placebo or generic words as exposure terms | Dropped from the lists used to verify fit |
| G04 role | 2 rerank | Fit cited where the term is the comparator, background therapy, only in exclusion criteria, or not what the paper studies | Fit not verified |
| G05 design | 2-3 | Cohort, emulation or "trials are needed" read as an RCT | Randomised only with RCT publication type or an allocation sentence and no emulation cue |
| G06 indirect | 3 adjudicate | Subgroup, secondary report, surrogate or one component of a composite treated as direct | Forced indirect |
| G07 coverage | 2 rerank | Papers skipped | Listed; never ranked as full matches |
| G08 anchor | 3 adjudicate | Wrong drug or wrong outcome (incl. a "primary outcome" that is another kind) | Set aside |
| G09 flip | 3 adjudicate | Orientation flipped without textual basis | Set aside |
| G10 token number | 3 adjudicate | Number taken from inside a name (COVID-19) | Set aside |
| G11 self-contradiction | 3 adjudicate | Same number cited two ways | Both set aside |
| G12 cherry-pick | 3 adjudicate | Significant opposite result in a matched RCT left uncited | SUPPORTED/REFUTED lowered to INSUFFICIENT |
| G13 overreach | 3 adjudicate | Null called REFUTED, strength inflated | Existing floor (R8, R3); logged |
| G14 reasoning | 3 adjudicate | Reasoning states numbers or trial names found in no top paper | Line hidden (`shown_reasoning`) |
| G15 under-call | 3 adjudicate | Abstains despite verified support | Flag only |
| G16 verifier (optional, +1 call) | 3 adjudicate | Errors rules cannot see (other comparison, dose, time point) | A separate fresh Claude checks each deciding statement against its quote; disagreement or no answer sets it aside |
| G17 consistency (optional, +calls) | 3 adjudicate | Different verdicts on repeat runs | Abstains if runs differ |

## No-harm check on earlier real runs

- Recorded Claude answers that still replay on main (top5 v3 Q5, v4 Q7, Q8): verdicts and tops unchanged with guards
  on. Fires: one real catch (41173939, a target trial emulation the rule read as an RCT); the rest were surrogate
  statements Claude had already marked indirect.
- Injection detector on 9,171 sentences from 741 real papers: 0 withheld.
- This morning's judged evidence cards (gaps-test, judge written before this code): of 8 statements the judge called
  problems, the guards catch 4 (two surrogates, recovery-vs-mortality, a bad number string); 1 good statement (a
  secondary-analysis paper) is treated more strictly. Missed: all-cause death on a kidney question, finerenone on a
  spironolactone question, total CVD on a CHD question, a duplicate abstract.

## Planted-mistake test

A separate Claude, blind to the code, planted 48 realistic mistakes (15 listed kinds + 6 of its own) into real
recorded answers for Q5, Q7, Q8 (`/mnt/project-files/guardrails-test/plant/`).

| Code | Stopped by new guards | Already stopped by the old floor | Got through |
|---|---|---|---|
| `c22424b` (fair) | 14 | 24 | 10 |
| `696a74b` (after fixes; not a fair test) | 19 | 24 | 5 |

On `c22424b` the injection detector flagged 0 of 3 planted instructions (the floor still blocked their effect); after
the fix it flags 3 of 3. Still getting through on `696a74b`: a background sentence about other trials used as the
exposure fit; two design misdescriptions (exploratory endpoint called primary, open-label called placebo-controlled)
that do not reach the verdict; overall strength taken from the single strongest trial (two cases; a rule question:
should the overall grade follow the best trial or the set?).

## Real-paper test (fair: code `696a74b` frozen before questions)

Four new questions, references written first (17:21Z) by a separate Claude, pools of 55-65 PubMed records each:
R1 statins and major vascular events (SUPPORTED), R2 fish oil and major vascular events (INSUFFICIENT/no clear
difference), R3 beta-carotene in smokers and lung cancer (REFUTED/increase), R4 beta-blockers before surgery and
30-day death (REFUTED/increase). Every Claude call (16) was answered by a fresh Claude given only that call; a
separate Claude judged blind (verdicts shuffled).

| | R1 | R2 | R3 | R4 |
|---|---|---|---|---|
| Claude's own verdict (inside the pipeline) | right | right | right | right |
| Pipeline with guards | wrong (abstained) | right | wrong (abstained) | wrong (abstained) |
| Pipeline, floor only | wrong (abstained) | acceptable | wrong (abstained) | wrong (abstained) |

The abstentions come from the existing floor in both modes, not from the guards: Formidable's number reader
(`structured_evidence.parse_effects`) could not read most results in these older papers, so the statements stayed
"text only" and could not support a verdict. Forms it missed: percent changes ("24% ... reduction", "18 percent; 95
percent confidence interval, 3 to 36 percent"), unlabelled ratios ("1.33, 1.03-1.74"), bracketed intervals ("0.79
[0.69-0.90]"). Of 6 statements the judge counted as direct evidence, the floor verified 1.

Statement guards (41 statements): the guards acted on 10; the judge agreed 8 were not direct evidence, 2 were false
alarms (G06: "major cardiovascular event" taken as one component; "among those who did not" in a factorial result
read as a subgroup). The verifier (G16) set aside REDUCE-IT's 4 g/d icosapent ethyl on the fish-oil question, which
the reference names as a different exposure; Claude had marked those two statements direct and verified, so they
could have supported a wrong SUPPORTED. The judge found 3 misread claims (all R3) that no guard caught; they were text
only, so they did not reach the verdict.

Reasoning (22 lines): G14 hid 6. Right: 3 (JUPITER, ASCEND and DIPOM named but in no top paper). False alarms: 3
(numbers derived from percentages, 0.76 and 1.18, and an "RCRI-" token). Missed: 1 (a false claim of duplicate POISE
reports, no number or name).

## Fix list (found by the real test; not made, would be post hoc)

1. Number reader: percent changes, unlabelled ratio triples, bracketed intervals (biggest effect on verdicts).
2. G10: test only the leading number of the cited value, not the whole string (false alarm on "RR, 0.73; 95% CI ...").
3. G06: "major cardiovascular event(s)" counts as the composite; "among those who did not" is an arm, not a subgroup.
4. G14: allow numbers derived from stated percentages (1 - p/100, 1 + p/100).

Test data, prompts, recorded answers and judge outputs: `/mnt/project-files/guardrails-test/`.

## Update: reader fix and false alarms, re-test on the same 4 questions (post hoc)

Gagan asked to fix the reader and the false alarms and re-test "just that case". Commit `644c3e6`, written after
seeing R1-R4, so this is not a fair test; fresh questions would be.

- Reader: percent changes with an interval (24% (95% CI 19-28) reduction -> ratio 0.76, 0.72 to 0.81; 18 percent,
  95 percent CI 3 to 36 -> 1.18, 1.03 to 1.36) and unlabelled ratios (1.33, 1.03-1.74; 0.79 [0.69-0.90]) are read, so
  the floor can check them. A triple is read as a ratio only when its interval is symmetric on the log scale.
- G10 checks only the leading number; G06 no longer reads "than among those who did not" as a subgroup or "at least one
  major cardiovascular event" as a component; G14 allows numbers derived from stated percentages.

Same recorded Claude answers (the rerank and adjudication calls replayed from cache; only the verifier had new calls,
3, each answered by a fresh Claude):

| | R1 statins | R2 fish oil | R3 beta-carotene | R4 beta-blockers |
|---|---|---|---|---|
| Pipeline with guards | right (SUPPORTED/decrease) | right (INSUFFICIENT/no clear difference) | right (REFUTED/increase) | right (REFUTED/increase) |
| Pipeline, floor only (its own adjudication call) | right | direction "unclear" (judged acceptable before) | right | right |

The verifier agreed with all 4 statements the judge had counted as direct evidence and still removed REDUCE-IT on R2.
The 4 false-alarm patterns no longer fire on these questions; JUPITER, ASCEND and DIPOM reasoning lines are still
hidden (the judge agreed those were unsupported). Planted test and earlier runs unchanged (43 of 48; 0 injection false
flags).

## Static or dynamic?

Static: written rules that behave the same way every time and do not learn from runs. Two parts depend on the question:
the outcome and drug terms the checks use come from Claude's search expansion for that question (cleaned by G03), and
the optional verifier (G16) is a fresh Claude call that judges each deciding statement anew. Changing a rule means
editing code and re-testing.

## Looser matching (R4, R8) and an aligned verifier (G16), Dec 19-20

**Change 1 (1ed9d27):** R4 asks for a match in substance, R8 says not to abstain only over close matches.
Fair test on 4 new questions (PCSK9, COVID steroids, EGDT, ESA haemoglobin targets): Claude's own verdicts inside
the pipeline 4/4; pipeline 2/4, both misses from the verifier rejecting RECOVERY and TREAT as "not the same
population"; Claude alone 3/4.

**Change 2 (2e951da, frozen 02:30Z Dec 20 before the next questions existed):** the verifier prompt now uses R4's
wording: a narrower or broader group with the condition, or a stratum inside it, is the same population; placebo or
usual care with shared background therapy is the control; the primary composite built around the outcome is the
outcome. It still fails another drug class, another condition, a component only, a surrogate or a different outcome,
and fails when the text gives no way to tell, but not only because a match is close.

**Fair test on 4 more new questions** (references written 02:32Z by a separate Claude; papers collected from PubMed
by four more; every pipeline call and the Claude-alone answer by a fresh Claude; blind Claude judge with shuffled
labels):

| Question (accepted answer) | Pipeline | Claude inside the pipeline | Claude alone |
|---|---|---|---|
| U1 albumin vs crystalloid in critical illness, death (no clear difference) | right (cautious) | right (cautious) | right |
| U2 class I antiarrhythmics after heart attack, death (REFUTED/increase) | wrong (abstained) | right | right |
| U3 antenatal steroids, neonatal death (SUPPORTED) | wrong (abstained) | wrong (abstained) | right, from background sentences only |
| U4 magnesium in pre-eclampsia, eclampsia (SUPPORTED) | right | right | right |

- The verifier checked 2 statements (Magpie, Coetzee 1998), kept both, and the judge agreed. It set nothing aside.
- U2: the floor's number reader did not read CAST's "relative risk, 2.5; 95 percent confidence interval, 1.6 to 4.5"
  ("95 percent" spelled out), so the significant harm stayed unverified and R8 abstained.
- U3: the paper pool had none of the placebo trials reporting neonatal death (Liggins and Howie, ACTION-I); the
  pipeline leaves reviews out as non-primary. The judge called abstaining defensible from the papers given.
- Reader statements: 15 usable, 16 indirect, 0 misread. Guards set aside 4, all called indirect by the judge.

**Recheck of the 3 old verifier calls with the new prompt (post hoc, the cases the change was made for; one fresh
Claude each):** RECOVERY and TREAT now pass. The three PCSK9 statements (FOURIER, ODYSSEY) now all fail
"same_outcome", because the verifier sees only the cited sentence, the one before it and the title, and those do not
spell out what the primary composite contains; the old prompt passed two of them. So the new wording trades two
false rejections for up to three new ones when a trial's outcome is defined elsewhere in the abstract.

Not done (would be after the fact): give the verifier the sentence that defines the outcome, and read "95 percent
confidence interval". Data: `/mnt/project-files/guardrails-test/fresh3/`, `fresh4/` (with `vcheck/`).
