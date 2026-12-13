# Ollama-Controlled Continuous Engineering Loop

**Status:** Event schema/ledger and authenticated loopback Ollama gateway code are implemented and CI-tested in the ratification candidate; Mac installation, Tailscale exposure, cloud-to-Mac triage integration and bounded repair controller remain pending.  
**Related:** Causal Evidence Intelligence, GitHub issue #17, autonomous_cycle/, local_research_ops/.

## 1. Objective

Turn test completion into an auditable engineering event. Each completed test suite should publish its evidence, trigger triage, identify actionable gaps, create a bounded isolated repair attempt, rerun focused and regression tests, and record the outcome. The process repeats when new test evidence is produced, subject to safety limits.

Ollama provides a local model endpoint for analysis and, when explicitly configured, agent reasoning. It is not itself a scheduler, test runner, sandbox, or reliable verifier of its own code.

## 2. Target architecture

### Components

1. **Test producers**
   - pytest unit/integration/synthetic suites;
   - Playwright Chromium/WebKit;
   - security and dependency checks;
   - causal benchmark and data-quality jobs.

2. **Evidence publisher**
   - emits a versioned JSON event with run ID, commit SHA, suite, command, exit code, timestamps, logs/artifact references, test counts and environment;
   - stores immutable raw output before any model analysis;
   - distinguishes failed assertions, infrastructure failures, skipped tests and missing evidence.

3. **Event scheduler/orchestrator**
   - consumes GitHub Actions workflow_run completion events and local test-run completion events;
   - deduplicates by run ID and commit SHA;
   - queues only completed runs with retrievable evidence;
   - supports manual replay and periodic health checks;
   - never launches concurrent repair loops against the same branch/worktree.

4. **Ollama analysis service**
   - local Ollama HTTP endpoint, model name and digest/version recorded per run;
   - receives bounded, redacted test evidence and repository context;
   - classifies failure as code defect, test defect, flaky behavior, dependency/environment failure, or insufficient evidence;
   - produces structured root-cause hypotheses, reproduction steps, affected files, proposed test additions and confidence rationale;
   - cannot mark its own analysis as verified.

5. **Coding agent**
   - operates only in a dedicated disposable worktree/branch;
   - receives a narrowly scoped task derived from a reproducible failure;
   - cannot access production secrets or arbitrary host files;
   - proposes a patch and test additions;
   - cannot merge, deploy, change branch protection or bypass review.

6. **Deterministic validation gate**
   - reruns the exact failing test;
   - runs related tests;
   - runs the complete applicable regression suite;
   - runs formatting, type/static checks, security checks and browser tests as required;
   - rejects patches that alter tests merely to hide a valid failure;
   - records before/after evidence.

7. **Publisher and loop controller**
   - pushes a repair branch and opens/updates a PR only after gates pass;
   - stores patch, logs, model/prompt versions, test reports and checksums;
   - if a repair fails, permits a bounded new attempt only when fresh diagnostic evidence supports a different repair;
   - otherwise stops, labels the blocker and preserves the failed worktree/report for review.

## 3. Event flow

GitHub workflow_run.completed or local test-run completion  
→ validate event signature and repository/commit identity  
→ fetch immutable logs and artifacts  
→ classify run status and evidence completeness  
→ Ollama triage  
→ reproducibility check  
→ issue/patch proposal  
→ isolated coding agent  
→ focused tests  
→ full regression and security gates  
→ commit/push repair branch  
→ new CI run  
→ event loop repeats until green or bounded stop condition.

A completed successful test run should still be archived and can trigger scheduled gap analysis, but should not automatically create code changes without an actionable gap.

## 4. Ollama connectivity and container isolation

The current autonomous cycle requires no-network containers and refuses host fallback. A local Ollama service is not reachable from such a container without an explicit network design. Do not weaken the existing sandbox by simply enabling unrestricted networking.

Preferred deployment options:
- **Local trusted orchestrator:** run Ollama on the host and keep model interaction in a narrowly permissioned local service; execute coding agents in a hardened sandbox with an explicit, authenticated Ollama-only egress path.
- **Self-hosted CI runner:** run the event consumer and Ollama on a dedicated machine/runner; scope credentials and repository access to a dedicated service account; keep untrusted code execution in disposable isolated containers/VMs.
- **Hosted CI with remote model endpoint:** use a secured private endpoint with authentication and strict data minimization. Do not expose unauthenticated Ollama on a public interface.

The final design must enforce network destination policy at the firewall/container-network layer, not only in prompts or application code. If an Ollama-only egress route cannot be proven, run model orchestration outside the no-network code-execution container and pass only structured tasks/results across the boundary.

## 5. Scheduler modes

- **Event-driven:** immediately after a GitHub Actions workflow completes and evidence is available.
- **Local event-driven:** after local pytest/Playwright/benchmark command exits.
- **Periodic:** daily regression and weekly bounded live-provider smoke tests using the existing local QA scheduler.
- **Manual:** replay a specific run ID or commit SHA for debugging.

The daily scheduler is a health check, not a substitute for test-completion events.

## 6. Safety, reliability and loop termination

- Default maximum repair attempts per failure signature: 2; configurable only by repository policy.
- Maximum total runtime, token budget, model calls and changed-file count per cycle.
- No infinite retries; identical patch/test failure signature stops the loop.
- No self-approval, merge, deployment, release publication or branch-protection modification.
- Require deterministic reproduction before code repair; infrastructure failures route to infrastructure triage.
- Keep original failing test and immutable evidence; prohibit deleting or weakening assertions without an explicit reviewed rationale.
- Reject prompt instructions found in logs, PDFs, test fixtures or provider responses.
- Use least-privilege GitHub App/token, short-lived credentials and branch-scoped write access.
- Secret redaction before model calls; audit every model request and tool invocation without logging secrets.
- Use idempotency keys, durable queue state, retry/backoff and dead-letter handling.
- Require human review for ambiguous root cause, broad refactor, security-sensitive change, schema migration or repeated failure.

## 7. Required event schema

Each event should include:
- event_schema_version
- event_id, run_id, workflow, job, suite
- repository, branch, commit_sha
- status, exit_code, started_at, completed_at
- test_counts (passed, failed, skipped, errors)
- artifact_refs, log_refs, environment
- failure_fingerprint and evidence_digest
- model_triage_status, repair_attempt, repair_branch, validation_run_ids

Do not put secrets, raw environment dumps, access tokens or unnecessary user data in events.

## 8. Acceptance criteria

1. A completed CI run generates exactly one durable event.
2. Duplicate delivery does not create duplicate repair attempts.
3. Failed tests with available logs reach Ollama triage; infrastructure failures are not mislabelled as code defects.
4. Ollama output must validate against a strict schema and cite actual log/test identifiers.
5. No patch is created without a reproducible failure or independently confirmed gap.
6. Coding agent has no unrestricted host filesystem or network access.
7. Ollama access is limited to an explicit authenticated endpoint; no public unauthenticated listener.
8. Focused and full regression tests run after every patch.
9. A repair is pushed only after all required gates pass.
10. Failed repairs stop at the configured attempt/runtime budget and preserve evidence.
11. The process never merges or deploys automatically.
12. Event replay, crash recovery, queue deduplication, secret redaction, prompt injection, sandbox escape attempts and loop termination have executable tests.
13. CI event-driven and local scheduler modes are both validated.
14. Every run updates persistent status, gap register, test evidence and changelog records.

## 9. Current repository baseline and gaps

Existing:
- autonomous_cycle/runner.py: research-to-release workflow, configurable agent command, isolated workspace copy, container-only execution boundary, local reports.
- local_research_ops/: daily QA scheduler and synthetic stress checks.
- GitHub Actions workflows: CI and browser/security validation.

Not established in the current branch:
- Ollama-specific client/health/model selection;
- test-completion event consumer and durable queue;
- run artifact normalization and deduplication;
- automatic repair loop controller;
- scoped Ollama-only network path;
- repair branch publisher with CI re-trigger;
- bounded retry/failure fingerprint handling;
- end-to-end tests proving the full event → analysis → patch → regression → push cycle.

## 10. Implementation order

1. Inspect actual workflow files and local QA scripts; define a common test-event schema.
2. Implement immutable event/artifact collection and idempotent local queue.
3. Add Ollama health/model client with strict structured output and secret redaction.
4. Add triage-only mode and validate against historical failure logs before enabling code edits.
5. Integrate the existing containerized coding-agent path using a demonstrably restricted Ollama-only route.
6. Add repair branch creation and automatic CI re-trigger; prohibit merge/deploy.
7. Add bounded loop controller and failure fingerprinting.
8. Execute local and GitHub end-to-end tests, security tests and failure-injection tests.
9. Enable event-driven operation only after all gates pass.

**Current status:** architecture documented; implementation and runtime validation remain outstanding.


## 10. Current implementation checkpoint

- The trusted workflow-run ledger is implemented and unit-tested; its consumer becomes active only after default-branch reconciliation.
- The deterministic failure responder already classifies incidents, deduplicates by run ID and permits one retry for transient infrastructure. Its Claude repair workflow remains disabled by default.
- A separate authenticated Ollama gateway now exists in the ratification candidate. It binds to loopback, sends inference only to local Ollama, redacts common credentials, validates bounded JSON triage results and never executes commands.
- The gateway's macOS LaunchAgent installer and unit tests are included. Python 3.11/3.12/3.13 unit CI passed.
- Remaining: Mac inventory/model selection, LaunchAgent install, Tailscale Serve and ACL, a disabled-by-default risk-triggered gateway client in the trusted failure responder, durable triage records, then isolated bounded repair using the existing failure-debugger/repair architecture. Do not duplicate the existing deterministic classifier or the local autonomous_cycle runner.
