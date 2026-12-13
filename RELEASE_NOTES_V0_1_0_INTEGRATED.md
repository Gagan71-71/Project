# Release 0.1.0 — Independent Integrated Research Workspace

## Added
- Persistent Saved Papers library in the main application.
- Research Map tab integrated into the main application with saved-paper roots, nested research directions, nested explorations, PRI imports under selected parents, status management, history and exports.
- Citation Integrity batch verification integrated into the workspace.
- Citation-context extraction with explicit heuristic-candidate labels.
- Claim-evidence adjudication workflow with evidence-ID validation and safe abstention by default; optional OpenAI-compatible model adapter.
- DOI-based Crossref/OpenAlex retraction and correction metadata lookup.
- Full-text PDF extraction and evidence retrieval retained from the existing Advanced Search module.

## Validation
- 93 unit tests passed.
- 10,000-record synthetic stress test: 0 failures.
- Python compilation passed.

## Not executed / not certified
- Streamlit application launch: Streamlit is not installed in the current build environment.
- Real-browser Playwright test: Chromium browser binary is not installed.
- Live Crossref/OpenAlex/DataCite/arXiv calls: external network access unavailable in this environment.
- Model-backed claim adjudication: requires user-provided endpoint, key and model configuration.

## Known scope limits
- Retraction metadata coverage is limited to Crossref and OpenAlex, not a comprehensive Retraction Watch/publisher index.
- Citation-context categories are heuristic candidates, not validated rhetorical classifications.
- Evidence adjudication quality depends on the configured model and requires human review; default mode abstains.
- OCR for scanned PDFs is not included.
