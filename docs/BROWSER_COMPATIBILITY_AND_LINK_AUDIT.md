# Cross-browser citation-link audit

## Supported targets

- Chromium: Chromium browser binary (the same rendering engine family used by Chrome).
- Edge: Microsoft Edge channel launched through Playwright's Chromium driver; it is a distinct product/configuration, not a distinct rendering engine.
- WebKit: WebKit engine build. This is **not** the Safari application and does not certify macOS Safari, Safari-specific ITP, iCloud Private Relay, or device-specific privacy settings.
- Firefox: Mozilla Firefox using Gecko.

## Two-tier design

### Tier 1 — HTTP prefilter

Uses bounded HTTPS GET requests with 100 default workers, 8-second timeout, a 32 KiB response sample, explicit exact-host allowlist, public-IP DNS validation, and manually checked redirects. It reports HTTP/TLS/reachability observations only. It does not use HEAD/OPTIONS as a CORS verdict and never labels a link CORS-accessible based on headers alone.

### Tier 2 — browser validation

Runs `fetch(url, {mode: 'cors', credentials: 'omit'})` from a controlled synthetic origin, then separately attempts top-level navigation. Redirects are intercepted and must remain on the explicit allowlist. Browsers are reused; concurrency is bounded. By default, one URL per domain is sampled, plus all URLs that were not HTTP-reachable. This is a triage strategy, not proof that every untested path on a domain behaves identically. Increase `--browser-samples-per-domain` or run `--engines` over all URLs for deeper coverage.

## Safe CLI

```bash
pip install -e '.[browser]'
playwright install chromium webkit firefox
# Install Microsoft Edge separately on the host for --engines edge.
python browser_check/scale_validator.py citations.csv \
  --column url \
  --allow-host doi.org \
  --allow-host pubmed.ncbi.nlm.nih.gov \
  --allow-host journals.plos.org \
  --concurrency 100 \
  --browser-workers 6 \
  --engines chromium,webkit,firefox,edge \
  --output link_audit_report.json
```

Input can also be a `.txt` file with one URL per line. Only exact, public HTTPS hosts explicitly allowlisted are accepted. Add every legitimate redirect host to the allowlist. Non-HTTPS URLs, non-default ports, credentials, private/non-global DNS destinations, and unallowlisted redirects are rejected. Do not use this utility against internal networks or endpoints you are not authorised to test.

## Interpreting results

- `http_state=reachable`: HTTP request received a successful response. This is not CORS success.
- `fetch.state=resolved`: browser fetch resolved; inspect `ok`, status and response type. A resolved HTTP 404 is not a successful resource retrieval.
- `fetch.state=rejected`: browser fetch rejected; causes include CORS, TLS, DNS, network, browser policy or request failure. It is not automatically proof of a CORS misconfiguration.
- `navigation.state=loaded`: top-level navigation completed; it says nothing about cross-origin script fetch access.
- `browser_binary_unavailable`: that browser was not installed. It is not a pass or fail.

## Known limitations

- WebKit on Linux is not Safari and does not reproduce all Safari ITP behaviours.
- Edge is Chromium-based; Edge and Chromium are separate product targets, not independent engines.
- Domain-level sampling can miss path-specific CORS, auth, content-type, redirect or CDN differences.
- Browser tests use an unauthenticated synthetic origin. Credentialed CORS, real application cookies, service workers, user sessions, extensions and production CSP need separate configured test fixtures.
- DNS validation before requests reduces SSRF exposure but is not a formal DNS pinning guarantee against rebinding. Run in a network-isolated worker for untrusted URL corpora.
- A 10,000-link throughput claim is environment-dependent. Measure elapsed time, rate limits, network conditions and browser sample size on the deployment host; do not promise a fixed number of minutes.
