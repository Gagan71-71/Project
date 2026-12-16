# Engineering Recovery Audit — 2026-12-15

Scope: `Gagan71-71/Project` at `main` `2981d9dced706df76af12c7e099163cdc8bce4e0`, open PRs #110, #118 and #119, and the
Ollama gateway, CI and cloud-supervisor pipeline. Corrective branch: `fix/gateway-contract-recovery`, stacked on PR #119.

Every statement below is tagged by how it is known:

- **Observed**: read directly from a file, a CI log or the GitHub API during this audit.
- **Inferred**: strongly supported by observed evidence, not directly observed.
- **Not verified**: needs access this audit did not have (the Mac, the tailnet, CI artifacts, repository variables).

Access limits during this audit: no tailnet route to the Mac; GitHub Actions artifact downloads and the runners and
variables APIs were refused by the session's network proxy. So the live response JSON of acceptance run #5, the Mac's
LaunchAgent state, Ollama version and repository variable values were **not** inspected.

## Post-merge update — 2026-12-15 15:25 UTC

The owner merged the corrective PR #120 into PR #119 (14:54 UTC) and PR #119 into `main` (15:07 UTC, merge commit
`7837817`), then ran Project Mac Runner Bootstrap and Acceptance. Results, all observed from the GitHub API and job logs:

| Run | Commit | Result |
|---|---|---|
| Autonomy Control Contract CI 49571587953 (push, main) | `7837817` | success |
| Research Workspace CI 49571587782 (push, main) | `7837817` | success |
| Browser E2E 49571587943 (push, main) | `7837817` | success |
| Workflow lint 49571587990 (push, main) | `7837817` | success |
| Ollama Gateway Live Acceptance 49571587979 (push, main, 15:07, before the bootstrap) | `7837817` | failure at the new version check, as designed: "The Mac gateway reports version 1.3.1, but main expects 1.3.3" |
| Project Mac Runner Bootstrap and Acceptance 49571865232 (dispatch, 15:08) | `7837817` | success on every step: runner identity, Ollama loopback and model digests, LaunchAgent install, local unauthenticated rejection, authenticated local triage and RCA probe, tailnet Serve health, 194 focused tests |

What this settles and what it does not:

- **LaunchAgent install (RC-3, W-03): PASS.** The PR #116 launchd logic worked on its first run.
- **Correction:** before this bootstrap the Mac reported gateway **1.3.1**, not 1.3.0 as inferred earlier. Live runs #4
  and #5 therefore hit 1.3.1, which also sent triage as free-form JSON, so RC-1 stands unchanged.
- **Mac runs 1.3.3: PASS.** Live acceptance 49574954669 logged `Deployed gateway version: 1.3.3; version under test: 1.3.3`.
- **Live acceptance over the tailnet (W-04, criterion 9): PASS.** Ollama Gateway Live Acceptance 49574954669 (dispatch,
  15:22 UTC, `7837817`) passed every step: OIDC join, reachability, version check, 401 rejection, and the triage and RCA
  probe. Summary line: `status: ok`, `gateway_version: 1.3.3`, triage `engineering-triage:v4` ok, RCA
  `engineering-rca:v1` ok.
- **Reboot persistence (W-06, criterion 12): PASS.** After the owner restarted the Mac, attempt 2 of run 49574954669
  (16:16 UTC) passed every step with no manual change: `Deployed gateway version: 1.3.3`, triage and RCA both `ok`.
- **Runner identity: observed.** Every self-hosted job on record (bootstrap ×4, smoke test ×2) ran on
  `Causal-Research-Mac-Runner`. Live acceptance runs on GitHub-hosted `ubuntu-24.04` and only calls the Mac. A second,
  offline registration `MacBookAir` carries `self-hosted, macOS, ARM64`, which also matches both Mac workflows'
  `runs-on`; if it came back online it could take those jobs (W-16).
- **New finding (W-15): the event ledger rejects every automatic QA event.** Ledger run 49499465991 (08:39 UTC, `main`
  `2981d9d`) failed with `workflow name does not match the allowlisted path`. `event_normalizer.py` compares
  `workflow_run.name` with the static workflow name `Causal Engine Autonomous QA`, but GitHub sends the run's display
  title there, and `causal-engine-autonomous-qa.yml` sets a dynamic `run-name` (this run was titled `QA schedule main`).
  The check fails closed, so nothing unsafe was written, but no automatic completion event can be recorded. Not fixed in
  this audit.
- **Cloud supervisor (RC-4, W-07): unchanged.** Still 0 runs.

---

## F. Executive assessment

**What genuinely works (observed).** The application test suite is broad and green on `main` (3,367 tests pass on Python
3.12). The tailnet path from GitHub to the Mac works: OIDC login, Tailscale ping, HTTPS health and the 401 rejection of
unauthenticated calls all passed in live acceptance run #5. The RCA model passes its contract live. The repair gates are
still closed in code (`CODE_GATE: "false"` is hard-coded in `causal-engine-repair-agent.yml`).

**What is not working.**

1. The triage model fails the live contract. Every version of the gateway on `main` asked the triage model for free-form
   JSON (`format: "json"`) instead of passing the schema, so a small local model could return `supporting_evidence` as an
   object instead of a list. PR #119 fixes this by passing a schema.
2. PR #119 itself fails CI because its last commit changed `repair_authorized` from `const: false` to `enum: [false]` and
   did not update the test written one commit earlier.
3. The Mac is probably not running the code under test. The only successful Mac bootstrap installed gateway 1.3.0
   (commit `affef53`); the two later bootstraps failed while installing the LaunchAgent, and the LaunchAgent fix in PR #116
   has never been run. Live acceptance does not check which version answers.
4. The cloud supervisor has never run. It has zero runs since merge and its state branch has no queue file.

**Most important risks.** Merging PR #119 alone will not make live acceptance pass, because nothing redeploys the Mac.
Real failure logs (up to 32,000 characters of evidence) do not fit the model's 4,096-token context, which the synthetic
probe never exercises. Rapid hotfix pushes keep cancelling CI runs, so broken intermediate commits go unseen.

**What blocks reliable autonomy.** The loop has detection and diagnosis pieces, but no verified deployment step for the
Mac worker, no running supervisor, no evidence that the Mac service survives a reboot, and no proven end-to-end run on a
real failure. Repair is correctly disabled and should stay that way until those are proven.

**Shortest defensible path to the milestone.**

1. Review and merge this corrective PR into PR #119, then merge PR #119 (owner decision).
2. Run **Project Mac Runner Bootstrap** on the Mac and confirm it passes end to end (first real test of PR #116).
3. Run **Ollama Gateway Live Acceptance**; with this PR it first checks the Mac reports gateway 1.3.3, then the contract.
4. Reboot the Mac, then rerun acceptance without touching anything, to prove persistence.
5. Dispatch **Cloud Autonomy Supervisor** once by hand and confirm it initialises its queue.
6. Fix the context-budget defect (W-05) before feeding real failure logs to the gateway.

---

## A. Complete system status

| Component | Intended function | Actual implementation | Status | Evidence | Remaining work |
|---|---|---|---|---|---|
| Research workspace app | Research intake, evidence, causal search | Streamlit app, API, retrieval, Evidence Lab | PASS | Research Workspace CI #785 on `main`: success (observed) | Scientific validation gaps G-05, G-14 in `GAP_REGISTER.md` |
| Full regression suite | Guard the app | pytest, Python 3.11–3.13 | PASS | #787 on PR #119 had 1 failure; fixed by PR #120; Research Workspace CI 49571587782 on main `7837817`: success (observed) | None |
| Browser E2E | UI validation | Playwright, Chromium and WebKit | PASS | #277 on PR #119: both engines success (observed) | Native macOS/Windows (G-13) |
| Event contract | Normalise workflow events | `event_contract.py`, `event_normalizer.py` | PASS | Contract CI #222 on main (observed) | None found |
| Triage schema | Constrain triage output | `triage_json_schema` (PR #119) | PASS on main | Contract CI 49571587953 on main `7837817`: success (observed) | Live proof pending W-04 |
| Triage validator | Enforce the triage contract | `validate_triage_result` | PASS on main | Merged via PR #120 → #119 → main (observed) | None |
| RCA contract | Substantive evidence-grounded RCA | `RCA_JSON_SCHEMA`, `validate_rca_result` | PASS | RCA ok in live #5 per earlier inspection; strict validator in code (observed) | None found |
| Gateway client | Bounded, redacted evidence; validate response | `gateway_client.py` | PASS on main | Merged via PR #120 → #119 → main (observed) | None |
| Gateway auth and binding | Loopback-only, bearer auth | `127.0.0.1:8766`, HMAC compare | PASS (code); live 401 PASS | Live #5 401 step passed (observed) | None found |
| Tailscale OIDC and reachability | CI reaches the Mac privately | tailscale action, OIDC subject pinned to main | PASS | Live #5 ping and health 200 (observed) | ACL scope not verified |
| Tailscale Serve | HTTPS 443 → gateway 8766 | configured by bootstrap | PASS (reachable) | Live #5 health 200 (observed) | Config not inspected |
| Mac LaunchAgent | Persistent gateway service | plist with RunAtLoad and KeepAlive, installed by bootstrap | PASS | Bootstrap 49571865232 success; after reboot, live acceptance 49574954669 attempt 2 success (observed) | None |
| Deployed gateway version | Mac runs current main | Copied by bootstrap only | PASS | Before bootstrap 1.3.1 (live 49571587979); after bootstrap 1.3.3 (live 49574954669) (observed) | None |
| Ollama models | `engineering-triage:v4`, `engineering-rca:v1` | Digests checked by bootstrap | PARTIAL | Bootstrap #2 and #3 passed the model-digest step (observed); Ollama version not recorded anywhere | Record Ollama version |
| Live gateway acceptance | Authenticated triage and RCA probe | `ollama-gateway-live-acceptance.yml` | PASS | 49574954669: every step success, triage ok, RCA ok (observed) | Reboot rerun (W-06) |
| Squid research egress | Controlled egress on `100.115.174.34:3128` | `verify_tailscale_egress.sh` | NOT VERIFIED | Not exercised in this audit | PR #118 adjusts its port checks |
| Cloud supervisor | Durable, leased task loop | `cloud-autonomy-supervisor.yml`, `cloud_supervisor.py` | NOT IMPLEMENTED in practice | 0 runs since merge at 05:04; `autonomous-state` branch has no `queue.json` (observed) | Manual dispatch, then watch schedule |
| Failure responder and repair agent | Diagnose then propose repair | workflows gated by `ENABLE_CLAUDE_REPAIR`, `AUTONOMOUS_REPAIR_LIVE_ACCEPTED`, `CODE_GATE` | BLOCKED (by design) | `CODE_GATE: "false"` hard-coded (observed); variable values not readable | Keep disabled |
| Network recovery judge | LLM-judged allowlisted network fixes | Not found in code | NOT IMPLEMENTED | No module or workflow found | Design W-12 |
| Workflow lint | Static workflow checks | actionlint | PASS | #244 on this branch (observed) | None found |

## B. Master RCA

Ranked by severity, then confidence.

### RC-1 Triage asked for free-form JSON (live acceptance #4 and #5) — severity high, confidence high

1. **Symptom:** live acceptance probe returns `status: partial`, client exits 2.
2. **Observed evidence:** run 49472444388 log line `{"evidence_count": 2, ..., "status": "partial"}` then
   `Process completed with exit code 2`; run 49451285000 (#4) shows the same. The per-model message
   `triage supporting_evidence must be an array` sits in the response artifact, which this audit could not download; it
   comes from the owner's earlier inspection and matches the validator's exact wording.
3. **Introduced:** in the first gateway on main (`affef53`, 1.3.0). Every main version through `2981d9d` (1.3.1) calls
   `ollama_chat` for triage with no schema, so `format` falls back to `"json"`.
4. **Direct cause:** JSON mode only guarantees valid JSON, not the shape. The model returned an object where the contract
   needs a list.
5. **Systemic cause:** the contract lived in three places (prompt text, validator, RCA schema) and only RCA was given a
   machine schema. Nothing kept them in step.
6. **Contributing:** low output diagnostics; one retry with the same free-form mode.
7. **Why not caught:** unit tests replace `ollama_chat` with fakes that always return valid shapes, and no test asserted
   the triage request carried a schema.
8. **Impact:** live acceptance never passes; repair latch can never be earned.
9. **Alternatives:** output truncated at `num_predict` (would usually give "invalid JSON", not this message); Mac running
   older code (true, see RC-3, but older code has the same defect).
10. **Corrective:** PR #119 passes `triage_json_schema`. This branch adds a test that fails if triage ever goes back to
    free-form JSON, and a test that reproduces the exact live error.
11. **Preventive:** validator now checks everything the schema promises (W-02).
12. **Verification:** `test_run_triage_sends_triage_schema_not_free_form_json`,
    `test_triage_validator_reproduces_live_acceptance_5_object_instead_of_array`; live acceptance after redeploy.

### RC-2 PR #119 schema and test disagree — severity high (blocks merge), confidence high

1. **Symptom:** Contract CI #225/#226 and Research Workspace CI #787 fail on 3.11, 3.12 and 3.13.
2. **Observed:** `assert {'enum': [False], ...} == {'const': False, ...}` at `test_ollama_gateway.py:407`.
3. **Introduced:** `1528431` added the test with `const`; `d953c52`, pushed a minute later, switched the code to `enum`.
   The CI runs for both earlier commits were cancelled (#223, #224), so nobody saw a green-then-red transition.
4. **Direct cause:** one side of a paired change edited without the other.
5. **Systemic cause:** the test pinned a spelling, not the safety rule; commits pushed without running tests locally.
6. **Resolution of the open question (`const` vs `enum`):** Ollama turns a `format` schema into a grammar with
   `llama.SchemaToGrammar`, which uses llama.cpp's `json-schema-to-grammar`. That converter checks `const` and `enum` before
   `type`, and both emit the literal `false`, so on current Ollama they are equivalent. `enum: [false]` is kept because
   enum has the longer support history across converters. The Mac's Ollama version is **not verified** and is not
   recorded anywhere in the repo, so this rests on upstream source, not a live test.
7. **Corrective:** the test now checks the invariant (exactly one allowed value, and it is the boolean `False`), with
   negative cases for `true`, `0`, `"false"`, widened enums and both keywords at once. A separate test pins the chosen
   spelling, and the validator rejects any value but `False` (`True`, `0`, `None`, `"false"`, lists, objects).
8. **Verification:** Contract CI #227 on `11859f0`: 236 passed on each of 3.11, 3.12, 3.13.

### RC-3 The Mac runs whatever the last successful bootstrap installed — severity high, confidence high (facts) / medium (current version)

1. **Symptom:** acceptance results do not track code merged to main.
2. **Observed:** live acceptance checks out main but only *calls* the Mac; it never deploys. Deployment happens only in
   `project-mac-runner-bootstrap.yml`. Runs: #1 `affef53` success; #2 `35d32f6` and #3 `e6ad792` failed in "Install persistent
   authenticated gateway" with launchd errors. PR #116 (`e5d8b33`) changed the launchd replacement logic but bootstrap has
   not run since.
3. **Inferred:** live #5 hit a gateway older than main, most likely 1.3.0. Because the failed steps copy code before
   calling launchctl, the files on disk may be newer than the running process, so a reboot could change the running version.
4. **Why not caught:** health reports a version, but acceptance never compared it.
5. **Corrective (this branch):** acceptance now fails early with "the Mac gateway reports version X, but main expects Y; run
   the bootstrap" when versions differ. Gateway responses now include `gateway_version`.
6. **Verification:** NOT VERIFIED until bootstrap and acceptance are run on the Mac.

### RC-4 Cloud supervisor never ran — severity medium, confidence high (fact) / low (cause)

Observed: zero runs of `cloud-autonomy-supervisor.yml` from merge (05:04Z) to the audit check (about 05:50Z) despite a
5-minute cron; `autonomous-state` exists at `2981d9d` with no `autonomous_control/runtime/queue.json`. Cause not verified:
GitHub often delays or skips new and frequent schedules. Durable state, leases, retries and idempotency are covered by unit
tests only and are **not verified** in production. Corrective: one manual dispatch (not done here, because it pushes to
the state branch), then confirm a scheduled run follows.

### RC-5 Context budget cannot hold the evidence the gateway accepts — severity medium (latent), confidence medium

Observed: `num_ctx` is 4,096 tokens while the gateway accepts up to 32,000 characters of evidence (roughly 8,000 tokens)
plus the prompt and schema. The synthetic probe sends two short lines, so acceptance cannot reveal this. Inferred: real
failure logs will exceed the context and Ollama will cut part of the input. Not verified on the Mac. Corrective: W-05.
This branch already reports `prompt_eval_count`, `num_ctx` and `num_predict` in rejected-response diagnostics.

### RC-6 Failures were not diagnosable from the job log — severity medium, confidence high

Observed: the client printed only `status: partial`; the per-model error was only in the artifact. Corrective (this
branch): the client prints a per-model summary (status, contract error, attempts, stop reason, whether the output budget
ran out) with no model text, evidence, prompts or tokens; a test asserts nothing else leaks.

### RC-7 Triage validator weaker than its schema — severity medium, confidence high

Observed on main: triage `supporting_evidence` quotes were never checked against the evidence, item shapes were not
checked, and extra keys were accepted. Corrective (this branch): parity with the schema and exact-quote checks, the same
standard RCA already met. The client also re-validates both results itself.

### RC-8 Process: rapid hotfix pushes hide failures — severity medium, confidence high

Observed: runs #212–#224 include many cancelled runs within seconds of each other on PR branches; PR #119's broken state
was pushed as three commits in about one minute. Workflows registered from other branches (`zz-policy-probe-*`,
`ollama-gateway-ci`, `formidable-build-ci`, `egress-runner-diagnostic`, `ratification-hotfix-validation`) still show as active
though absent from main. Preventive: W-09, W-10.

**Shared vs independent causes.** RC-1 and RC-7 share one cause: the contract was not a single source of truth. RC-2 is
independent (an edit slip in the fix). RC-3 is independent and masks progress on RC-1. RC-4 and RC-5 are independent.

## C. Architecture and dependency map

```
GitHub (cloud control plane, ephemeral runners)
 ├─ Research Workspace CI / Browser E2E / Contract CI / Workflow lint  (no Mac dependency)
 ├─ Cloud Autonomy Supervisor (cron) ── state on branch autonomous-state         [never run]
 ├─ Failure responder → repair agent   (gated: ENABLE_CLAUDE_REPAIR, AUTONOMOUS_REPAIR_LIVE_ACCEPTED, CODE_GATE=false)
 └─ Ollama Gateway Live Acceptance (main only)
        │ 1. GitHub OIDC → Tailscale (subject pinned to refs/heads/main)       [TRUST BOUNDARY: identity]
        ▼
 Tailnet (WireGuard, DERP relay observed)
        │ 2. TCP 443 to 100.115.174.34 (ACL grant for tag:ci)                   [TRUST BOUNDARY: network ACL]
        ▼
 MacBook Air
  ├─ Tailscale Serve  https://gagans-macbook-air.tailf92c24.ts.net:443 → http://127.0.0.1:8766
  ├─ Gateway (LaunchAgent com.project.autonomy.ollama-gateway)             [TRUST BOUNDARY: bearer token]
  │     /health (public on tailnet)   /v1/triage (bearer, 64 KiB, 1 inference at a time)
  │     deployed ONLY by Project Mac Runner Bootstrap (self-hosted runner)   [FAILURE POINT: version drift]
  │       ▼ http://127.0.0.1:11434 (loopback only)
  └─ Ollama → engineering-triage:v4, engineering-rca:v1                       [FAILURE POINT: context and output budget]
  └─ Squid 100.115.174.34:3128 (research egress)                              [not verified]
```

Failure points seen so far, in path order: OIDC ref (run #1 era), TCP 443 ACL (run #2), triage contract (runs #4, #5),
LaunchAgent install (bootstrap #2, #3).

## D. Remaining work register

| ID | Task | Priority | Dependency | Owner/component | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| W-01 | Review and merge `fix/gateway-contract-recovery` into PR #119, then PR #119 into main | P1 | none | Owner | Contract, Research Workspace and Browser CI green on the merge commit | Done (main `7837817`, all CI green) |
| W-02 | Triage validator parity with schema | P1 | W-01 | gateway | Tests in E pass | Done (on main) |
| W-03 | Run Project Mac Runner Bootstrap with PR #116 logic | P0 | W-01 | Mac / launchd | Bootstrap job green; Mac `/health` reports 1.3.3 | Done (49571865232; 1.3.3 confirmed by 49574954669) |
| W-04 | Live acceptance against redeployed gateway | P0 | W-03 | acceptance workflow | Version check, 401, triage ok, RCA ok, digests present | Done (49574954669) |
| W-05 | Fit evidence to the context budget | P1 | none | gateway | Max-size evidence probe returns valid triage; `prompt_eval_count` below `num_ctx`; either raise `num_ctx` after measuring Mac memory or cap evidence tokens | Open |
| W-06 | Reboot persistence test | P0 | W-04 | Mac | After reboot, without manual steps, acceptance passes | Done (49574954669 attempt 2) |
| W-07 | First supervisor run | P1 | none | cloud supervisor | Manual dispatch creates `queue.json`; a scheduled run follows within an hour; a lease and a retry are recorded | Not started |
| W-08 | Record Ollama version in bootstrap evidence and health checks | P2 | W-03 | bootstrap | Version appears in the bootstrap summary | Open |
| W-09 | Stop pushing several commits per minute on PR branches; run `pytest tests/autonomous_control` before push | P2 | none | process | No cancelled-then-red pattern on next three PRs | Open |
| W-10 | Disable stale workflow registrations (`zz-policy-probe-*` and others not on main) | P3 | none | Owner | Actions list matches files on main | Open |
| W-11 | Real-failure fixture set (recorded model outputs, valid and invalid) for the gateway | P2 | W-04 | tests | At least 10 recorded responses replayed in CI | Open |
| W-12 | Design the bounded network-recovery judge (allowlist, snapshot, rollback, audit, escalation) | P3 | W-07 | design | Written design reviewed by owner; nothing enabled | Not implemented |
| W-13 | PR #118 (Tailscale port check) review | P2 | none | Owner | Its CI already green (#786, #276) | Awaiting review |
| W-14 | M0/M1 acceptance checklist in `autonomous_control/ACCEPTANCE_CRITERIA.md` is mostly unticked | P2 | W-04, W-07 | control plane | Each box backed by a linked run | Open |
| W-16 | Offline runner `MacBookAir` matches the Mac workflows' labels | P2 | none | Owner | Remove the stale runner, or require `project-autonomy` in `runs-on` | Open |
| W-15 | Event ledger rejects automatic QA events: name check compares the run's display title with the static workflow name | P1 | none | `event_normalizer.py` | A scheduled QA completion is recorded on `autonomous-ledger`; path and repository checks stay strict | Fix in PR #122 (green, unmerged) |

## E. Repair and validation evidence

**Branch:** `fix/gateway-contract-recovery` (base: `fix/gateway-triage-structured-output`, PR #119).
**Fix commit:** `11859f0a66` (report commit follows on the same branch).

Files changed:

- `autonomous_control/ollama_gateway.py` — validator parity, safe diagnostics, `gateway_version` in responses, version 1.3.3.
- `autonomous_control/gateway_client.py` — re-validates both results, per-model log summary.
- `.github/workflows/ollama-gateway-live-acceptance.yml` — deployed-version check before the probe.
- `tests/autonomous_control/test_ollama_gateway.py`, `tests/autonomous_control/test_gateway_client.py` — 13 new test functions and 1 rewritten (32 new test cases in total).
- this report.

Tests run (observed results):

| Where | What | Result |
|---|---|---|
| Local, PR #119 head `d953c52` | `pytest tests/autonomous_control` | 1 failed, 161 passed (reproduces CI) |
| Local, `11859f0`, Python 3.11 / 3.12 / 3.13 | `pytest tests/autonomous_control .github/ci` + `compileall` | 236 passed each; compile ok |
| Local | `actionlint` on the changed workflow | ok |
| CI Autonomy Control Contract #227 (`11859f0`) | 3.11, 3.12, 3.13 | success, 236 passed each |
| CI Workflow lint #244 (`11859f0`) | actionlint | success |
| CI Research Workspace #788 (`11859f0`, dispatched) | full regression 3.11–3.13, focused, native browser | success; 3,400 passed, 28 skipped on each Python version |
| CI Browser E2E #278 (`11859f0`, dispatched) | Chromium, WebKit | success on both engines |

CI runs inspected: Live acceptance #1 49449317070, #2 49450225702, #4 49451285000, #5 49472444388; Contract CI #222,
#223–#226; Research Workspace #785, #786, #787; Browser E2E #275, #276, #277; Mac bootstrap #1 49448951233,
#2 49460814931, #3 49462520120.

### Completion criteria (from the brief)

| # | Criterion | Status |
|---|---|---|
| 1 | Original failure explained | PASS — mechanism shown in code and reproduced in a unit test; live artifact not read |
| 2 | Triage contract enforced | PASS (branch) |
| 3 | RCA contract enforced | PASS |
| 4 | Regression tests pass | PASS (contract and full suites) |
| 5 | All Python versions pass contract suite | PASS (3.11, 3.12, 3.13) |
| 6 | Research Workspace CI passes | PASS (#788 on `11859f0`) |
| 7 | Browser E2E passes | PASS (#278 on `11859f0`) |
| 8 | Client validates the complete response | PASS (branch) |
| 9 | Live acceptance passes on updated gateway | PASS — run 49574954669 |
| 10 | Model identity and digest checks pass | PASS — client re-validated both models in 49574954669 |
| 11 | Auth and unauthenticated rejection | PASS in live #5 (older deployment) |
| 12 | Restart and persistence | PASS — acceptance passed after a Mac reboot (49574954669 attempt 2) |
| 13 | Repair remains disabled | PASS — no gate, variable or secret touched; variable values not readable here |
| 14 | No merge, deploy or network change | PASS — every merge and the bootstrap were run by the owner |

The incident is **not resolved** until criteria 9, 10 and 12 are observed.
