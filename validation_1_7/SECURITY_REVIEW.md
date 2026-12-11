# Validation 1.7 — security review and residual risks

## Implemented and regression-tested

- External paper links rendered in Streamlit are passed through `safe_external_url`; non-HTTPS schemes, URL credentials, non-default ports, IP-literal URLs, malformed hostnames and unsafe `mailto:` values are rejected. The UI uses `st.link_button`, not interpolated Markdown links, for metadata-controlled destinations.
- Citation URL audit requires exact hostname allowlists, HTTPS, default port, public DNS answers and revalidates redirect hosts.
- Publisher licence fetcher requires explicit exact-host allowlists, HTTPS, bounded redirects and a 1 MB response cap; it stores response metadata and HTML SHA-256 when successful.
- Existing LLM screening and evidence adjudication prompts explicitly treat paper titles, abstracts and passages as untrusted data and instruct models to ignore embedded commands.
- Model-comparison harness includes an adversarial evidence fixture and never evaluates evidence text as code.
- Unknown and conflicting licence declarations remain held; open-access flags alone do not grant permission.

## Residual risks / not certified

1. **DNS rebinding / connection pinning:** hostnames are resolved and checked before the HTTP/browser client opens its connection. The client performs its own subsequent DNS resolution. A hostile DNS change between validation and connection is a residual TOCTOU risk. Before production use with arbitrary URLs, pin the validated address to the actual connection or route all egress through a controlled proxy that enforces destination IP policy.
2. **Prompt injection is mitigated, not solved:** system instructions establish an untrusted-data boundary, but model behaviour must still be tested adversarially across actual configured models. The three-provider run was not possible without credentials.
3. **Publisher licence parsing is evidence extraction, not rights determination:** pages can contain misleading or conflicting statements; individual figures/tables and third-party credit lines require human review.
4. **Streamlit UI security and interaction were not browser-tested:** Streamlit is absent and browser navigation is blocked by this execution environment.
5. **Dependency audit incomplete:** `pip check` reports an environment-level conflict: `moviepy 2.2.1` requires `pillow<12.0,>=9.2.0`, while installed Pillow is `12.3.0`. This is not declared as a project dependency, but the environment is not dependency-clean.

## Security sign-off

The source-level regressions pass. Full security sign-off is **NOT APPROVED** until DNS connection pinning, real model prompt-injection evaluation, live UI testing and dependency/environment reproducibility are completed.
