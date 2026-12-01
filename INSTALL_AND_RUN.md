# Install and run — macOS and Windows

## Requirements
- Python 3.11 or newer
- Internet connection for package installation
- Install from the repository root in a virtual environment
- Optional OCR: Tesseract executable installed and available on PATH
- Optional AI workflows: an approved OpenAI-compatible HTTPS endpoint, API key and model ID
- Optional live provider/model requests: an operator-managed public-only egress proxy configured as `SYCO_PUBLIC_EGRESS_PROXY`

## macOS
1. Extract the release ZIP or clone the repository.
2. Open Terminal in the project root.
3. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip
   ```
4. Install the application and test/runtime extras:
   ```bash
   python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
   ```
5. Install Chromium for browser checks:
   ```bash
   python -m playwright install chromium
   ```
6. Launch the application:
   ```bash
   python -m streamlit run app.py
   ```
7. Open the local URL printed by Streamlit (normally `http://localhost:8501`).

## Windows
1. Extract the release ZIP or clone the repository.
2. Open PowerShell in the project root.
3. Create and activate a virtual environment:
   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   ```
4. Install the application and test/runtime extras:
   ```powershell
   python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
   ```
5. Install Chromium for browser checks:
   ```powershell
   python -m playwright install chromium
   ```
6. Launch:
   ```powershell
   python -m streamlit run app.py
   ```

## Optional environment configuration
Copy `.env.example` to `.env`. Keep real credentials only in the local `.env`; never commit it.

For model-assisted workflows, configure:
- `RESEARCH_LLM_ENDPOINT`
- `RESEARCH_LLM_API_KEY`
- `RESEARCH_LLM_MODEL`

For live scholarly-provider, model and external-link requests, configure `SYCO_PUBLIC_EGRESS_PROXY` to an operator-managed HTTPS-capable policy proxy. It must reject loopback, private, link-local, reserved and cloud-metadata destinations and revalidate destinations after DNS resolution and redirects. Do not use an arbitrary public proxy. Without this setting, outbound requests fail closed by design; local UI, saved workspace and offline tests remain usable.

## Data and privacy
- Projects and chats are stored locally under `data/workspace/`.
- AI workflows send the relevant question and selected project or extracted-paper content to the model endpoint you configure.
- Do not submit confidential material unless the provider is approved for it.
- Back up `data/workspace/` before moving or upgrading the application.

## Troubleshooting
- If `python3` is not found on macOS, install Python 3.11+ and rerun the setup.
- On Windows, install the Python 3.11 launcher (`py`) and permit PowerShell script activation for the current user if required by your machine policy.
- If dependency installation fails, confirm that the virtual environment is active and rerun the install command.
- If port 8501 is already in use, run `python -m streamlit run app.py --server.port 8502`.
- OCR fallback requires the Tesseract executable in addition to the Python packages.
