# Validation 1.7 — Build and independent release assessment

**Date:** 2026-11-25  
**Build basis:** Validation 1.6 source archive and its extracted project workspace  
**Release status:** Validation 1.7 release candidate; production/gold-standard sign-off not approved

> Superseded for the current programme (2026-12-17): human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

## 1. Changes built

1. Added executable live DOI/registry and allowlisted URL audit runner (`validation_1_7/live_citation_audit.py`). It preserves per-record DOI and URL outcomes and treats network errors as unknown.
2. Added publisher/repository licence evidence parser and optional live allowlisted fetch (`validation_1_7/publisher_license_probe.py`). It extracts explicit CC licence declarations, flags common third-party credit-line phrases and stores fetched-page hash/metadata when live fetch succeeds.
3. Added provisional seed-label retrieval benchmark (`validation_1_7/retrieval_benchmark.py`) with P@K on judged retrieved records, judged coverage, seed-pool Recall@K, nDCG@K and MRR. Unjudged records are not counted as irrelevant.
4. Prepared two separate blinded reviewer CSVs for all 131 pooled records, a relevance rubric, and a dual-review benchmark runner that calculates Cohen's kappa and refuses to calculate final metrics until all labels and disagreements are resolved.
5. Added identical frozen-case API comparison harness for OpenAI, Anthropic and Gemini, with model IDs configured by environment, latency, usage, optional model-specific cost calculation and raw response retention. Added an adversarial metadata injection case.
6. Added Streamlit + Playwright UI journey runner for Chromium, WebKit and Firefox, including default diagnostics visibility and opt-in developer diagnostics.
7. Added live 10,000-unique-URL runner that refuses to inflate small corpora; retained a separate mocked 10k workload test.
8. Hardened metadata-controlled external links with `safe_external_url` and `st.link_button`; strengthened prompt-injection boundaries in existing LLM screening/adjudication prompts.
9. Added security review, residual risk register, reproducible commands and this assessment.

## 2. Executed results

| Check | Result | Interpretation |
|---|---:|---|
| Full pytest suite | **291 passed** | All source regression tests passed in this run |
| New Validation 1.7 gate tests | **17 passed** | Offline harness, licence fixtures, security and workflow checks |
| Python compileall | **PASS** | `src`, `tests`, `app.py`, `validation_1_7` compile |
| Existing 100 × 100 retrieval stress test | **10,000 records, 0 failures** | Local synthetic workload, not external provider load |
| 10,000-link synthetic mocked test | **10,000 rows, 250 sampled domains** | Mocked HTTP only; not live network throughput |
| Licence parser fixtures | **4/4 expected states** | CC BY, CC BY-NC, CC BY-NC-ND parsed; unknown held; 2 third-party flags |
| Live DOI attempt | **5/5 unknown network errors** | DNS/network unavailable; no records called fake or verified |
| Live URL attempt | **5/5 unknown/rejected due DNS** | No live endpoint reachability established |
| Live Nature licence page | **NOT_VERIFIED** | `www.nature.com` DNS resolution failed in this environment |
| Provisional retrieval benchmark | **12 seed labels** | Only 4 Engine, 6 Consensus and 2 Scopus exact-title matches; conditional metrics only |
| Blinded human pool | **131/131 unreviewed** | Reviewer A/B sheets prepared; no gold-standard results can be calculated |
| OpenAI / Anthropic / Gemini | **9/9 not run** | Missing API keys and model IDs |
| Streamlit UI | **NOT RUN** | Streamlit package unavailable |
| Chromium / WebKit / Firefox UI journeys | **NOT RUN** | Playwright installed; browser binaries unavailable; system Chromium navigation blocked by administrator policy |
| Live 10k unique-link run | **NOT RUN** | Input corpus has 235 unique URLs; required minimum is 10,000 |
| `pip check` | **FAIL — environment conflict** | Installed `moviepy 2.2.1` requires Pillow <12, but environment has Pillow 12.3.0; not a project dependency |

## 3. Provisional retrieval metrics — do not interpret as accuracy

The existing `data/gold_labels.csv` contains 12 seed labels (9 direct, 1 adjacent, 2 irrelevant). These are not documented as dual-reviewed expert labels. Exact-title matching yielded:

| System | Retrieved | Matched to seed labels | Judged coverage @10 | Judged-only P@10 | Seed-pool Recall@50 |
|---|---:|---:|---:|---:|---:|
| Engine | 57 | 4 | 0.20 | 1.00 | 0.4444 |
| Consensus | 50 | 6 | 0.30 | 1.00 | 0.6667 |
| Scopus | 133 | 2 | 0.00 | N/A | 0.1111 |

These are **conditional exploratory diagnostics**, not a fair ranking comparison: the judged sample is tiny, exact title matching misses variants, most records are unjudged, and the seed labels have no documented independent adjudication. A judged-only P@10 of 1.00 does not mean 100% precision when judged coverage is 20–30%.

The prior pooled top-50 review file contains 131 records and all 131 have blank labels with `adjudication_status=unreviewed`. Two independent blank reviewer sheets and a rubric have now been generated under `benchmark/validation_1_7_adjudication/`. The dual-review script currently returns `INCOMPLETE_ADJUDICATION` as designed.

## 4. Gate decisions

| Gate | Decision | Evidence / blocker |
|---|---|---|
| 1. Live citation and link verification | **BLOCKED — environment** | Harness built; 5 DOI and URL attempts failed at DNS/network layer; Nature live page fetch failed DNS |
| 2. Real licence validation | **PARTIAL** | 4 offline parser fixtures pass; real publisher fetch attempted but DNS blocked; third-party material still needs human review |
| 3. Gold-standard retrieval benchmark | **BLOCKED — human labels** | Reviewer sheets and scorer built; 131 pooled records remain unreviewed; 12 seed labels are provisional |
| 4. External AI comparison | **NOT RUN — credentials** | Harness built; no OpenAI/Anthropic/Gemini keys or model IDs configured |
| 5. UI/browser validation | **NOT RUN — dependencies/policy** | Harness built; Streamlit absent, Playwright browser binaries absent, system Chromium navigation blocked |
| 6. Security and scale | **PARTIAL** | Source-level tests pass; mocked 10k test and 10k-record stress test pass; live 10k impossible with 235 unique URLs; DNS rebinding TOCTOU remains |
| 7. Final release and sign-off | **RELEASE CANDIDATE ONLY** | ZIP integrity and regression suite can be verified; production/gold-standard approval withheld |

## 5. Security findings

Metadata-controlled links now reject unsafe schemes and are rendered with `st.link_button` rather than interpolated Markdown. Existing LLM relevance/evidence prompts explicitly treat bibliographic text as untrusted. Unknown/conflicting licences remain held. The security review identifies a residual DNS rebinding/connection-pinning risk: hostname validation and the eventual HTTP/browser connection perform separate DNS resolutions. This must be addressed before accepting arbitrary URLs in a production environment.

## 6. Required actions to close release gates

1. Run the live audit commands from a network-enabled environment and archive registry responses, redirect chains, timestamps and page hashes.
2. Complete both blinded 131-record reviewer sheets; adjudicate every disagreement; run `adjudicated_retrieval_benchmark.py`.
3. Configure current model IDs and authorized API keys for OpenAI, Anthropic and Gemini; provide exact model-specific pricing to estimate cost; adjudicate model outputs.
4. Install Streamlit and Playwright browsers; run the UI journey script on Chromium, WebKit and Firefox. Run Microsoft Edge and Safari on their supported operating systems.
5. Supply at least 10,000 unique real HTTPS citation URLs from the target corpus; run the live scale test from a network-enabled environment.
6. Pin validated DNS addresses to actual connections or enforce egress via a controlled proxy; repeat SSRF and redirect tests.
7. Resolve environment dependency conflicts and rerun all tests in a clean locked environment.

## 7. Final decision

**Software regression: PASS. Offline fixtures: PASS. 10k synthetic/mocked throughput: PASS as a simulation only.**

**Live citation authenticity, publisher licence evidence, human-adjudicated retrieval quality, external model comparison, full browser UX, and live 10k link throughput remain unverified.**

Validation 1.7 is a reproducible **release candidate**, not a production-ready or gold-standard research system. No unsupported accuracy, legal-clearance, or external-service claims are approved.
