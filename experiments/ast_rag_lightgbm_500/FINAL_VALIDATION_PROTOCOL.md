# AST RAG + LightGBM final validation protocol

- Six independent deterministic seeds.
- 500 query scenarios per seed; 10 candidates per query (5,000 candidate rows per seed).
- Entire task families are held out: 14 families for training and 6 unseen target families for testing.
- Compare TF-IDF, deterministic AST-aware scoring, lexical-only LightGBM, and AST-feature LightGBM.
- Report held-out nDCG@5, Recall@5, counterevidence coverage@5, MRR, parse success and feature importance.
- A component is retained only if it passes its gate in at least 80% of seeds.
- AST retrieval gate: at least +0.03 nDCG@5 over TF-IDF.
- AST+LightGBM gate: additionally at least +0.02 nDCG@5 over lexical-only LightGBM.
- All runs require at least 99% parser success and zero target-family overlap.

The synthetic suite is a controlled code-retrieval test, not a real-repository or scholarly-literature benchmark. A positive result authorizes only a blinded, human-labelled real-corpus pilot.
