# Autonomy wiring and acceptance simulations (roadmap section 4)

Status as of 2026-12-16. This builds on PR #186 and the pipeline PRs #146, #149
and #150. Nothing here enables autonomous repair, merging or deployment:
`ENABLE_CLAUDE_REPAIR` stays off, no workflow gained a secret, and no
permission was widened. Everything below marked "offline-tested" was checked
with deterministic tests that make no network or model calls. Nothing here is a
live result.

## Issue #190: the event ledger failed on main

**What happened.** The run that triggered ledger run 49891241380 was
`Causal Engine Autonomous QA` run 49888132405 (a pull request run at
`ad09c613`). Its attempt 1 finished as `failure` at 19:59:31Z. Someone re-ran
it, and attempt 2 started at 19:59:38Z. The ledger job started a few seconds
later and called `gh api repos/.../actions/runs/49888132405`. That endpoint
always returns the **latest** attempt, which was attempt 2 and still
`in_progress`. The inline check then stopped with
`##[error]that run has not completed yet` (job log, 19:59:43Z). Attempt 2
finished as `success` at 20:07:02Z. So the ledger read the wrong attempt.
Nothing was wrong with the event or the run.

**Fix.** The `workflow_run` event carries `run_attempt`. The ledger workflow
now reads `actions/runs/{id}/attempts/{n}`, which is the exact attempt that
completed. The new module `autonomous_control/completion_event.py` builds the
completion payload and refuses a different run id, a different attempt or an
unfinished run. It also normalizes the event before anything is written. The
concurrency group now includes the attempt, so each attempt gets its own
record. Manual dispatch takes an optional `run_attempt` input. Without one it
still reads the latest attempt, and that attempt must have completed.

The same latest-attempt read was in `autonomous-ollama-gateway-triage.yml`.
That workflow also built a payload without the `workflow` object that
`normalize_workflow_run` needs, so it was fixed too. The disabled repair
workflow (`causal-engine-repair-agent.yml`, behind `ENABLE_CLAUDE_REPAIR`) has
the same two defects. It was left untouched because it is a repair path.
Fix it before the repair latch is ever turned on.

Separately, the failure responder labelled issue #190 `product_code_defect`
with low confidence. The only reason was that the failing step's name contains
"Build" (`.github/ci/failure_debugger.py`). The new deterministic triage
correctly abstains on this log. See
`test_issue_190_log_is_an_abstention_not_a_product_defect`.

Regression tests are in `tests/autonomous_control/test_completion_event.py`.
They include `test_issue_190_reading_the_latest_attempt_cannot_build_the_completed_event`
and `test_issue_190_the_exact_attempt_builds_the_event_for_the_attempt_that_completed`.

## Wiring (E-WIRING)

| Link | Where it runs now | Notes |
| --- | --- | --- |
| intake -> task spec -> durable queue | `project-prompt-intake.yml` -> `cloud_supervisor.enqueue` | Already wired before this change. `enqueue` derives and validates a `task_spec` contract. |
| spec scope -> change-set guard | `project-engineering-task.yml` guard step (`--task-json`) | **Behaviour change.** A patch outside the task's `allowed_paths` now fails the guard. The defaults are `src/`, `tests/`, `docs/`, `app.py`, `api_server.py` and `mcp_server.py`, so a patch that edits `README.md` or `scripts/` is now refused. The patch must also stay within the file and byte budget. The agent's brief lists its scope. |
| ledger -> triage/RCA contract | `autonomous-orchestrator-ledger.yml`, step "Record the integrity-checked event and its deterministic triage" | `event_triage.py` admits the event into `LocalEventLedger`. A stale or invalid event is quarantined. Replay is guarded, and the step writes a `project.triage-record/v1` that may abstain. No model is called. The RCA stays `not_started` until a reviewer is available. The result is an advisory artifact kept for 30 days. |
| judge policy (review chain) | `project-engineering-task.yml` judge gate (`--claude-outcome`) | Claude -> Ollama -> `review_unavailable` via `review_judge`. The gate can only make a verdict stricter. A missing or refused reviewer can never pass a change. |
| notification outbox | every `engineering_pipeline notify` call (`--outbox ... --sync-outbox`); supervisor backstop `notification_outbox dispatch --sync` | The outbox file is written before any delivery is tried. A failed delivery is recorded and retried with backoff. The GitHub comment marker keeps it to one notice per target. The file is `autonomous_control/runtime/notification_outbox.json` on the `autonomous-state` branch. |

Durability caveat: the `LocalEventLedger` used by the triage step lives in the
runner's temp directory and survives only as the run artifact. Event
idempotency across runs still comes from the GitHub contents ledger on the
`autonomous-ledger` branch.

## Acceptance map

| ID | Status | Evidence |
| --- | --- | --- |
| AI-03 backlog reconciliation | COMPLETE (offline-tested) | `test_acceptance_simulations.py::test_ai03_backlog_reconciliation_queues_only_undelivered_work` |
| AI-06 idempotent replay | COMPLETE (offline-tested) | `test_lifecycle_acceptance.py::test_ai06_replay_after_a_crash_reuses_the_pr_instead_of_opening_a_second`, `..._a_foreign_change_on_the_task_branch_blocks_instead_of_overwriting` |
| AI-07 resume from checkpoint | COMPLETE (offline-tested, existing plus replay) | `test_cloud_lifecycle_simulation.py::test_interrupted_worker_resumes_from_its_checkpoint_after_restart`, `test_durable_queue.py::test_interruption_resumes_from_checkpoint_but_a_failed_attempt_restarts`, AI-06 replay test |
| CL-03 atomic claim/lease | COMPLETE (offline-tested) | `test_cl03_concurrent_workers_on_the_state_branch_claim_one_task_once` (two git clones, threads, real fast-forward race), `test_cl03_concurrent_consumers_of_one_event_produce_one_triage` |
| CL-04 dependency ordering | COMPLETE (offline-tested) | `test_cl04_dependency_chain_runs_strictly_in_order`, plus the existing dependency tests in `test_durable_queue.py` |
| CL-05 budgets | COMPLETE (offline-tested) | `test_cl05_budgets_bound_attempts_and_runtime`, `test_durable_queue.py::test_task_timeout_caps_the_lease_and_heartbeat_cannot_pass_it`, `::test_attempts_are_bounded_by_the_task_budget` |
| CL-06 cloud/Mac routing | COMPLETE (offline-tested) | `capability_routing.py`; `test_cl06_capability_routing_between_cloud_and_mac` |
| CL-07 Mac offline | COMPLETE (offline-tested) | `test_cl07_mac_offline_holds_mac_work_without_failing_or_charging_it`, `test_event_triage_wiring.py::test_cl07_mac_offline_triage_runs_in_the_cloud_without_pretending_model_work` |
| CL-08 artifact binding | COMPLETE (offline-tested) | `artifact_binding.py`; `test_cl08_*` in `test_lifecycle_acceptance.py` |
| CL-09 path/branch collisions | COMPLETE (offline-tested) | `test_cl09_overlapping_paths_are_serialised`, `test_durable_queue.py::test_branch_isolation_prevents_two_running_tasks_on_one_branch` |
| EV-02 stale/mismatched SHA | COMPLETE (offline-tested) | `test_event_triage_wiring.py::test_ev02_*` |
| EV-03 duplicate event | COMPLETE (offline-tested) | `test_ev03_duplicate_event_gives_one_record_and_one_triage` |
| EV-09 secrets/injection in logs | COMPLETE (offline-tested) | `test_ev09_secrets_and_prompt_injection_in_logs_cannot_leak_or_change_policy` |
| EV-10 classification incl. abstain | COMPLETE (offline-tested) | `test_ev10_classification_fixtures_including_abstain` (9 fixtures, including the #190 log) |
| RP-09 PR publication failure | COMPLETE (offline-tested) | `test_rp09_*` in `test_lifecycle_acceptance.py` |
| RP-10 rollback | COMPLETE (offline-tested, existing, simulation only) | `test_repair_controller.py::test_every_rollback_path_undoes_what_the_attempt_created`, `::test_post_publication_close_failure_keeps_the_branch_and_asks_for_a_human` |
| RP-11 retry termination | COMPLETE (offline-tested, existing) | `test_cloud_lifecycle_simulation.py::test_failed_checks_retry_then_end_as_terminal_failure`, `test_repair_controller.py::test_two_attempts_per_fingerprint_then_escalation`, `test_notification_outbox.py::test_failed_deliveries_retry_with_backoff_then_park_as_dead` |
| 4.7 notifications | COMPLETE (offline-tested) | `test_notification_wiring.py`: PR-ready, access-required, blocked and critical-safety payloads; one item per transition; recorded failure, then retry, then delivery |

## Still needs a person or live infrastructure

- **Live failure -> ledger -> Ollama triage: BLOCKED_EXTERNAL.** This needs the
  Mac online, Tailscale Serve with its ACL and OIDC set up, the
  `OLLAMA_GATEWAY_URL` and `OLLAMA_GATEWAY_TOKEN` repository settings, and a
  gateway route that accepts a triage or review request. Until then the RCA
  stays `not_started` and the triage is deterministic only.
- **Claude review with the subscription token: BLOCKED_EXTERNAL.** This needs
  `CLAUDE_CODE_OAUTH_TOKEN` created with `claude setup-token` and saved as a
  repository secret. The owner must then run one engineering task.
- **Cloud-only run with the Mac switched off: BLOCKED_EXTERNAL.** This needs one
  live dispatched engineering task while the Mac is off. The simulation
  passes, but a simulation is not a live run.
- **Live autonomous repair: DEFERRED.** It is disabled by policy. The latch
  stays off.
- **Run attempts and cross-run triage durability: IMPLEMENTED_UNVERIFIED** until
  a real re-run on main is recorded by the fixed ledger workflow.
