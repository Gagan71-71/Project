# Causal engine improvement loop: rounds 1 to 3

Bar for merging: more correct causal statuses than main (9a3f0b5) on a fresh frozen set, and no rise in any
critical-error type. Each round is scored once, on a set written blind to the code and frozen before scoring.

| Set | Role | main status | candidate status | main critical errors | candidate critical errors | Bar met |
|---|---|---|---|---|---|---|
| v1+v2+v3 (396) | practice | 126 | 212 | 13 | 0 | (practice, not a test) |
| v4 (130) | round 1 holdout, then practice | 40 | 59 | 5 (missed_direct 5) | 12 (wrong_direction 5, missed_direct 4, unsupported_upgrade 2, false_direct 1) | no |
| v5 (130) | round 2 holdout, then practice | 41 | 53 | 7 (missed_direct 6, wrong_direction 1) | 16 in 15 cases (unsupported_upgrade 6, missed_direct 4, false_direct 3, wrong_direction 3) | no |
| v6 (130) | round 3 holdout | 45 | 63 | 6 (missed_direct 6) | 25 in 25 cases (unsupported_upgrade 12, false_direct 4, missed_direct 4, wrong_direction 4, nonsignificance_as_equivalence 1) | no |

Round 2 detail (runs/v5, decide() from improvement_loop): status 0.315 -> 0.408, direction 0.238 -> 0.446,
class 0.06 -> 0.34; new critical errors false_direct_contradiction +3, unsupported_causal_upgrade +6,
wrong_direction +2. keep = false.

The v5 run used FORMIDABLE_PRECEDENTS pointing at a precedent library built from the owner's taxonomy
document (kept outside this public repository). Scoring v5 again without it gives the same numbers, so on
v5 the precedent lookup neither helped nor hurt.

v4 was scored in round 1 with the round-1 working tree using a local scoring helper, not adjudication_run.py;
its per-case files are in runs/v4. v4 was then used as practice for round 2, so v4 numbers after round 1 are
not a test.

## Where round 2 still fails (v5)

- Unsupported causal upgrades (6): trial-quality problems worded in new ways were not read as caveats:
  unblinded subjective outcome, per-protocol-only analysis, stopping early for benefit, competing risks,
  and two contradiction cases where one trial's flaw was missed.
- False direct contradictions (3): a named genotype subgroup, progression-free versus overall survival,
  and four trials whose outcome polarity differs were treated as comparable opposite effects.
- Missed direct contradictions (4): absolute differences, a cluster trial with an editorial, and outcomes
  worded differently between the two trials.
- Wrong direction (3): differential attrition, confounding by indication and outcome polarity.

Practice error counts fell to 0 while fresh-set critical errors stayed at 12 to 16, so most round fixes
did not generalise. The next round should target caveat detection by meaning (precedent retrieval at the
study level, not only the verdict level) rather than more wording rules.

## Real test (known answer, no longer blind after round 1)

REAL-HRT-CHD-01: estrogen therapy and coronary heart disease in postmenopausal women. Nurses' Health Study
cohort (PMID 1870648), HERS trial (PMID 9718051) and WHI estrogen plus progestin trial (PMID 12117397).
Known answer: not supported; the cohort and the trials disagree by design. Abstract text is kept outside the
repository. Main: INSUFFICIENT_EVIDENCE, direction unclear. Candidate after round 2: REFUTED, direction
increase, relationship METHODOLOGICAL_DISAGREEMENT, which matches the known answer. Its gaps (alternative
exposure name, relative hazard label, ratios listed under a heading) were fixed after looking at the case.

## Round 3 (v6)

v6 was written by a separate blind writer from a brief that named only the case families and the answer
format, frozen (manifest_sha256 prefix 2a506d7d569120f3) before any code was run on it, and scored once with
adjudication_run.py run-local and report. The candidate ran on the round-3 working tree on top of 1918107
(the report's commit field shows 1918107 because the changes were committed after scoring; the scored tree
is the one committed with this file). Main ran from a worktree at 9a3f0b5. Both used the same
FORMIDABLE_PRECEDENTS library.

decide() from improvement_loop: status 0.346 -> 0.485 (gain 0.138), direction 0.346 -> 0.515, class 0.06 -> 0.12,
no metric regressions; new critical errors unsupported_causal_upgrade +12, wrong_direction +4,
false_direct_contradiction +4, nonsignificance_as_equivalence +1. keep = false.

Round 3 fixes were made on v5 (then practice): trial flaws (open label with a self-rated outcome, stopped
early for benefit, per-protocol only), outcomes counted by their absence (still smoking, did not achieve
remission, hazard ratio for death against survival), carriers against non-carriers, progression-free
against overall survival, counts read as percentages, primary-outcome names, hyphenated abbreviations,
camel-case programme names, trials described as randomised but labelled vaguely, settings that lacked a
resource the other had, and follow-up stated as a median. On v5 these took critical errors from 16 to 1;
practice sets stayed at 0.

### Where round 3 still fails (v6)

- Unsupported causal upgrades (12): the engine now reads more findings than main and calls them causal
  when the caveat is worded in a way it has not seen: per-protocol only, broken allocation concealment,
  pleiotropy in Mendelian randomisation, a soft component driving a composite, small-study effects in a
  meta-analysis, and five cases where the effect depends on setting, population or sex.
- False direct contradictions (4) and missed direct contradictions (4): population or method differences
  not recognised, and opposite trials whose findings were not both read.
- Wrong direction (4): cohort against trial, a nested case-control and two contradiction sets.

Three rounds show the same pattern: practice errors fall to near 0 while fresh-set critical errors stay
high (12, 16, 25), and main has few critical errors mainly because it abstains. Detecting each flaw by its
wording does not generalise. A different rule is needed before another round: call a randomised finding
causal only when the paper states the protections that make it so (concealed allocation, analysis by
assigned group, blinded or objective outcome assessment, one consistent setting), and otherwise report it
as unconfirmed.

Real test after round 3 (not blind): candidate REFUTED, direction increase; main INSUFFICIENT_EVIDENCE.
