# Evidence-chain and synthesis integrity gates

This implementation adds deterministic validators in
`src/sycophancy_search/evidence_chain.py`.

## Multi-hop attribution

A path is accepted only when each hop:
- connects the previous claim node to the next claim node;
- names an existing evidence record;
- contains an exact quote found in the supplied source text;
- passes an optional page-text SHA-256 and exact character-offset check;
- is explicitly marked reviewed; and
- lists the target claim in the evidence record's `attributed_claim_ids`.

A connected path is a traceability chain, not proof of causation or truth.
Graph connectivity alone is never treated as evidence.

## Semantic synthesis integrity

Synthesis assertions may carry structured semantic facts: population,
intervention, comparator, outcome, timeframe, study design, direction, polarity,
causal status, effect value/unit and confidence interval. The validator requires
reviewed source annotations for each asserted field and rejects mismatches,
direction reversals, polarity flips, numeric drift and causal-strength upgrades.

The validator intentionally does not claim to understand arbitrary prose.
Natural-language entailment and scientific correctness require separately
validated models and independent expert adjudication. Missing annotations cause
abstention rather than guessed values.

## Test coverage

The focused suite exercises source tampering, hash and offset integrity,
disconnected paths, unreviewed evidence, population swaps, direction and polarity
reversal, causal upgrades, numeric drift, missing annotations and unknown IDs.
These are deterministic software invariants, not estimates of scientific accuracy.
