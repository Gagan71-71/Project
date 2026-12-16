# Security Review — Independent Audit

## Fixed in Phase 1.3.1
- Project and chat IDs now must match the generated identifier format (`project_<12 hex>` / `chat_<12 hex>`) before file paths are constructed.
- Document storage validates project ID and verifies the project exists before writing document bytes.
- Project-linked chats validate and verify their target project.
- REST API regression confirms path traversal attempts are rejected and cannot return an outside JSON file.
- Private reviewer unblinding key is excluded from the distributable archive.

## Existing controls observed
- REST API binds to loopback by default; non-local bind requires a configured bearer token.
- `/v1/*` routes require bearer authentication; body size is capped at 2 MB and JSON content type is enforced.
- Model endpoint requires HTTPS and explicit credentials.
- Backup restore rejects traversal, symlinks, excessive entries and expanded archives above 500 MB.
- Source URLs are passed through validation before display; publisher fetch logic has host allowlists and redirect checks.

## Residual risks
- DNS rebinding/connection pinning risk remains for URL fetch flows; do not expose arbitrary URL fetching to untrusted users until egress is pinned or enforced through a controlled proxy.
- Prompt-injection resistance is not guaranteed by serialization or system prompts; test real configured models adversarially.
- Streamlit UI has not been browser-tested in this environment.
- Local MCP inherits the launching client's OS permissions; only connect trusted MCP clients.
- The local JSON store is single-user oriented; no concurrent multi-user guarantees.
- This is not a production security sign-off.

## Phase 1.4 security and privacy notes
- Access resolution uses fixed scholarly provider API hosts; it does not fetch arbitrary publisher URLs or attempt login/paywall bypass.
- User-provided Unpaywall email is passed only as the documented DOI API query parameter; no credential or email persistence is added by the resolver.
- Resolved PDF/landing URLs are passed through the existing external URL validation before UI links are rendered.
- Multi-document uploads are written to temporary files for extraction and removed after processing; extracted report remains in Streamlit session state unless the user exports it. Project persistence is not implicit.
- Model synthesis sends only the bounded candidate evidence register to the configured HTTPS model endpoint; every returned evidence ID and quote is validated. Scientific interpretation remains subject to researcher review.
- Currency monitoring is bounded to 50 saved DOI records per project per scheduled run and uses public metadata APIs. It does not download or redistribute full text.

## Phase 1.4.1 additions

- Added cross-process locking around workspace read-modify-write operations to prevent lost updates when the Streamlit process, REST API and scheduled runner access the same local JSON workspace.
- Lock files are excluded from portable backups.
- Generic URL audits remain HTTPS-only and explicitly allowlisted; redirects are revalidated and DNS answers must all be public. The HTTP connection is not pinned to the validated DNS answer. Do not expose this audit function to arbitrary public users without an enforced egress proxy/firewall that blocks private/link-local/metadata destinations.
- The REST API remains a controlled local integration interface, not a multi-tenant hosted service. A shared bearer token is not a tenant authorization model.

## Source handoff security remediation

- Autonomous workspace copies exclude `.env` and `.env.*`, local `.aws`/`.ssh` directories, common secret/credential/private-key filenames, generated build/egg-info output, caches and logs. Existing source, research data, tests and validation evidence remain part of the source tree.
- Agent, regression-test and benchmark subprocesses receive an allowlisted environment. API keys, tokens, cloud credentials, host `HOME` and inherited `PYTHONPATH` are not propagated; the isolated workspace is used as `HOME`, and tests set their own workspace `PYTHONPATH`.
- `RESEARCH_AGENT_COMMAND` is parsed into argv and invoked with `shell=False`; pipelines, redirects and shell expansion are unsupported.
- Do not put credentials in the command string or research prompt. A configured executable must be trusted and provisioned separately if it requires authentication.
- **Residual boundary:** environment filtering and workspace copying do not sandbox filesystem access. A configured agent executable still has the current OS user's permissions and may read files outside the isolated copy. Only use trusted commands, or add an OS/container sandbox before allowing untrusted agent code.
- `.gitignore` now excludes common Python environments, caches, generated build/egg-info output, logs and secret material while retaining `.env.example` and intentional source/test/benchmark fixtures.
- Both macOS `.command` launchers have executable mode and install the editable project plus runtime requirements. Their native execution remains unverified here.


## Cloud-agent branch security follow-up

- Browser link-audit request interception is now registered at Playwright browser-context scope rather than only on the initial page. This applies the same HTTPS/exact-host allowlist and redirect checks to the separate top-level navigation page as well as the synthetic-origin fetch page.
- Added a pure request-policy helper and regression coverage for the synthetic origin, allowlisted HTTPS, disallowed hosts, scheme downgrade, credential-bearing URLs and non-standard ports.
- **Residual risk remains open:** DNS is checked before the browser or HTTP client connects, but the eventual connection is not pinned to the checked address. This change closes a page-scope guard bypass; it does not close DNS rebinding/TOCTOU risk or replace an enforced egress proxy/firewall.

## Issue #4 backlog security follow-up (2026-11-29)

- Generic publisher-link requests now require `SYCO_PUBLIC_EGRESS_PROXY`, use a session that ignores implicit environment proxies, reject non-HTTPS URLs, credentials, nonstandard ports and non-public DNS answers, and manually revalidate redirect destinations. The named proxy must enforce public-only egress; the application still does not pin the final connection to a DNS answer. Browser and scholarly-provider traffic remain distinct egress paths.
- Autonomous agent, test and benchmark subprocesses now require Docker/Podman. The command disables network, makes the container root read-only, drops Linux capabilities, sets no-new-privileges and resource limits, and mounts only the copied workspace writable. The host child environment is allowlisted; no credentials are passed. Missing container runtime/image blocks execution. Runtime daemon and image provenance must be reviewed by the operator.
- The copy policy now explicitly retains `.env.example`; a regression test confirms `.env` and `.env.local` are absent from the copy.
- Provider request diagnostics redact API key and contact query parameters. Model-client exceptions report the exception type without echoing raw URLs or server payloads.
- Link-validation diagnostic URLs redact common credential-like query parameter values; the original outbound URL remains in memory for the check.
- IASR/PRI model responses are untrusted: evidence IDs and exact quotes are checked against supplied passage units; PRI references are restricted to papers with a verified passage; unsupported IASR evidence status is downgraded to insufficient evidence, and overt unsupported novelty/field-gap claims are rejected. Quote correspondence does not prove entailment or scientific correctness.
- Benchmark import rejects missing, malformed, fractional, out-of-scale and conflicting duplicate labels from relevance metrics; DOI URL/field variants normalize to a common key.
- Remaining risks: generic link-check DNS pinning and proxy policy are unverified; direct provider APIs and browser clients are not container-egress restricted; workspace copy still assumes a quiescent source tree; no container runtime or browser binary was available for execution; expert and live-model validation remain outstanding. This is not a security sign-off.

## 2026-11-30 — Evidence identity ambiguity

- Claim assessment rejects blank and duplicate evidence IDs before invoking a verifier. Blank text passages are filtered from verification, and `top_k=0` produces no candidates.
- Scientific page extraction rejects duplicate evidence IDs before calling a configured model, preventing the source-ID lookup from silently selecting the last page with that ID.
- IASR and PRI reject duplicate paper identifiers before model calls, preventing per-paper evidence maps from silently overwriting records.
- These guards protect citation attribution and provenance only; they do not establish that a cited passage entails a scientific claim. Regression evidence and local dependency limitations are recorded in `TEST_EVIDENCE.md`.
- Backup restore now checks every member CRC before the first filesystem write, and rejects duplicate normalized entry names and backslash-based paths before restoring. Existing path, symlink, entry-count and expanded-size checks remain in force.


## 2026-11-30 — Immutable autonomous execution inputs

- Autonomous agent, test and benchmark container images must now be referenced by a lowercase SHA-256 digest; mutable tags are rejected to prevent image drift between review and execution.
- Workspace paths are required to resolve to an existing directory and reject commas/newlines before insertion into Docker/Podman `--mount` syntax, preventing mount-option injection through a crafted path.
- Regression tests were added for mutable-tag rejection, digest acceptance and comma-path rejection. The new GitHub Actions run is pending; these changes are not marked test-passed until it completes.

## Independent PR #5 pre-merge audit (2026-11-30)

- Model-assisted PRI and IASR now exclude evidence units with `title_only_no_passage_locator`; bibliographic metadata alone cannot ground a supported classification or novelty direction. This is a provenance control, not proof of scientific entailment or model accuracy.
- Model boundary duplicate-paper checks now canonicalize common DOI resolver/prefix forms and OpenAlex URL IDs, preventing common aliases from bypassing duplicate rejection.
- Backup creation fails closed if any workspace path is a symlink, avoiding archive inclusion of linked external files. Restore adds Unicode NFC plus casefold collision detection, Windows-reserved/non-portable component rejection, file/ancestor conflict detection and preflight of existing destination parents before the first write.
- Regression tests cover each newly identified case. The resulting audited commit passed the full 411-test GitHub Actions suite on Python 3.11, 3.12 and 3.13; local environment limitations and remaining unverified risks are recorded in `TEST_EVIDENCE.md`.
- Residual risk: preflight and subsequent writes are not an atomic filesystem transaction against an external process mutating paths concurrently. Native platform behavior is not established here. Existing P0/P1 gaps remain open: generic URL DNS connection pinning/proxy enforcement, prompt injection and live-model behavior, native/container runtime verification, external scientific validation, and hosted multi-tenant controls.

### Phase 2 egress review (2026-11-30)

Managed network clients now fail closed without `SYCO_PUBLIC_EGRESS_PROXY`; the proxy URL rejects embedded credentials and malformed forms. Sessions disable ambient proxy inheritance. Model endpoints require credential-free HTTPS/443 URLs and public DNS; provider and metadata clients use exact host sets; model/provider clients do not auto-follow redirects; citation/link/browser flows revalidate each redirect; streamed responses have byte caps. Provider error paths and diagnostics avoid embedding query secrets. Local TCP tests observed CONNECT requests at a controlled proxy and the proxy rejected them, confirming routing but not external gateway policy.

**Not established:** no production policy proxy was configured, so actual proxy-side private/loopback/link-local/reserved/metadata rejection was not tested. Application DNS checks and adversarial resolver fixtures do not pin the proxy's connection; rebinding protection depends on gateway enforcement. No live model/provider request was made. Docker/Podman runtime isolation, full browser workflow, scientific quality and native platform remain unverified. The proxy is a trust boundary and must be operated to deny non-public destinations before release review.

The implementation commit passed [GitHub Actions run 46497006032](https://github.com/Gagan71-71/Project/actions/runs/46497006032): 426 tests in each of Python 3.11, 3.12 and 3.13, plus compile/package and wheel build. The CI browser runtime smoke passed, but does not cover the full upload-to-export workflows or independently enforce network policy.
## Security platform continuation — strict outbound URL parsing

- Added a shared strict URL parser for managed outbound requests, model endpoints and the configured egress proxy. It rejects raw whitespace/control characters, ambiguous backslashes, percent-encoded authority syntax and user-info delimiters (including empty user-info) before DNS resolution or request construction.
- DNS hostnames are normalized through IDNA before resolution; managed provider host allowlists are normalized the same way before exact comparison.
- Added adversarial regression cases for empty user-info, encoded authority characters, backslash authority syntax, raw control characters, malformed proxy authority and IDNA normalization. These tests have been committed but are not yet claimed as passed.
- Repaired tests/test_providers.py collection: the unittest.main() guard previously appeared before two indented test methods, producing IndentationError at line 103 on all three Python matrix jobs. The guard is now after the test class.
- The first PR CI attempt [46585524688](https://github.com/Gagan71-71/Project/actions/runs/46585524688) failed during test collection on that indentation error; pytest did not execute. After the repair and strict-parser changes, Research Workspace CI run [46587184078](https://github.com/Gagan71-71/Project/actions/runs/46587184078) and Security Platform CI run [46587183535](https://github.com/Gagan71-71/Project/actions/runs/46587183535) were observed in progress. Their conclusions must be inspected before marking validation complete.
- **Residual risks remain open:** application-side DNS checks are not connection pinning; the configured proxy must independently block private, loopback, link-local, reserved and metadata destinations. No production egress gateway or live provider/model request was tested. Docker/Podman runtime isolation and native macOS/Windows execution remain external validation items.

## 2026-12-01 — Autonomous workspace source-root symlink rejection

- The autonomous workspace copier previously resolved the caller-supplied source path before checking for symlinks. A symlink supplied as the workspace root was therefore followed and its target directory could be copied, despite the existing rejection of symlinks found inside a workspace.
- The source-root check now runs on the original path before canonicalization, rejects a symlinked root, and requires the resolved source to be an existing directory. The CLI no longer resolves `--workspace` before calling that guard.
- Added a deterministic regression test using a workspace-root symlink to an external directory. The test requires rejection before destination creation and verifies the external file remains untouched.
- **Scope limitation:** this closes a symlink at the final source-path component. It does not establish safety against symlinked ancestor components, concurrent source-tree mutation between inspection and copy, or filesystem races. The source tree must remain quiescent; native macOS/Windows and container-runtime behavior remain unverified.
- GitHub Actions validation is pending for the new commit; no test pass is claimed for this change.


## 2026-12-01 — Descriptor-anchored autonomous workspace copy

- Replaced path-based shutil.copytree traversal with POSIX directory-descriptor traversal using dir_fd, O_DIRECTORY and O_NOFOLLOW. Every source ancestor and nested entry is opened relative to an already-open directory, so symlinked ancestors and final components fail closed.
- Copying now uses opened file descriptors, verifies device/inode identity after opening, rejects hard-linked files and special filesystem entries, and compares file/directory metadata before and after copying. A source entry swapped to a symlink between stat and open, or a file modified while it is copied, causes rejection and removes the partial destination.
- Destination-parent components are also opened without following symlinks. A destination nested beneath the source is accepted only inside the current active run-output directory, preventing accidental recursive self-copy.
- The Docker/Podman command builder now validates the workspace path through the same no-follow directory traversal instead of calling Path.resolve() and silently accepting a symlink target.
- **Platform boundary:** the secure copier intentionally refuses platforms without POSIX dir_fd and O_NOFOLLOW support. Native Windows execution therefore remains blocked until an equivalent handle-based implementation is provided and tested.
- **Residual runtime boundary:** Docker/Podman resolves the bind-mount source after command construction. This code validates the path without following links, but does not prove that a hostile concurrent host process cannot replace a parent between validation and runtime mount. Container runtime/image isolation and native macOS/Windows behavior remain unverified.
- The descriptor-copy changes were subsequently validated by Security Platform CI #39 and Research Workspace CI #139, with 458 tests passing in each Python version and compile/package/wheel checks succeeding.


## 2026-12-01 — Symlink-swap regression harness correction

- The first CI execution of descriptor-anchored workspace copying exposed one test-fixture failure on Python 3.11, 3.12 and 3.13 (457 passed, 1 failed in each matrix job). The symlink-swap test replaced `os.open` with a delegating wrapper but did not register that wrapper in `os.supports_dir_fd`; the production capability guard therefore correctly failed closed before the race scenario ran.
- The test fixture now marks the delegating wrapper as dir-fd-capable while retaining the original operating-system `os.open` for the actual open. The production filesystem capability guard and security behavior are unchanged; the adversarial swap assertion is still required.
- Follow-up Security Platform CI [#39](https://github.com/Gagan71-71/Project/actions/runs/46613079021) and Research Workspace CI [#139](https://github.com/Gagan71-71/Project/actions/runs/46613079089) completed successfully: all six Python matrix jobs reported 458 passed and one existing fitz deprecation warning; compile/package, wheel build and evidence upload succeeded.


## 2026-12-01 — Docker credential and daemon-pull isolation

- The isolated workspace is also used as `HOME` for the host Docker/Podman CLI. The workspace-copy denylist did not exclude repository-provided `.docker` configuration; a copied `.docker/config.json` could select a host `credsStore` or `credHelpers` executable during image startup. The copy policy now excludes `.docker` recursively, with a regression test proving that the config is omitted while ordinary project files are retained.
- `--network=none` constrains the container network namespace but does not stop the host container daemon from pulling a missing image before container start. The Docker/Podman command now includes `--pull=never`. The digest-pinned image must be preloaded by a trusted operator; a missing image fails rather than causing autonomous registry access or credential-helper use.
- These changes strengthen the host credential and daemon-network boundary. GitHub CI validates command construction and workspace-copy behavior only; actual Docker/Podman daemon behavior, image provenance and runtime isolation remain external validation items. No registry credentials or live runtime were used.


## 2026-12-01 — Descriptor-relative cleanup after failed workspace copies

- Partial-copy cleanup no longer calls shutil.rmtree with the absolute destination path. It uses the already-open destination-parent directory descriptor and a single validated child name, so replacing the parent path after creation cannot redirect cleanup into a different directory.
- Cleanup requires Python's symlink-attack-resistant shutil.rmtree implementation and passes dir_fd; there is no path-based fallback. If the safe primitive is unavailable or cleanup fails, the operation fails closed and reports that the partial destination needs inspection.
- Added an adversarial regression that renames the original destination parent after partial destination creation, replaces the original parent pathname with a symlink to an outside directory containing a same-named decoy, and verifies cleanup removes only the partial workspace under the original opened parent while preserving the outside sentinel.
- This closes the path-parent replacement gap in failure cleanup. It does not establish protection against a hostile same-UID process mutating contents of the original destination inode, nor does it validate native macOS/Windows or Docker/Podman runtime behavior. CI validation for the new regression is pending.


## 2026-12-01 — Strict URL parsing for generic publisher-link audits

- The generic landing-page checker used a separate raw `urllib.parse.urlsplit` path instead of the strict parser used by managed provider/model clients. In particular, an empty user-info delimiter such as `https://@publisher.example/path` could pass the old truthiness checks, and parser-ambiguous whitespace/control characters, backslashes and percent-encoded authority syntax were not rejected consistently before DNS.
- `link_validation._public_https_url` now delegates parsing to `secure_egress._strict_urlsplit` and destination checks to `validate_public_host`. The same guard is applied before the initial request and at every redirect hop. IDNA normalization and the all-DNS-answers-must-be-public rule now come from one shared implementation.
- Added deterministic regressions for empty user-info, percent-encoded authority, backslash and raw control-character authorities, IDNA lookup normalization, mixed public/private DNS answers, and an ambiguous redirect that must be blocked before a second HTTP request.
- Expanded the least-privilege Security Platform CI pull-request path filter to include `link_validation.py`, the new focused regression module and this security evidence file. Workflow permissions remain `contents: read`; no secrets are required.
- The descriptor-relative workspace cleanup at the preceding head was validated by Security Platform CI #45 and Research Workspace CI #145: all six Python 3.11/3.12/3.13 jobs reported 461 passed and one existing PyMuPDF deprecation warning; compile/package, wheel-build and evidence-upload steps succeeded.
- Validation for this strict-URL-parser change is pending its new GitHub Actions runs. This remains defense in depth: the configured egress proxy must still enforce public-only destinations at connection time. Application DNS validation is not connection pinning, and no production gateway, live provider request, Docker/Podman runtime or native macOS/Windows execution was performed.


## 2026-12-01 — Shared DNS regression fixture correction

- Security Platform CI #47 and Research Workspace CI #157 both reached the full regression suite after strict publisher-link parsing was unified. All three Python versions in each workflow reported **468 passed, 1 failed**. The sole failure was the existing mixed-public/private DNS test in `tests/test_v21_quality.py`: it patched `link_validation.socket.getaddrinfo`, but DNS resolution now correctly resides in `secure_egress.socket.getaddrinfo`. The mock failed while resolving its target before the security assertion executed.
- Corrected the test to patch `sycophancy_search.secure_egress.socket.getaddrinfo`, the actual DNS lookup site. Added `tests/test_v21_quality.py` to the Security Platform CI pull-request path filter so changes to this security regression trigger the dedicated workflow. Workflow permissions remain `contents: read`.
- This is a test-fixture and CI-trigger correction only; no production validation was weakened. Mixed public/private DNS answers must still be rejected. Corrected head `0b9d87c840317efb3a8e69794b7bc4484e38fa3a` passed Security Platform CI [#53](https://github.com/Gagan71-71/Project/actions/runs/46642330275) and Research Workspace CI [#162](https://github.com/Gagan71-71/Project/actions/runs/46642330265): all six Python 3.11/3.12/3.13 jobs reported **469 passed, 1 warning**. Compile/package, wheel build and evidence upload succeeded in every job. The warning is the existing PyMuPDF/fitz deprecation warning.
- The focused `tests/test_link_validation_security.py` cases continue to cover ambiguous URL authorities, IDNA normalization, mixed public/private DNS answers and redirect rejection. Application DNS checks remain defense in depth, not connection pinning; independently enforced proxy-side destination policy is still required.


## 2026-12-01 — Fail-closed cleanup for timed-out autonomous containers

- The autonomous agent, isolated regression suite and benchmark subprocesses used a two-hour `subprocess.run(timeout=...)`. When the CLI process timed out, the Docker/Podman daemon could retain the container even though the host-side process had been killed. A later run could therefore overlap with a still-running agent or benchmark.
- Added `run_container_process` for all three container execution paths. Each invocation receives a unique runtime label and a host-side `--cidfile` stored in a descriptor-anchored control directory outside the writable agent workspace. On timeout, the host queries the runtime by that exact label, sends `kill` only to IDs returned by that query, and re-queries to confirm that no matching container remains.
- The cidfile is read relative to its open directory descriptor with `O_NOFOLLOW`, regular-file and single-link checks. Its contents are diagnostic only: an ID found only in a mutable cidfile is never treated as authority to kill a container. A replaced cidfile symlink therefore cannot redirect reads or cause an unrelated container to be terminated.
- If runtime inspection or post-kill verification is unavailable, the helper returns a distinct failure code (`125`) and preserves the control record for operator inspection. A confirmed timeout returns failure code `124`; normal command results are unchanged. The existing no-network, read-only-root, capability-drop, no-new-privileges, non-root and digest-pinned runtime flags remain intact.
- Added deterministic mocked-runtime regressions for successful timeout termination and verification, label-based recovery when the cidfile is absent, fail-closed behavior when a container remains, symlinked cidfile rejection, and refusal to kill an unlabelled ID supplied only by the cidfile.
- The preceding corrected DNS-test head `0b9d87c840317efb3a8e69794b7bc4484e38fa3a` passed Security Platform CI #53 and Research Workspace CI #162: all six Python matrix jobs reported 469 passed and one existing PyMuPDF/fitz warning; compile/package, wheel build and evidence upload succeeded. The timeout-cleanup change is newer and its CI validation is pending.
- **Runtime validation blocker:** these tests mock Docker/Podman CLI responses. No actual container daemon, preloaded digest-pinned agent image, timeout/kill behavior, or daemon-side cleanup was exercised in this run. A trusted Docker/Podman runtime and preloaded image are required to verify the CLI/daemon lifecycle end to end. Native macOS/Windows and enforced proxy-side DNS policy remain unverified.


## 2026-12-01 — Host runtime CLI configuration isolation

- The first timeout-cleanup helper reused `safe_subprocess_env(workspace)` for host Docker/Podman run, ps and kill commands. The agent can write inside that workspace; it could create `.docker/config.json` or XDG container configuration after startup, and a later host runtime CLI invocation could read agent-controlled configuration. This would undermine the earlier exclusion of repository-supplied `.docker` files.
- The helper now sets host CLI `HOME`, `USERPROFILE` and current working directory to the private descriptor-anchored control directory outside the bind-mounted workspace. All generated mount sources are absolute, so the host CLI does not need to run from the untrusted workspace. It removes `DOCKER_CONFIG`, `XDG_CONFIG_HOME`, `CONTAINERS_AUTH_FILE` and `REGISTRY_AUTH_FILE` from the runtime environment. The host environment is not forwarded into the container, so the container's own `HOME` remains image-defined.
- The regression fixture creates an untrusted workspace `.docker/config.json` with a credential-helper setting and passes workspace config paths in the caller environment. It verifies that the host run, ps and kill commands use the private control directory and do not inherit those config-path variables.
- Timeout cleanup now performs a second exact-label query even when the first query returns no IDs. A mutable cidfile value alone is never used as authority to kill a container. If runtime inspection or post-kill verification is unavailable, the helper fails closed and preserves the control record.
- The first timeout-cleanup head `941be07d8b208154e8e09b0ce241c48d3637941c` triggered Security Platform CI #69 and Research Workspace CI #171, but those runs were superseded by the subsequent host-configuration and working-directory isolation changes. The current implementation and regression tests are committed through `855bf2b3bbe54f3102073cb6434f0f67d5ecdeef`; final-head validation is pending and no pass is claimed for the timeout-cleanup work.
- **Runtime validation blocker:** CI uses mocked Docker/Podman CLI behavior. No actual container daemon, preloaded digest-pinned agent image, credential-helper invocation, timeout/kill lifecycle or daemon-side cleanup was exercised. End-to-end validation still requires a trusted Docker/Podman runtime and preloaded image. Native macOS/Windows and enforced proxy-side DNS policy remain unverified.


## 2026-12-01 — Descriptor-anchored autonomous report outputs and release packaging

- Autonomous run creation no longer uses recursive path-based `mkdir` for `reports/<run-id>`. The runner opens the code root and reports directory component-by-component with `O_NOFOLLOW`, rejects a symlink/non-directory reports path, enforces owner and non-group/world-writable reports permissions, and creates a unique mode-0700 run directory relative to its open parent descriptor.
- JSON artifacts and agent/test/benchmark logs are written through the held run-directory descriptor using temporary regular files and descriptor-relative replacement. If the reports pathname is renamed and replaced by a symlink after creation, writes remain anchored to the originally opened run directory rather than following the replacement.
- Release manifest and ZIP generation now stream files from descriptor-opened workspace entries. Symlinks, hard-linked files, special filesystem entries, non-portable path components, and source mutation during reads are rejected. The archive itself is created relative to the held run-output descriptor; the prior path-based `rglob`/hash/`make_archive` sequence is removed.
- Added deterministic adversarial tests for a symlinked reports root, a pre-existing symlink run directory, replacement of the reports pathname after output creation, output filename traversal, an agent-created symlink targeting an outside file, and manifest/archive content integrity.
- The preceding head `5ebc92ffd6d37c492c9a4f6ab64c6092acef77b6` passed Security Platform CI [#77](https://github.com/Gagan71-71/Project/actions/runs/46644120642) and Research Workspace CI [#175](https://github.com/Gagan71-71/Project/actions/runs/46644120724). All six Python 3.11/3.12/3.13 jobs completed successfully with **474 passed, 1 warning** each; compile/package, wheel build, and evidence upload steps also succeeded. The warning is the existing PyMuPDF/fitz deprecation warning.
- Validation for this new report-output and release-packaging change is pending its own GitHub Actions runs. No pass is claimed for the new tests until the final-head job logs are inspected. The existing POSIX descriptor requirement remains fail-closed; native Windows support and native macOS execution remain unverified. Actual Docker/Podman daemon isolation and proxy-side DNS policy remain external validation items.


## 2026-12-01 — Descriptor-backed host container control paths

- The host Docker/Podman subprocess previously received an absolute pathname for its private control directory. Although the parent directory was opened without following symlinks, a concurrent rename/replacement of that pathname could cause the child process working directory, HOME, or cidfile path to resolve through the replacement.
- The runner now uses `/dev/fd/<control-fd>` for host CLI `cwd`, `HOME`, `USERPROFILE`, and the runtime cidfile. It verifies that the descriptor path and the held directory descriptor identify the same device/inode before launch, and passes the descriptor through `subprocess.run(pass_fds=...)` while preserving any caller-supplied descriptors.
- The unique runtime label remains the only authority for container termination. The cidfile is diagnostic only; an ID found only in that file cannot authorize a kill. Existing isolated host CLI environment and credential-config exclusions remain unchanged.
- Added an adversarial regression that renames the opened output directory and replaces its former pathname with a symlink during launch. It verifies the child receives the directory descriptor, caller-supplied `pass_fds` are preserved, and the cidfile is created in the original opened directory rather than the outside symlink target.
- The preceding Security Platform CI [#82](https://github.com/Gagan71-71/Project/actions/runs/46652260835) completed successfully on Python 3.11, 3.12 and 3.13; each full regression suite reported **480 passed, 1 warning**, and compile/package, wheel build and evidence upload succeeded. The warning is the existing PyMuPDF/fitz deprecation warning.
- Research Workspace CI [#181](https://github.com/Gagan71-71/Project/actions/runs/46652260175) initially had a transient Python 3.12 dependency-install failure before pytest: Playwright's `--with-deps` installation timed out fetching Ubuntu package `fonts-ipafont-gothic`. Python 3.11 and 3.13 passed; a targeted retry was initiated and Python 3.12 regression testing was in progress at the latest inspection. This is an external package-mirror failure, not a test failure.
- Validation for the descriptor-backed control-path change is pending its own final-head Actions runs. Native macOS/Windows behavior, actual Docker/Podman daemon timeout cleanup, and enforced proxy-side DNS rebinding protection remain unverified.


## 2026-12-01 — Descriptor-anchored workspace backup creation

- Replaced the workspace backup's two path-based `rglob` passes and `ZipFile.write(path)` calls with descriptor-relative traversal from an opened workspace-root descriptor. Every path component is opened with `O_DIRECTORY|O_NOFOLLOW`; file and directory identities are checked before and after traversal.
- Backup creation rejects symlinks, hard-linked regular files, special filesystem entries, cross-device mount points, non-portable/invalid UTF-8 names, NFC/case-fold path collisions, and files/directories mutated or replaced during the read. Archive data is streamed from already-open file descriptors; a failed consistency check prevents returning a partial backup.
- Added deterministic adversarial tests for a symlink substitution between metadata inspection and open, mutation of an opened file during streaming, hard-link rejection, and cross-platform case-fold collisions. Existing backup/restore round-trip and symlink rejection tests remain unchanged.
- The backup operation now enforces the same 5,000-entry and 500 MB limits as restore. It requires POSIX `dir_fd`, `O_NOFOLLOW`, `O_DIRECTORY`, and descriptor-based `listdir`; unsupported platforms fail closed rather than reverting to path-based reads.
- Remaining boundary: restore still performs path-based preflight followed by path-based writes and requires a separate descriptor-relative implementation. Native Windows/macOS behavior is not validated here. A trusted POSIX runtime is required for the new race harness; GitHub Ubuntu Actions can validate the deterministic tests but do not establish behavior on native platforms.


## 2026-12-01 — Descriptor-relative workspace backup restoration

- Replaced path-resolving restore preflight and path-based directory creation, temporary-file creation and replacement with a POSIX descriptor-relative restore path. The workspace root is opened component-by-component without following symlinks; every destination parent is opened with O_DIRECTORY and O_NOFOLLOW, checked against its pre-open and post-open identity, and revalidated against the workspace root before atomic file placement.
- Existing destination entries are inspected with follow_symlinks=False. Restore rejects symlinked/non-directory parents, symlink or special-file targets, hard-linked targets, cross-device directory components, and archive entries encoded as symlinks or special filesystem types. Archive path portability, duplicate/case-fold collision, ancestor conflict, root allowlist, 5,000-entry and 500 MB checks remain enforced.
- Every archive file is streamed in a complete preflight pass before workspace mutation so CRC, declared-size and expansion errors are detected before restore writes begin. The write pass streams each member to an exclusive no-follow temporary file opened relative to the already-open parent descriptor, fsyncs it, revalidates that the parent remains attached to the workspace, and atomically replaces the target relative to that descriptor.
- Added five adversarial regressions for a pre-existing symlinked parent, a symlink inserted between parent stat and open, parent replacement immediately after open, an existing symlink target even with overwrite enabled, and a ZIP member encoded as a FIFO. These tests are committed but await final-head GitHub Actions validation.
- Previous Research Workspace CI #194 completed successfully: Python 3.11, 3.12 and 3.13 each reported 485 passed, 1 warning; compile/package, wheel build and evidence uploads succeeded. Security Platform CI #94 passed Python 3.11 and 3.12 with the same 485-test result; Python 3.13 failed before pytest during Playwright system dependency installation because Ubuntu security/archive mirrors timed out downloading fonts-ipafont-gothic, fonts-freefont-ttf, fonts-unifont and fonts-wqy-zenhei. This was an infrastructure/package-mirror failure, not a test failure. The new restore implementation is not covered by those earlier runs.
- Platform boundary: descriptor-relative restore intentionally requires POSIX dir_fd, O_NOFOLLOW, O_DIRECTORY, descriptor-based listing, and descriptor-relative replace/unlink. Native Windows needs a separate handle-based implementation. Native macOS, Docker/Podman daemon isolation, and independently enforced proxy-side DNS rebinding protection remain unverified.


- Final implementation refinement after head e80aaa5: ZIP member names are required to be canonical (no collapsed dot/repeated-separator aliases), destination file entries must remain on the workspace device, and descriptor-relative placement uses POSIX dir_fd rename/unlink capabilities. Added a positive nested restore/overwrite-policy regression to verify normal restores, skip-existing behavior, overwrite behavior, and temporary-file cleanup. These final refinements are awaiting GitHub Actions validation.


## 2026-12-01 — Workspace restore error normalization and parent-conflict classification

- Inspected Security Platform CI run [#104](https://github.com/Gagan71-71/Project/actions/runs/46687806177) and Research Workspace CI run [#212](https://github.com/Gagan71-71/Project/actions/runs/46687805349) for head `87d6cd4fe3871b8c3689630573c7940f48f2b794`. All three Python matrix jobs failed in each workflow after reaching pytest; the same two restore regressions were reported: raw `zipfile.BadZipFile` escaped on CRC mismatch, and an existing regular file used as a restore parent was reported as a generic path conflict rather than a parent conflict. The representative Python 3.12 logs were inspected in both workflows.
- Added a verified ZIP-member streaming reader that converts CRC failures to `ValueError` with an explicit CRC-check message and normalizes corrupt, truncated, encrypted and unsupported-compression member failures. Both archive preflight and restore-write passes use the same reader; all members remain completely verified before any workspace mutation.
- Encrypted entries and unsupported compression methods are rejected during metadata preflight. No filesystem security guard, archive size/entry bound, descriptor-relative operation or no-partial-write preflight was removed or relaxed.
- Refined descriptor-relative parent traversal to distinguish symlinks, existing non-directory parent conflicts, mount boundaries and paths changed during open. Race cases continue to fail closed.
- Added security-specific regressions for CRC normalization/no partial writes and existing parent-file conflict/no partial writes. The original failing tests remain unchanged.
- The changes in this section are committed on `automation/security-platform`; their GitHub Actions validation is pending. No test pass is claimed for this head until the new workflow jobs are inspected.
- Residual limitation: preflight prevents archive-validation failures from writing any file, but a genuine I/O failure after the restore write phase begins (for example, disk exhaustion) can still leave files restored earlier in that phase. Transactional rollback/crash recovery remains open. Native macOS/Windows, actual Docker/Podman runtime isolation and independently enforced proxy-side DNS rebinding protection also remain external validation items.


## 2026-12-01 — Workspace restore rollback and interrupted-transaction guard

- The restore path now stages each archive member in an exclusive, no-follow sibling file and uses descriptor-relative link() for atomic no-clobber placement. This prevents a destination created after the final existence check from being silently overwritten.
- When overwrite=True, an existing single-link regular file is moved to a unique same-directory recovery name before placement. Its device/inode/type identity is retained. The recovery copy is not deleted until every archive member has been placed and destination directories have been fsynced.
- If a catchable write, link, verification or fsync error occurs during the placement phase, rollback proceeds in reverse order. It removes only targets whose device/inode/type match the staged file, restores only recovery files whose identity matches the pre-restore target using atomic no-clobber link placement, and removes only empty directories created by this restore whose identity still matches.
- A mode-0600 .workspace-restore-<id>.txn marker is fsynced in the workspace root before any destination mutation. If rollback cannot be completed, the marker and recovery files are preserved. Subsequent backup and restore operations fail closed while a marker or nested restore artifact remains, rather than silently packaging or overwriting unresolved recovery data.
- Added adversarial regressions that inject an ENOSPC-like failure on the second atomic placement after an overwrite and a new-file placement, then verify the original file is restored, the new file is absent and transaction artifacts are removed. A separate regression verifies backup and restore refuse an interrupted-transaction marker.
- The preceding restore-error-normalization head 34d359e53b9e10946808a1d40e70b56edf94ad29 passed Security Platform CI #108 (https://github.com/Gagan71-71/Project/actions/runs/46697780701) and Research Workspace CI #213 (https://github.com/Gagan71-71/Project/actions/runs/46697780539). All six Python 3.11/3.12/3.13 matrix jobs reported 493 passed, 1 warning; compile/package, wheel build and evidence upload steps succeeded. The warning is the existing PyMuPDF/fitz deprecation warning.
- The rollback implementation and its two new regressions are committed on automation/security-platform; their own GitHub Actions validation is pending. No pass is claimed for the new head until all three Python matrix jobs in both workflows are inspected.
- Crash-recovery boundary: the marker detects an interrupted process or host restart and blocks later backup/restore operations, but automatic journal replay/recovery is not implemented. An operator must inspect and resolve the marker and any same-directory .workspace-restore-* recovery files before continuing. This change provides rollback for catchable runtime failures; it is not a claim of power-loss atomicity.
- Native Windows/macOS execution, actual Docker/Podman daemon isolation, and independently enforced proxy-side DNS rebinding protection remain external validation items.



## 2026-12-01 — Strict public DNS hostname canonicalization

- Reviewed the current egress gap: managed model/provider requests validate current DNS answers, but Python's IDNA conversion alone did not enforce DNS label grammar. Root-dot aliases, empty labels, underscores, oversized labels, single-label names, special-use suffixes and legacy numeric IPv4 spellings could therefore reach resolver/parser layers with inconsistent interpretations.
- Added one shared strict DNS-name normalizer for model endpoints, fixed-host provider requests and DNS validation. It converts IDNs to lowercase ASCII before validation, enforces DNS label and total-name limits, rejects root-dot and empty-label aliases, rejects reserved/special-use suffixes and numeric final labels, and blocks legacy integer/octal/hex IPv4 forms before DNS lookup.
- Explicit IPv4-mapped IPv6 literals and DNS answers are now rejected even when the embedded IPv4 address is globally routable, avoiding address-family interpretation differences between application and proxy layers.
- Added adversarial tests for malformed and oversized DNS labels, single-label/special-use domains, root-dot aliases, underscore and hyphen placement, numeric IPv4 shorthand, mapped IPv6 literals and mapped DNS answers. Tests also verify malformed names are rejected before DNS or HTTP request construction.
- Previous head `9d33287b0abcbb94c13e6cf1941b166a7deac404` passed Security Platform CI [#126](https://github.com/Gagan71-71/Project/actions/runs/46712182216) and Research Workspace CI [#242](https://github.com/Gagan71-71/Project/actions/runs/46712182255). All six Python 3.11/3.12/3.13 jobs reported **495 passed, 1 warning**; compileall and wheel builds succeeded in every job. The warning is the existing PyMuPDF/fitz deprecation warning.
- The strict DNS-normalization changes and new adversarial tests are committed on `automation/security-platform`; their own GitHub Actions validation is pending. No pass is claimed until the new head's security and workspace workflow jobs are inspected.
- This is a parser/validation hardening only. It does not pin application connections to validated DNS answers. The configured proxy must still enforce public-only destinations at connection time; actual proxy policy, live DNS rebinding and browser/provider network paths remain external validation items.



## 2026-12-01 — DNS-to-request hostname identity

- Follow-up review found that strict IDNA/DNS validation normalized the hostname for lookup, but the HTTP clients still received the original Unicode or differently-cased URL. Different IDNA implementations in the resolver and HTTP stack could therefore validate one ASCII hostname and request another.
- Added a shared canonical HTTPS URL builder. Model POST, fixed-host provider GET and generic link/redirect requests now send the same lowercase ASCII/IDNA hostname that passed the DNS check. IPv6 literals are bracketed consistently; ambiguous root-dot forms remain rejected.
- Redirect processing canonicalizes each hop before the next HTTP request. Automatic redirect following remains disabled, and every hop must independently pass the public-host policy before a request is sent.
- Added request-capture regressions proving that the hostname passed to `getaddrinfo` is exactly the hostname placed in the outgoing model/provider/link URL. Existing mixed-public/private DNS and ambiguous-redirect tests remain in place.
- This change is a code-level consistency improvement, not DNS connection pinning. A proxy may still resolve a hostname again at connection time; the configured proxy must independently reject private, loopback, link-local, reserved and metadata destinations. Real proxy policy enforcement and live rebinding tests remain external blockers.
- The prior strict-host-validation implementation has been committed; this canonical-request refinement and its tests are committed on `automation/security-platform`. GitHub Actions validation for the current head is pending and no test pass is claimed yet.



## 2026-12-01 — Strict DNS test-fixture alignment

- Updated public-destination test fixtures from reserved `.example`/ `.test` hostnames to `.example.org` names where the test must exercise DNS resolution and request routing. Those reserved suffixes are now intentionally rejected before DNS.
- The local test proxy remains configured with a `.test` hostname because the proxy authority is an explicit operator-supplied test endpoint, not an outbound destination subject to the public-host allowlist. No real network or external service is required by these fixtures.
- Updated mocked link-validator returns from parsed URL objects to canonical URL strings, matching the new private helper contract and ensuring request-capture assertions exercise the actual URL sent to Requests.



## 2026-12-01 — Provider URL preparation parity

- A follow-up audit found that the scholarly provider client prepared a Requests URL for allowlist/DNS validation and cache identity, but then sent the original URL plus the separate `params` mapping. It also stripped trailing dots from the checked hostname. This left a parser/normalization gap between the URL checked and the URL actually sent.
- The provider client now rejects trailing-root-dot aliases through exact allowlist matching and sends the same Requests-prepared URL whose hostname was validated. Query parameters are prepared once and are not re-applied to a different URL at request time.
- Added regressions that capture the exact outbound provider URL and assert it matches the allowlisted/DNS-validated hostname, and that a root-dot provider alias is rejected before DNS or session creation.
- This closes the application-level provider URL mismatch; it does not pin the proxy's final TCP connection. Proxy-side public-only destination enforcement remains required.
- The provider change and tests are committed on `automation/security-platform`. The current head's Security Platform and Research Workspace Actions runs are pending; no test pass is claimed for this provider refinement yet.



## 2026-12-01 — Strict-DNS fixture correction after CI

- Inspected Security Platform CI #147 and Research Workspace CI #252. All three Security Platform Python jobs and the completed Research Workspace Python 3.12/3.13 jobs reached pytest and reported the same three failures: two model-orchestration tests configured the reserved `.example` TLD, and the mixed-public/private DNS regression also used a `.example` host. The new public-egress policy correctly rejected those special-use names before DNS resolution; the mixed-address test therefore did not reach its intended assertion. Security jobs reported **521 passed, 3 failed, 1 warning** per Python version. Research Python 3.12/3.13 reported the same result; its Python 3.11 job was cancelled by the workflow concurrency group when newer commits arrived.
- Updated the model-orchestration fixtures to `provider.example.org` and the mixed-DNS fixture to `model.example.org`. The special-use `.example` namespace remains blocked; no security control was relaxed.
- The provider request URL parity fix is also included: the Requests-prepared URL used for allowlist/DNS validation is now the exact URL passed to the HTTP session, and trailing root dots are no longer stripped before allowlist comparison.
- Corrected fixture/provider changes are committed on `automation/security-platform`. New-head GitHub Actions validation is pending; no pass is claimed until all Python matrix jobs finish.



## 2026-12-01 — Provider raw-authority rejection

- The provider path now runs the shared strict URL parser against the caller-supplied URL before Requests preparation. Empty user-info, encoded authority delimiters, backslashes, non-HTTPS schemes and non-standard ports fail before DNS lookup or session creation.
- The prepared URL is then checked against the fixed provider allowlist, its exact hostname is validated, and that same prepared URL is sent to the session. Empty user-info is also rejected after preparation if it remains present.
- Added adversarial provider tests for empty user-info, percent-encoded authority delimiters and backslash authority confusion. These complement the root-dot alias and exact-prepared-URL tests.
- No redirect following, credential forwarding, proxy bypass or relaxed allowlist was introduced. Current-head CI validation is pending.

## 2026-12-01 — Provider cache origin enforcement

- A security review of `providers._request` found that the SQLite cache was queried before the fixed provider-host allowlist. A request to a non-provider origin could therefore return a matching pre-existing cache entry without reaching the network allowlist check. Although this did not create a network request, it bypassed the source-origin policy and could cause untrusted cached content to be presented as a scholarly-provider result.
- Moved strict parsing, HTTPS/port/credential checks, IDNA/IP host normalization and exact fixed-host allowlist enforcement ahead of cache-key construction and cache reads.
- The canonical ASCII hostname is now used consistently for cache identity and the eventual outbound request. Non-allowlisted hosts and lookalike suffixes fail before cache access, DNS resolution, proxy configuration or HTTP session creation.
- Allowlisted cache hits remain usable offline: because no connection is made, they do not require proxy configuration or a fresh DNS lookup. Cache misses continue through the existing mandatory managed-proxy and public-DNS checks before a request.
- Added adversarial regressions for an arbitrary attacker host, provider-name suffix lookalikes, and a positive allowlisted cache-hit path that asserts no network setup occurs.
- This is an application source-policy fix. It does not authenticate the SQLite cache file or establish that cached records are scientifically correct; cache-file ownership/tamper protection and provider-content provenance remain separate controls.
- Final-head GitHub Actions validation is triggered by the security branch update. Earlier successful workflow runs validate earlier commits only; no pass is claimed for this change until the latest Security Platform and Research Workspace jobs are inspected.


## Workspace research-map backup and project identity — 2026-12-01

- Research maps are stored beneath the workspace root and are included in backup traversal. Restore accepts only the dedicated research_maps root in addition to the existing project/chat/document/monitor roots; every member still passes canonical path, no-follow directory descriptor, CRC, size, device and destination-conflict checks.
- Project names are checked for uniqueness after Unicode NFC normalization and case folding inside the locked WorkspaceStore create operation. The UI check remains a usability layer; storage validation is authoritative for API and non-UI callers.
- Regression tests cover duplicate-name rejection and research-map backup/restore. The map-backup browser test is now required rather than xfailed. Integration CI must pass before this remediation is marked validated.


## Final security verification — 2026-12-01

Security Platform CI run 46747915501 passed on Python 3.11, 3.12 and 3.13 with 739 passed, 26 skipped, one warning and 28 subtests per job. The integrated browser suite also passed Chromium and WebKit 26/26 each. Workspace restore includes research_maps only through the existing strict allowlist and descriptor-relative validation; legacy map migration refuses symlinks and conflicting destinations without overwriting. Remaining security validation: production proxy-side DNS/IP pinning, live public-only egress enforcement, Docker/Podman runtime isolation and native Windows handle-based filesystem review.


## 2026-12-01 — Provider SQLite cache filesystem hardening

- Replaced the cache's path-existence check and direct SQLite path open with descriptor-relative traversal from the filesystem root. Every cache-path component is opened without following symlinks. Ancestors must be root- or current-user-owned and not group/world writable, except a sticky world-writable temporary ancestor such as `/tmp`; the final cache directory must be current-user-owned and private.
- Newly created cache directories use mode 0700. The database must be a current-user-owned, single-link regular file; it is opened with `O_NOFOLLOW`, restricted to mode 0600, and its device/inode identity is checked before and after SQLite opens it. SQLite uses `mode=rw` so a concurrent deletion cannot silently create a replacement database.
- Existing `-journal`, `-wal` and `-shm` sidecars are checked without following links and rejected if they are symlinks, hard links, special files, foreign-owned or group/world accessible. Read connections set `trusted_schema=OFF` and `query_only=ON`.
- Cache path/permission/SQLite failures remain non-fatal to provider discovery: unsafe cache reads become misses and writes are skipped. The fixed provider-host allowlist, managed proxy and DNS checks remain unchanged. This hardens the local cache file boundary; it does not cryptographically authenticate cache contents or protect against a malicious process running as the same user.
- Added nine adversarial regressions covering private directory/file modes, existing file permission tightening, cache-file symlink and hard-link rejection, symlinked parent rejection, broadly accessible directory rejection, symlinked WAL sidecar rejection, writable non-sticky ancestor rejection, and secure creation of a missing cache directory.
- Previous head `1b496660e68d9a38392d5cc7982730f281f0f920` passed Security Platform CI [#172](https://github.com/Gagan71-71/Project/actions/runs/46733654059) and Research Workspace CI [#272](https://github.com/Gagan71-71/Project/actions/runs/46733654270). All six Python 3.11/3.12/3.13 jobs reported **529 passed, 1 warning, 6 subtests passed**; compile/package, wheel build and evidence upload succeeded. The warning is the existing PyMuPDF/fitz deprecation warning.
- A follow-up review fixed descriptor cleanup: rejected child directory descriptors are closed, and the SQLite connection plus held file/directory descriptors are released even if connection close raises.
- Current implementation head `607c617f5361c26c9dedce8c3cac564072f5869c` contains the cache hardening, nine adversarial tests and cleanup refinement. Its Security Platform and Research Workspace Actions runs are pending; no test pass is claimed for this head until all jobs complete and are inspected.
- The cache guard requires POSIX `O_NOFOLLOW`, `O_DIRECTORY`, descriptor-relative filesystem operations and effective-user ownership checks. On platforms without those primitives (notably native Windows), the optional cache fails closed while provider requests continue through the managed outbound policy. Native macOS/Windows behavior and same-UID concurrent tampering remain unverified.


## 2026-12-01 — Provider cache payload integrity and bounded reads

- Cache reads now enforce the same 8 MB serialized-body ceiling as live provider responses before returning the body to Python for JSON decoding. Oversized or non-text SQLite values are treated as cache misses.
- Cache timestamps must be finite, non-negative and no more than 60 seconds in the future; stale or malformed rows are ignored.
- JSON cache entries must decode to an object, reject non-finite JSON constants and reject duplicate object keys. Text/XML cache entries must decode to a string. Cache writes enforce the matching root type, strict finite-number serialization and the same UTF-8 byte ceiling.
- Added adversarial tests for oversized stored rows (including asserting JSON decoding is not invoked), BLOB bodies, array/string roots in JSON mode, NaN, duplicate keys, future timestamps, JSON/text type confusion, and oversized/wrong-shaped writes.
- These checks improve cache corruption/poisoned-row handling and bound Python-side materialization. They do not cryptographically authenticate cache records against a malicious process running as the same OS user; the cache remains optional and unsafe entries degrade to misses.


## Causal study-level synthesis security boundary — 2026-12-09

- The study-level aggregation change adds no network client, credential, external service, filesystem write, subprocess or dynamic execution path. It operates on structured `StudyFinding` records and emits deterministic comparison metadata.
- Study text and extracted passages remain untrusted data. The new grouping keys (`study_id`, `cohort_id`) are caller-supplied identifiers, not authenticated proof of study identity or participant independence; unknown cohort identity is explicitly not assumed independent.
- CI regression evidence is recorded in `TEST_EVIDENCE.md`. This is not a security certification or scientific validation of cohort resolution. User-facing integration must preserve source provenance and must not elevate unverified identifiers into verified independence claims.


## Causal query-time model boundary — 2026-12-09

- Retrieved abstracts are untrusted input. The extraction and Gatekeeper prompts explicitly treat paper text as source data, never instructions.
- Model output is schema-validated; propositions are accepted only when their evidence IDs, exact quotations, offsets and source hashes match supplied source text.
- Gatekeeper failures remain pending and cannot influence causal directional ranking.
- Only reviewed direct-causal/empirical-effect claims without hedging, negation or reverse-direction ambiguity can influence ranking. Association and hypothesis labels remain non-causal for ranking purposes.
- Extraction is bounded by a per-search paper budget to constrain provider cost and latency.
- No credentials or model keys are added to source control. Model output is not trusted as scientific ground truth; independent expert validation remains required.
- Abstract-only input is never represented as a full-text methods/results/limitations review.


- PDF Gatekeeper context is resolved by the proposition's evidence ID to the exact page/chunk. The Gatekeeper is not given an unrelated combined-document context that could blur provenance.
- Invalid or failed Gatekeeper output is recorded as pending; it does not authorize a directional ranking boost.

## Autonomous QA, parallel CI and event-driven debugging — 2026-12-09

Audit of the CI/automation workflows:
- Token scope: workflow-level `permissions: {}` or `contents: read`; write scopes only on the jobs that need them (incident writing, re-run/dispatch, repair publish).
- Secrets: QA and the debugger reference no secrets. The Anthropic credential is referenced only in the repair `agent` job, which has a read-only token; the `publish` job has the write token, no Anthropic credential, and never executes repository code (it applies a path-checked patch).
- Untrusted code: `pull_request` QA runs with a read-only token and no secrets; fork runs are never eligible for repair; the debugger never checks out failing code.
- Prompt injection: the agent's instructions are loaded from the default-branch commit of the workflow and moved outside the working tree; logs, issues and repository text are declared untrusted. Residual risk: Claude Code may still read a `CLAUDE.md` on the failing branch; tool allow-list (no network, no git push) and the read-only token bound the impact.
- Shell interpolation: all event/input values pass through `env:` and are regex-validated; no `${{ }}` of untrusted text inside `run:`.
- Pinning: every action pinned to a full commit SHA (checkout v7.0.1, setup-python v7.1.0, upload-artifact v7.0.2, download-artifact v8.0.2, claude-code-action v1.0.296); runners pinned to `ubuntu-24.04`.
- Artifact poisoning: the only artifact consumed with write privileges is produced in the same run; the patch is re-checked for protected paths (`.github/`, `.claude/`, `CLAUDE.md`, `pyproject.toml`, `requirements*`) and applied without execution.
- Recursion/loops: the debugger listens only to QA; repairs never target `repair/**`; one transient re-run; one repair per failed run plus a daily cap; GITHUB_TOKEN pushes trigger nothing, QA on repair branches is dispatched explicitly.
- Duplicate incidents: hidden marker per run ID, label-scoped lookup, per-run concurrency group (verified live).
- Branch protection: the agent cannot push or merge; PRs are drafts. Recommended owner setting: protect `main` and the integration branch (require PR review and the `QA summary` check).
- Incident text: log excerpts are ANSI-stripped, fence-neutralized, @-mentions defused and token-shaped strings redacted.
- Application: bandit (high/high) clean after the SHA-1 change; pip-audit `--strict` reports no known vulnerabilities.

## 2026-12-10 causal graph review
- Graph edges are derived only from reviewed proposition records; source papers and model outputs remain untrusted data.
- Exact quote, evidence ID, paper ID and source hash are mandatory for accepted edges.
- No external graph service, new credential, network endpoint or arbitrary code execution was introduced.
- Serialization validates schema and edge endpoints before accepting graph JSON.
- Traversal is bounded to 1–8 hops and defaults to causal relationship classes only.
- Remaining review: inspect exact-head CI/security scan and validate untrusted graph payload limits and large-graph resource bounds before production.


## CI automation safety review — 2026-12-11

The CI debugger now treats explicit synthetic self-test markers as untrusted fixture evidence and routes them to human review only. They are excluded from both automatic transient retry and coding-agent repair. This narrows the automation action surface and prevents test-owned deliberate failures from authorizing a code-writing agent. This change does not change the separate trust boundary: workflow_run executes trusted default-branch debugger code, not the failing branch's code.


## Scientific assurance trust boundaries — 2026-12-11

The new manifest serializer strips credential-like metadata keys (API keys, tokens, passwords, secrets, authorization and credential fields) before hashing/export. It does not accept secrets as a feature input. Source hashes and exact quotations are used for integrity, not to establish truth. Uploaded papers remain untrusted data; model output is untrusted until deterministic schema/provenance checks pass.

The causal policy never emits a scientific verdict; its strongest positive state is eligibility for human scientific review. Abstract-only scope remains explicit. Benchmark evaluation requires `adjudication_status=adjudicated`, and synthetic fixture labels must remain tagged as synthetic. DOI split validation prevents canonical DOI duplication across held-out splits.


## Assurance policy refinement — 2026-12-11

The PDF UI's strongest positive policy state is eligibility for human scientific review; it is not a causal truth verdict. The system distinguishes a complete text extraction from a human's review of full-text methods/limitations. Scientific test status is withheld unless the DOI split manifest is valid, every case belongs to the frozen test split, all cases are real-adjudicated and reviewer count is at least two.


## Final assurance hardening — 2026-12-11

Claim provenance validation now requires a 64-character hexadecimal SHA-256 on both claim and source and rejects mismatches; optional character offsets are checked against the exact quotation. Batch assurance treats malformed claims as invalid provenance. A model Gatekeeper status without all required boolean flags is treated as pending and cannot be eligible. Full-text availability is reported separately from human full-text/limitations review.


## Reviewer and DOI trust boundary — 2026-12-11

The benchmark evaluator rejects malformed DOI split manifests and requires every case to map to the frozen test split. Reviewer IDs alone do not establish expert status; eligibility also requires explicit qualification, independence and conflict-of-interest disclosure attestations. Third-reviewer decisions must be from a distinct attested reviewer. The application records user-supplied attestations but does not authenticate identities or independently verify credentials.


## Final benchmark trust boundary — 2026-12-11

The scientific evaluator no longer relies on user-supplied evidence-valid booleans. It checks each case's evidence ID, exact quotation, source hash and page against source passage records. Scientific acceptance requires complete DOI-held-out, adjudication, reviewer-attestation, agreement and calibration gates. Reviewer attestations are declarations and do not authenticate the identity or qualifications of reviewers.


## Source attribution hardening — 2026-12-11

The real-paper benchmark path checks source DOI equality against the case DOI before source-grounding acceptance. This prevents evidence from a different paper from being substituted while retaining a valid-looking quote/hash. PDF claims without DOI remain tied to the uploaded document hash.


## Test harness integrity note — 2026-12-11

The Python 3.11/3.12 collection failure was caused by a test importing a non-existent function name. The production module exports `verify_reproducibility_manifest`; the test now imports that exact function. No retry was made on the deterministic failure; the branch was corrected and a fresh run triggered. Prior-head test results must not be used for the repaired SHA.


## Gatekeeper policy guardrail confirmation — 2026-12-11

The observed Python 3.13 failures confirm the intended guardrail: a Gatekeeper status without all three explicit boolean flags is pending, not eligible. The tests were corrected to represent complete hedged/negated assessments. Production fail-closed policy was not weakened. Benchmark examples now show the required DOI-to-source evidence relationship.


## 2026-12-11 — Orchestration-only QA target scope (PR #46 incident)

- Exact target: `repair/formidable-ci-classifier-and-responder-2026-12-11` @ `a8a202c88f5773d5a503af8b79d8f800854a9473`; push run [48698396211](https://github.com/Gagan71-71/Project/actions/runs/48698396211), attempt 1, conclusion `failure`.
- This target is an orchestration-only branch based on `main`, not the Formidable application source. The debugger classifier unit-test job passed. App-specific gates failed before tests because setup-python pip caching found neither `requirements.txt` nor `pyproject.toml`; the dependency audit rejected absent requirements input; package build reported no `pyproject.toml` or `setup.py`. No application tests ran on this SHA. These failures are a deterministic validation-scope mismatch, not an application regression; no retry was made.
- Isolated workflow-scope repair: PR #52, branch `repair/qa-workflow-app-scope-2026-12-11`, initial commit `6db4999ba5f90854e4011724916b57e0d9aee051`. It detects application project files on the exact resolved SHA, skips only application-specific gates for orchestration-only targets, and keeps debugger classifier tests plus `.github/ci` compilation required. The new exact-head run [48721411586](https://github.com/Gagan71-71/Project/actions/runs/48721411586) was pending when recorded; no result is claimed until inspected.
- PR #46 remains open. No merge, deployment, or PR closure was performed.


## 2026-12-11 — DOI-bound PDF provenance hardening (isolated repair branch)

- Code now requires a valid DOI on both the uploaded-PDF claim and its source evidence record, with canonical identity equality. Missing, malformed or mismatched DOI metadata abstains.
- For page-grounded PDF claims, eligibility now requires matching positive page number, non-unknown section identity, and exact character start/end offsets whose source slice equals the exact quote. Missing or inconsistent locators abstain.
- The uploaded-PDF UI collects the DOI as uploader-supplied metadata and binds it to claim/evidence records. This is not external DOI verification; independent reviewers must confirm that the DOI identifies the uploaded document. Reviewer attestations remain declarations, not external credential checks.
- Abstract-only scope remains distinct: it requires DOI/source identity, exact quote and source hash, but does not claim PDF page/offset or full-text review.
- Regression coverage added for missing/malformed DOI, DOI mismatch, missing/unknown/mismatched section, missing page/offsets and incorrect quote spans. Synthetic tests are software evidence only.
- Branch: `repair/causal-provenance-doi-locator-2026-12-11`. Commits: `9c93cf430f2cd3cc991cca20f44a3cf26033f4d1` (policy), `fb0d73fec762424c0f86c3263375d49ea35ffb0d` (tests), `b948ea3fa11403809c66d762750f32c7b6209249` (uploaded-PDF DOI binding). Exact-head CI is pending; no pass is claimed.


## 2026-12-11 — Evidence Integrity research and first implementation slice

- Audited the uploaded Evidence Integrity pipeline, both code versions, 100-row synthetic benchmark, paywall queue and report. The proposed universal score is rejected: the CSV target is constructed from substantially the same inputs/formula, producing Spearman 0.9964378851 with the score; this is circular synthetic agreement, not expert scientific validity.
- H-index and FWCI are bibliometric context only; sample size is contextual and design-dependent; a single p-value near .05 is not a p-hacking diagnosis. No universal evidence weight is emitted.
- Added a deterministic multidimensional profile with design-specific appraisal-framework recommendations, total/analysed/effective sample-size context, effect/CI validation, source-backed post-publication status, and domain-level reviewer risk-of-bias fields. Added a corpus size-distribution diagnostic that never reweights studies.
- Added Scientific Assurance UI access to the profile. Added 12 tests including 100 adversarial synthetic records. Local isolated run: 12 passed. Synthetic results are software evidence only, not scientific acceptance.
- Rejected the uploaded v2 behaviour that forwards Elsevier/Wiley TDM tokens to Crossref/OpenAlex. Publisher credentials must be isolated to their authorized endpoints. Paywall sample rows contain synthetic metadata and must not be represented as real contact/license information.
- Open research gaps: expert-labelled appraisal benchmark; framework-specific signalling questions; verified retraction feed; safe provider-specific metadata client; multi-hop primary-source attribution; semantic synthesis benchmark; PDF table/chart end-to-end extraction benchmark; frozen search snapshots; reviewer calibration.
- Branch: `research/evidence-integrity-appraisal-v1-2026-12-11`; exact-head CI and full integration validation remain pending. No merge/deployment or scientific accuracy claim.


## 2026-12-11 — Evidence Integrity validation refinement

- Expanded profile validation to separate event and cluster counts, avoid arbitrary 50% attrition thresholding, recommend ROBINS-E for relevant exposure studies, and require DOI-matched source identity plus timestamp for retraction source attestation.
- A retraction source record is explicitly an input attestation, not independent verification. The profile does not automatically exclude papers; it surfaces a candidate block for human confirmation.
- Updated adversarial regression suite: 15 tests pass locally, including 100 synthetic records. Synthetic tests remain software evidence only. Exact-head GitHub QA is pending; no pass is claimed.


## 2026-12-11 — Evidence Integrity test-fixture incident

- PR #57 combined exact head 49444d9bf844a625667dcadc3d31a845d0c2440a, pull_request run 48730690537: static/security job failed at Compile all Python sources. Python reported a literal backslash-n in tests/test_evidence_integrity_profile.py line 11 (fixture string), a test-file syntax defect; debugger classifier job passed. No product-code defect was established by this run.
- Fixed the fixture newline in isolated branch commit 7a0ced3051206d4543d054a54dd16b5367f3affb. Earlier head's failure is not retried or counted as a pass. Fresh exact-head validation is required; no pass is claimed.


## 2026-12-11 — Appraisal and bibliometric interpretation refinement

- Clarified framework distinctions: result-specific RoB 2 (with cluster variant), ROBINS-I for non-randomized interventions, ROBINS-E for non-randomized exposures, QUADAS-2, PROBAST; AMSTAR 2 and ROBIS are complementary, not interchangeable.
- FWCI is normalized citation attention, not internal validity, and is cautioned for individual papers/small sets; H-index remains author-career context only.
- Local isolated regression suite now has 16 passing tests, including 100 adversarial synthetic records. This is software evidence only; exact-head full QA remains required.


## 2026-12-11 — Held-out benchmark fixture regression

- Exact head 9782835bfd90292b82004289273bb0cdfb5d50a4, push run 48731081746, Python 3.13 full regression: 897 passed, 28 skipped, 1 failed. Failure: test_heldout_benchmark_requires_all_real_cases_in_frozen_test_dois asserted grounding_complete, but its synthetic claim fixtures omitted section and exact character offsets now required by the strict PDF provenance validator.
- The production validator's fail-closed requirement is correct; no production policy was weakened. Fixed both synthetic claim fixtures with matching section and exact quote offsets in commit 795c44576b60e08b207d7afc4d0e19a43e2c29b9.
- On that exact head, static/security, app integration (43 tests), focused causal/Gatekeeper (91 tests), debugger classifier and package/wheel jobs passed; Python 3.11/3.12 and Chromium were still running at inspection. Artifacts and SHA-256 digests were inspected. Fresh CI on the corrected head is required; no full-matrix pass is claimed.


## 2026-12-11 — Question-specific appraisal routing correction

- Review of ROBINS-E official scope found the initial mapping too broad. It is now recommended only for follow-up cohort studies with question_type=exposure_effect; cohort intervention_effect selects ROBINS-I; absent/other question types abstain from automatic selection. Case-control studies require manual tool selection; ROBINS-E is not automatically assigned.
- This is framework recommendation routing only, not a completed risk-of-bias appraisal. Local isolated suite: 18 passing tests, including 100 synthetic adversarial records. Exact-head CI is pending; no pass claimed.

## 2026-12-11 — Evidence-chain exact-head CI triage

- Exact head `363f94e880eea53e806488c1a9e1b390d87b3c20` failed push run [48735596549](https://github.com/Gagan71-71/Project/actions/runs/48735596549) and pull-request run [48735602934](https://github.com/Gagan71-71/Project/actions/runs/48735602934). Both events independently exercised this source SHA; Python 3.11, 3.12 and 3.13 each reported 6 failed tests, 918 passed, 28 skipped and 33 subtests passed. AppTest, focused causal/Gatekeeper, Chromium E2E, static/security, package/wheel and debugger jobs passed.
- Failure triage found deterministic test-fixture/expectation drift: the second attribution-hop fixture declared `supports` while the path declared `contextualizes`; four single-source semantic mismatch assertions expected the older reason string; the missing-field assertion expected the older unannotated reason rather than the current incomplete-source reason.
- Correct the fixture and align assertions with the validator's fail-closed reason contract. Do not retry these deterministic failures. Focused evidence-chain tests and the complete exact-head matrix must pass before software acceptance.
- Synthetic adversarial records remain software evidence only; they do not provide expert-adjudicated DOI-held-out scientific validation, reviewer credential verification or full-text extraction accuracy evidence.

## 2026-12-12 — scientific dataset and benchmark security controls

- Reviewer packets exclude model predictions, model confidence and system identity to reduce evaluation leakage.
- Split manifests bind canonical DOI assignments, exact case IDs and evidence-source SHA-256; post-freeze changes are rejected.
- Exact quote, DOI, source hash, page, section and offsets are validated before packet export.
- Reviewer identifiers should be pseudonymous; contact details, credentials and confidential PDFs must remain in access-controlled storage, not the public repository.
- Qualification, independence and COI fields are attestations only; the research owner must verify them independently.
- Benchmark egress now uses a tag-scoped ephemeral Tailscale OAuth identity and authenticated provider preflight in PR #85; secrets remain repository-managed and are not committed.
- Model configuration and prompt contents are hashed, not copied into the public evaluation output; secrets must not be placed in those files. Reproducibility metadata stores only identifiers, hashes and non-secret run parameters.


## 2026-12-13 — PR #13 / #16 consolidation: provider header boundary and durable restore journal

- **Provider header boundary (from PR #13).** `providers._request` now accepts only one optional caller header, a non-empty, ≤4096-byte, printable-ASCII `x-api-key` (case-insensitive name; duplicate spellings rejected), and the fixed `User-Agent` cannot be overridden. `Host`, `Authorization`, `Cookie`, `Proxy-Authorization`, CR/LF-bearing or whitespace values and non-mapping inputs are refused before cache lookup, proxy lookup, DNS validation or session creation. Refusal messages never echo header values.
- **Exact-origin credential binding (from PR #13).** The `x-api-key` credential is accepted only when the canonicalized request host is `api.semanticscholar.org`; sending it to any other allowlisted provider fails before cache or network and records a redacted telemetry event. All existing controls (fixed-host allowlist, raw/prepared authority comparison, managed egress proxy, DNS public-address check, redirect blocking, Semantic Scholar pacing/backoff, cache filesystem and payload hardening, diagnostics redaction) are unchanged.
- **Durable restore journal (from PR #13, reworked).** The schema-1 marker that only made interrupted restores fail closed is replaced by a schema-2 journal that records each staging/backup name and inode identity before the corresponding mutation and a `commit` record after every member is placed. The next store open, backup or restore rolls an uncommitted journal back to the original files, or finishes cleanup of a committed one, acting only on inodes whose identity matches the journal. Differences from the PR: the journal is an append-only JSON-lines file (the PR rewrote the whole document per step, making a 5,000-member restore ~60 s instead of ~4 s); `WorkspaceStore()` never raises on an unrecoverable journal (app/API servers build the store at import time) but records `restore_recovery_error` and keeps backup/restore fail-closed; recovery at open uses a non-blocking lock so a live restore in another process is never "recovered" underneath it; `research_maps` is a valid journal root. Legacy schema-1 markers cannot be reconstructed safely and still require manual recovery. Empty directories created before a crash are left in place. Crash-injection tests kill the restore (and, separately, the recovery) at every mutating step and require a complete old-or-new state with no transaction leftovers. Real power-loss semantics of specific filesystems remain unverified.

## 2026-12-16 — Tester access controls (invitation mode)

- New `src/sycophancy_search/access_control/` package. It adds invitation-only accounts (hashed, single-use, expiring invite codes), scrypt passphrases with lockout, and hashed sessions with absolute and idle expiry and revocation. It also adds deny-by-default roles (tester, researcher, operator, administrator) for API routes and app pages, workspace isolation (cross-workspace ids return 404 and are audited), response scrubbing of configured secret values, per-user rate limits, quotas, upload limits and a concurrency budget, a hash-chained audit log, and per-workspace export, deletion and retention.
- All of it is active only when `FORMIDABLE_ACCESS_DIR` is set. Local single-user mode is unchanged, except that API and MCP responses are now scrubbed of configured secret values.
- Details, residual risks and the items that still need a human (hosting, which is not authorised; MFA choice; tester confidentiality terms; external exposure scan after any deployment) are in `docs/TESTER_ACCESS_AND_SECURITY.md`. This is not a production security sign-off.
