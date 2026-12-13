# Manual Engineering Runbook (Codex-free)

This runbook is for checking out, running and validating the Research Workspace without Codex. Source changes are made on the engineering branch and reviewed through PR #5. Do not merge or deploy as part of these steps.

## 1. Get the engineering branch

The repository is private; authenticate with GitHub using your normal Git credential manager. Do not paste a personal access token into chat or commit it.

```bash
git clone https://github.com/Gagan71-71/Project.git
cd Project
git fetch origin
git checkout engineering/codex-backlog-handoff
git pull --ff-only origin engineering/codex-backlog-handoff
```

Confirm the checked-out branch and commit:

```bash
git status --short --branch
git log -1 --oneline
```

Expected branch: `engineering/codex-backlog-handoff`.

## 2. Create the local Python environment

Use Python 3.11, 3.12 or 3.13. Python 3.14 is not part of the current CI matrix.

macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
python -m playwright install chromium
```

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
python -m playwright install chromium
```

Tesseract is an optional native dependency for OCR fallback. Install it separately if you need scanned-PDF OCR.

## 3. Run the application

```bash
python -m streamlit run app.py
```

Open the localhost URL Streamlit prints, normally `http://localhost:8501`. Keep the terminal open while using the app. Stop it with Ctrl+C.

## 4. Run the full automated checks

Run these from the repository root with the virtual environment active:

```bash
DISABLE_EMBEDDINGS=1 python -m pytest -q
python -m compileall -q app.py api_server.py mcp_server.py src scripts tests
python -m pip wheel --no-deps --wheel-dir dist .
```

PowerShell equivalent for pytest:

```powershell
$env:DISABLE_EMBEDDINGS="1"
python -m pytest -q
Remove-Item Env:DISABLE_EMBEDDINGS
python -m compileall -q app.py api_server.py mcp_server.py src scripts tests
python -m pip wheel --no-deps --wheel-dir dist .
```

CI runs the full suite on Python 3.11, 3.12 and 3.13, installs Chromium and Tesseract, compiles the application and builds a wheel. A local pass does not replace the CI matrix.

## 5. Configure live network access safely

Outbound scholarly-provider, model and external-link requests fail closed unless `SYCO_PUBLIC_EGRESS_PROXY` is configured. Copy `.env.example` to `.env` and set it only to an approved operator-managed policy proxy.

The proxy must enforce public-only destinations (deny loopback, private, link-local, reserved and cloud metadata IP ranges), enforce destination policy after DNS resolution, and safely handle redirects. Application-side DNS checks are not DNS connection pinning. Do not point this setting at an arbitrary public proxy and do not disable the guard to make requests work.

Model workflows additionally require `RESEARCH_LLM_ENDPOINT`, `RESEARCH_LLM_API_KEY` and `RESEARCH_LLM_MODEL`. Keep credentials local and never commit `.env`.

## 6. Docker/Podman: only for the autonomous coding-cycle runner

Docker/Podman is not required to launch the Streamlit research application or run the ordinary Python test suite. It is required only if you deliberately run `autonomous_cycle/runner.py` with an agent command.

That runner requires:
- Docker or Podman installed and running.
- A prebuilt agent image referenced by immutable `image@sha256:<64 lowercase hex characters>`.
- `RESEARCH_AGENT_COMMAND` and `RESEARCH_AGENT_CONTAINER_IMAGE` configured locally.
- No host fallback: agent, test and benchmark commands run in a no-network, read-only-root container with only the isolated workspace writable.

The runner does not pull or build the image for you. Do not configure this until the image has been reviewed and built from trusted source. The container daemon itself is a privileged host component and requires separate security review.

## 7. What you must send back after running

Send the following output (redact usernames, local paths and any private data):

1. `git log -1 --oneline`
2. Python version: `python --version`
3. Full pytest summary and any failure traceback.
4. Whether Streamlit opens at localhost and which page fails, if any.
5. Whether browser checks launch Chromium.
6. Whether a policy proxy is available. Do not send proxy credentials or API keys.

Do not send `.env`, tokens, API keys, private papers or workspace data.

## Current verified CI baseline

At commit `6a49ca897cc0dbc315debefe00f4c6956cfc866e`, GitHub Actions run [46530162270](https://github.com/Gagan71-71/Project/actions/runs/46530162270) completed successfully:
- Python 3.11: 429 passed, 1 warning.
- Python 3.12: 429 passed, 1 warning.
- Python 3.13: 429 passed, 1 warning.
- Compile/package and wheel-build steps completed in all three jobs.

This is automated CI evidence on GitHub-hosted Ubuntu runners. It does not establish local macOS/Windows compatibility, real provider/model connectivity, proxy policy enforcement, Docker/Podman isolation, OCR accuracy on representative scans, or scientific validity of research rankings.
