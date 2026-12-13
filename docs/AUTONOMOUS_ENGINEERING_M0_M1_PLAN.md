# Autonomous Engineering System — M0/M1 Plan

**Status:** Planning baseline committed for review; no runtime orchestration implemented by this document.  
**Prepared:** 2026-12-12 (America/Phoenix)  
**Repository:** `Gagan71-71/Project`  
**Selected application baseline:** `cde7516d87973c1d62e4ff37453803484a3bc0c3`  
**Planning branch:** `engineering/autonomy-control-plane-m0-m1-2026-12-12`

## 1. Confirmed operating decisions

- Cloud-first, event-driven orchestration using GitHub Actions.
- Ollama runs on the user's Mac, which is also the Tailscale/Squid network host.
- No additional paid API expenditure is authorized.
- Claude QA is risk-triggered, not run on every task.
- Autonomy is milestone-based: complete and commit a milestone, then continue within the approved scope.
- Do not merge, deploy, publish releases, alter production infrastructure, or change branch protections as part of this phase.
- Keep human approval for production actions, protected-branch merges, security/identity changes, high-cost work, irreversible actions, and scientific acceptance.
- Do not send unsolicited routine progress messages; preserve durable state and surface blockers or material exceptions.

## 2. M0 — authoritative baseline and repository alignment

### 2.1 Selected baseline

The selected baseline is the exact head commit of PR #86:

- PR: https://github.com/Gagan71-71/Project/pull/86
- Head branch: `research/scientific-adjudication-dataset-kit-2026-12-12`
- Head SHA: `cde7516d87973c1d62e4ff37453803484a3bc0c3`
- Parent SHA: `9efe04d28ee0c6f4373b7b88c2e48db8102e31e4`
- Commit signature: GitHub reports the commit as verified.
- Exact-head QA run: https://github.com/Gagan71-71/Project/actions/runs/49040243085
- The exact-head QA run reports 11/11 jobs successful, including Python 3.11/3.12/3.13 regression, focused causal/Gatekeeper tests, Streamlit AppTest, Chromium E2E, package/wheel validation, static/dependency/security checks, debugger classifier tests, and QA summary.
- A separate synthetic benchmark check associated with the revision also reports success: https://github.com/Gagan71-71/Project/actions/runs/49040243071

These checks establish the recorded CI result for this revision. They do not establish external scientific adjudication, production egress enforcement, macOS/Windows/Firefox coverage, production deployment readiness, or live provider/model validation.

### 2.2 Critical branch relationship

PR #86 is **open and draft**, and its base is `feature/evidence-integrity-appraisal-v1-2026-12-11`, not `main`. Its head is the selected commit above.

The GitHub comparison of `main...cde7516...` reports a divergent history (818 commits ahead and 28 behind at audit time). Therefore:

1. Treat the selected SHA as an immutable application baseline, not as proof that PR #86 is ready to merge.
2. Do not retarget PR #86, merge it, rebase it, or rewrite either branch in this phase.
3. Keep control-plane planning and implementation work on a separate branch.
4. Before any integration to `main`, produce an explicit branch reconciliation plan and review the actual diffs and required checks. Do not attempt a blind merge of the full application history.

#

## 2.6 Mandatory release integration and reconciliation policy

**This release gate takes precedence over any direct feature-to-`main` integration.** Every release gets its own dedicated hotfix/integration branch. The branch is the release's integration candidate, not a shortcut around QA.

### Branch lifecycle

1. **Create a release hotfix branch** from the current protected `main` tip, using `hotfix/<release-id>` (for example, `hotfix/2026.12.1`). Record the exact starting SHA and release manifest. Do not reuse a prior release's branch.
2. **Build the feature manifest.** Enumerate every feature intended for that release, its PR, source branch, exact latest commit SHA, dependency order, owner, and acceptance tests. "Latest" means the latest reviewed/eligible commit at the release freeze, not an unreviewed moving branch tip.
3. **Integrate all approved features into the hotfix branch.** Merge feature branches in dependency order, preserving provenance and resolving conflicts explicitly. Include the latest eligible versions of all features in the release scope, not merely the features that happen to have been merged to `main`. Do not include abandoned, draft, experimental, or blocked work unless explicitly promoted into the release manifest.
4. **Freeze the candidate.** Record the final integrated tree SHA and manifest. No silent source changes after the freeze; any change invalidates the prior release validation and restarts the required gates.
5. **Run the complete release gate on the hotfix branch.** This includes full regression across supported Python versions, package/build/install checks, static analysis and dependency/security scans, application integration, Chromium E2E (plus other supported browser/platform gates), evidence/provenance integrity, causal/scientific acceptance tests, and required real-corpus/provider/network checks. Separate software correctness from scientific validity. Missing required evidence is a blocked gate, not a pass.
6. **Repair only on the same release hotfix branch or a clearly linked repair branch.** Every repair must be traceable to a failure, include a regression test where appropriate, and rerun affected tests plus the full release gate. The release candidate SHA changes whenever code changes.
7. **Reconcile with `main` only after the frozen candidate passes.** Open a dedicated PR from `hotfix/<release-id>` to `main`, review the complete diff and commit graph, ensure the base `main` has not moved unexpectedly, and rerun required checks against the exact merge candidate. Merge only after required human approval and branch protections pass. If `main` moved or conflicts arise, update/reconcile the hotfix branch and rerun affected and full required gates; never force-push or blindly overwrite `main`.
8. **Tag and close the release** only after the approved reconciliation merge. Preserve the release manifest, exact SHAs, test run IDs, benchmark evidence, approvals, and reconciliation record.

### Release manifest (required per release)

Store under `releases/<release-id>/`:

- `RELEASE_MANIFEST.json`: release ID, creation time, base `main` SHA, included feature PRs/branches/SHAs, dependency order, exclusions and reasons, owner/approvals.
- `INTEGRATION_LOG.md`: each merge/cherry-pick, source SHA, resulting SHA, conflict resolutions and provenance.
- `RELEASE_CANDIDATE.json`: frozen candidate SHA/tree, test matrix, workflow run IDs, pass/fail/blocked status.
- `RECONCILIATION_RECORD.md`: main SHA before/after, final diff, merge commit, required approvals, tag and release result.

### Hard rules

- No feature is considered part of a release until it appears in the manifest and its exact SHA is integrated.
- No release passes on a subset of the required feature set or on a stale feature version.
- No failed, skipped-required, inconclusive, or unrun mandatory gate is interpreted as success.
- No direct feature-branch merge to `main` bypasses the release hotfix branch.
- A passing hotfix branch is necessary but not sufficient for reconciliation: the final diff, merge-base, branch protection and human approval must also be valid.
- Do not reconcile this selected PR #86 baseline with `main` blindly. First resolve the current divergent branch graph through a release manifest and explicit integration sequence.
- No merge/deploy authority is granted to the autonomous agent by this policy. The agent can prepare branches, manifests, test evidence and PRs; protected-branch reconciliation remains human-approved.

### Release state machine

`planned → hotfix_branch_created → manifest_frozen → features_integrated → candidate_frozen → release_validation_running → release_validation_passed → reconciliation_review → main_reconciled → tagged`

Failure/stop states: `integration_conflict`, `validation_failed`, `required_evidence_missing`, `main_moved`, `human_review_required`, `release_abandoned`.

No transition to `main_reconciled` is permitted unless the frozen candidate is green and the reconciliation PR is approved.

## 2.3 Existing components found on the selected baseline

- GitHub Actions workflows include Causal Engine Autonomous QA, Research Workspace CI, Security Platform CI, Browser E2E, and a paid Codex workflow.
- `.github/ci/failure_debugger.py` and its tests provide failure classification logic.
- `autonomous_cycle/runner.py` implements a local research-to-release cycle with isolated workspace/container execution and local reporting.
- `local_research_ops/` contains a local daily orchestrator and data-quality sweep.
- `docs/OLLAMA_CONTINUOUS_ENGINEERING_LOOP.md` describes the target loop and explicitly says runtime integration is not implemented.

### 2.4 Gaps verified on the selected baseline

- No Ollama-specific client, model health/identity check, or strict model-output adapter was found in the documented loop.
- No durable workflow-completion event consumer/queue and end-to-end event-to-repair controller is established.
- The selected baseline's `.github/workflows/` tree does not contain a dedicated failure-responder or Claude repair-agent workflow, despite related concepts appearing in other project history/documentation. Do not assume those workflows are present on this exact SHA.
- The local autonomous cycle is not a resident cloud orchestrator and does not continue after the local process exits unless separately scheduled.
- The paid Codex workflow requires `OPENAI_API_KEY` and an explicit enable flag; it is incompatible with the no-additional-API-spend decision and must remain disabled.
- Repository branch-protection configuration and secret values were not verified by the available read path. Their status is **unknown**, not absent.
- The Mac's Ollama model inventory, Tailscale ACLs, Squid policy, runner registration, firewall rules, and local sandbox configuration have not yet been inspected.

### 2.5 M0 exit criteria

M0 is complete only when the following evidence is recorded:

- [x] Exact application baseline pinned to the PR #86 head SHA.
- [x] PR base/head relationship and divergence from `main` documented.
- [x] Exact-head CI evidence recorded.
- [ ] Local Mac inventory captured (hardware/OS, Ollama version, installed model names and digests, available disk/RAM).
- [ ] Tailscale status and ACL/device identity verified without exposing auth keys.
- [ ] Squid proxy configuration reviewed for allowlist, private-address blocking, DNS rebinding protections, no direct-network fallback, and loop prevention.
- [ ] Self-hosted runner inventory and trust boundaries verified.
- [ ] GitHub Actions permissions, branch rules and required checks reviewed by an authorized repository administrator.
- [ ] Existing workflow triggers and artifact retention mapped on the actual default branch and selected application baseline.
- [ ] A baseline test/benchmark inventory and known open blockers captured.

## 3. M1 — cloud event-driven control plane

### 3.1 Design objective

Build a durable, auditable controller that reacts to completed CI evidence, classifies failures, dispatches local Ollama analysis on the Mac, and coordinates bounded repair/validation cycles. GitHub Actions is the cloud scheduler and durable workflow engine; it is not a permanently running LLM session.

### 3.2 Target topology

1. **GitHub control plane (cloud):** a small trusted workflow on the repository default branch receives completion events, validates repository/workflow/branch/SHA identity, records an idempotent event, and schedules eligible work.
2. **Durable ledger and queue:** immutable event records keyed by GitHub workflow run ID plus attempt; explicit state transitions and a concurrency/lease mechanism prevent duplicate or overlapping repairs.
3. **Mac worker:** a dedicated self-hosted macOS runner polls GitHub for authorized jobs. No inbound public listener is required. The worker is not a general-purpose runner for arbitrary untrusted pull-request code.
4. **Ollama service:** stays on the same Mac. A narrow authenticated local gateway mediates model requests, enforces model allowlists, request-size/time limits, and structured output validation. Ollama itself must not be exposed unauthenticated to the LAN, tailnet, or public internet.
5. **Isolated execution boundary:** code execution occurs in a disposable container/VM/worktree with least privilege. The existing no-network sandbox must not be weakened merely to make Ollama reachable. If model access is needed, provide a narrowly scoped authenticated gateway route and prove the network policy at the firewall/container layer.
6. **Tailscale and Squid:** Tailscale provides private connectivity for explicitly authorized remote systems/MCP services. Squid provides allowlisted external research egress. Deny loopback/private/link-local destinations where appropriate, block proxy self-routing, and prohibit direct-network fallback.
7. **Independent QA:** deterministic tests are mandatory. Claude review is invoked only for configured risk classes and only after a compliant, genuinely available no-additional-cost authentication path is verified. Until then, Claude QA remains a documented integration point, not an assumed capability.

### 3.3 Event flow

`workflow_run.completed`  
→ verify event/repository/workflow/branch/SHA  
→ retrieve bounded logs and artifact metadata  
→ redact secrets and untrusted instructions  
→ persist immutable event and evidence digest  
→ deduplicate by run ID/attempt  
→ classify: code defect / test defect / dependency / infrastructure / policy / unknown  
→ route eligible reproducible defects to Mac Ollama triage  
→ validate strict JSON triage schema and evidence references  
→ create isolated repair task  
→ reproduce exact failure  
→ patch and add/adjust regression test  
→ focused tests  
→ full regression/security/browser gates as applicable  
→ commit to a dedicated repair branch and trigger CI  
→ repeat only within bounded retry/time/resource budgets  
→ stop on success, ambiguity, repeated fingerprint, or budget exhaustion.

Successful runs are archived and may feed scheduled gap analysis; success alone must not trigger speculative source edits.

### 3.4 Event record

Each event record must contain, at minimum:

- `schema_version`, `event_id`, `workflow_run_id`, `run_attempt`
- `repository`, `workflow_name`, `workflow_path`, `event_type`
- `head_branch`, `head_sha`, `base_branch`, `pull_request_number` when applicable
- `status`, `conclusion`, `started_at`, `completed_at`
- `jobs`, `test_counts`, `artifact_ids`, `log_references`
- `evidence_digest`, `failure_fingerprint`, `classification`
- `triage_model`, `triage_model_digest`, `prompt_version`
- `repair_attempt`, `repair_branch`, `validation_run_ids`
- `state`, `created_at`, `updated_at`

Never store tokens, secret values, unrestricted environment dumps, raw credentials, or unnecessary personal data in the event record.

### 3.5 State machine

`received → validated → persisted → triage_pending → triaged`

Eligible failure path:
`triaged → reproduction_pending → reproduced → repair_pending → repair_running → validation_pending → validated_green → committed → ci_pending → closed_success`

Stop states:
`ignored_policy`, `duplicate`, `insufficient_evidence`, `not_reproducible`, `human_review_required`, `budget_exhausted`, `repeated_failure`, `infrastructure_blocked`, `security_blocked`.

Every transition must be recorded with actor, timestamp, reason, input evidence digest, and output artifact references.

### 3.6 Reliability and autonomy limits

Initial conservative defaults:

- Maximum two repair attempts per failure fingerprint.
- One active repair cycle per repository/branch/fingerprint.
- Maximum one active task per Mac worker until capacity is measured.
- Explicit per-cycle wall-clock timeout, model request count, context size, changed-file limit, and artifact-size limit.
- Retry transient infrastructure failures at most once before routing to infrastructure triage.
- Do not retry identical patches or identical failure fingerprints.
- Require deterministic reproduction before code edits.
- A model may propose a cause; only tests and human review can establish correctness.
- No automatic merge, deployment, release publication, branch-protection change, secret rotation, or production data mutation.
- Security-sensitive, broad, ambiguous, scientific-label, and schema changes require human review.
- Preserve original failing evidence and never weaken a valid assertion merely to obtain a green run.

### 3.7 Cost policy

- Use local Ollama for routine triage and code-agent reasoning where quality is sufficient.
- Use GitHub Actions only within available included quotas; monitor minutes, storage and runner costs because zero API spend does not guarantee zero infrastructure cost.
- Keep paid Codex disabled.
- Do not call paid model APIs, paid scholarly APIs, or paid hosted inference without a separate explicit approval.
- Claude QA is disabled until an existing subscription's supported programmatic authentication and usage terms are verified. A consumer subscription must not be assumed to provide free API access.
- Record per-run compute time, model, model digest, prompt bytes/tokens where measurable, CI minutes, artifact storage and any external provider usage.

## 4. Implementation sequence

### M0 — inventory and baseline freeze
1. Capture local Mac/Ollama/Tailscale/Squid/runner inventory.
2. Verify GitHub permissions, default-branch workflows, branch rules and Actions quota.
3. Capture current test and benchmark baseline from the exact selected SHA.
4. Create an approved branch reconciliation plan; do not merge PR #86.

### M1.1 — event contract and deterministic controller
1. Add versioned event schema and JSON schema validation.
2. Add event normalizer for supported GitHub workflow completion events.
3. Add immutable event persistence and duplicate-delivery tests.
4. Add concurrency lock/lease and crash-recovery behavior.
5. Add evidence retrieval, redaction and prompt-injection-safe handling.
6. Add failure classification adapter around the existing debugger where appropriate.
7. Add a dry-run controller that records decisions but cannot invoke code repair.
8. Add replay, failure injection, permissions and loop-termination tests.

### M1.2 — Mac worker and local model gateway
1. Inventory the actual Mac; confirm model capacity and Ollama health.
2. Design a least-privilege self-hosted runner group and dedicated service identity.
3. Implement a narrow local Ollama gateway with model allowlist, authentication, strict schemas and audit metadata.
4. Keep untrusted code execution isolated from the host and from unrestricted tailnet access.
5. Verify Tailscale ACLs and Squid egress policy with positive and negative network tests.
6. Add a health check and a safe offline/worker-unavailable state.

### M1.3 — triage-only event loop
1. Connect the cloud dispatcher to the Mac worker.
2. Run against historical CI failure logs and synthetic fault fixtures.
3. Compare automated classifications against known outcomes.
4. Validate idempotency, replay, recovery, redaction and cost ceilings.
5. Keep source modification disabled until triage meets acceptance criteria.

### M1.4 — controlled repair enablement (future milestone)
1. Enable isolated patch proposals for reproducible code/test defects only.
2. Require focused and full regression/security gates.
3. Publish a reviewable repair branch/PR only after gates pass.
4. Trigger CI on the repair branch and close the loop with bounded retries.
5. Preserve no-merge/no-deploy policy.

## 5. Explicitly out of scope for M0/M1

- Merging PR #86 or any other pull request.
- Reconciling or force-updating `main`.
- Deploying the application or publishing a release.
- Enabling paid Codex or paid model/provider APIs.
- Enabling autonomous merge/deploy or modifying branch protection.
- Exposing Ollama directly on a public interface or tailnet.
- Giving an agent unrestricted MCP, filesystem, shell, GitHub administration, or production credentials.
- Claiming scientific validity from software test pass rates or synthetic fixtures.

## 6. Current blockers and unknowns

| Item | Current evidence | Required action |
|---|---|---|
| Branch alignment | PR #86 is draft and targets a feature branch; selected SHA is 818 commits ahead / 28 behind `main` in compare output | Maintain separate baseline and prepare explicit integration plan |
| Mac/Ollama | User confirms same Mac; host state not inspected | Capture versions, models, resources and service binding |
| Tailscale/Squid | Prior CI evidence shows a real-corpus workflow can fail at Tailscale join; configuration values are not inspected | Verify identity, ACLs, proxy URL and enforcement without disclosing secrets |
| Self-hosted runner | Security CI uses macOS ARM64 self-hosted labels | Verify exact runner identity, isolation, access and whether it is the same Mac |
| Event consumer | Architecture documented; no dedicated completion-event consumer in selected baseline workflow tree | Implement on default branch only after safe PR review |
| Claude QA | Not present in selected baseline workflow tree | Verify subscription authentication/terms; keep disabled meanwhile |
| Branch protection | Not readable in current connector path | Owner/admin review required |
| API spend | Paid Codex workflow requires API key and enable flag | Keep disabled; measure Actions and local compute separately |

## 7. Definition of done for M0/M1 preparation

- [x] User decisions recorded.
- [x] Baseline commit pinned and exact-head CI evidence recorded.
- [x] Branch divergence and PR draft status documented.
- [x] Separate planning branch created from the selected baseline.
- [x] Durable execution state, task queue and acceptance criteria seeded.
- [ ] Local infrastructure inventory completed.
- [ ] Event schema/controller design reviewed against default-branch workflow constraints.
- [ ] Mac worker and Ollama gateway threat model approved.
- [ ] Dry-run implementation plan approved before enabling event-driven writes.
- [ ] M1 runtime implementation and tests completed in a later milestone.

**Status:** M0 baseline pinning and planning artifacts are complete. M0 infrastructure verification remains open. M1 is design/preparation only; no runtime event consumer or autonomous repair loop has been enabled.
