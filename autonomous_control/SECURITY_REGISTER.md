# M0/M1 Security Register

| ID | Risk | Required control | Verification | Status |
|---|---|---|---|---|
| SEC-01 | Untrusted workflow logs/artifacts contain prompt injection | Treat all run output as untrusted data; never execute artifact content; bounded extraction and quoting | Malicious fixture replay | Open |
| SEC-02 | Duplicate workflow events launch duplicate repair loops | Idempotency key = repository + workflow run ID + run attempt; immutable GitHub ledger | Unit idempotency/conflict tests pass; live webhook replay pending | Partially mitigated |
| SEC-03 | Concurrent repairs race on the same branch/worktree | Per-branch/failure-fingerprint lease and one active worker | Concurrency stress test | Open |
| SEC-04 | Ollama endpoint is exposed without authentication | Keep Ollama loopback-only; authenticated narrow gateway; no public listener | Gateway code binds 127.0.0.1:11435 and passes unit CI; Mac install/Tailscale exposure not yet verified | Partially mitigated |
| SEC-05 | Sandboxed code reaches host or arbitrary network | Disposable VM/container; deny-by-default egress; only explicit model gateway path | Network namespace/firewall negative tests | Open |
| SEC-06 | Squid becomes an SSRF or open-proxy path | Domain allowlist; reject private/loopback/link-local/metadata IPs; DNS rebinding checks; no proxy self-route | PR85 smoke: 31 PASS, 3 NOT_TESTED; public exposure not tested; real-corpus Mac ping failed | Partially mitigated |
| SEC-07 | Self-hosted runner executes hostile PR code with persistent credentials | Hosted runners for candidate builds; isolate any Mac runner from untrusted PRs | Hotfix gate uses hosted Ubuntu; legacy self-hosted workflows still require audit | Partially mitigated |
| SEC-08 | GitHub token has excessive permissions | Job-scoped minimum permissions; short-lived token; separate read and write jobs | Event-ledger job uses contents:write only; repository-wide workflow audit pending | Partially mitigated |
| SEC-09 | Secrets leak into events/model prompts/logs | Allowlisted event fields, redaction, no environment dumps, audit without secret values | Canary-secret regression test | Open |
| SEC-10 | Model produces fabricated diagnosis or unsafe patch | Strict schema, citations to log/test IDs, deterministic reproduction, independent test gate | Historical replay and fault injection | Open |
| SEC-11 | Infinite retry or runaway compute | Two repair attempts per fingerprint; wall-clock/model/CI budgets; stop on repeated fingerprint | Loop termination tests | Open |
| SEC-12 | Paid API usage occurs contrary to $0 budget | Paid Codex and hosted inference disabled; local Ollama only unless separately approved | Workflow/config scan and usage ledger | Open |
| SEC-13 | Claude subscription mistaken for free API entitlement | Keep Claude QA disabled until programmatic auth and terms are verified | Provider documentation/account review | Open |
| SEC-14 | Main and application branch histories are blindly reconciled | Separate control-plane and application branches; explicit merge-base/diff review | Branch reconciliation review | Open |
| SEC-15 | Agent self-approves, merges or deploys | No merge/deploy permissions in agent jobs; human approval gates | Workflow permission review | Open |

**Rule:** no risk is considered mitigated merely because it is mentioned in a prompt or design document. Each mitigation needs an executable verification artifact.


## Current verified status (2026-12-13)

- Event normalizer, strict schema and immutable ledger have passing unit/CI tests. The default-branch consumer is not active until reconciled to main.
- Tailscale OIDC and Squid ACL smoke passed on the PR #85 source branch; a later real-corpus run failed because the Mac peer did not respond to ping. OIDC preflight itself passed.
- The authenticated Ollama gateway code and LaunchAgent installer are implemented and unit-tested in the ratification candidate, but the Mac service is not installed and Tailscale Serve/ACL are not verified. Do not enable model-assisted triage or repair yet.
- Main was reported unprotected by the branch listing; branch-protection API access returned 403. Main reconciliation remains blocked.

- Gateway boundary: only bounded, redacted evidence is accepted; local Ollama is called over loopback with proxy inheritance disabled; response JSON is validated; no command execution or source write path exists.
