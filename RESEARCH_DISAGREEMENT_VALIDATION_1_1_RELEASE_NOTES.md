# Research Disagreement Validation 1.1

## Added
- Approximate independent-effect difference testing using 95% CIs, with explicit abstention for dependent estimates or mismatched metrics.
- Benjamini-Hochberg p-value adjustment across the 30 Many Labs 2 effect comparisons.
- Reproducible article licence and selected full-text ingestion audit for Ibrahim et al. (2026), Nature, DOI 10.1038/s41586-026-10410-0.
- Article page provenance fixture and audit JSON output.
- Regression tests for CC BY 4.0 detection, third-party rights review, open-access-without-licence hold, page provenance, statistical assumptions and citation intelligence.

## Defect found and corrected
The paper licence adapter incorrectly treated `license_url` (the Creative Commons licence deed) as a separate access-terms URL. This caused a false `ACCESS_TERMS_ALSO_APPLY` condition. The adapter now separates `license_url` from `access_terms_url` / `terms_url`; a regression test verifies that a licence URL alone does not trigger an access-terms flag.

## Validation
- Full test suite: 175 passed.
- Python compileall: passed.
- Article licence: CC-BY-4.0 recognised; attribution condition reported.
- Article with third-party materials flagged: REVIEW.
- Open-access status without explicit licence: UNKNOWN_HOLD.
- Four selected article text chunks created with printed page provenance.
- Many Labs 2: 30/30 effect comparisons computationally estimable under stated independent-estimate assumptions; 15 raw p < .05; 12 BH q < .05.

## Not claimed
- No expert adjudication was performed.
- No live LLM adjudication was run.
- Original publisher PDF bytes were not downloaded locally; selected publisher-parsed passages were used to test chunking and page provenance.
- The 30 Many Labs 2 effect comparisons are not 30 independent publications.
- Statistical comparison is an approximate compatibility screen, not a meta-analysis or proof of scientific contradiction.
- Streamlit browser interaction was not tested because Streamlit is not installed in the build environment.
