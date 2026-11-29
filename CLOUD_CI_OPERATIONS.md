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

A real GitHub-hosted matrix run (run 6, 29 Nov 2026) successfully installed the package and dependencies on Python 3.11, 3.12 and 3.13, then exposed one dependency defect: the default TF-IDF retrieval fallback imports scikit-learn, which was not declared in the base runtime dependencies. Each matrix job reported 368 passed and 1 failed. The defect was corrected by declaring `scikit-learn>=1.4.0` in both `pyproject.toml` and `requirements.txt`. The workflow now emits JUnit XML so test results are retained as downloadable artifacts. The corrected matrix run (run 11) is pending at the time of this update; compilation, wheel build and green regression status are not yet claimed.
