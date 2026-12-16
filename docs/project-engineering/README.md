# Prompt-driven autonomous engineering (ChatGPT → Project → judge → notification)

One explicit prompt sent from ChatGPT becomes a durable task, is implemented and verified
on GitHub-hosted runners, is reviewed by an independent LLM judge bound to the exact patch,
and ends in exactly one of two notifications: **READY FOR MERGE** or **HUMAN INTERVENTION
REQUIRED**. Nothing is ever merged or deployed automatically. The Mac and Ollama are not
required.

Setup: [CHATGPT_ACTION_SETUP.md](CHATGPT_ACTION_SETUP.md). Contract: [openapi.yaml](openapi.yaml).

## Data flow

```
ChatGPT (Custom GPT, explicit "Send to Project", fine-grained token: Issues only)
   │ POST /repos/Gagan71-71/Project/issues   "[project-task] …" + ```project-submission JSON
   ▼
Project Prompt Intake (.github/workflows/project-prompt-intake.yml, trusted code from main)
   │ allowlisted author + OWNER/COLLABORATOR role · schema v1 · 24 h replay window
   │ credential scan (reject, redact the public issue, close it) · size limits · NFC
   │ idempotency key = sha256(repo, submission_id) · content-hash dedup
   ▼
Durable queue  (autonomous-state branch, autonomous_control/runtime/queue.json, schema v2)
   │ fetch/apply/push with retries (state_sync) · leases bound to one run id · ≤3 attempts
   │ ≤1 engineering task running · audit history · tasks are never deleted
   ▼
Project Engineering Task (.github/workflows/project-engineering-task.yml, ubuntu-24.04)
   claim     lease the task, pin the base SHA
   implement Claude Code (subscription OAuth) with Read/Edit/Write/Glob/Grep + read-only git;
             writes plan.md before editing; synthetic_e2e tasks use a deterministic executor
   guard     protected paths, secrets, skip/xfail, removed asserts, deleted tests, size, diff --check
   verify    no secrets, read-only token: apply the exact patch, compileall, full pytest
   judge     separate Claude session, Read/Write only, structured verdict; deterministic gate
   publish   (approved, or high-risk for the owner) branch project/task-eng-<id>, DRAFT PR,
             dispatch Research Workspace CI + Browser E2E on that branch
   finalize  record evidence; retry (bounded) / block; HUMAN INTERVENTION notice if blocked;
             start merge readiness for a published PR
   ▼
Project Merge Readiness (.github/workflows/project-merge-readiness.yml, API only)
   dispatched by finalize (waits up to 50 min for required CI), or on completion of
   required CI that a person's push started on a project/task-eng-* branch:
   stale   PR head ≠ judged head → approval void, re-judge (≤2 times, then escalate)
   pending required CI still running on that head → keep waiting; past 50 min → escalate
   ready   all required CI green on that exact head + judge approval bound to the patch
           → mark PR ready for review, READY FOR MERGE notice (no merge)
   failed  → HUMAN INTERVENTION notice
   ▲
Cloud Autonomy Supervisor (event-driven, no schedule)
   started when Prompt Intake completes, when finalize or merge readiness could not deliver
   a notice, or by hand; backstop: dispatch queued engineering work that has no run, retry
   undelivered notices (READY retries capped at 3). Expired leases are recovered by the next
   claim; finalize runs even when earlier jobs fail or the run is cancelled.

Runs started with the workflow token (every engineering run, and CI dispatched on a task
branch) send no workflow_run event, which is why the workflows above dispatch each other
directly instead of relying on completion events.
```

Failure RCA for any of these workflows continues to come from the existing
*Causal Engine Failure Responder* (facts / inferences / hypotheses), which watches all
workflows.

## Task record

`id`, `idempotency_key`, `submission` (submission id, source, timestamp, content hash, mode,
issue number/url, submitter login), `prompt`, `context`, `acceptance_criteria`,
`classification`, `risk`, `repository`, `base_branch`, `base_sha`, `status`, `phase`,
`attempts`/`max_attempts`, `lease`, `branch`, `pr_number`/`pr_url`, `head_sha`,
`patch_sha256`, `evidence` (gate status, run URL, last failure), `judge` (verdict, confidence,
overrides, findings, rejected claims), `blocker` (the six escalation parts), `disposition`,
`notification` (key, status, attempts), `reevaluations`, `history`.

Statuses: `queued`, `running`, `retrying`, `awaiting_ci`, `blocked`, `succeeded`, `failed`,
`cancelled`. A READY FOR MERGE task is `succeeded` with disposition `ready_for_merge`.

## The judge

The coding agent never approves its own work. The judge is a second Claude session that can
only read files and write `judge.json`. Its verdict (`ready_for_merge`, `needs_changes`,
`human_intervention_required`, `insufficient_evidence`) is accepted only if it is bound to
the task id, base SHA and patch digest, reviews exactly the changed files, assesses every
acceptance criterion verbatim, and cites evidence IDs that exist in the run's manifest.
The deterministic gate (`autonomous_control/judge_policy.py`) can only make a verdict
stricter: claims that cite failed or missing evidence become `insufficient_evidence`; gate
failures, severe findings, unmet criteria or unrelated impact become `needs_changes`;
medium-risk work needs high confidence; high-risk work always goes to the owner. A new PR
commit voids the approval. Required CI on the exact head is a second, independent check.

Ollama is not used as a judge: the private gateway only exposes the CI triage/RCA contract,
and exposing a judging endpoint would need a Mac-side change. Without a working Claude
subscription token the pipeline escalates instead of approving.

## Notifications

Only the two final outcomes are sent, as comments on the intake issue (and the PR when one
exists). GitHub emails/pushes them to the issue author. Each carries a hidden
`project-notification:<key>` marker; delivery checks the marker first, so retries never
duplicate. Failed deliveries are recorded and retried by the supervisor.

Claude Duet cannot be pushed to from GitHub. To see results there, ask the Claude Duet
channel to watch the intake issues (it reads GitHub through its connector).

## Operations

- **Cancel a task:** close its intake issue.
- **Pause all engineering:** set repository variable `PROJECT_ENGINEERING_PAUSED=true`.
- **Retry:** Actions → Project Engineering Task → Run workflow (claims the next runnable task).
- **Re-check readiness:** Actions → Project Merge Readiness → Run workflow with the task id.
- **Inspect state:** `autonomous_control/runtime/queue.json` on branch `autonomous-state`.

## Safety boundaries kept

`ENABLE_CLAUDE_REPAIR` and `CODE_GATE` stay false, `AUTONOMOUS_REPAIR_LIVE_ACCEPTED` is
unchanged, nothing merges or deploys, no network or Tailscale policy changes, no paid model
APIs (`ANTHROPIC_API_KEY`/`OPENAI_API_KEY` are absent; tests enforce it), retries and
re-evaluations are bounded, the agent has no shell beyond read-only git, tests run without
secrets, and credentials are rejected at intake and redacted from notices.
