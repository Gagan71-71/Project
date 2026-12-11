# Cloud CI operations

## Purpose

Research Workspace uses GitHub-hosted Actions for repeatable, laptop-independent validation. The low-cost configuration runs tests on pull requests and changes to the default branch. It does not provision a persistent VM or run a continuously active AI agent.

## Low-cost regression workflow

Workflow: `.github/workflows/research-workspace-ci.yml`

Triggers:
- Pull requests targeting `main`, `engineering/source-integrity-remediation` or `engineering/symlink-copy-hardening`
- Pushes to `main`
- Manual dispatch on a selected branch

It deliberately does not run on every push to every engineering branch. Work on feature branches is tested when a pull request is opened or updated. No recurring schedule is configured, avoiding idle runner consumption.

Each run:
- Tests Python 3.11, 3.12 and 3.13
- Installs app and test dependencies
- Runs the full pytest suite
- Compiles the application and package
- Builds a distributable wheel
- Retains test/build artifacts for 7 days

The workflow uses read-only repository permissions and does not require OpenAI API keys or other application secrets. It is the default background automation.

## Cost controls

- GitHub-hosted runner minutes and artifact storage are subject to the repository's GitHub plan and usage allowance. Check the repository's Actions billing/usage page; this workflow is not guaranteed to be free in every account configuration.
- No schedule, persistent VM, paid hosted database or external model endpoint is provisioned.
- Three Python versions are tested for pull requests and default-branch pushes. If Actions usage approaches the account allowance, the matrix can be reduced to one primary Python version for ordinary PRs and retain the full matrix for release validation.
- Artifact retention is 7 days to limit storage.
- Concurrency cancels superseded runs on the same ref.
- The workflow does not deploy or auto-merge.

## AI coding: Pro-first, no API automation by default

Workflow: `.github/workflows/cloud-engineering-agent.yml`

This workflow uses `openai/codex-action@v1`, which requires an OpenAI API key and can incur API charges. A ChatGPT Pro subscription login is not an API key and does not make this GitHub Actions API workflow free.

To prevent accidental charges, the workflow's engineering job is disabled unless the repository variable `ENABLE_PAID_CODEX_AGENT` is explicitly set to `true`. Do not set that variable for the low-cost configuration. The workflow also requires `OPENAI_API_KEY` if deliberately enabled.

For AI development under the Pro plan, use Codex Cloud / Codex signed in with the Pro account and assign bounded repository tasks. Those tasks use the plan's included usage and limits; they are not a continuously running agent. Start a task when work is ready, then review the proposed changes and pull request. No API key is needed for that Pro-signed-in workflow.

## How to run regression manually

1. Open the repository on GitHub.
2. Select **Actions → Research Workspace CI**.
3. Select **Run workflow** and choose the branch.
4. Inspect the Python 3.11, 3.12 and 3.13 jobs.
5. Download the evidence artifacts within the 7-day retention period.

## Security boundaries

- CI jobs execute pull-request code with read-only repository permissions.
- No production credentials are added to the regression workflow.
- Do not run untrusted code with deployment credentials.
- GitHub-hosted runners are ephemeral; they are not a persistent research database or worker queue.
- The paid Codex Action is gated off by default and does not auto-merge.
- AI-generated changes must be reviewed; green CI does not establish scientific accuracy.

## Validation evidence

- Corrected matrix run #13 (GitHub Actions run ID `46282929323`, commit `87db45cc68320e12b3c83ea199cb76997d2cff44`) passed 369 tests on each of Python 3.11, 3.12 and 3.13, including compilation and wheel build.
- Latest verified run for the cloud-agent branch before this low-cost trigger adjustment: run ID `46334071995`, commit `46eca77d062d452d633d9adc85031d0823f78c97`. All three Python matrix jobs passed; full test suite, compile and wheel build succeeded.
- These results apply to the commits stated. The current trigger/guard changes require their own pull-request CI run.
- CI success is software regression evidence, not expert validation of research relevance, synthesis correctness, live scholarly provider reliability, or production readiness.
