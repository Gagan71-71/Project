# Validation 1.6 — Independent Release Assessment

**Build basis:** `Independent_Research_Workspace_Validation_1.5(1).zip`  
**Assessment date:** 2026-11-25  
**Assessment mode:** local/offline; no external provider credentials or live network verification used.

## Changes in this iteration

1. Provider diagnostics, capability flags, provider summaries, request traces, retrieval counts and query-control telemetry are removed from the default research presentation. They are available through the opt-in sidebar control **Show internal diagnostics (developer view)** and remain in run JSON exports.
2. Added a faculty-facing **Citation & licence integrity** demonstration panel.
3. Added deterministic demonstration fixtures for fabricated DOI/invalid URL, DOI-vs-supplied destination review, citation/access separation, CC BY, CC BY-NC, CC BY-ND, all-rights-reserved and unknown-licence cases, and authenticity-vs-relevance separation.
4. Added regression tests for the demonstration and fail-closed licence conditions.

## Executed checks

| Check | Result |
|---|---:|
| Full pytest suite | **274 passed** |
| New citation-demo tests | Included in full suite; 3 passed |
| Python compileall (`src`, `app.py`) | Passed |
| ZIP integrity after packaging | Passed |
| Synthetic 10,000-link test in inherited Validation 1.5 report | Passed with mocked HTTP only |
| Streamlit interactive launch in this environment | Not run; Streamlit dependency unavailable |
| Live DOI/publisher endpoint verification | Not run; network access not established |
| Live OpenAI / Claude / Gemini comparison | Not run; no provider API credentials supplied |
| Real Chromium/WebKit/Firefox interaction against revised UI | Not run in this iteration |

## Citation and link integrity interpretation

The existing product code includes registry-backed identifier verification, title matching, and separately recorded URL reachability. A network failure is intended to be inconclusive rather than evidence that a citation is fake. The faculty demonstration added here is an **offline policy/fixture demonstration**, not a live proof that the sample DOI resolves.

A different host from `doi.org` is not, by itself, evidence of a fake link: DOI resolution normally redirects to publisher or repository domains. A production mismatch decision must compare the resolved destination and registry metadata/title with the claimed work. The demo therefore flags a destination for identity review rather than asserting fraud.

## Licence interpretation

The demonstration calls the bundled licence parser. It records CC BY attribution, CC BY-NC non-commercial restriction, CC BY-ND no-adapted-version sharing restriction, and unknown/all-rights-reserved review states. A `NO_KNOWN_BLOCKER` state is not legal clearance. Third-party material, rights-holder authority, access terms and intended reuse still require review.

## Release decision

**Software regression gate: PASS.**  
**Offline faculty demonstration gate: PASS.**  
**Live research-quality and external-service gate: NOT ESTABLISHED.**  
**Production-ready / gold-standard claim: NOT APPROVED.**

Remaining evidence required for an unqualified release:
- Run Streamlit locally and execute browser interaction tests on the revised UI.
- Run live DOI/DataCite/OpenAlex/NCBI and publisher URL checks with network access; archive responses and timestamps.
- Run live scholarly provider retrieval and a pooled, blinded human-labelled benchmark; report Recall@K separately from ranking metrics.
- Run identical frozen prompts and evidence against OpenAI, Claude and Gemini using authorized API credentials; publish actual model/version, token/cost, latency and adjudication results.
- Complete real publisher link checks at scale; the inherited 10,000-link result is mocked and is not a live throughput claim.
