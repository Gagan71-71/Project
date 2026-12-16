# Repository-wide failure intake

Status: merged to `main` in PR #127 (Dec 15, 2026, 19:03 UTC).
Verdict after the post-merge live acceptance: **PASS** for every step in section 6.
Coverage by the event trigger is demonstrated for every workflow that has run since
the merge (five, including one that no file names); workflows that have not run yet
are covered by the same glob and, as a backstop, by the 3-hour reconciliation sweep.
One defect was found live (one issue per run instead of one per failure when
pytest's duration changes) and is fixed in the follow-up PR described in section 6.

## 1. Root cause of the coverage gap

Before this change the only failure handler, **Causal Engine Failure Responder**,
listened to exactly one workflow:

```yaml
workflow_run:
  workflows: ["Causal Engine Autonomous QA"]
```

`workflow_run` filters are matched by workflow *name*, so every other workflow,
and every workflow added later, was invisible to triage. Evidence from the last
300 runs (all on 2026-12-15):

| Workflow | Failed runs | Incidents |
|---|---|---|
| AST RAG regression and real-paper benchmark (PR #125, new) | 9 | 0 |
| AST RAG regression and real-corpus benchmarks (renamed) | 7 | 0 |
| Autonomy Control Contract CI | 6 | 0 |
| Workflow lint | 5 | 0 |
| Ollama Gateway Live Acceptance | 4 | 0 |
| Project Mac Runner Bootstrap and Acceptance | 2 | 0 |
| Research Workspace CI, Browser E2E, ledger, supervisor, OAuth smoke, ablation | 1 each | 0 |

PR #124 tried to close the gap from the Cloud Autonomy Supervisor with a list of 15
workflow names. That list would have missed PR #125's workflow (added the same day)
and duplicated the responder's evidence collection, so this change **supersedes
PR #124**: it extends the existing responder instead of adding a second system.

A second gap was found live: GitHub reports a job that exceeds `timeout-minutes` as
a **cancelled** job and a **cancelled** run, not `timed_out` (run 49617313205, job
annotation "The job has exceeded the maximum execution time of 1m0s"). A listener
that only accepts `failure`/`timed_out` never sees real timeouts.

## 2. Architecture

Before:

```
QA ──workflow_run──> Failure Responder ──> ci-incident issue, 1 retry, gated repair
every other workflow ──> (nothing)
```

After:

```
any workflow (now or future) ──workflow_run, workflows: ["**"]──> Failure Responder
    job if: not the responder itself (loop guard)
    1. validate: run ID / attempt digits, event repository == this repository
    2. re-fetch the run from the API (source of truth), check id and attempt
    3. intake_decision: reject | skip | triage | record_only (forks) |
       record_success (passing re-run) | inspect_cancelled (time-limit check)
    4. collect: failed jobs, failed steps, annotations, sanitized log excerpts
    5. classify_run (existing classifier, plus a new "timeout" class)
    6. build_rca: facts, primary hypothesis, mechanism, confidence, verification
       status, supporting / contradictory / missing evidence, ranked alternatives,
       verification plan, recommended action
    7. durable incident: one issue per run ID; recurrences of the same workflow +
       branch + failure fingerprint update the same OPEN issue
    8. bounded actions: 1 retry for transient failures of read-only CI only;
       repair dispatch only for QA and only through the unchanged gates
    9. reconcile: failed runs from the last 3 h with no incident (3 at most)
   10. step summary for every decision; self-failure -> one ci-responder-health issue
```

### Alternatives evaluated

| Option | Coverage of new workflows | Needs | Decision |
|---|---|---|---|
| `workflow_run` with a list of names (PR #124) | No: every new or renamed workflow is missed | Nothing | Rejected |
| `workflow_run` with `workflows: ["**"]` | Yes, if GitHub's documented glob matching holds | Nothing; runs as GITHUB_TOKEN | **Chosen**, must be proven live after merge |
| Reusable "report failure" job called by each workflow | Only workflows that remember to call it | Edit every workflow | Rejected: opt-in, misses new workflows and jobs that never start |
| GitHub App or webhook receiving `workflow_run` / `workflow_job` for the whole repo | Yes, no 3-level chain limit | A hosted HTTPS service, an App, its private key and a secret, owned and operated by the owner | Not built. Documented as an optional upgrade; **not operational** |
| Timer that scans recent runs | Yes, eventually | Nothing | Kept only as reconciliation inside the responder, because this repository's schedules barely fire (the supervisor's 5-minute schedule never ran) |

### Known GitHub limits (not hidden)

- `workflow_run` runs only from the default branch's copy of the responder.
- Chains of `workflow_run` are limited to three levels. QA -> ledger -> responder is
  two levels. A workflow that is itself four levels deep would not trigger it.
- GitHub documents glob patterns for the `workflows` filter
  (docs.github.com, "Workflow syntax", `on.workflow_run.<branches|branches-ignore>`
  and `workflows`). Whether `"**"` matches *every* name is not confirmed by GitHub
  staff; it is the first post-merge acceptance check. "Causal Engine Autonomous QA"
  stays named explicitly so QA coverage cannot regress if the glob misbehaves.
- Timeouts arrive as `cancelled`, so the responder also runs for every cancelled
  run (about 100 a day here, mostly concurrency superseding older runs). Each costs
  one jobs listing plus annotations and stops with `skip`. Public repository
  minutes are free.
- Reconciliation does not backfill missed time-limit cancellations.
- Two different runs with the same failure group finishing at the same second can
  still open two issues (each run has its own concurrency group). Re-deliveries of
  the same run cannot.

## 3. Coverage matrix

"Before" = reached any triage before this change. "After" = covered by the glob.
Retry = eligible for the single transient retry. Repair = can reach the gated
repair agent.

| Workflow file | Name | Triggers | Before | After | Retry | Repair |
|---|---|---|---|---|---|---|
| ast-rag-lightgbm-500.yml | AST RAG LightGBM 500-query experiment | push, PR, dispatch | No | Yes | No | No |
| autonomous-ollama-gateway-triage.yml | Autonomous Ollama Gateway Triage | dispatch | No | Yes | No | No |
| autonomous-orchestrator-ledger.yml | Autonomous Orchestrator Event Ledger | workflow_run (QA), dispatch | No | Yes | No | No |
| autonomy-control-contract-ci.yml | Autonomy Control Contract CI | push, PR (paths), dispatch | No | Yes | Yes | No |
| browser-e2e.yml | Browser E2E | push, PR, dispatch | No | Yes | Yes | No |
| causal-engine-autonomous-qa.yml | Causal Engine Autonomous QA | push feature/** repair/**, PR, schedule, dispatch | **Yes** | Yes | Yes | Yes (gated) |
| causal-engine-failure-responder.yml | Causal Engine Failure Responder | workflow_run, dispatch | n/a | Self: recorded on a health issue, never re-triaged | No | No |
| causal-engine-repair-agent.yml | Causal Engine Repair Agent | dispatch | No | Yes | No | No |
| claude-oauth-smoke.yml | Claude subscription OAuth smoke | dispatch | No | Yes | No | No |
| cloud-autonomy-supervisor.yml | Cloud Autonomy Supervisor | workflow_run (Project Prompt Intake), dispatch | No | Yes | No | No |
| cloud-engineering-agent.yml | Cloud Engineering Agent | dispatch | No | Yes | No | No |
| large-corpus-retrieval-ablation.yml | Large-corpus real retrieval model ablation | push, dispatch | No | Yes | No | No |
| mac-runner-smoke.yml | Mac Runner Smoke Test | push (own file), dispatch | No | Yes | No | No |
| ollama-gateway-live-acceptance.yml | Ollama Gateway Live Acceptance | push (own file), dispatch | No | Yes | No | No |
| project-mac-runner-bootstrap.yml | Project Mac Runner Bootstrap and Acceptance | dispatch | No | Yes | No | No |
| provider-key-check.yml | Provider key check | push, dispatch | No | Yes | No | No |
| qa-coverage-probe.yml (new) | QA Coverage Probe | push qa-probe/**, dispatch | n/a | Yes, never named | No | No |
| research-workspace-ci.yml | Research Workspace CI | push, PR, dispatch | No | Yes | Yes | No |
| runner-diagnostic.yml | Runner Diagnostic | push, dispatch | No | Yes | No | No |
| security-platform-ci.yml | Security Platform CI | push, PR | No | Yes | Yes | No |
| tailscale-infrastructure-smoke.yml | Tailscale infrastructure smoke | push, dispatch | No | Yes | No | No |
| workflow-lint.yml | Workflow lint | push, PR | No | Yes | Yes | No |
| Workflows only on branches (e.g. PR #125's ast-rag-real-regression.yml) | various | push, PR | No | Yes, matched by name | No | No |

The retry and repair columns are policy constants in `failure_debugger.py`
(`RETRY_SAFE_WORKFLOW_PATHS`, `REPAIR_WORKFLOW_PATHS`), not coverage lists: a new
workflow is triaged and recorded at its first failure, and is only ever retried or
repaired after someone adds it to those sets on purpose. Anything that writes
state, reaches the Mac, the tailnet or a paid API is never re-run automatically.

The guard against coverage drifting back to a list is
`tests/autonomous_control/test_failure_intake_workflow.py`: it fails if the filter
loses `"**"`, gains any other name, or if any workflow file's name is not matched.
At run time, reconciliation lists failed runs with no incident in every responder
step summary, so a gap shows up as evidence, not silence.

## 4. Security and permissions

| Concern | Control |
|---|---|
| Untrusted PR or fork code with a privileged token | `workflow_run` executes the default-branch responder; it checks out only `.github/ci` at its own commit, with `persist-credentials: false`, and never a head SHA or branch. Test: `test_responder_never_checks_out_or_runs_the_failing_code`. |
| Fork runs on a public repository | Analysed in the run log only: no issue (avoids attacker-controlled public issues), no retry, no repair. |
| Forged or mismatched events | Run ID and attempt validated as digits; event repository must equal this repository; the run is re-fetched and its id and attempt checked; a run from another repository is rejected. |
| Untrusted log, branch and commit text | Rendered only inside fenced blocks after `sanitize()` (ANSI stripped, token-shaped strings redacted, fences and @mentions neutralised). Event values reach scripts only through `env:`. |
| Loops | The job skips the responder's own runs; responder failures go to one `ci-responder-health` issue via a `failure()` step; reconciliation lists but never processes responder runs; catch-up never retries. |
| Unbounded retries | At most one re-run, attempt 1 only, transient class only, read-only CI only, never forks, never timeouts. |
| Repair | Unchanged gates: `ENABLE_CLAUDE_REPAIR` and `AUTONOMOUS_REPAIR_LIVE_ACCEPTED` must both be `'true'`, `CLAUDE_REPAIR_DAILY_CAP` applies, plus a new first check that only QA failures qualify. No variable was changed. |
| Merge, deploy, production | The debugger has no merge, deployment or contents write call; a test asserts no such write occurs. |
| Token scope | Top-level `permissions: {}`; job: `actions: write`, `checks: read`, `contents: read`, `issues: write` (unchanged from before). No secrets are referenced. |
| Model-based RCA | Not added for non-QA workflows: the Ollama gateway triage requires an immutable ledger record, and the ledger accepts QA only by an owner decision (PR #92 review). Widening that is the owner's call. The RCA here is deterministic and labelled "unverified". |

## 5. Tests

Mocked (in-memory GitHub, `.github/ci/test_repo_wide_intake.py`, 35 tests) plus
static workflow guards (`tests/autonomous_control/test_failure_intake_workflow.py`,
12 tests) and the existing classifier tests. Mapping to the required list:

| Required test | Test(s) | Kind |
|---|---|---|
| Application, research and security workflow failures trigger QA | `test_failure_in_any_workflow_creates_one_incident[QA, RESEARCH, SECURITY, BRAND_NEW]` | Mocked |
| New workflow covered without editing the listener | `test_every_current_workflow_name_is_matched_by_the_filter`, `test_probe_workflow_is_covered_without_being_named_by_the_responder`, `test_new_workflow_is_not_named_anywhere_in_the_debugger` | Static; live after merge |
| Timeout triggers the response | `test_job_time_limit_reported_as_cancelled_becomes_timeout_incident`, `test_timed_out_conclusion_is_an_incident_never_repaired` | Mocked, built from the live observation |
| Duplicate event, no duplicate incident | `test_duplicate_delivery_updates_instead_of_duplicating` | Mocked |
| Re-run correlated with the original | `test_rerun_attempt_is_correlated_with_original_incident`, `test_passing_rerun_is_recorded_and_never_repairs` | Mocked |
| Success does not trigger repair | `test_success_triggers_nothing` | Mocked |
| QA workflow failure causes no infinite loop | `test_responder_never_triages_its_own_failure`, `test_responder_skips_its_own_runs_to_prevent_loops`, `test_self_health_keeps_one_open_issue` | Mocked + static |
| Fork PR cannot run privileged untrusted code | `test_responder_never_checks_out_or_runs_the_failing_code`, `test_fork_failure_is_analysed_without_issue_retry_or_repair` | Static + mocked |
| Evidence passed to triage and RCA | `test_incident_carries_job_evidence_and_a_complete_rca`, `test_rca_states_missing_evidence_instead_of_inventing_it`, `test_build_rca_has_every_required_field` | Mocked |
| Repair blocked unless all gates set | `test_repair_is_blocked_outside_qa_even_with_every_gate_open`, `test_repair_is_blocked_for_qa_while_the_gate_is_off`, `test_repair_dispatch_happens_only_when_every_gate_allows_it`, `test_responder_repair_gate_still_needs_both_owner_variables` | Mocked + static |
| No merge or deploy | `test_nothing_merges_deploys_or_edits_code` | Mocked + source scan |
| Simultaneous failures, recurrences, branches | `test_simultaneous_failures_in_different_workflows_get_separate_incidents`, `test_recurrence_of_same_failure_correlates_into_one_open_incident`, `test_same_failure_on_another_branch_is_a_separate_incident`, `test_closed_incident_is_not_reopened_by_a_new_recurrence` | Mocked |
| Reconciliation | `test_select_missed_skips_known_young_fork_and_self_runs`, `test_reconciliation_catches_a_missed_failure_once` | Mocked |

### Live evidence gathered before merge (real GitHub runs, read-only)

The new debugger ran locally in dry-run mode (`DRY_RUN=true`, zero writes) against
real runs in this repository on 2026-12-15:

| Run | Workflow | Decision | Class (confidence) |
|---|---|---|---|
| 49614445604 | AST RAG regression and real-paper benchmark (PR #125) | triage | dependency_environment (high) |
| 49466025236 | Workflow lint | triage | unclassified (low) |
| 49571587979 | Ollama Gateway Live Acceptance | triage | product_code_defect (low); repair blocked: outside allowlist |
| 49472863743 | Autonomy Control Contract CI | triage | product_code_defect (medium); repair blocked: outside allowlist |
| 49499465991 | Autonomous Orchestrator Event Ledger | triage | unclassified (low) |
| 49591302561 | Cloud Autonomy Supervisor | triage | unclassified (low) |
| 49462520120 | Project Mac Runner Bootstrap and Acceptance | triage | dependency_environment (medium) |
| 49617313205 | QA Coverage Probe, timeout (reported `cancelled`) | triage | synthetic_test_failure |
| 49617317571 | QA Coverage Probe, failure | triage | synthetic_test_failure |
| 49615998553 | Browser E2E, cancelled by concurrency | skip | - |
| 49617313154 | Workflow lint, success | skip | - |
| 49592260117 | Causal Engine Failure Responder (itself) | skip (loop guard) | - |

A reconciliation dry run over the 3 hours before 15:46Z saw 20 failed runs and
selected 3 with no incident for processing.

## 6. Post-merge live acceptance (needs `main`)

1. Push a commit to branch `qa-probe/failure`. Expect: a responder run for the
   QA Coverage Probe run and a `ci-incident` issue classified
   `synthetic_test_failure`. This proves a never-named workflow is covered.
2. Push to `qa-probe/timeout`. Expect: the probe run reported `cancelled`, the
   responder inspects it and records a time-limit incident.
3. Re-deliver: dispatch the responder with the probe run's ID. Expect the same
   issue updated, no second issue.
4. Re-run the failed probe job. Expect a comment on the same issue.
5. Push to `qa-probe/success`. Expect the responder to skip, no issue.
6. Check that the responder's own runs are skipped, and that no responder run was
   triggered by another responder run beyond GitHub's chain limit.

### Results (live, Dec 15, 2026, on `main` at 88dc3b8)

| Step | Run(s) | Observed | Result |
|---|---|---|---|
| 1 failure | probe 49622861814, responder 49622900725 | issue #130, `synthetic_test_failure` | PASS |
| 2 timeout | probe 49622869508 (GitHub: `cancelled`), responder 49623154716 | issue #134, conclusion shown as `timed_out (GitHub reported cancelled)` | PASS |
| 3 re-delivery | dispatch 49623650487 | comment on #130, no new issue | PASS |
| 4 re-run | probe 49622861814 attempt 2, responder 49623699887 | comment on #130, no new issue | PASS |
| 5 success | probe 49623664633, responder 49623697960 | responder skipped, no issue | PASS |
| 6 no loop | all responder runs after the merge | none triggered by the responder itself | PASS |

Event delivery seen in the first minutes after the merge, none of these named in
the responder: Workflow lint, Autonomy Control Contract CI, Research Workspace CI,
Browser E2E, QA Coverage Probe. Successful runs were skipped as designed.

The reconciliation sweep also opened incidents for failures from the three hours
before the merge (issues #131 to #143: AST RAG, Cloud Autonomy Supervisor, Browser
E2E), three per responder run, which proves the backstop path live.

Defect found: seven AST RAG runs failing the same test on the same branch got
seven issues instead of one, because the failure fingerprint included pytest's
elapsed time ("in 1.43s" against "in 1.05s"). Replaying the real job logs of runs
49609862552 and 49610041534 gives different fingerprints on 88dc3b8 and the same
fingerprint after the fix, which normalizes durations. Two unit tests cover it.
Duplicate deliveries still add one comment each to the same issue; they never
open a second issue.

## 7. Remaining dependencies

- Merge the fingerprint fix (owner) so repeated failures group into one issue.
- Optional: a GitHub App or webhook receiver, if `"**"` turns out not to match
  every workflow, or to cover workflows deeper than three `workflow_run` levels.
  Not built and not operational.
- Optional: owner decision to widen the ledger allowlist if model-based RCA from the
  Mac gateway should cover workflows other than QA.
