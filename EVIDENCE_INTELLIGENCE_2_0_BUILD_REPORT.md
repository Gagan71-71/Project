# Evidence Intelligence 2.0 — Build Report

## Implemented
- Claim-level passage relationship contract: supports / contradicts / neutral / insufficient.
- Evidence-set aggregation: supported / partially_supported / contradicted / mixed / insufficient_evidence.
- Evidence-ID validation and source-bound passage attribution.
- Fail-closed abstention when no verifier is configured.
- Optional OpenAI-compatible structured verifier adapter.
- Streamlit Evidence Intelligence 2.0 panel added to the Evidence & Citation Intelligence workspace tab.
- Benchmark fixture cases for direct support, direct contradiction, neutral topical overlap, insufficient evidence, causal overreach, population mismatch and cross-study conflict.
- Evaluation protocol and research-basis documentation.

## Test results
- Full pytest suite: 106 passed.
- Python compileall: passed.
- ZIP integrity: to be verified at packaging.

## Not yet validated
- Live model endpoint execution (requires local endpoint URL, API key and model).
- Calibration of model confidence (confidence is not empirically calibrated).
- Human-labelled evidence benchmark and inter-rater reliability.
- Full browser launch and Streamlit interaction test.
- Dedicated cross-paper synthesis of study-level contradictions.

## Research interpretation
The system now separates candidate retrieval from evidence verdicts. Lexical similarity alone never produces a support or contradiction verdict. Without a configured verifier, it abstains. This is an engineering safety property, not proof of scientific accuracy.

## Research sources consulted
- CoBiT, EMNLP 2026: https://aclanthology.org/2026.emnlp-main.44/
- SciVER, ACL 2025: https://aclanthology.org/2025.acl-long.420/
- MedRAGChecker, 2026 preprint: https://arxiv.org/abs/2601.06519
- RAG evaluation scoping review: https://pmc.ncbi.nlm.nih.gov/articles/PMC13432247/
