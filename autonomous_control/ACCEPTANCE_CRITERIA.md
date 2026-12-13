# M0/M1 Acceptance Criteria

This file is normative for the initial control-plane milestones. A green model response is never a substitute for deterministic evidence.

## M0 — baseline and infrastructure inventory

- [x] Application baseline is pinned to exact PR #86 head SHA `cde7516d87973c1d62e4ff37453803484a3bc0c3`.
- [x] PR #86 draft state, base branch and divergence from `main` are recorded.
- [x] Exact-head CI evidence is linked and its scope/limitations are stated.
- [ ] Mac/Ollama host inventory is recorded without secrets.
- [ ] Tailscale identity/ACL and Squid egress controls are verified with negative tests.
- [ ] Self-hosted runner trust boundary is documented and tested.
- [ ] GitHub branch rules, required checks and Actions quotas are reviewed by an authorized owner.
- [ ] Baseline test/benchmark inventory is pinned to the selected SHA.

## M1 — dry-run event control plane

- [ ] A completed eligible workflow run produces one normalized event.
- [x] Event schema validation rejects malformed, oversized or missing-identity events (unit and Python 3.11/3.12/3.13 CI).
- [x] Duplicate `workflow_run` delivery is idempotent by run ID and attempt (immutable GitHub contents ledger unit tests). Runtime webhook replay remains pending.
- [ ] Exact source SHA is retained; controller never substitutes default-branch HEAD.
- [x] Controller validates repository, workflow path/name allowlist, fork origin and conclusion. Branch policy enforcement and runtime replay remain pending.
- [ ] Logs/artifacts are treated as untrusted data; no artifact scripts are executed.
- [ ] Secret redaction occurs before model analysis and is tested.
- [ ] Prompt-injection content in logs, PDFs, fixtures and provider output is treated as data.
- [ ] Infrastructure, permission, dependency, test and product failures are separated.
- [ ] Ollama output conforms to a strict versioned schema and cites evidence identifiers.
- [ ] Event ledger survives live duplicate delivery, worker restart and replay (unit idempotency tests pass; live workflow_run activation waits for main).
- [ ] Concurrency/lease logic prevents overlapping repair loops for one branch/fingerprint.
- [ ] Dry-run mode cannot write source files, create commits, open PRs or deploy.
- [ ] Retry, runtime, payload, model-request and changed-file budgets are enforced.
- [ ] Loop terminates on repeated fingerprint, ambiguity, missing evidence or budget exhaustion.
- [ ] Tests cover forged events, wrong repository/SHA, replay, partial artifacts, worker offline, redaction, DNS/network denial and recovery.
- [ ] No merge, deploy, release publication, branch-protection edit or secret mutation occurs.

## M1.2 — Mac worker and model gateway

- [ ] Ollama binds only to a deliberately selected local interface; Mac inventory has not yet been run.
- [ ] Gateway requires authentication and enforces a model allowlist.
- [ ] Gateway limits request size, concurrency, runtime and output tokens.
- [ ] Model name/digest, prompt version and evidence digest are recorded.
- [ ] Untrusted code cannot access host credentials or unrestricted tailnet resources.
- [ ] Sandboxed code execution has no general network; Ollama access is only through a proven narrow route.
- [ ] Worker offline behavior is safe and leaves durable queued work.

## Release gate

M1 is not complete until all required criteria are tested on the exact candidate commit, test evidence is retained, and a human reviews the security model. Runtime repair remains disabled until the dry-run control plane is accepted.


## Per-release hotfix integration gate

- [ ] A unique `hotfix/<release-id>` branch is created from the exact current protected `main` SHA.
- [ ] A release manifest lists every approved feature, PR, source branch, exact latest eligible SHA, dependencies and exclusions.
- [ ] All approved release features are integrated into the hotfix branch in dependency order.
- [ ] Integration provenance and conflict resolutions are recorded.
- [ ] Candidate tree and commit SHA are frozen before release validation.
- [ ] Full regression, build/package, security, application, browser, evidence-integrity and required scientific/real-corpus gates pass on the frozen candidate.
- [ ] Any code change after freeze creates a new candidate SHA and restarts required validation.
- [ ] A passing candidate receives a reviewed reconciliation PR to `main`.
- [ ] Final diff, merge-base, current `main` tip, required checks and human approval are verified.
- [ ] No direct feature-to-`main` merge bypasses the release hotfix branch.
- [ ] Release manifest, integration log, candidate evidence and reconciliation record are retained.
- [ ] Autonomous agent has no authority to merge to protected `main` or deploy.


## Verified integration evidence (2026-12-13)

- [x] PR #11 consolidated application foundation integrated through hotfix PR #94.
- [x] PR #86 selected application baseline integrated through hotfix PR #97.
- [x] PR #92 control-plane implementation passed hosted integration gate run [#49080000845](https://github.com/Gagan71-71/Project/actions/runs/49080000845): Python 3.11/3.12/3.13, Chromium E2E, dependency security and benchmark fixture security.
- [x] Event normalizer, schema and idempotent ledger tests passed in [#49079751239](https://github.com/Gagan71-71/Project/actions/runs/49079751239).
- [x] Tailscale/Squid smoke on PR #85 branch passed 31 checks; 3 checks were not tested. Real-corpus benchmark later failed on Mac peer reachability and emitted a missing Semantic Scholar key error annotation.
- [ ] PR #98 final manifest update and integration merge.
- [ ] PR #85 egress/real-corpus candidate integration and full benchmark.
- [ ] Ollama gateway and end-to-end cloud-to-Mac triage.
- [ ] Independent scientific adjudication.
- [ ] Branch protection and final reconciliation review.


## M1.3 — authenticated Ollama gateway implementation

- [x] Gateway service binds only to 127.0.0.1:11435; raw Ollama remains at 127.0.0.1:11434.
- [x] Bearer authentication, bounded request size/evidence, serialized inference and strict response validation are implemented.
- [x] Common credentials are redacted before evidence is sent to the model.
- [x] The gateway returns suggestions only and cannot execute commands, edit files, merge or deploy.
- [x] Unit tests passed on Python 3.11, 3.12 and 3.13; shell scripts are syntax-checked in CI.
- [ ] Run the Mac host inventory and select an installed model.
- [ ] Install and verify the per-user LaunchAgent.
- [ ] Configure Tailscale Serve and a dedicated least-privilege autonomy tag/ACL.
- [ ] Verify authenticated health and triage calls from an ephemeral hosted runner.
- [ ] Connect the default-branch failure responder to the gateway behind a disabled-by-default feature flag.
