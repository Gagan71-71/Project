# Validation 1.9 — Research Intelligence Expansion

## Objective
Integrate the next recommended product capabilities into one testable workflow, while explicitly separating implemented offline logic from capabilities that require external services, full-text sources, human review or scheduled deployment.

## Market capability gaps and positioning
Competitor documentation reviewed on 2026-11-25:
- Consensus Research Agent: multi-step search planning, citation crawling, DOI/author/similar-paper tools, study comparison, collection gap analysis and citation-backed synthesis.
- Elicit: guided systematic reviews, abstract/full-text screening, structured extraction, source quotations, PRISMA-style reports and optional dual review.
- Scite: citation-statement classification as supporting, contrasting or mentioning, with citation context.
- Scopus AI: concept maps, foundational documents and emerging research themes.
- Litmaps: citation maps and ongoing new-paper monitoring.

These tools are not missing all advanced research capabilities. Our differentiation cannot be a claim that we uniquely invented multi-step search, gap analysis, contradiction analysis, systematic review, citation mapping or monitoring. Our proposed differentiation is a unified, reproducible chain from user-defined interpretation to segment-level evidence, cross-study investigation and targeted follow-up discovery.

## Implemented in 1.9
1. `research_intelligence_workflows.py`
   - `verify_claim_against_corpus`: source passage retrieval; abstains without verifier; validates verifier evidence IDs via EvidenceIntelligence.
   - `investigate_study_pair`: calls existing conservative study comparability engine, optionally compares independent same-metric estimates from 95% CIs, and creates targeted follow-up questions.
   - `build_research_intelligence_report`: integrates PRI recommendations, supplied study-pair investigations and evidence inventory into a reproducible report.
   - `create_review_audit`: protocol validation, dual-review conflict accounting and simplified PRISMA-style flow.
   - `ResearchMonitor`: compares caller-supplied snapshots for new, removed, changed and retraction/correction status records.
   - `representation_report`: exposes descriptive metadata coverage and missingness via existing representation audit.
2. Tests in `tests/test_research_intelligence_workflows.py`.
3. Updated release assessment and handoff.

## Test results
- Full pytest suite: 302 passed.
- New Validation 1.9 integration tests: 7 passed.
- Compileall: run as part of release verification.
- ZIP integrity: run as part of packaging verification.

## Evidence boundaries and remaining gaps
- Full-text PDF extraction is available for supplied/licensed PDFs; this does not provide universal full-text coverage, OCR for scanned PDFs, robust table/figure extraction or publisher entitlement.
- Evidence verification is an adapter contract. Without a configured verifier, it explicitly abstains. A configured LLM verdict still requires calibrated human validation before research-grade use.
- Contradiction investigation now orchestrates the existing comparison and optional approximate independent-estimate comparison, but automatic study-data extraction from arbitrary full texts and evidence-backed causal explanation generation remain unimplemented.
- The effect comparison is not meta-analysis. It requires independent estimates on the same metric and normal approximation from 95% CIs; dependent studies and heterogeneity require specialist methods.
- ResearchMonitor is snapshot comparison, not a scheduler or live provider poller. A deployment scheduler and API integrations are required for unattended alerts.
- Systematic-review support records protocols and dual screening, but does not replace independent reviewers or certify PRISMA compliance. Full-text retrieval and extraction remain input-dependent.
- Representation audit is descriptive and cannot establish population representativeness without target-population denominators.
- No live comparison against Consensus, Elicit, Scite, Scopus AI or Litmaps was performed.
- No claims of superiority or gold-standard scientific accuracy are made.

## Release decision
**Offline integration and regression: PASS.**
**Full autonomous end-to-end research investigation over live full text: NOT ESTABLISHED.**
**Human gold-standard and competitor superiority: NOT ESTABLISHED.**
**Production monitoring and external-provider integrations: NOT ESTABLISHED.**
