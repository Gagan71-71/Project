# Autonomous engineering system — gap audit and closure

**Scope:** directive sections 7–10 (task intake, durable queue and cloud orchestration, event ledger, Ollama gateway/worker contract, evidence-grounded RCA, Claude QA / LLM judge with Ollama fallback, bounded repair controller with rollback, notifications).
**Baseline audited:** `main` at `eb5927a`.
**Status:** contract-level implementation and deterministic tests. Nothing in this document is a live result: no workflow run, Mac gateway, Ollama model, Claude session or GitHub write was exercised.

## How to read this

Each row says what existed before (with the owning file), what this change adds, the test that proves it, and what is still unproven live. "Still live-unproven" never means "works": it means the code path is tested with fakes only.

All new code is standard-library only, like the rest of `autonomous_control/`, so it runs in the existing Autonomy Control Contract CI (pytest only, Python 3.11–3.13). The suite was also run under Python 3.11 locally.

## New and changed modules

| File | Purpose |
|---|---|
| `autonomous_control/task_spec.py` (new) | `project.engineering-task/v1` intake contract; schema `schemas/engineering_task.schema.json` |
| `autonomous_control/cloud_supervisor.py` (additive) | priority, dependencies, branch isolation, hard timeout + `heartbeat`, `checkpoint`/`resume_point`, hash-chained `execution_ledger`; CLI `heartbeat`, `checkpoint`, `verify-ledger` |
| `autonomous_control/event_ledger.py` (new) | integrity-checked event records, replay protection, restart recovery, failure classes, diagnosis binding |
| `autonomous_control/github_ledger.py` (additive) | `record()` also returns `content_sha256` of the stored bytes |
| `autonomous_control/rca_contract.py` (new) | RCA report and triage record contracts; schemas `rca_report.schema.json`, `triage_record.schema.json` |
| `autonomous_control/review_judge.py` (new) | Claude → Ollama → `review_unavailable` chain and authoritative deterministic gates around the existing `judge_policy` verdict contract |
| `autonomous_control/repair_controller.py` (new) | simulation-only repair state machine with limits and rollbacks |
| `autonomous_control/notification_outbox.py` (new) | durable outbox, three kinds, backoff, confirmed-only delivery via `notifications.py` |
| `autonomous_control/cloud_lifecycle.py` (new) | one checkpointed cloud worker pass tying the above together |
| `autonomous_control/cloud_tasks.py` (additive) | readiness audit requires the new modules and a simulation-only repair controller |

No workflow YAML, `AGENTS.md`, `causal-engine-repair-agent.yml`, `src/` or `app.py` file was changed. `ENABLE_CLAUDE_REPAIR` stays off.

## 1. Durable queue and intake

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| Lease with expiry | `cloud_supervisor.claim_next`: lease bound to one numeric run id; `recover_expired_leases` charges an attempt | unchanged, plus `timeout_at` on the lease | `test_project_queue.py`, `test_durable_queue.py::test_task_timeout_caps_the_lease_and_heartbeat_cannot_pass_it` | lease recovery on the real `autonomous-state` branch |
| Concurrency control | one running engineering task; `state_sync` fast-forward pushes; workflow concurrency groups | plus per-branch isolation at claim time | `test_branch_isolation_prevents_two_running_tasks_on_one_branch` | contended pushes between real workflows |
| Duplicate suppression | idempotency key (`sha256(repo, submission_id)`) and content-hash dedup | same key used for explicit specs | `test_duplicate_spec_is_suppressed_by_idempotency_key`, existing intake tests | — |
| Retry with max attempts | fixed cap 3, engineering default 2 | per-task `resource_budget.max_attempts` (1–3) | `test_attempts_are_bounded_by_the_task_budget` | — |
| Task timeout | only the 2 h lease; no renewal, no distinct timeout | `max_runtime_seconds` is a hard deadline; `heartbeat` renews only up to it; expiry past it is recorded as a timeout (`last_error`, and the `lease_expired` entry's detail) | `test_task_timeout_caps_the_lease_and_heartbeat_cannot_pass_it` | heartbeat calls from a real workflow (not wired yet) |
| Dependency scheduling | none | `dependencies` must already be queued (no cycles); dependents wait; a failed/cancelled dependency blocks the dependent for a human | `test_dependencies_gate_claiming_and_unknown_dependencies_are_rejected`, `test_a_failed_dependency_blocks_its_dependent_instead_of_running_it` | — |
| Priority | first-in, first-out only | `critical > high > medium > low`, stable within a level; ChatGPT submissions default to `medium`, so their order is unchanged | `test_priority_orders_claims_and_equal_priority_stays_first_in_first_out` | — |
| Branch isolation | each task named a `project/task-…` branch, never checked | claim refuses a branch held by a running task | as above | — |
| Resume after interruption | expired lease → retry from scratch | completed steps are checkpointed (with digests); the next claim resumes after them; a failed attempt clears checkpoints and restarts | `test_interruption_resumes_from_checkpoint_but_a_failed_attempt_restarts`, `test_cloud_lifecycle_simulation.py::test_interrupted_worker_resumes_from_its_checkpoint_after_restart` | real runner cancellation |
| Execution ledger | per-task history, capped at 100 entries | state-level append-only ledger, hash-chained, bounded at 500 with a retained chain base; `verify-ledger` CLI | `test_execution_ledger_is_hash_chained_and_detects_tampering`, `test_execution_ledger_stays_bounded_and_verifiable` | — |
| Intake fields: id, objective, scope, requirements, acceptance criteria, priority, dependencies, allowed paths, required checks, resource budget, state | id, title, prompt, criteria, status, classification/risk | all present on every engineering task (`task_spec`); explicit specs validated; allowed paths can never include protected paths; mandatory gates cannot be dropped | `test_submission_intake_carries_every_required_task_field`, `test_spec_validation_rejects_unsafe_or_malformed_specs`, `test_changed_files_are_checked_against_the_task_scope` | explicit-spec intake has no submission channel yet (ChatGPT intake derives a spec) |

## 2. Event ledger

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| Exact source SHA, never latest main | `event_contract` requires a 40-hex `head_sha`; `repair_policy` compares the diagnosis SHA | `event_ledger.assert_exact_source` refuses refs (`main`, `HEAD`, short SHAs) and any other SHA | `test_event_ledger.py::test_record_keeps_the_exact_source_sha_and_hashes_the_stored_bytes` | — |
| Repo/workflow allowlist | `event_normalizer` only; the ledger checked the repository | the event record enforces repository and workflow path/name | `test_repository_workflow_sha_and_credential_checks` | — |
| Run id + attempt idempotency | `github_ledger` path `run-attempt.json`, identical content is a duplicate | same rule for records; different content or evidence under one identity is a conflict | `test_run_id_and_attempt_are_the_idempotency_identity` | — |
| Replay protection | redelivery was idempotent, but nothing stopped a stage from processing an event twice | per-consumer processing markers: completed → `ReplayRejected`; in progress → only the same run (or after its lease) may resume | `test_replay_protection_and_resume_by_the_same_run`, `test_a_dead_worker_marker_can_be_taken_over_after_its_lease`, `test_repair_controller.py::test_replayed_event_is_ignored` | — |
| Payload size limits | 16 KiB event | plus 64 KiB record, 80 evidence items, 1.5 KB per item | `test_payload_and_evidence_limits` | — |
| Secret redaction | `gateway_client.redact` before model calls | evidence redacted before storage; credential-like event fields rejected | `test_secrets_in_evidence_are_redacted_before_storage` | — |
| Integrity (content hash) | none explicit | `event_sha256` = SHA-256 of the exact bytes the GitHub ledger stores (now returned as `content_sha256`), `record_sha256` over the envelope, both verified on every read | `test_event_hash_matches_what_the_github_ledger_stores_and_reports`, `test_tampering_is_detected_on_read` | GitHub ledger writes (workflow) |
| Recovery after restart | GitHub branch is durable | `recover()` re-verifies every record, reports corrupt ones, lists unfinished processing; writes are exclusive and atomic | `test_recovery_after_restart_verifies_records_and_lists_unfinished_work` | — |
| Failure classification | `.github/ci/failure_debugger.py` (workflow) and Ollama triage (model) | deterministic `classify_failure` stored in the record, same category names as the debugger | `test_failure_classification_is_deterministic` | — |
| Diagnosis references the immutable record | identity + SHA comparison in `repair_policy` | `bind_diagnosis` requires event id, exact SHA, the record hash and only known evidence ids | `test_a_diagnosis_must_reference_the_immutable_event_record` | — |

`LocalEventLedger` is a file store. In CI it is meant to live in a checkout of a state branch (like the queue); that wiring is not done.

## 3. RCA contract

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| Observed facts, primary hypothesis, mechanism, alternatives, supporting/contradicting/missing evidence, confidence descriptor, ordered verification plan, recommended action | Ollama RCA schema (`ollama_gateway.RCA_JSON_SCHEMA`) had hypothesis, mechanism, alternatives, supporting/contradicting quotes, plan, confidence; no observed facts, missing evidence, recommended action or confidence rationale | `rca_contract.validate_rca` requires all of them; plan steps ordered `1..n`; `high` needs ≥2 supporting and no missing/contradicting evidence; `repair_candidate` needs moderate/high | `test_rca_contract.py` (every field required, confidence/action rules, plan order) | the Ollama gateway still returns its v4 schema; mapping it to `project.rca-report/v1` is not done |
| "Inspected file X / ran command Y" backed by evidence | — | claims must reference `file_inspection`/`command_execution` records with the same path/command (and an exit code); free-text claims without such a record are rejected | `test_claims_of_inspection_or_execution_need_matching_evidence_records`, `test_free_text_claims_without_evidence_are_rejected` | — |
| Triage and RCA separate | both live in one gateway response | disjoint record types; RCA only references triage by hash; both bind to the same event record | `test_triage_and_rca_records_stay_separate` | — |

## 4. Judge (Claude QA with Ollama fallback)

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| Claude → Ollama → `review_unavailable` | Claude-only judge (`judge_policy`); missing verdict → `insufficient_evidence` | `review_judge.run_review` chain; `review_unavailable` is never approved | `test_no_reviewer_means_review_unavailable_which_is_never_a_pass`, simulation `test_no_reviewer_reachable_means_human_intervention_not_a_pass` | **no live Ollama review endpoint exists** (the gateway serves only `/v1/triage`), so with Claude unavailable the live outcome today is `review_unavailable` |
| Claude auth failure is not a review | `classify_claude_run` detected `credential_invalid` | recorded as `auth_failed`, chain moves on | `test_claude_auth_failure_is_not_a_review_and_falls_back_to_ollama`, `test_claude_backend_from_a_workflow_run` | Claude subscription OAuth acceptance |
| Deterministic gates authoritative (security, protected paths, merge/deploy, tests, evidence integrity) | `judge_policy` could only make a verdict stricter | `final_decision` blocks on any failed **or missing** gate whatever the review says; `gates_from_manifest` re-hashes retained logs | `test_the_judge_cannot_override_a_failed_or_missing_deterministic_gate` (10 cases), `test_gates_from_manifest_are_deterministic_and_check_log_integrity` | — |
| One verdict contract | `judge_policy.validate_judge_verdict` (Claude judge) | both reviewers answer in `judge_policy`'s contract and are validated by it; `review_judge` adds no second schema. The local Ollama fallback needs `high` confidence to approve even at low risk | `test_reviews_are_validated_by_judge_policy_and_invalid_ones_fall_through`, `test_review_outcomes_map_to_strict_decisions`, `test_there_is_one_verdict_contract` | — |

The existing engineering workflow still calls `judge_policy` directly (Claude judge). `review_judge` wraps the same contract with the fallback chain and is used by `cloud_lifecycle` and the repair controller; wiring it into `project-engineering-task.yml` is a follow-up.

**Overlap check against the merged pipeline work (#146, #149, #150).** All three are on `main` and in this branch's base. No file conflicts: #149 and #150 changed `engineering_pipeline.py`, workflows and tests that this change does not touch; #146's `cloud_supervisor.py` and `cloud_tasks.py` are extended, not replaced. The queue (`cloud_supervisor`), intake (`prompt_intake`), ledger contract (`event_contract`, `event_normalizer`), notifications (`notifications.deliver`) and Claude-run classification (`classify_claude_run`) are reused as they are. The one parallel piece found, a separate eight-dimension review schema in `review_judge`, was removed in favour of `judge_policy`'s verdict contract.

## 5. Repair controller

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| State machine detect → … → notify | gates in `repair_policy`, orchestration spread across `causal-engine-repair-agent.yml` and the failure responder | `repair_controller.RepairController` runs the 19 stages in a fixed, self-checked order | `test_happy_path_runs_every_stage_in_order_and_ends_as_a_draft_pr`, `test_review_changes_lead_to_correct_then_re_qa` | everything live: the controller is simulation-only |
| Limits: 2 per fingerprint, 1 per branch, 3 per day, 1 per source commit | in the workflow/responder | `RepairBudget` (durable) | `test_two_attempts_per_fingerprint_then_escalation`, `test_one_repair_per_source_commit_and_one_active_per_branch`, `test_at_most_three_repairs_per_day`, `test_budget_is_durable_across_restarts` | — |
| Reproduction before patch; no repair-of-repair; never merge/deploy; PR stays draft | workflow gates | enforced in the controller; effects object has no merge/deploy; a non-draft PR is rolled back | `test_reproduction_is_required_before_any_patch`, `test_no_repair_of_repair_and_only_repairable_classes`, rollback case `not_draft` | — |
| Rollback: patch, regression, security, review rejection, PR publication, post-publication QA | publication and post-QA cleanup in workflows | each path undoes exactly what the attempt created; a branch backing a PR is kept; an unconfirmed PR close keeps the branch and asks a human | `test_every_rollback_path_undoes_what_the_attempt_created` (12 cases), `test_post_publication_close_failure_keeps_the_branch_and_asks_for_a_human` | live branch/PR operations |
| `ENABLE_CLAUDE_REPAIR` off by default | off in the workflow | controller refuses any mode but `simulation`; the flag is reported, not honoured | `test_live_mode_is_refused_even_if_the_repair_flag_is_set`, `test_repair_workflow_keeps_claude_repair_disabled_by_default`, readiness audit | — |

## 6. Notifications

| Requirement | Before | After | Test | Still live-unproven |
|---|---|---|---|---|
| Durable outbox | final notices posted directly; failures re-driven by `recover-notifications` | items are written first, then dispatched; JSON file, atomic save | `test_dedup_key_suppresses_duplicates_and_persists` | outbox not yet wired into the workflows |
| Retries with backoff, dedup key | marker dedup in `notifications.deliver`; fixed short retries | exponential backoff (60 s doubling, 1 h cap), dead-letter after the attempt budget; `sha256(task, kind, anchor)` key | `test_failed_deliveries_retry_with_backoff_then_park_as_dead` | — |
| Only three kinds with required fields | two kinds (ready, intervention) | `pr_ready`, `human_intervention`, `terminal_failure`; `pr_ready` needs URL, objective, summary, exact SHA, tests, security, RCA, limits and a merge recommendation that can only be "human review recommended" or "do not merge" | `test_only_three_kinds_with_their_required_fields`, `test_pr_ready_cannot_carry_a_merge_order_or_a_moving_ref` | — |
| Delivered only when confirmed | status taken from the workflow step result | `delivered` only with `confirmed: true` and a non-empty receipt; exceptions/unconfirmed results are failed attempts | `test_unconfirmed_delivery_is_never_recorded_as_delivered` (6 cases), `test_confirmed_delivery_records_the_receipt` | — |
| Existing mechanism, no new service | `notifications.GitHubComments` + markers | `github_transport` reuses `notifications.deliver`; a retry after a partial post never double-posts | `test_github_transport_uses_the_existing_marker_dedup` | live GitHub comments |

## 7. End-to-end simulation

`tests/autonomous_control/test_cloud_lifecycle_simulation.py` drives a ChatGPT intake issue through `prompt_intake` → `cloud_supervisor.enqueue` → lease → fake worker → deterministic checks → review (Claude auth failure → fake Ollama reviewer) → draft-PR record → `judge_policy.evaluate_merge_readiness` on the exact PR head → outbox → confirmed delivery. The Mac gateway client, the local Ollama calls and every socket connect are replaced by functions that fail the test if called, and the gateway environment variables are removed. It also covers interruption and resume across a save/load restart, no reachable reviewer (blocked, human intervention, nothing published), failed checks (retry, then terminal failure) and failed CI on the PR head.

The fake Ollama reviewer is an injected callable. It shows the chain works when an Ollama reviewer is reachable; it does not show that one is reachable from the cloud, which today it is not (see section 4).

## Ollama gateway / worker contract

Unchanged and already tested (`ollama_gateway.py`, `gateway_client.py`, `test_ollama_gateway.py`, `test_gateway_client.py`): authenticated HTTPS Tailscale edge, model allowlist and digests, evidence digest binding, request/response size limits, advisory-only output. Live acceptance (Mac host, Tailscale Serve, ACL, OIDC, model calls) is still pending per `docs/M1_3_AUTONOMOUS_REPAIR_ACCEPTANCE.md`.

## What remains (honest list)

1. **Wiring.** The new modules are tested libraries. No workflow calls `cloud_lifecycle`, `review_judge`, `event_ledger`, `notification_outbox` or `repair_controller` yet; the existing workflows keep their current behaviour. Wiring needs workflow edits that this change deliberately did not make.
2. **Ollama review endpoint.** The gateway has no review route, and it runs on the Mac. A cloud-reachable Ollama reviewer does not exist; with Claude unavailable the live result is `review_unavailable` → human intervention.
3. **Claude subscription OAuth** acceptance for unattended use is still open.
4. **RCA mapping.** The Ollama RCA output (v4 schema) is not yet converted into `project.rca-report/v1`; a converter must not invent observed facts or missing evidence.
5. **Live repair** stays disabled; every repair-controller result is a simulation.
6. **Event ledger store.** `LocalEventLedger` needs a durable location in CI (a state-branch checkout); not set up.
