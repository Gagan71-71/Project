# Independent Research Workspace — integrated build

This is an independent application package. Earlier Trident material was used as reference input only; no Trident runtime/source dependency exists.

## Integrated features

- Existing v2.6.5-dev discovery engine, provider retrieval, ranking, PRI recommendation layer and IASR advanced evidence workflow.
- Persistent Saved Papers library (`data/saved_papers.json`).
- Research Map Mode in the app: saved paper root, multi-level directions/explorations, saved-paper attachments, PRI recommendation import under a selected parent, node status/editing, event history, JSON and Mermaid export. Map files persist under `data/research_maps/`.
- Citation Integrity batch interface: DOI/arXiv registry checks (Crossref, OpenAlex, DataCite / arXiv), conservative metadata comparison, endpoint checks with an HTTPS host allowlist and redirect restrictions.
- Citation-context extraction from user-supplied full text with provisional supporting/contrasting/mentioning language candidates. These are heuristics, not adjudicated citation functions.
- Claim–evidence adjudication contract with strict evidence-ID validation. Without a configured model it abstains as `insufficient_evidence`. Optional OpenAI-compatible endpoint is configured through `.env`/environment variables.
- DOI retraction/correction metadata lookup against Crossref and OpenAlex. This is a signal check, not a complete Retraction Watch or publisher-notice index; absence of a signal is not proof of no retraction.
- Local PDF text extraction and evidence passage retrieval remain available through Advanced Search. OCR is not bundled for scanned PDFs.

## Run

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
streamlit run app.py
```

## Optional model-backed claim adjudication

Set `RESEARCH_LLM_ENDPOINT`, `RESEARCH_LLM_API_KEY`, and `RESEARCH_LLM_MODEL`. The endpoint must be HTTPS and support an OpenAI-compatible Chat Completions request with JSON response mode. Model outputs are checked against the evidence IDs supplied to the model. This is not a substitute for human review on high-stakes claims.

## Tests

```bash
PYTHONPATH=src python -m pytest -q
python -m compileall -q app.py src tests
python tests/stress_test_100x100.py
```

Browser test (requires a separately installed Chromium browser and an explicitly approved public HTTPS hostname):

```bash
pip install playwright
playwright install chromium
python browser_check/playwright_check.py https://approved.example/paper --allow-host approved.example
```

Live registry and browser checks are environment-dependent. Offline tests do not certify live provider availability or the truth of scholarly claims.

## Explicit limitations

- Retraction detection is limited to Crossref/OpenAlex metadata returned for the DOI; it is not exhaustive.
- Citation-context labels are heuristic candidates, not Scite-style validated rhetorical classifications.
- Claim-evidence verdicts require a configured external LLM adapter; default behavior is a safe abstention.
- Full-text interpretation depends on lawfully supplied PDFs/text and available extraction quality. Scanned PDF OCR is not included.
- Browser test and live network tests must be run in the deployment environment; they were not represented as passed in this build report.
- Streamlit is a declared dependency but was unavailable in the current build environment, so the UI could not be launched here. Python syntax and all offline tests passed.
