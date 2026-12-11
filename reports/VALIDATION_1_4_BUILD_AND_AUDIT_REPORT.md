# Validation 1.4 — Build and Audit Report

Date: 2026-11-25

## Scope delivered

1. Cross-browser citation-link validation package with HTTP prefilter and browser CORS/navigation checks.
2. Chromium, WebKit, Firefox and Microsoft Edge channel targets.
3. Explicit allowlisting, HTTPS-only policy, public-IP DNS checks, redirect validation, response-size limits and bounded concurrency.
4. Systematic-review workflow integrity: protocol completeness, dual independent screening, conflict preservation and PRISMA-style arithmetic checks.
5. Dataset representation/missingness audit using only supplied metadata; no sensitive-attribute inference or automatic reweighting.
6. Streamlit workspace tabs for link/browser audit and review/representation audit.
7. Installed CLI entry point: `sycophancy-link-audit`.

## Test results

- Full pytest suite: **237 passed**.
- Python compileall: passed.
- Package wheel build: passed.
- Wheel inspection: confirmed browser compatibility, systematic review and representation audit modules are packaged.
- 10,000 synthetic URL domain-sampling test: 10,000 input URLs across 100 domains reduced to 100 browser samples in the local benchmark; measured 0.0238 seconds for sampling only. This is not a network throughput benchmark.
- Playwright Python package is installed in the build environment, but browser binaries are not. A Chromium launch probe correctly returned `browser_binary_unavailable`.

## Not tested / not claimed

- No live HTTP test against 10,000 external citation URLs was run.
- No Chromium, WebKit, Firefox or Edge browser binary was available for a live browser run.
- Streamlit is not installed in the build environment; UI launch and browser interaction were not tested.
- WebKit engine results must not be described as Safari application or macOS ITP certification.
- Edge is a distinct product/channel target on Chromium, not a fourth independent rendering engine.
- Domain sampling does not prove all paths on a domain behave identically.
- Systematic-review module validates process completeness and arithmetic; it does not replace expert screening or a registered protocol.
- Representation audit describes the provided metadata; it cannot establish population representativeness without an external target-population denominator.
- No competitor superiority claim is made.

## Security model and limitations

The URL checker accepts only explicitly allowlisted, credential-free HTTPS URLs on default port 443. It validates DNS answers as public, manually validates redirect hosts, limits concurrency and response sampling, and blocks non-allowlisted browser requests. DNS validation is not a formal DNS pinning guarantee against rebinding; run untrusted corpora in a network-isolated worker with egress policy enforcement.

## Commands

```bash
pip install -e '.[browser]'
playwright install chromium webkit firefox
sycophancy-link-audit citations.csv --column url \
  --allow-host doi.org --allow-host pubmed.ncbi.nlm.nih.gov \
  --engines chromium,webkit,firefox,edge --output link_audit_report.json
```

Install Microsoft Edge separately on the host before selecting the `edge` target. Use a TXT file with one URL per line as an alternative to CSV.

## Release decision

**Software regression release: PASS.**

**Live browser compatibility release: NOT EVALUATED.** Browser executables, Streamlit and live network execution were unavailable. This release is not certified gold-standard browser compatibility or scientific validity.
