# v2.6.4-dev — Large-scale baseline harness

- Added a resumable 100-topic standard-search runner with per-topic and aggregate JSON/CSV exports.
- Added DOI registry audit output that is separate from ranking and never silently drops papers.
- Added blind human adjudication sheets with no automatically generated gold labels.
- Added provider/capability/error provenance and isolated topic failures.
- Added protocol defining the user's 100-topic baseline, 500 PRI cases and 500 IASR cases.
- Added tests for topic manifest integrity, stable blind IDs and export provenance.
- Validation: 80 tests passed; live provider pilot blocked by DNS resolution in this runtime.
- Frozen core v2.4.1 was not modified.
