# Install and run — macOS and Windows

## Requirements
- Python 3.11 or newer
- Internet connection for package installation and live scholarly-provider searches
- Install the package in editable mode from the project root so the package and CLI entry points are registered.
- Optional: an OpenAI-compatible HTTPS model endpoint, API key and model ID for AI-assisted claim extraction, project chat and semantic roadmap placement
- Optional OCR: Tesseract executable installed and available on PATH. Native digital-PDF extraction does not require Tesseract.

## macOS
1. Extract the ZIP to a folder you can write to.
2. In Finder, right-click `RUN_RESEARCH_WORKSPACE.command` and choose Open. Confirm the first-run security prompt if macOS displays one.
3. The launcher creates `.venv`, installs the project in editable mode plus the requirements file, and opens the local Streamlit application in your browser. To install manually, run `python -m pip install -e ".[app]" -r requirements.txt`, then `python -m streamlit run app.py`.
4. To enable model workflows, edit `.env` and set `RESEARCH_LLM_ENDPOINT`, `RESEARCH_LLM_API_KEY`, and `RESEARCH_LLM_MODEL`.

## Windows
1. Extract the ZIP to a folder you can write to.
2. Double-click `RUN_RESEARCH_WORKSPACE_WINDOWS.bat`.
3. The launcher creates `.venv`, installs the project in editable mode plus the requirements file, and opens the local Streamlit application in your browser. To install manually, run `python -m pip install -e ".[app]" -r requirements.txt`, then `python -m streamlit run app.py`.
4. Edit `.env` to configure the optional model endpoint and credentials.

## Data and privacy
- Projects and chats are stored locally under `data/workspace/`.
- Do not share `.env`, API keys, or private paper files in a public archive.
- Back up `data/workspace/` before moving or upgrading the application.
- AI workflows send the relevant question and selected project or extracted-paper content to the model endpoint you configure. Do not submit confidential material unless that provider is approved for it.

## Troubleshooting
- If `python3` is not found on macOS, install Python 3.11+ and rerun the launcher.
- On Windows, install the Python 3.11 launcher (`py`) and rerun the batch file.
- If dependency installation fails, open Terminal/Command Prompt in this folder, activate `.venv`, and run `python -m pip install -r requirements.txt`.
- If a port is already in use, stop the other Streamlit process or run `python -m streamlit run app.py --server.port 8502` from the activated environment.
- OCR fallback requires Tesseract in addition to the Python package dependencies.
