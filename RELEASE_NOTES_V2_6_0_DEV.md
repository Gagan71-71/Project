# v2.6.0-dev — Advanced Search / Multi-Perspective Intent Alignment

- Added an optional Advanced Search panel, separate from the standard search page and ranking.
- Added independent Evaluation 1 and Evaluation 2 for alternative user interpretations.
- Added extractive candidate research-question generation from available title/abstract/full-text/methods/findings text.
- Added evidence-unit provenance and separate semantic, conceptual, intent, and relationship diagnostic scores.
- Added up to eight user-entered additional retrieval queries as separate branches.
- Added a separate advanced ranking that preserves the original relevance tier and score.
- Added JSON export of advanced alignment reports.
- Current offline question generation and scores are deterministic heuristics, not LLM judgments or calibrated probabilities.
- Validation: 63 unit tests passed; 10,000-record synthetic ranking stress test passed; compileall passed.
