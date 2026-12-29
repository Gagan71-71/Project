# Research Workspace — Phase 1.4 access-aware evidence and currency build

The current user interface has eight sections: **New Research, Access & Evidence, Evidence Lab, Systematic Review, Projects, Chats, Research Map, and Settings**. Projects persist searches, PRI recommendations, IASR outputs and saved papers. Research Map contains the research graph; Write holds a format-specific Roadmap for journal articles, review/systematic reviews, theses, audiobooks, videos/presentations, podcasts/lectures, books/chapters, proposals and custom outputs. Chats persist locally and can be linked to projects.

The application includes model-assisted interpretation alignment (IASR), corpus-grounded research directions (PRI), page/quote-validated scientific extraction, evidence-linked two-study investigations, project-aware chat, source-placement suggestions, saved source PDFs and extraction artefacts with reviewer corrections, persistent literature snapshots, and citation graph snapshots. Model scores remain uncalibrated advisory outputs. The clean UI excludes developer demos and raw diagnostics. QA fixtures and test modules remain in the source archive, outside the normal interface. The release assessment is in `FINAL_BUILD_RELEASE_ASSESSMENT.md`; run instructions and limits are documented below.

**Plan & Write:** the Write view has a Deliverable dropdown (articles, reviews, thesis, book, proposal, audiobook, podcast, PPTX, study guide, synthesis). Each deliverable has its own outline, papers and drafts. Generate uses the local Ollama model and paper abstracts only, never overwrites typed text, and its output is not checked. Audio files and `.pptx` export are not included. **Markdown file for LLMs** writes one short context file (under 250 words) from the chosen papers, their focus notes and your appraisal.

**Research assistant:** a floating button on every page opens a panel on the right. It answers from the project's saved papers, focus notes, review and earlier analyses, and from papers you attach from other projects. It fetches nothing from the web; messages go through the scope guard before a model answers. Each saved paper has a **My focus** tab for what you want from it.

**Validation boundary:** existing reports record historical test runs. Current Issue #4 implementation results, exact commands and unavailable validations are recorded in `TEST_EVIDENCE.md`; historical results are not represented as current test results. Synthetic/Streamlit AppTest coverage does not establish browser behavior or scientific accuracy. Live providers, expert adjudication and native Windows execution remain unverified.

---

# Research Discovery Engine — v2.5.1 development

A reproducible, iterative scholarly-search prototype for discovering research about sycophancy in AI/LLMs while filtering unrelated uses of *sycophancy* (including human/social/neuroscience contexts).

## What it does
- Searches OpenAlex, Crossref and Semantic Scholar using public APIs (no API key required for the default adapters; providers may impose rate limits).
- Normalizes title/abstract/keyword text, removes general stop words while preserving domain phrases and meaningful terms.
- Scores papers with a transparent hybrid of BM25-style lexical relevance, exact phrase/title boosts, AI-domain evidence and off-topic penalties. Optional semantic models are explicitly reported as loaded or unavailable.
- Runs an unchanged exact-query baseline, followed by topic-aware research dimensions and bounded lexical expansion.
- Uses two query variants per dimension; the Sycophancy in AI topic has a dedicated taxonomy while other topics use a generic evidence-oriented taxonomy.
- Can expand through OpenAlex backward references and forward citing works; citation discovery is tracked separately and never promotes relevance.
- Uses BM25 lexical scoring plus optional local sentence-transformer semantic scoring and cross-encoder reranking.
- Deduplicates by DOI, OpenAlex ID, Semantic Scholar ID and normalized title.
- Exports a CSV and JSON search ledger with iteration, source, score, decision and expansion provenance.
- Imports comparison results from Scopus AI, Elicit, Consensus or Semantic Scholar exports for a like-for-like benchmark.
- Computes judged-only precision@k, recall@k (against an explicitly labelled pool), nDCG@k and judged coverage. Missing, malformed or conflicting labels are unjudged; nDCG is withheld when top-k results include unjudged records.

## Important limitations
- This is a research prototype, not a replacement for systematic-review protocols or licensed database access.
- API coverage differs by provider. Missing records are not necessarily retrieval failures.
- With the optional `semantic` install, two local models rank results by default (see docs/MODEL_FIRST_RANKING.md). Without it, ranking is explainable lexical/domain scoring. Neither is human-level understanding.
- Abstract availability is incomplete. Full-text screening requires lawful access to the paper and is not silently inferred from metadata.
- Convergence means no new relevant papers were found under the configured query/API budget; it does not prove that all literature has been found.
- Comparative model-output evaluation is conducted through independent, blinded LLM adjudication using ChatGPT, Claude and Gemini. New human-labelled or human-adjudicated acceptance cases are not required for the current programme. Existing published benchmark annotations may be retained for conventional benchmark metrics, with their original provenance and split definitions preserved. LLM-panel results are labelled `LLM_JUDGED` (no model judges its own output) and are reported separately from published-annotation metrics; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`. The bundled seed set is a smoke-test set, not a complete gold standard.

## Local development loop

1. Install once (see **Quick start** below), then run `python -m streamlit run app.py` from the repository root and keep the browser tab open.
2. In a second terminal in the same folder, start Claude Code (`claude`) or open the folder in Cursor. `CLAUDE.md` points Claude Code to the rules in `AGENTS.md`.
3. Ask for the screen change and its behavior in one request. `.streamlit/config.toml` reruns the app on save.
4. Work on a branch, run `python -m pytest -q`, and open a pull request. Hosting steps are in `STREAMLIT_DEPLOYMENT.md`.

## Quick start

The live scholarly adapters require an internet connection when you run the app. The build environment used for packaging had outbound networking disabled, so the adapters were validated with mocked provider responses; see `docs/VALIDATION_REPORT.md`.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
python -m pip install --upgrade pip
python -m pip install -e ".[app,test]" -r requirements.txt
python -m streamlit run app.py
```

Editable installation registers the `sycophancy_search` package and its CLI entry points. The `test` extra installs pytest. `requirements.txt` adds the project's broader PDF, OCR and browser dependencies. To install only the UI and core package, use `python -m pip install -e ".[app]"`.

Or run from the command line:

```bash
python -m sycophancy_search.cli run --query "Sycophancy in AI" --iterations 8 --per-provider 50 --output outputs/run
python -m sycophancy_search.cli benchmark --gold data/gold_labels.csv --systems data/system_results_example.csv --output outputs/benchmark.json
python -m pytest -q
```

## Application and service entry points

- `app.py`: eight-section local Streamlit user interface.
- `api_server.py`: loopback-first authenticated REST API; see `API_INTEGRATION.md`.
- `mcp_server.py`: local MCP stdio server; see `CLAUDE_DESKTOP_MCP_SETUP.md`.
- `sycophancy-search` and `sycophancy-link-audit`: installed CLI commands declared in `pyproject.toml`.
- `autonomous_cycle/runner.py`: opt-in research and isolated implementation workflow. Configured agent, test and benchmark commands require a no-network Docker/Podman container and run without shell interpretation; unavailable container support blocks execution. See `autonomous_cycle/README.md` for the trust boundary.

Set `OPENALEX_MAILTO` to an email address to identify polite API use. Optional `SEMANTIC_SCHOLAR_API_KEY` increases Semantic Scholar rate limits.

External provider, model and link-audit requests require `PUBLIC_EGRESS_PROXY` in the local environment. Configure an operator-managed HTTP(S) proxy that enforces public-address-only egress, including blocking loopback, private, link-local, reserved and cloud metadata destinations. The app ignores ambient proxy variables, validates DNS answers as defense in depth and blocks automatic redirects. It does not pin DNS answers to the proxy's connection; proxy policy enforcement is required to prevent rebinding at connection time. See `.env.example` and `SECURITY_REVIEW.md`.

## Benchmarking Scopus AI
1. Run the exact query `Sycophancy in AI` in Scopus AI.
2. Export the result list with title, DOI, abstract and year if your subscription permits. If export is unavailable, paste the first N titles/DOIs into a CSV with the same columns.
3. Save as `scopus_ai.csv` and run:

```bash
python -m sycophancy_search.cli compare --ours outputs/run/results.csv --baseline scopus_ai.csv --gold data/gold_labels.csv --k 10,20,50
```

Do not use credentials or automate access in violation of Scopus/Elsevier terms. The project does not claim to have queried Scopus AI.

## CSV schema for benchmark imports
Required: `title`. Recommended: `doi`, `abstract`, `year`, `source`, `url`.

## Relevance labels
- `2` = directly about AI/LLM sycophancy (definition, causes, measurement, benchmarks, mitigation, effects, multimodal/model-specific work).
- `1` = substantively adjacent (AI agreement/agreeableness/deference, truthfulness under user pressure, preference optimization) but sycophancy is not a central construct.
- `0` = not relevant (human sycophancy, neuroscience/clinical/social sycophancy without AI as research object, unrelated uses).

For primary evaluation, count only label 2 as relevant; report label 1 separately as adjacent.

## Full-text PDF screening

The discovery adapters search metadata and abstracts. For complete-paper screening, provide lawful local PDFs:

```bash
pip install -e '.[pdf]'
sycophancy-search screen-pdfs papers/*.pdf --output outputs/pdf_screening.csv
```

Image-only/scanned PDFs need OCR; the current extractor reports low/empty extracted text rather than inventing content. The PDF screen is a relevance triage aid, not a substitute for human full-text review.



## Version 2.6.3-dev — Intent alignment repair and benchmark expansion

After the initial search, the app profiles the retrieved papers and presents optional research directions. Each recommendation explains its rationale, shows matched concepts and supporting papers from the current corpus, reports corpus coverage, and proposes follow-up queries. Selecting a direction launches an independent search branch and ranking; standard results are never modified. Sparse coverage is described as possible undercoverage, not a proven literature gap.

The current recommendation profiles are transparent deterministic heuristics, not an LLM literature synthesis. A model-backed recommendation adapter and human-calibrated confidence are future work. See `docs/PROACTIVE_RESEARCH_RECOMMENDATIONS_V2_6_2.md`.

## Version 2.0 improvements

- Corpus-level BM25 with document-frequency IDF and average document length.
- Multi-branch query expansion rather than one combined expansion query.
- Optional local sentence-transformer embeddings and cross-encoder reranking.
- Optional OpenAI-compatible relevance verifier (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `RELEVANCE_MODEL`).
- Bidirectional OpenAlex citation discovery (references and citing works).
- Citation-velocity and metadata completeness signals; no fabricated journal-impact score.
- Capability status in `run.json` makes optional models and verification status explicit.

### Enable optional semantic ranking

```bash
pip install -e ".[semantic]"
```

Set `DISABLE_EMBEDDINGS=1` to force deterministic lexical-only mode. The first model run may download model weights and requires internet access.

### Enable LLM relevance verification

Set `OPENAI_API_KEY`; optionally set `OPENAI_BASE_URL` and `RELEVANCE_MODEL`. The verifier screens up to 20 top-ranked candidates and records `llm_label`, `llm_confidence`, `llm_rationale`, `llm_evidence`, and model name. It is advisory, not ground truth. It is disabled automatically when no key is configured.

### Important validation boundary

Offline tests validate ranking math, query planning, deduplication, provider parsing, and failure handling. They do not establish live retrieval recall, scholarly completeness, or parity with commercial databases. Optional embedding/reranker/LLM layers require their respective dependencies, model downloads, credentials, and live tests.


### Run v2

```bash
pip install -e ".[app]"
streamlit run app.py
```

Semantic embeddings and cross-encoder reranking always run when installed; the app has no switch for them. To run without them, set `DISABLE_EMBEDDINGS=1` and `DISABLE_RERANKER=1`. The app then shows **Basic search mode** with the results. The LLM verifier only activates when an API key is configured.


## Version 2.1 — strict screening and verifiable retrieval

- Strict, explainable relevance screen separates direct / adjacent / irrelevant AI-sycophancy research.
- Ranking score combines corpus BM25 with strict relevance evidence; screen confidence and evidence are exported.
- Same-title preprint/published-version deduplication, preserving alternate DOI identifiers.
- Live retrieval can require independent Crossref or DataCite DOI metadata verification AND a reachable DOI/publisher landing URL before retaining a record.
- Verification audit records accepted/rejected papers and reasons. Network failures are not mislabeled as invalid papers.
- Three-way benchmark script applies the same strict scoring model to the existing Engine, Consensus and Scopus exports and reports metadata coverage, duplicate counts, P@K, Recall@K and nDCG where prior labels exist.

### Run the three-way benchmark

```bash
python benchmark/three_way_benchmark.py \
  --engine /path/to/sycophancy_ai_results.csv \
  --consensus "/path/to/Sycophancy in Large Language Models - 22 Nov 2026.csv" \
  --scopus /path/to/Scopus_133_results_title_screened.csv
```

For live DOI registry and landing-page checks (requires outbound internet):

```bash
python benchmark/three_way_benchmark.py \
  --engine /path/to/sycophancy_ai_results.csv \
  --consensus "/path/to/Sycophancy in Large Language Models - 22 Nov 2026.csv" \
  --scopus /path/to/Scopus_133_results_title_screened.csv \
  --verify-links
```

If internet is unavailable, link states are recorded as `not_tested_network_blocked`; they are never called invalid. A DOI that exists in a registry is not automatically considered reachable: the DOI/publisher landing URL must return a reachable HTTP response for live retrieval acceptance.


The v2.1 ZIP includes the three supplied benchmark input exports under `benchmark/input/`. From the project root, run:

```bash
python benchmark/three_way_benchmark.py
python benchmark/three_way_benchmark.py --verify-links
```

The second command performs live checks when network access is available.


## v2.1.1 — enriched Consensus export

The benchmark input now includes the Consensus CSV + RIS pair. The RIS metadata is joined to the CSV by normalized title and provides DOI and Consensus paper-page URLs for all 50 papers. See `benchmark/CONSENSUS_RIS_INGESTION_AND_BENCHMARK_ADDENDUM_V2_1_1.md` and `benchmark/consensus_ris_metadata_audit.csv`.

Run the three-way benchmark from the project root:

```bash
python benchmark/three_way_benchmark.py
python benchmark/three_way_benchmark.py --verify-links
```


## Version 2.2 — Research Integrity & Provenance Gate

This release adds a fail-closed authenticity layer independent of topical relevance.

### Supported identifiers
- DOI (Crossref and DataCite registration metadata)
- arXiv ID (arXiv Atom API)
- PMID and PMCID (NCBI E-utilities)
- OpenAlex Work ID
- Semantic Scholar paper ID

ORCID, ISSN, ISBN and ROR are recognized as author, journal, book and institution identifiers respectively; they are not accepted as paper identifiers.

### Publication policy
A newly retrieved record is publishable only when at least one supported paper identifier resolves to authoritative metadata, the registered title matches, and a source landing URL is reachable. Identifier mismatches are rejected. Access blocks, rate limits and network failures are quarantined as inconclusive, never labelled fake. No URL or identifier is fabricated to fill missing metadata.

### Run the integrity benchmark
From the project root:

```bash
python benchmark/integrity_benchmark.py
```

This produces an inventory without making network claims. To perform real registry and URL checks:

```bash
python benchmark/integrity_benchmark.py --live
```

The live run writes `benchmark/three_way_integrity_audit.csv` and `benchmark/three_way_integrity_summary.csv`. Network failures remain inconclusive.


## v2.3 — paper reuse/licence triage

Each ranked paper now includes a `licence_summary` object and the Streamlit paper panel shows the reuse decision. Missing licence evidence is `UNKNOWN_HOLD`, never permission. For a held record the summary includes author names, any author email actually present in provider metadata, and a publisher/repository contact route when an email is absent. It also includes a clear non-legal-advice disclaimer.

Run the frozen three-way licence audit:
```bash
python benchmark/paper_licence_benchmark.py
```
Outputs: `benchmark/three_way_paper_licence_audit.csv` and `benchmark/three_way_paper_licence_summary.json`.

**Important:** the integrated Trident v0.2.3 triage code has unresolved upstream review findings N10 (high) and N11 (medium), documented in `src/sycophancy_search/licensing/TRIDENT_ADAPTATION_NOTES.md`. It is advisory only; do not treat it as legal clearance. The current competitor exports contain no explicit licence declarations, so all 240 benchmark records are held for manual licence confirmation. This does not prove the papers are actually unlicensed.


## v2.3.1 integrity corrections

- Maps Consensus `Consensus URL` into the integrity audit and falls back to the DOI resolver URL when a verified DOI exists but no source URL was supplied.
- Uses dtype-safe pandas CSV loading to avoid mixed-type `fillna` warnings.
- Normalizes title punctuation and accepts meaningful registry-shortened title variants using token containment.
- Conflicting identifier evidence is routed to `manual_review` instead of automatic rejection.
- Adds bounded retries for transient HTTP 429/5xx and network errors.
- Writes decision reasons, link-attempt evidence and verified-identifier counts to the audit CSV.
- Declares ReportLab and pandas in package dependencies.

`publish` means the configured identity and landing-link checks passed; it is not a legal licence grant or independent topical-relevance approval. `manual_review`, `quarantine`, and `reject` remain separate outcomes.


## Version 2.4.0 — Hybrid retrieval and reproducible evaluation

### Added scholarly sources
- arXiv Atom API for AI/ML preprints (no API key; the adapter enforces a 3-second pause between arXiv requests).
- Europe PMC REST API for biomedical and interdisciplinary literature (no API key).
- Existing OpenAlex, Crossref, and Semantic Scholar adapters remain enabled.

### Reliability
- Local SQLite response cache (default 24-hour TTL; configurable with `SYCO_SEARCH_CACHE` and `SYCO_SEARCH_CACHE_TTL`).
- Bounded retry/backoff for transient HTTP statuses and connection timeouts.
- Retry-After support for rate-limited responses.
- OpenAlex and Crossref polite-pool contact settings via `OPENALEX_MAILTO` and `CROSSREF_MAILTO`.
- Optional OpenAlex API key via `OPENALEX_API_KEY`; optional Semantic Scholar key via `SEMANTIC_SCHOLAR_API_KEY`.

### Hybrid ranking
- Corpus BM25 remains the lexical baseline.
- Optional local sentence-transformer embeddings and cross-encoder reranking remain optional; install with `pip install -e ".[semantic]"`.
- No model score is treated as human ground truth. The engine exports ranking evidence and screening explanations.

### Equal top-50 and blinded common-pool evaluation
Prepare equal-size exports and a blinded common review pool from fresh platform exports:

```bash
python benchmark/prepare_equal_top50.py \\
  --engine path/to/engine_results.csv \\
  --consensus path/to/consensus_top_results.csv \\
  --scopus path/to/scopus_top_results.csv \\
  --out benchmark/final_comparison
```

This writes top-50 exports for each platform, a deduplicated and deterministically shuffled common-pool review file, and a manifest. Label columns are deliberately blank. Under the current programme the pool is judged by the blinded LLM panel in `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`; its labels are `LLM_JUDGED` and must not be entered or reported as human labels. Judges must not see platform scores or the engine's predicted relevance label. After adjudication, calculate P@10/20/50 and graded nDCG@10/20/50 using the same labels. Report unique-paper discovery separately from ranking quality.

### API and data caveats
- API coverage, indexing policies, metadata completeness and rate limits differ by source.
- A paper appearing in multiple APIs is deduplicated, but source provenance is retained.
- A DOI or URL being resolvable does not grant rights to reuse the abstract or full text.
- arXiv and Europe PMC increase discovery coverage but do not guarantee topical relevance.
- Fresh live retrieval and benchmark results must be measured on the user's machine; offline tests do not prove recall or superiority over commercial platforms.


## v2.4.1 provider diagnostics

The Streamlit app now includes a provider coverage panel showing provider calls, raw records returned, HTTP statuses, cache hits, elapsed time, and errors. It also reports records before merge, unique records after merge, and DOI/title verification outcomes. Enable **Use exact query only** (default) to execute only the entered research question without generated expansion queries. See `benchmark/V2_4_1_RELEASE_AND_PROVIDER_DIAGNOSTICS.md` for the release notes and recommended baseline settings.

## v2.5.0 development — multi-dimensional research discovery

The development branch adds a structured 11-dimension query plan. The exact user query is executed first as an identifiable baseline; dimension-specific branches then explore definitions/taxonomy, mechanisms, elicitation triggers, training/alignment, measurement/benchmarks, mitigation, outcomes/harms, human–AI interaction, agents/multimodal systems, related constructs, and limitations/open problems.

Every candidate retains its discovery dimension(s), exact discovery query/queries, and query type. Deduplication preserves all discovery paths. Dimension results continue through the existing verification and relevance-screening gates; no dimension receives a shortcut around integrity checks. The dashboard reports distinct retained-paper counts by dimension.

Run with dimensions enabled by default:

```bash
pip install -e ".[app]"
streamlit run app.py
```

In the sidebar, keep **Search across 11 research dimensions** enabled. For a single-query baseline run, pass `exact_query_only=True` to `run_search`; the app has no switch for it. See `docs/RESEARCH_DIMENSIONS_V2_5.md` for the protocol and limitations.

This increment improves query planning and coverage instrumentation. It does not establish superiority over Consensus; that requires a controlled, independently adjudicated comparison using synchronized top-k exports and the same relevance pool.


## v2.5.1 development: accuracy and breadth are independent

- The result order is tiered: direct/core first, adjacent/supporting second, screened-out records last. Citation counts only break ties within a tier.
- Discovery dimensions, citation graph provenance and provider count do not increase a paper's relevance tier.
- The UI separates core, supporting and screened-out records into distinct tabs.
- Generic research dimensions are topic-anchored, so unrelated titles are not searched with sycophancy-specific terminology.
- See `docs/RETRIEVAL_AND_RANKING_POLICY_V2_5_1.md` for the acceptance rules.


## Ten-topic generalization smoke suite

`benchmark/topic_suite/topic_suite_v1.csv` defines the initial ten-query suite. The exact primary query is `Sycophancy in AI`; the other nine queries test whether the generic topic-anchored planner and relevance screen work outside that domain. These are engineering smoke tests, not live scholarly recall benchmarks. Live retrieval, human relevance adjudication, and platform comparisons are separate evaluation stages.

## v2.5.2-dev — universal intent navigation and Top 100

The discovery interface now supports a Top-100 result view (configurable from 10 to 100) and exports `top_results.csv` separately from the full corpus. Each result receives transparent, domain-agnostic intent clusters and a descriptive technical-depth label. An MMR-style selector reduces near-duplicate results within each relevance tier while preserving the original relevance score and the strict direct → adjacent → screened-out order.

These are navigation aids, not universal truth or quality scores. The lexical intent classifier is a deterministic baseline and should be calibrated against labelled datasets for each domain. Run tests with `pytest -q`.

## Advanced Search (v2.6.0-dev)

The optional **Advanced Search — Paper-to-Intent Alignment** panel compares a standard research question with two independent user interpretations and paper-derived candidate questions. It can also run additional user-entered retrieval queries. The advanced ranking is separate from the standard ranking and preserves original relevance tiers.

Current limitation: the no-API implementation uses deterministic extractive candidate-question templates and transparent lexical/concept/relationship heuristics. It is an engineering prototype, not a validated LLM semantic evaluator. Full-text availability, licensed extraction, model-backed interpretation, evidence-grounded support/contradiction adjudication, and calibration remain future work. See `docs/ADVANCED_INTENT_ALIGNMENT_V2_6_DEV.md`.

## v2.6.1-dev — evidence-grounded Advanced Search

Advanced Search now supports optional local PDF uploads, page-aware text extraction, overlapping evidence chunks, and candidate passage retrieval. Install the optional stack with `pip install -e ".[app,evidence]"`. Sentence-transformers provides semantic embeddings; FAISS is optional; TF-IDF is the local fallback. The app displays separately retrieved passages for the standard research question and each alternative interpretation.

A provider-neutral model-analysis adapter contract is included. It requires generated questions and support/contradiction/mixed/insufficient-evidence assessments to cite known evidence IDs. No API is called by default. Candidate retrieval similarity is not evidence of support, causal validity, or author intent. OCR and a live model provider integration remain future work.


## v2.6.3-dev validation note

See `docs/VALIDATION_AND_GAP_REPORT_V2_6_3_DEV.md` for current test results, known limitations, the 100-topic synthetic smoke suite, and the 20-prompt manual/two-LLM benchmark pack. Live provider retrieval and Streamlit browser testing have not been completed in this runtime.

## Research Engineering Control Center

On macOS, double-click `CONTROL_CENTER.command` to create/use `.venv`, install dependencies and open the control menu. From Terminal, run `python control_center/console.py menu`. The menu can launch Streamlit, run the full QA suite, focus-test PRI/IASR, run benchmark tests and inspect reports. See `control_center/README.md`.

Product positioning and evidence-based competitor gap assessment: `PRODUCT_POSITIONING_AND_GAP_ASSESSMENT.md`.


## Autonomous research-to-release cycle

Submit a research improvement prompt and create an auditable cycle report:

```bash
python autonomous_cycle/runner.py --prompt "Improve semantic evidence alignment and contradiction detection"
```

The cycle searches OpenAlex and Crossref, stores raw records, validates metadata shape, creates a research gap/implementation report, copies the project into an isolated workspace, and prepares testing and local-release gates. For actual code generation, configure `RESEARCH_AGENT_COMMAND` to a local coding-agent CLI that accepts instructions on stdin and modifies only the isolated workspace. Without that backend, it deliberately stops at an implementation specification and marks build/tests/release as not executed or blocked.

Public deployment and production merge are disabled by default. See `autonomous_cycle/README.md` and `autonomous_cycle/OPERATING_POLICY.md`.


## Evidence Intelligence 2.0
A claim-level evidence relation engine is available in `src/sycophancy_search/evidence_intelligence.py`. It distinguishes passage candidate retrieval from support/contradiction verdicts, requires evidence IDs and rationale, rejects invalid attribution, and abstains without a configured verifier. See `docs/EVIDENCE_INTELLIGENCE_2_0.md`.

### Citation Network (Validation 1.2)
The Research Workspace includes a separate Citation Network tab. It builds an auditable directed citation graph from reference lists supplied by OpenAlex records, computes within-snapshot co-citation and bibliographic coupling, persists snapshots in SQLite, and exports graph diagnostics. These graph metrics do not alter relevance scores or ranking. See `docs/CITATION_GRAPH_1_2.md` and `docs/COMPETITIVE_FEATURE_GAP_AUDIT_2026-11-25.md` for scope, limitations, competitor capability inventory and roadmap.

## Validation 1.7 — seven-gate release candidate

Validation 1.7 adds executable harnesses for live DOI/link verification, publisher licence evidence extraction, dual-reviewer relevance adjudication, identical OpenAI/Anthropic/Gemini comparison, Streamlit/Playwright UI checks, live 10k unique-link validation, and security regression tests. Start with `validation_1_7/README.md` and `reports/VALIDATION_1_7_RELEASE_ASSESSMENT.md`.

The current execution passed the full regression suite (291 tests), compileall, and local synthetic stress tests. Live registry/publisher access, human gold labels, external model APIs, full browser UI journeys, and live 10k throughput remain blocked or incomplete in this environment. Validation 1.7 is a release candidate, not production or gold-standard approval. Do not present mocked/synthetic outcomes as live validation.

## Phase 1.2 model workflows

The Evidence Lab supports source-quote-checked claim and study-variable extraction, evidence-linked two-paper contradiction hypotheses, and claim assessment. Project-linked chats can use saved project context, and the roadmap can request model-assisted source placement. See `docs/MODEL_ORCHESTRATION_AND_EVIDENCE_WORKFLOWS.md` and the Phase 1.2 report for validation boundaries.

## External model integration

For Claude Desktop and MCP-compatible clients, see `CLAUDE_DESKTOP_MCP_SETUP.md` and `mcp_server.py`. For controlled REST integration, see `API_INTEGRATION.md` and `api_server.py`. The REST API requires a bearer token and binds to localhost by default.


## Phase 1.4 — Access-aware evidence workflows

The **Access & Evidence** page adds: (1) a paper access resolver that distinguishes metadata, abstract and provider-listed open full-text locations; and (2) hierarchical multi-PDF evidence extraction with per-page coverage, unreadable-page reporting and exact candidate passages. Optional model synthesis is validated against evidence IDs and verbatim quotations.

Saved Papers also supports on-demand Crossref/OpenAlex publication-status checks for saved DOI records. The scheduled project monitor performs bounded DOI status checks for up to 50 saved papers per project per run.

Important: a provider-listed full-text location does not mean the application has read the paper or verified redistribution rights. Candidate extraction is not a guarantee of semantic recall. A missing retraction/update signal is not proof that no publisher notice exists.
