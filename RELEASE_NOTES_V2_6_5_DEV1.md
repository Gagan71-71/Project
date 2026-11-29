# v2.6.5-dev1 — Validation 1.3

- Fixed clean-checkout pytest import configuration.
- Hardened citation graph identifier normalization and reference input parsing.
- Corrected graph coverage diagnostics for duplicate records, duplicate references, self-citations and unresolved external references.
- Optimized bibliographic coupling using an inverted reference index.
- Hardened Graphviz string escaping in the Citation Network UI.
- Versioned citation graph output schema as 1.1.
- Added regression coverage for the defects above.
- Re-ran full tests, compilation, synthetic stress and import/CLI smoke checks.

See `reports/VALIDATION_1_3_BUILD_AND_AUDIT_REPORT.md` for exact results and limitations.
