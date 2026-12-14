# QA Run — Research Disagreement Validation 1.0

- Full pytest suite: **161 passed**.
- Python compileall (`src`, `app.py`, `tests`): **passed**.
- Synthetic adversarial suite: **50 individually parametrized cases**, all passed.
- Real-literature suite: **30 original-versus-replication effect records** transcribed from Table 2 of Klein et al. (2018), all passed source-data interval and deterministic directional-triage checks.
- Extra guard tests: missing data abstention; outcome/measurement mismatch cannot be reported as direct conflict.
- Live model endpoint: **not tested**; no endpoint credentials were configured.
- Streamlit UI/browser execution: **not tested**; Streamlit is not installed in the build runtime. UI code compiled, but compilation does not prove browser functionality.
- Expert scientific adjudication: **not performed**. The 30 real records are source-table grounded and rule-checked, not an expert-labelled gold set.
- Ranking/retrieval non-interference: by design, the new module is called only in its own UI panel and does not modify retrieval or ranking functions. A dedicated end-to-end UI regression test remains outstanding.

## Interpretation
161/161 software tests passed. This confirms the explicit software assertions and the reproducibility of the CI-based triage on the transcribed table values. It does not prove universal scientific accuracy or expert agreement.
