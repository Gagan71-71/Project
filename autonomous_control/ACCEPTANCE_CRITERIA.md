# M0/M1 Acceptance Criteria

This file is normative for the initial control-plane milestones. A green model response is never a substitute for deterministic evidence.

**Baseline:** `main` at `eb5927a49ca7d374876be23de5c4f826915bbad2`. A box is ticked only for evidence on
`main`. Work that exists only in an open pull request is listed under "Open pull request evidence" and
stays unticked. Overall item status lives in `docs/engineering_inventory.json`.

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
- [ ] Event schema validation rejects malformed, oversized or missing-identity events.
- [ ] Duplicate `workflow_run` delivery is idempotent by run ID and attempt.
- [ ] Exact source SHA is retained; controller never substitutes default-branch HEAD.
- [ ] Controller validates repository, workflow allowlist, branch policy and conclusion.
- [ ] Logs/artifacts are treated as untrusted data; no artifact scripts are executed.
- [ ] Secret redaction occurs before model analysis and is tested.
- [ ] Prompt-injection content in logs, PDFs, fixtures and provider output is treated as data.
- [ ] Infrastructure, permission, dependency, test and product failures are separated.
- [ ] Ollama output conforms to a strict versioned schema and cites evidence identifiers.
- [ ] Event ledger survives duplicate delivery, worker restart and replay.
- [ ] Concurrency/lease logic prevents overlapping repair loops for one branch/fingerprint.
- [ ] Dry-run mode cannot write source files, create commits, open PRs or deploy.
- [ ] Retry, runtime, payload, model-request and changed-file budgets are enforced.
- [ ] Loop terminates on repeated fingerprint, ambiguity, missing evidence or budget exhaustion.
- [ ] Tests cover forged events, wrong repository/SHA, replay, partial artifacts, worker offline, redaction, DNS/network denial and recovery.
- [ ] No merge, deploy, release publication, branch-protection edit or secret mutation occurs.

## M1.2 — Mac worker and model gateway

- [ ] Ollama binds only to a deliberately selected local interface.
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

## Open pull request evidence (not on `main`, boxes stay unticked)

PR #186 (`feature/autonomy-gap-closure`) implements, with offline tests only:

- [ ] Event ledger: content hash, replay protection per consumer, restart verification (`event_ledger.py`).
- [ ] Separate triage and RCA contracts with evidence-backed claims (`rca_contract.py`).
- [ ] Review order Claude, then Ollama, then `review_unavailable`, which never counts as a pass (`review_judge.py`).
- [ ] Queue priority, dependencies, branch isolation, timeout, checkpoint/resume, hash-chained execution ledger (`cloud_supervisor.py`).
- [ ] Durable notification outbox limited to PR ready, human intervention and terminal failure (`notification_outbox.py`).
- [ ] Simulation-only repair controller with the existing limits and six rollback paths (`repair_controller.py`).

None of these is called by a workflow yet, and live repair stays disabled until live acceptance and
explicit authorisation.

