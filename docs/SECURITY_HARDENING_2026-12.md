# Security hardening, December 2026 (directive sections 6.2 and 6.3)

This note covers the secure-egress negative test suite, three small defect fixes
it found, the proxy-propagation audit of every entry point, and three new
utilities: safe archive extraction, an untrusted-text wrapper for model prompts
and a supply-chain integrity check. It builds on `SECURITY_REVIEW.md`,
`autonomous_control/SECURITY_REGISTER.md` and `docs/FACET_PROVIDER_EGRESS.md`.
None of it is a production security sign-off.

## What was found and fixed

| # | Defect | Fix | Proving test |
|---|--------|-----|--------------|
| 1 | Python's `is_global` is `True` (3.11, 3.12 and 3.13) for NAT64 `64:ff9b::/96`, IPv4-compatible `::/96` and multicast. So `https://[64:ff9b::a9fe:a9fe]/`, or a hostname whose AAAA answer is that address, passed the application's public-address check. Through a NAT64 gateway that address reaches `169.254.169.254`. | `secure_egress._reject_ipv4_mapped_ipv6` now also calls `_reject_translated_or_multicast`, which refuses multicast, NAT64, IPv4-compatible and 6to4/Teredo addresses with a non-global embedded IPv4. This is one isolated hunk that does not touch `configured_public_egress_proxy` (PR #145). `browser_compatibility.validate_host` reuses the same check. | `test_non_public_ip_literals_are_refused_everywhere[64:ff9b::…, ::7f00:1, 224.0.0.251, ff02::1]`, `test_hostname_resolving_to_non_public_address_is_refused[nat64, multicast]`, `test_link_audit_rejects_nat64_dns_answer` |
| 2 | `model_post` and `managed_get` passed raw `requests` exceptions through. urllib3's `ProxyError` text names the proxy host and port. `api_server.py` (`400 {"error": "<Type>: <message>"}`) and `mcp_server.py` (`isError` text) both return that text through `OpenAICompatibleVerifier`, so the `SYCO_PUBLIC_EGRESS_PROXY` value reached API and MCP clients. | Transport exceptions are re-raised as the **same class**, with the message `Outbound request failed (<Type>); details redacted.` and no `__cause__`. Callers that branch on `requests.Timeout` or report `type(e).__name__` are unchanged. | `test_transport_errors_never_carry_the_proxy_value`, `test_timeouts_keep_their_type_after_redaction`, `test_verifier_error_as_api_server_would_render_it_has_no_proxy` |
| 3 | `browser_compatibility._http_check` returned the unredacted `final_url` (query tokens included) when the redirect limit was hit. | It now uses `redact_url(current)`, like every other branch. | `test_link_audit_redirect_limit_redacts_final_url` |
| 4 | `api_server.py` and `mcp_server.py` never loaded the local git-ignored `.env`. A proxy configured only there was ignored, and every outbound call failed closed as "proxy not configured". | Both now load `.env` the same way `app.py` does (`load_dotenv(ROOT/'.env')`, so exported variables still take precedence), before any package import. | `test_entry_points_that_read_dotenv_load_it_before_package_imports` |

With fixes 1 to 3 reverted, 13 tests in `tests/security/` fail. With them in place, all pass.

## Control-by-control table

| Control | Where enforced | Test (tests/security/…) | Residual risk |
|---------|----------------|-------------------------|---------------|
| Proxy required, fail closed | `secure_egress.configured_public_egress_proxy`, called before DNS or socket by `model_post`, `managed_get`, `providers._request` (after cache miss), `link_validation.request_status` and `browser_compatibility` | `test_missing_proxy_fails_closed`, `test_unset_proxy_fails_closed`, `test_every_transport_refuses_before_dns_or_socket` | A cache hit in `providers._request` is served without a proxy, by design: there is no network. |
| Malformed proxy rejected (scheme, credentials, path, query, fragment, whitespace, control, backslash, percent, port) | same | `test_malformed_proxy_is_rejected_without_echoing_it` (18 forms) | `:0`, an empty port and a bare `?`/`#` are still accepted. They are harmless but malformed, and recorded as `xfail` for PR #145's `validate_public_egress_proxy_value`. |
| Ambient `HTTPS_PROXY`/`ALL_PROXY` ignored | `session.trust_env = False` plus an explicit `proxies={"https": proxy}` on every send | `test_ambient_proxy_variables_are_ignored`, `test_approved_transports_disable_ambient_proxies_and_pass_the_managed_proxy` (static) | none known |
| Fixed host allowlist | `providers._request` (`ALLOWED_PROVIDER_HOSTS`/`FACET_PROVIDER_HOSTS`), `managed_get(allowed_hosts=…)`, link audit `allow_hosts` | `test_unapproved_provider_origin_is_refused_before_cache_dns_or_socket` | `link_validation.request_status` has no allowlist, only public-address checks. It is meant for arbitrary citation URLs and must stay behind the policy proxy. |
| Private, loopback, link-local, metadata, reserved, broadcast, multicast IPs refused | `_normalize_host_or_ip`, `validate_public_host`, `_reject_ipv4_mapped_ipv6`, `_reject_translated_or_multicast` | `test_non_public_ip_literals_are_refused_everywhere` (30 literals, 6 entry points each) | none known |
| IPv4-mapped / NAT64 / IPv4-compatible / 6to4 IPv6 | same | same, plus the `mapped` and `nat64` DNS cases | Other operator-specific translation prefixes (a local NAT64 `/96` other than `64:ff9b::`) are not known to the application. The proxy must block them. |
| Decimal / octal / hex / short / root-dot / percent IP encodings, special-use names (`localhost`, `.internal`, `.local`, `.home.arpa`, `.onion`) | `_strict_urlsplit`, `_normalize_dns_hostname` | `test_alternative_ip_encodings_and_special_names_are_refused` (20 forms; asserts no DNS lookup happens) | none known |
| DNS-rebinding style (name resolves inward, or mixed answers) | `validate_public_host` requires **every** answer to be public | `test_hostname_resolving_to_non_public_address_is_refused` (9 answer sets) | **Not connection pinning.** A resolver that answers public at check time and private at connect time defeats the application check. The policy proxy (Squid on the egress host) is the primary control. |
| DNS failure is a refusal, not empty success | `validate_public_host` raises `SecureEgressError`; `search_all` reports `status: error` | `test_dns_failure_is_a_refusal_not_an_empty_result`, `test_empty_dns_answer_is_refused` | `facets/search._status_for` labels *any* `SecureEgressError`, a DNS failure included, as `blocked_egress_not_configured`. It is wrong in wording only and still never success. `facets/` is outside this workstream. |
| Redirects never followed with credentials | `allow_redirects=False` everywhere. 3xx raises in `model_post`, `providers._request` and `managed_get`, unless the caller opts in and re-validates. `link_validation` and the link audit re-validate every hop. | `test_model_redirect_is_never_followed_with_credentials`, `test_managed_get_redirect_is_blocked_or_returned_unread`, `test_provider_redirect_is_refused_after_one_request`, `test_link_check_revalidates_every_redirect_hop` (6 targets), `test_link_check_stops_at_redirect_limit`, `test_link_audit_redirect_to_unlisted_or_inward_host_is_rejected`, `test_no_automatic_redirect_following_anywhere_in_the_package` (static) | none known |
| Response size cap (declared and streamed) | `_read_bounded_response` (`secure_egress`), `_buffer_provider_response` (`providers`), 8 MB default | `test_declared_oversize_is_refused_without_reading`, `test_invalid_content_length_is_refused`, `test_undeclared_stream_is_cut_at_the_cap`, `test_model_stream_is_capped_at_8_mb`, `test_provider_stream_is_capped_at_8_mb` | Up to one extra 64 KB chunk is buffered before the cut. |
| Auth failure (401/403) is a credential state, not an empty success | `providers._request` raises `ProviderRequestError("… HTTP 401")` with no retry; `facets/search` maps it to `blocked_provider_refused`; `link_validation` maps it to `blocked_or_rate_limited`; the model client raises `ModelResponseError` | `test_provider_auth_failure_is_an_error_not_zero_results`, `test_facet_auth_failure_maps_to_credential_state`, `test_missing_required_credential_is_reported_before_any_request`, `test_link_check_auth_wall_is_not_reachable`, `test_model_auth_failure_raises_instead_of_returning_a_result` | Core `search_all` reports 401/403 as generic `error` (with `HTTP 401` in the text), not a dedicated credential status. |
| Secrets never in errors, diagnostics or logs (proxy value, API keys, mailto) | `providers._redact_url`/`_redact_text`, sanitized transport errors (fix 2), `secret_redaction.redact_text`, proxy errors that never echo the value | `test_transport_errors_never_carry_the_proxy_value`, `test_provider_diagnostics_and_logs_hold_no_secrets`, `test_proxy_validation_errors_do_not_echo_credentials`, `test_shared_redactor_masks_proxy_credentials_and_keys` | `api_server.py` and `mcp_server.py` still echo `str(exc)` for non-transport errors. Those messages are application-written, and none carries a secret today. |
| Only approved modules open network connections | `secure_egress`, `providers`, `link_validation`, `browser_compatibility` | `test_no_direct_network_clients_outside_approved_transports` (AST scan of `src/sycophancy_search`) | `autonomous_control/github_ledger.py` and `notifications.py` use `urlopen` for GitHub and notification endpoints. They are outside the package and outside this workstream. |
| Safe archive extraction | `src/sycophancy_search/safe_archive.py` | `test_sec_safe_archive.py` (47 tests) | Not yet wired into any caller; see below. |
| Untrusted text in prompts | `src/sycophancy_search/untrusted_text.py` | `test_sec_untrusted_text.py` (21 tests) | Structural fencing reduces injection risk but cannot remove it. Not yet adopted by existing prompt builders. |
| Dependency and action pin integrity | `scripts/ci/check_dependency_integrity.py`, run in `security-platform-ci.yml` | `test_sec_dependency_integrity.py` (31 tests) | Heuristic line scanner: a `curl` and an `\| sh` split across YAML lines are not joined. |

## Proxy propagation audit

The egress modules read `SYCO_PUBLIC_EGRESS_PROXY` from `os.environ` at call
time. So every entry point works when the variable is *exported*. The question
is only whether a value kept in the local `.env` file reaches the process.

| Entry point | Outbound calls | Loads `.env`? | Status |
|-------------|----------------|---------------|--------|
| `app.py` (Streamlit) | providers, link checks, model | yes (`load_dotenv`, line 8) | OK |
| `api_server.py` | `run_search`, model verifier | **was no; now yes** (fix 4) | closed here |
| `mcp_server.py` | `run_search`, model verifier | **was no; now yes** (fix 4) | closed here |
| `sycophancy-search` → `cli.py:main` | `run_search` | no on main | expected to be closed by PR #145 (`runtime_config.py`, CLI `egress-check`). `cli.py` is deliberately not touched here. |
| `sycophancy-link-audit` → `browser_compatibility:main` | link audit (tier 1 HTTP and tier 2 Playwright) | no | **Open gap.** Not known to be closed by #145. Once #145 merges, wire its `runtime_config` loader into `main()` rather than adding a second loader. Until then, export the variable. |
| `scripts/run_project_monitor.py` | `run_search` | yes | OK |
| `scripts/ci/provider_preflight.py`, `scripts/ci/semantic_scholar_preflight.py` | provider probes | env only (CI secrets) | OK for CI. Locally, export the variable. |
| `scripts/ci/tailscale_oidc_preflight.py` | GitHub OIDC token endpoint | n/a | Not a research egress path. It goes to GitHub's own URL. |
| `scripts/run_scale_synthetic_1_5.py`, `run_article_audit.py`, validation scripts | none live (synthetic or local) | n/a | OK |
| `autonomous_cycle/runner.py`, `autonomous_control/*` | GitHub, notification and gateway endpoints | n/a | Outside the provider egress policy, by design (see `SECURITY_REGISTER.md`) |

## New utilities

### `safe_archive` (zip and tar)

```python
from sycophancy_search.safe_archive import inspect_archive, extracted_archive, ArchiveLimits
members = inspect_archive(path)                 # validate only, writes nothing
with extracted_archive(path, ArchiveLimits(max_total_bytes=50_000_000)) as folder:
    ...                                         # fresh 0700 temp dir, deleted afterwards
```

The module refuses:

* absolute paths, drive letters, backslashes, `..`, `.`, empty segments and control characters;
* overlong or over-deep paths;
* case or Unicode-normalization collisions, and a file used as a parent directory;
* symlinks, hardlinks, devices, FIFOs, sockets, sparse and encrypted members;
* unsupported zip compression methods;
* archives over the member-count, per-member, total-size or archive-file limits, and compression ratios over 100:1 (judged from 1 MiB).

Extraction writes each file with `O_EXCL|O_NOFOLLOW` through directory file
descriptors and re-counts bytes while streaming, so an under-stated header
cannot over-expand. Archive modes are discarded: files are written 0600 and
directories 0700. A failure removes the temp directory. The existing workspace
backup restore (`workspace_store.py`) and the xlsx container check
(`dataset_readers.py`) keep their own domain-specific checks. New archive
consumers should use this module.

### `untrusted_text`

```python
from sycophancy_search.untrusted_text import untrusted_prompt_section
prompt = system_text + "\n\n" + untrusted_prompt_section(paper_text, label="PAPER_TEXT")
```

The helper strips C0/C1 control characters, bidi overrides and isolates,
zero-width characters and Unicode tag characters, and normalizes NFC and
newlines. It bounds length with an explicit marker and fences the text between
`<<<BEGIN UNTRUSTED LABEL nonce>>>` and `<<<END UNTRUSTED LABEL nonce>>>`
markers, with a fresh 96-bit nonce per call. Forged end markers inside the data
cannot match the nonce.

`autonomous_control/engineering_pipeline.py` uses fixed
`<<<BEGIN/END UNTRUSTED REQUEST>>>` markers that a request could forge. That
file is outside this workstream and was not edited. Adopting this helper there
is recommended.

### `scripts/ci/check_dependency_integrity.py`

```
python scripts/ci/check_dependency_integrity.py            # text report; exit 1 only on dangerous
python scripts/ci/check_dependency_integrity.py --json --no-fail --min-severity info
```

* **Dangerous (fails CI):** download piped to a shell (`curl|sh`, `iwr|iex`), `pip install git+http://` or `git+git://`, plain-HTTP indexes, links or archives, and requirements from plain-HTTP or unauthenticated VCS URLs.
* **Warning:** `--trusted-host`, `--extra-index-url`, VCS refs not pinned to a 40-hex SHA, direct URL requirements without `#sha256=`, and actions pinned to a tag or branch.
* **Info:** first-party `actions/*` or `github/*` actions on a major tag, and requirements with no version specifier.

Current repository: 0 dangerous findings and 0 warnings. The former warning,
`openai/codex-action@v1` in `cloud-engineering-agent.yml`, is now pinned to the
commit of its `v1` tag (`7c536bb5d85a1862fb9196883f1e73ac7f857114 # v1`,
2026-12-16). There are 15
info findings, first-party actions on `@v4`/`@v5` in `ast-rag-lightgbm-500.yml`,
`cloud-engineering-agent.yml` and `research-workspace-ci.yml`. Workflows were
not edited.

`security-platform-ci.yml` gained one step, which runs `pytest tests/security`
and this check before the full regression suite, plus path-filter entries for
the new files.

## Running the suite

```
DISABLE_EMBEDDINGS=1 python -m pytest -q tests/security
```

The suite never touches the network: an autouse fixture makes
`socket.connect`/`create_connection` raise, `socket.getaddrinfo` is a table,
and `requests.Session` is a recording fake. It passes on Python 3.11 and 3.13
locally. CI also runs 3.12.

## Limits and external dependencies

* The application checks are defense in depth. The operator-managed policy proxy must enforce public-only egress, including DNS-rebinding and NAT64 protection, for the guarantees above to hold end to end.
* `safe_archive` and `untrusted_text` are available and tested, but no existing code path was switched over in this change. Adopting them in callers is follow-up work, kept out to avoid touching shared modules.
* PR #145 coordination:
  * `secure_egress.py` changes are limited to the two isolated hunks above (the address check and the exception redaction).
  * `cli.py` is untouched.
  * The degenerate proxy forms are left for #145's value validator.
