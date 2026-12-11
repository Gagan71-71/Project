# Validation 1.8 — Autonomous Validation Edition

Run from project root:
```bash
PYTHONPATH=src:. python validation_1_8/autonomous_validation.py
PYTHONPATH=src:. pytest -q
python -m compileall -q src app.py validation_1_8
```

The offline suite exercises production ranking, URL-safety and licence-policy functions. It generates 500 controlled queries and 10,000 documents, compares engine hybrid/BM25/keyword baselines, checks 10,000 reserved-domain URLs plus 1,000 unsafe URL cases, repeats 1,000 licence-policy cases, and serializes 500 prompt-injection payloads.

**Evidence boundary:** synthetic ranking labels are not human judgments; offline URL parsing is not live availability or DNS pinning; licence fixtures are not publisher verification or legal clearance; injection serialization is not LLM robustness; no external model comparison or interactive browser test is claimed.

Results are written to `validation_1_8/results/`.
