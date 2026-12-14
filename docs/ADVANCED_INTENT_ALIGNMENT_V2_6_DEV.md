# Advanced Search: Multi-Perspective Semantic Intent Alignment (v2.6.0-dev)

## Purpose

An optional second-pass workflow over the standard search corpus. It compares the user's standard research question, independent alternative interpretations, and question-like representations derived from each paper's available content. It creates a separate advanced ranking and never changes the standard search results, scores, or first-page behavior.

## Two independent evaluations

For each paper, Evaluation 1 compares the paper-derived candidate question and evidence against User Interpretation 1. Evaluation 2 repeats the process independently for User Interpretation 2. Each evaluation also retains a separate comparison of the standard question against the alternative interpretation.

## Evidence pipeline

1. Use available abstract, full text, methods, and findings fields to extract evidence units.
2. Preserve the source field and sentence index for each unit.
3. Generate candidate questions that represent what the supplied paper text appears to investigate or provide evidence about.
4. Compare each candidate question to the standard question and each user interpretation separately.
5. Retain the best matching candidate question, its evidence unit(s), and the score components.
6. Rerank only within the existing relevance tiers. Existing direct/core papers remain above adjacent/supporting papers; advanced alignment cannot promote an adjacent paper over a direct one.

## Score dimensions

- Semantic similarity: lexical-set Jaccard proxy in the current offline fallback.
- Conceptual alignment: proportion of standard/interpretation concepts shared.
- Intent alignment: shared content-token overlap.
- Relationship alignment: overlap in explicit relationship categories such as causal, repeated pressure, position change, and preferred answer.
- Overall alignment: equal-weight mean of the four current heuristic components.

These are uncalibrated diagnostic scores, not probabilities, truth scores, or proof of academic support. Semantic similarity and conceptual equivalence are not interchangeable.

## Important implementation boundary

The current version uses deterministic extractive candidate-question templates and sentence-level evidence units. It does **not** yet use an LLM to interpret methodology/findings, does not claim to recover an author's intended research question, and does not yet provide calibrated semantic embeddings or FAISS indexing for this feature. The UI explicitly discloses this limitation. A configured model adapter and independently validated evaluation set are required before describing the output as model-validated semantic interpretation.

The feature supports additional user-entered search queries as separate, verified retrieval branches. Their results are deduplicated into the advanced corpus and do not alter the primary result list.

## Accuracy protections

- Standard search remains unchanged unless the user explicitly opens Advanced Search.
- Additional queries are separate branches with query provenance.
- Original relevance tier is the primary sort key; advanced alignment only reranks within a tier.
- No score is described as a probability or evidence of causality.
- Evidence excerpts retain their source field; unavailable full text is not fabricated.
- A high alignment score does not establish that a paper's findings support the proposed causal relationship.

## Next implementation stages

1. Add model-backed paper question generation with structured JSON and evidence-span citations.
2. Add licensed/open-access full-text acquisition and robust PDF extraction; OCR only for scanned documents when needed.
3. Add chunk embeddings and vector retrieval (FAISS or equivalent) as a candidate-selection accelerator, not a relevance verdict.
4. Use a lightweight LLM to adjudicate shortlisted evidence passages in batches; require quoted evidence and uncertainty labels.
5. Evaluate against human-labelled examples with inter-annotator agreement, calibration, false-positive and false-negative analysis.
6. Add a separate support/contradiction/insufficient-evidence verdict based on methods and findings, not question similarity alone.

## v2.6.1-dev — local evidence extraction and candidate retrieval

- Added page-aware PDF extraction using PyMuPDF when installed, with pypdf fallback.
- Added overlapping evidence chunks with stable IDs and page/field provenance.
- Added local evidence retrieval: sentence-transformer embeddings when installed, optional FAISS inner-product index, and TF-IDF cosine fallback when model weights/dependencies are unavailable.
- Added an optional PDF uploader to Advanced Search. Uploaded PDFs are processed locally for the current run; extraction statistics, scanned-PDF/OCR warnings, and separate candidate passage sets are shown for the standard question and each interpretation.
- Added a provider-neutral model-analysis adapter contract, prompt builder, required JSON structure, and evidence-ID validation. No API provider is invoked by default.
- Vector retrieval is candidate selection only. It is not a support verdict, causal inference, relevance label, or evidence of author intent.
- PDF extraction is not OCR. Scanned image-only files are flagged; OCR is a separate future capability.
- Only upload papers that the user is authorised to process. Open access does not itself grant unrestricted text reuse or redistribution rights.

Install optional local evidence dependencies with:

```bash
pip install -e ".[evidence,app]"
```

For a lightweight no-model fallback, the base dependencies plus scikit-learn are sufficient for TF-IDF retrieval. Sentence-transformer weights are downloaded on first use; FAISS is optional.

The model adapter is a callable interface. The application does not make paid API calls until a provider implementation is explicitly configured. Structured outputs must cite known evidence IDs; invalid or uncited outputs are rejected before reporting.
