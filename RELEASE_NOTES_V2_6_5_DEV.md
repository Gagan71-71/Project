# v2.6.5-dev — PRI + IASR tester package

- Consolidates PRI research-direction recommendations and IASR paper-to-intent analysis in one Streamlit app.
- Adds a direct PRI JSON export.
- Adds an IASR JSON report and flat evidence-review CSV export.
- Updates the app identity and labels to name PRI and IASR explicitly.
- Adds an external tester guide and Streamlit Community Cloud deployment guide.
- Adds a minimal Streamlit server configuration.
- Existing standard search and ranking remain independent of PRI/IASR branches.

## Implementation boundaries

PRI remains deterministic concept-profile generation; it is not model-generated synthesis. IASR remains extractive question generation and concept-normalized lexical alignment; it is not calibrated semantic similarity or model-based evidence adjudication. PDF retrieval is candidate passage retrieval only. See `TESTER_GUIDE.md`.

## Validation

Core automated suite: 80 tests passed before packaging changes. Re-run the full suite on the final package; live provider and hosted-browser tests are separate.
