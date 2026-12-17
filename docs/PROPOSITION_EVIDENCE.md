# Proposition evidence and cross-study synthesis (issue #215)

`src/sycophancy_search/proposition_evidence.py` tests papers against one directional proposition, such as
"statins decrease stroke in adults". It is rule-based and offline. It is not a meta-analysis and not expert review.

## Labels

Rules run in this order. The first that applies decides.

| Label | When |
|---|---|
| `insufficient_evidence` | Quote not verbatim in the paper, retracted record, contextual reading abstained, or exposure, outcome, direction or roles unreadable |
| `neutral` | Different exposure or outcome, null finding, hypothesis, prediction only, or the opposite direction in a different scope or from weaker evidence |
| `contradiction` | Opposite direction in matching scope from evidence strong enough for the proposition, or equivalence with a stated margin |
| `partial_support` | Same direction with a limit: different or unstated population, comparator or timeframe, subgroup, exploratory, non-human, or a design that does not support a causal proposition |
| `direct_support` | Same direction, matching scope, strong enough design |

Every label carries its reasons, exact quote, locator, source hash, study context, effects and access status.

## Comparing papers

`consistent`, `genuine_contradiction`, `heterogeneity`, `non_replication`, `null_finding`, `different_scope`,
`incompatible_outcome_definition`, `insufficient_information`, `not_independent`. Opposite directions count as a
contradiction only when population and comparator are stated in both papers and match.

## Avoiding double counting

- **Merged into one study:** same DOI or PMID, preprint and article, one shared trial registration, same `cohort_id`.
- **Flagged as uncertain:** shared cohort name, pooled papers naming several trials, reviews with no inclusion list.
- **Reviews** are reported but never counted as extra primary studies.

## Confidence

`none`, `low` or `moderate`. Moderate needs two agreeing primary studies with no uncertain overlap. High is never
given, because risk of bias and publication bias are not assessed. The levels are rules, not probabilities.

## Graph

`evidence_graph` writes the existing `causal-evidence-graph-v1` schema, so current validation and path tools work.
Only findings from causal designs become causal edges. An edge records what one paper reports; it is not proof.

## Validation

```bash
python -m pytest -q tests/causal_evidence
python benchmark/causal_evidence_benchmark.py --output causal_results.json
```

`benchmark/causal/proposition_cases.v1.jsonl` has 41 synthetic cases with expected answers written before the first run.

| Metric | Development | Holdout |
|---|---|---|
| Cases correct | 22 of 22 | 18 of 19 |
| False support upgrades | 0 of 14 | 0 of 11 |
| False contradictions | 0 of 13 | 0 of 11 |
| Comparison relation | 7 of 7 | 5 of 5 |
| Contradiction versus heterogeneity | 3 of 3 | 3 of 3 |
| Study counting | 1 of 1 | 3 of 3 |
| Valid locators | 29 of 29 | 26 of 26 |

The holdout miss is `h12`: the direction in "caused weight loss" is not read, so the system abstains. It was left
unfixed because fixing it would tune on the holdout.

**These are synthetic results written by the implementer, with small denominators. They are not scientific accuracy.**
Independent expert adjudication (protocol section 6): NOT RUN. It needs at least two qualified reviewers.

## Known limits

- Entity matching is lexical. Synonyms outside the small built-in list are treated as different.
- The user supplies the quote. The module does not choose which sentence represents a paper.
- Comparing two papers with several quotes each yields one comparison per pair of quotes.
- Overlap between studies that name no shared identifier cannot be detected.
