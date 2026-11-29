# PRI + IASR — External Tester Guide

## What is included

This package combines the existing literature-discovery engine with two additive workflows:

### 1. PRI — Proactive Research Intelligence
- Profiles the papers returned by the standard search.
- Produces research directions across training/alignment, methodology/measurement, prevention/mitigation, guardrails/robustness, mechanisms/triggers, contradictory findings/gaps, and human–AI effects.
- Shows matched concepts, supporting paper references, corpus coverage, and suggested follow-up queries.
- Allows a tester to select a direction and launch independent scholarly search branches.
- Preserves the original standard search results and ranking.

### 2. IASR — Intent-Aligned Segment Retrieval
- Takes a standard research question and independently supplied alternative interpretations.
- Extracts evidence units from available abstract, methods, findings, and full-text fields.
- Creates auditable candidate questions from paper text and compares each with the standard question and each alternative interpretation.
- Reports transparent heuristic alignment components and evidence excerpts.
- Optionally accepts lawfully obtained PDFs, extracts page-aware text, chunks the text, and retrieves candidate passages for each intent.
- Keeps the advanced ranking separate and preserves the original relevance tier as the primary ranking key.

## Important interpretation limits

- PRI research directions currently come from deterministic concept profiles. They are corpus-grounded prompts for exploration, not LLM-generated literature reviews.
- IASR candidate questions currently use deterministic extractive templates. Scores are lexical/concept-normalization heuristics, not embedding-based semantic probabilities, calibrated confidence, or proof that a paper supports a claim.
- PDF passage retrieval identifies candidate evidence only. It does not adjudicate support, contradiction, causality, or study quality.
- Metadata-only records will yield abstract/title evidence only. Full-paper section analysis requires the tester to upload PDFs they are authorised to process.
- Scanned PDFs require OCR; OCR is not included in this build.
- Scholarly retrieval requires outbound network access to the configured provider APIs. Provider outages/rate limits can affect results.

## Local setup

Recommended Python: 3.11 or 3.12.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\\Scripts\\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL printed by Streamlit (normally `http://localhost:8501`).

## Suggested tester workflow

1. Run the same baseline research question and save the standard result export.
2. Review the PRI directions. For each direction, check whether its supporting papers genuinely justify the direction and whether the coverage count is accurate.
3. Select one PRI direction and run its follow-up branch. Check whether the branch finds useful new papers and whether it preserves direct/adjacent relevance tiers.
4. Open IASR. Keep the standard question fixed and enter two distinct interpretations.
5. Run IASR without PDFs first. Check whether the extracted evidence and candidate questions faithfully represent the abstract text.
6. Repeat with one or more full-text PDFs that you are authorised to process. Check page locations, evidence excerpts, and whether the retrieved passages are actually relevant to each interpretation.
7. Download `pri_recommendations.json`, `iasr_analysis_report.json`, and `iasr_evidence_review.csv` and record incorrect matches, missing evidence, duplicate questions, and useful discoveries.
8. Compare the standard result list before and after PRI/IASR. The standard list and scores should remain unchanged.

## Feedback template

For each issue, report:
- Feature: PRI or IASR
- Research question
- Paper title and DOI/URL
- Expected result
- Actual result
- Error type: false positive / false negative / unsupported inference / missing evidence / ranking issue / extraction issue / provider failure
- Screenshot or exported JSON/CSV row

## Automated validation

From the project root:

```bash
python -m pip install pytest
PYTHONPATH=src python -m pytest -q
```

The test suite validates core logic and regression protections. It does not establish live-provider recall, external platform parity, calibrated alignment accuracy, or full-text coverage.
