# Deploy this package to Streamlit Community Cloud

This application is already a Streamlit app. The easiest way to give an external tester a browser link is Streamlit Community Cloud.

## 1. Prepare a clean GitHub repository

1. Extract this ZIP.
2. Open the folder `advanced-search-v2.6.4-dev` (the folder containing `app.py`).
3. Create a new GitHub repository, preferably private while the project is under evaluation.
4. Upload/push the **contents** of this folder to the repository root. `app.py`, `requirements.txt`, `src/`, `data/`, and `.streamlit/` must be at the repository root level; do not upload an extra enclosing folder layer.
5. Confirm `requirements.txt` is in the repository root beside `app.py`.

## 2. Deploy

1. Sign in at https://share.streamlit.io/ using GitHub.
2. Choose **Create app** / **Deploy an app**.
3. Select the repository and branch.
4. Set the app file path to `app.py`.
5. In Advanced settings, select Python 3.11 or 3.12.
6. Deploy. Streamlit will install `requirements.txt` and provide a `*.streamlit.app` URL.

Official instructions: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app

## 3. Configure optional provider credentials

The app's basic provider integrations can run without user-supplied secrets, subject to provider rate limits. Optional integrations may require credentials. Never put API keys in source code or commit them to GitHub.

If a provider key is required, open the deployed app's **Manage app → Settings → Secrets** area and add only the keys the provider integration actually uses. The current code reads environment variables such as `OPENALEX_MAILTO` and `SEMANTIC_SCHOLAR_API_KEY`; inspect `src/sycophancy_search/providers.py` and `src/sycophancy_search/verifier.py` before adding any further secrets. Do not share secrets with testers.

## 4. Share with the tester

Send the deployed `https://...streamlit.app` URL and `TESTER_GUIDE.md`. Keep the GitHub repository private if you do not want to disclose the source. Configure the app's sharing/access settings according to the sensitivity of the research data and tester group.

## 5. Updating the app

Push code changes to the selected GitHub branch. Community Cloud detects repository updates and redeploys the app. Dependency changes in `requirements.txt` trigger dependency installation again.

## Deployment cautions

- `requirements.txt` includes the local ranking models (`sentence-transformers`, which pulls in
  PyTorch). The first deploy after this takes longer, and the first search downloads the two
  models (about 100 MB) from Hugging Face. If the app runs out of memory, untick the two model
  boxes under **Search controls**, or remove those two lines from `requirements.txt`.

- Community Cloud runs in a hosted Linux environment with outbound network restrictions/rate limits imposed by external scholarly providers.
- Uploaded PDFs are processed during the app session; do not treat the hosted instance as durable or confidential document storage.
- Do not upload copyrighted or restricted full text unless you have the right to process it.
- A public app URL can expose the research interface to anyone who can access it. Use repository/app access controls for a closed test.
