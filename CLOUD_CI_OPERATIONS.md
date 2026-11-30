# Cloud CI operations

## Purpose

GitHub Actions provides the first cloud execution layer for Research Workspace. It runs repeatable Python regression, compilation and wheel-build checks on GitHub-hosted Ubuntu runners. It does not provide a persistent VM, autonomous coding agent, hosted application, or continuous background process.

## Workflow

Workflow: `.github/workflows/research-workspace-ci.yml`

Triggers:
- Pull requests targeting `main` or `engineering/source-integrity-remediation`
- Pushes to `main` and `engineering/**`
- Manual dispatch from the GitHub Actions tab

Matrix:
- Python 3.11, 3.12 and 3.13
- Editable installation with app and test extras plus `requirements.txt`
- Full `pytest` suite
- Python compile check
- Wheel build
- Test/build evidence artifact retention for 14 days

The workflow uses read-only repository permissions and does not require application API keys. Live model/provider tests that require credentials are not enabled in this baseline workflow.

## How to run manually

1. Open the repository on GitHub.
2. Select **Actions**.
3. Select **Research Workspace CI**.
4. Select **Run workflow** and choose the branch to validate.
5. Inspect all three Python matrix jobs.
6. Download the evidence artifact when a job completes.

A commit or pull request should also trigger the workflow automatically. If no run appears, check whether Actions are enabled for the repository and whether organization/repository policy blocks GitHub-hosted runners.

## Permissions and cost

The workflow requests only `contents: read`. No cloud-provider account, VM, deployment secret, or paid third-party service is required for this CI design.

GitHub-hosted runner consumption, artifact storage and included minutes depend on repository visibility and the GitHub plan. Check the repository's Actions billing/usage page before increasing frequency or adding long-running browser/live-network jobs. This change does not provision infrastructure or incur a separate server charge.

## Security boundaries

- CI jobs execute untrusted pull-request code; permissions remain read-only.
- Do not add production credentials to this workflow.
- Do not run untrusted code with deployment credentials.
- Provider/model integration tests must use dedicated least-privilege test credentials and a separate protected workflow/environment if added later.
- GitHub-hosted runners are ephemeral; they are not a persistent research database or worker queue.

## Current validation status

A real GitHub-hosted matrix run (run 6, 29 Nov 2026) successfully installed the package and dependencies on Python 3.11, 3.12 and 3.13, then exposed one dependency defect: the default TF-IDF retrieval fallback imports scikit-learn, which was not declared in the base runtime dependencies. Each matrix job reported 368 passed and 1 failed. The defect was corrected by declaring `scikit-learn>=1.4.0` in both `pyproject.toml` and `requirements.txt`. The workflow now emits JUnit XML so test results are retained as downloadable artifacts. The later corrected matrix run (run 13, GitHub Actions run ID `46282929323`, commit `87db45cc68320e12b3c83ea199cb76997d2cff44`) completed successfully: **369 tests passed on each of Python 3.11, 3.12 and 3.13**. The workflow jobs, including compilation and wheel-build steps, completed successfully. This evidence applies to the source state at that commit; it does not validate later changes on the cloud-agent branch.


## Bounded cloud engineering agent

Workflow: `.github/workflows/cloud-engineering-agent.yml`

This is separate from the regression-only CI workflow. It runs on GitHub-hosted Ubuntu infrastructure after a manual **workflow_dispatch**. It does not require the user's laptop to be on.

### One-time credential setup

1. Create an OpenAI API key in the OpenAI Platform.
2. In the GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret**.
3. Name the secret exactly `OPENAI_API_KEY` and paste the key as its value.
4. Do not put the key in a file, commit, workflow YAML, issue, or chat message.

The Codex GitHub Action requires a provider API key. A ChatGPT subscription login is not automatically a GitHub Actions credential. API usage is billed separately under the API account. Set an API usage budget/alert in the OpenAI Platform before enabling runs.

### Start a cloud engineering run

1. Open **Actions → Cloud Engineering Agent**.
2. Select **Run workflow** on branch `engineering/cloud-autonomous-build-runner`.
3. The runner reads the repository's roadmap and selects one bounded incomplete milestone.
4. It runs the existing regression suite, asks Codex to implement one milestone, reruns the full suite and static checks, then opens a reviewable PR if changes pass.
5. Review the PR and its evidence. The workflow never auto-merges.

### Security and limits

- Codex runs on an ephemeral GitHub-hosted Linux runner using the action's workspace permission profile and `drop-sudo` safety strategy.
- The Codex step receives the API key through the action's secure proxy input. The GitHub write token is used only in the later publishing step.
- The agent is instructed not to change workflows, branch protections, release credentials or deployment settings.
- One manual dispatch performs one bounded engineering milestone; it is not an always-on worker or an unlimited autonomous loop.
- A new run requires a separate dispatch. A recurring schedule is intentionally not enabled until API spend limits and cadence are explicitly approved.
- CI green means automated software checks pass. It does not establish scientific accuracy or external validation.

### Current activation status

The workflow and operating prompt are committed on `engineering/cloud-autonomous-build-runner`. It is **not yet activated**: the repository secret `OPENAI_API_KEY` must be configured by the repository owner. No API key is stored in this repository or supplied by this change. After the secret is added, manually dispatch the workflow. The first cloud run is the end-to-end activation test.
