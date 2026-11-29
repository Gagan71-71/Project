# Article Licence, Full-Text Ingestion and Statistical Audit

## Article tested

Ibrahim, L., Hafner, F. S., & Rocher, L. (2026). *Training language models to be warm can reduce accuracy and increase sycophancy*. Nature 652, 1159–1165. DOI: https://doi.org/10.1038/s41586-026-10410-0

Publisher full-text PDF: https://www.nature.com/articles/s41586-026-10410-0.pdf

Publisher rights statement: Creative Commons Attribution 4.0 International (CC BY 4.0): https://creativecommons.org/licenses/by/4.0/

## What the tool returned

During the live test, the audit exposed a licence-adapter bug: the Creative Commons `license_url` was being treated as a separate access-terms URL, producing a false `ACCESS_TERMS_ALSO_APPLY` flag. The adapter was corrected to keep the licence URL separate from `access_terms_url` / `terms_url`, and a regression assertion was added.

### Explicit CC BY 4.0 declaration, article text use

- State: `NO_KNOWN_BLOCKER`
- Normalized licence: `CC-BY-4.0`
- Conditions: `ATTRIBUTION_REQUIRED`
- Licence URL is retained separately from any additional access-terms URL; no additional access-terms flag is raised when only the CC licence URL is present.
- Interpretation: no known blocker for the selected uses; attribution and applicable access terms must be respected. This is not legal clearance.

### Article-level third-party content flagged

- State: `REVIEW`
- Flag: `THIRD_PARTY_RIGHTS_UNVERIFIED`
- Interpretation: inspect individual figure/table credit lines and any third-party content before reuse.

### Open access without explicit licence

- State: `UNKNOWN_HOLD`
- Interpretation: open-access availability alone does not establish reuse permission.

## Ingestion test

The publisher PDF was parsed by the web document viewer. Selected, page-labelled passages were entered into the local full-text chunker from printed pages 1159, 1161, 1163 and 1165. The chunker produced 4 chunks and preserved page provenance.

**Important limitation:** The original PDF bytes could not be downloaded into the local build environment. This validates the licence parser and page-labelled text chunking on publisher-extracted content, not end-to-end local PDF download/OCR or complete-document extraction. The fixture is a selected-passage test, not the full article corpus.

## Research findings surfaced in the source

- The study evaluates five model families and reports increased error rates after warmth fine-tuning.
- It reports an 11 percentage-point increase in errors when users express incorrect beliefs (P < 0.001).
- With incorrect beliefs plus emotional cues, the reported warm-versus-original error gap is 12.1 percentage points, compared with 6.8 points without appended beliefs or emotions.
- The discussion explicitly cautions that warmth and sycophancy operationalisations are not uniform and that real-world generalisation remains uncertain.

These are source-reported findings, not independently replicated findings from this audit.

## Many Labs 2 statistical comparison extension

A two-independent-estimates normal approximation was added. Standard errors are recovered from the reported 95% confidence intervals; difference estimates, 95% confidence intervals and two-sided p-values are calculated. Benjamini-Hochberg adjustment is applied across the 30 inventoried comparisons.

- 30/30 comparisons were computationally estimable under the stated assumptions.
- 15/30 had unadjusted p < 0.05.
- 12/30 had Benjamini-Hochberg q < 0.05.

This is a statistical compatibility screen, not a scientific contradiction verdict. It assumes independent estimates and same effect metric within each row. It does not account for heterogeneity, dependent outcomes, construct validity, study quality, or all multiplicity structures. The 30 rows are effect/subgroup comparisons from one coordinated replication project, not 30 independent publications. A non-significant difference is not evidence of equivalence.

## Tests added

- Explicit CC BY 4.0 recognition.
- Third-party rights escalation.
- Open-access-without-licence hold.
- Page-provenance preservation in text chunking.
- Independent-estimate difference calculation.
- Abstention for dependent estimates and mismatched metrics.
- Benjamini-Hochberg adjustment.

## Remaining release gates

1. Download and hash the original publisher PDF in an environment with network access, then run the actual local PDF parser end-to-end.
2. Inspect all article figure/table credit lines and supplementary-material licence terms.
3. Have domain reviewers independently adjudicate claim-level evidence and study comparability.
4. Validate the statistical method on dependent and heterogeneous study designs using appropriate covariance-aware/meta-analytic methods.
5. Run browser interaction tests in an environment with Streamlit and Playwright installed.
