# Cloud Autonomy Control Plane

## Purpose

The cloud supervisor is the control-plane scheduler. It runs on GitHub-hosted Ubuntu runners and does not require the Mac to be powered on for cloud-safe tasks. The Mac remains an optional inference/operations worker for local Ollama, Tailscale and Squid-dependent work.

This is a GitHub-hosted, event/schedule-driven service made from ephemeral jobs, not a permanently running VM or daemon. The selected project decision is cloud GitHub Actions with an additional API budget of $0. It uses the repository's included Actions quota; it does not create a paid cloud VM or call hosted model APIs.

## Components

1. **Trusted controller code** — checked out from main, never from an untrusted PR head.
2. **Durable mutable task queue** — autonomous-state branch, separate from the immutable autonomous-ledger event branch and source branches.
3. **Lease and recovery state machine** — autonomous_control/cloud_supervisor.py; one task lease per workflow run, lease expiry recovery, bounded retries (maximum three), and task-kind allowlisting.
4. **Cloud worker** — .github/workflows/cloud-autonomy-supervisor.yml, event-driven (no schedule): it starts when Project Prompt Intake completes, when the Project engineering or merge-readiness workflows dispatch it to retry an undelivered notice, and by manual dispatch. It uses GitHub-hosted ubuntu-24.04, claims one task, runs only a fixed allowlisted task implementation, checkpoints the result, and dispatches a continuation when runnable tasks remain.
5. **Seed queue** — autonomous_control/cloud_task_queue.seed.json; starts with contract CI, workflow lint, and safety readiness audit. Mac-dependent acceptance is explicitly blocked while the Mac/gateway is unavailable.
6. **Existing specialized workflows** — immutable event ledger, Mac Ollama triage, bounded Claude/Ollama repair proposal workflow, Mac gateway bootstrap and CI workflows remain separate components.

## State and execution guarantees

- The task queue is committed after lease acquisition and again after completion.
- A worker crash leaves a lease that expires; a later invocation reclaims it, charging the failed attempt.
- A task can be retried only up to its configured maximum (capped at three).
- Only contract_ci, workflow_lint, and readiness_audit task kinds are accepted. Queue data cannot supply a shell command or arbitrary action.
- Workflow concurrency prevents two supervisor jobs from processing the queue simultaneously.
- The supervisor has no permissions to merge, deploy, change repository secrets, change Tailscale policy, or enable repair.
- The event ledger remains immutable and the mutable queue has its own branch.

## Mac-offline behavior

Cloud-hosted tests, workflow validation, static readiness checks, GitHub event processing, and other explicitly cloud-safe tasks can continue while the Mac is off. Tasks requiring local Ollama, Tailscale Serve, Squid, or Mac host configuration remain blocked and are not falsely reported as complete. When the Mac returns, those tasks require their separate authenticated live acceptance workflow.

## Model and budget boundary

No OpenAI API, Anthropic API, paid Codex API, or other hosted inference API is called by the supervisor. The existing Claude subscription OAuth path is not treated as validated until its credential and supported unattended-use mode pass live acceptance. Local Ollama remains unavailable while the Mac is off. Therefore this supervisor provides durable cloud scheduling and cloud-side validation, but it does not pretend that free cloud model inference or cloud code generation exists.

## Activation and remaining acceptance

This workflow runs from the default branch. Validate:
- state-branch initialization and write permissions;
- queue claim/complete commits and expired-lease recovery;
- workflow self-dispatch continuation and bounded retry behavior;
- event-triggered execution under the repository's GitHub Actions quota;
- Mac-offline operation and blocked Mac task preservation;
- Mac-online OIDC, tailnet, gateway and model acceptance separately.

The supervisor no longer has a cron schedule (removed 2026-12-16 at the owner's request; GitHub never started it on schedule and the event-driven Project workflows supersede it). Expired leases are recovered the next time a task is claimed, and account quota/concurrency limits apply. A dedicated cloud VM/service would require a provider selection, account access and a separate cost/operations decision; no provider or VM credentials have been selected in the project baseline.

## Safety boundaries preserved

ENABLE_CLAUDE_REPAIR=false, CODE_GATE=false, and the AUTONOMOUS_REPAIR_LIVE_ACCEPTED latch remain unchanged. Repair proposals stay behind their existing evidence, reproduction, independent-review and deterministic publication gates. No merge, deployment, protected-branch change, or network-policy change is performed by this supervisor.
