# Evidence Intelligence 2.0

## Purpose
Move from passage retrieval and lexical intent alignment toward claim-level evidence relationships with source-bound provenance and conservative abstention.

## Implemented in this increment
- Passage-level `supports`, `contradicts`, `neutral`, `insufficient` relation contract.
- Aggregation into `supported`, `partially_supported`, `contradicted`, `mixed`, `insufficient_evidence`.
- Every verdict requires cited evidence IDs, rationale and confidence in [0,1].
- Rejects unknown evidence IDs and cross-passage attribution.
- No-verifier mode always abstains; lexical similarity is candidate selection only.
- Optional OpenAI-compatible verifier adapter configured through environment variables.
- Streamlit panel in Evidence & Citation Intelligence tab.
- Seven benchmark fixture types for direct support, contradiction, neutral evidence, insufficiency, causal overreach, population mismatch and cross-study conflict.

## Important limitation
The adapter is a model-assisted passage classifier, not a calibrated scientific NLI model. Confidence is model-reported, not empirically calibrated. Cross-study conflict is aggregated only when the adapter independently classifies passages; a dedicated study-level synthesis layer remains future work.

## Evaluation protocol
- Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved.
- Build a benchmark (published annotations, or blinded LLM-panel labels marked `LLM_JUDGED`) with claim, passage, relation, evidence span, paper DOI, population, intervention, comparator, outcome, timeframe and rationale.
- Split by paper DOI to prevent passage leakage.
- Report macro-F1, per-class precision/recall, contradiction recall, evidence-ID precision, abstention rate, selective risk/coverage and calibration (Brier/ECE).
- Run counterfactual pairs: swap polarity, population, outcome, comparator, causal language and numeric values.
- Include hard negatives with high lexical overlap but no actual support.
- Compare lexical baseline, current adapter, and a fixed open NLI baseline on identical examples.
- LLM judges are blinded to system identity and never judge their own output; report inter-judge agreement (see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`).

## Research basis
- CoBiT (EMNLP 2026) demonstrates the need to test claim/counterclaim consistency and confirmation bias at retrieval/reranking/generation stages.
- SciVER (ACL 2025) supplies expert-annotated scientific claim verification examples with evidence spans.
- MedRAGChecker (2026 preprint) motivates claim-level support/contradiction diagnostics and separation of retrieval and generation failures.
- Evidence-sufficiency work motivates explicit abstention for absent, conflicting or insufficient evidence.

This increment does not claim novelty or superiority over these works. Its contribution is a source-bound, fail-closed integration point in this application, ready for calibrated benchmarking.
