# Test refactor log

The per-task workflow is in `AGENTS.md`. Add new entries at the top of "Done".

## In progress

Nothing.

## Next

Follow the module order in `TEST_AUDIT.md`, starting with whatever the current task touches. Known open items:

- Private calls remain in `tests/test_providers.py`, `tests/test_engine_model_cache_wiring.py` and `tests/causal_evidence/`.
- The dead-code list in `TEST_AUDIT.md` comes from name searches only. Confirm each item before removing it.
- The CI dependency audit fails on `pillow` (CVE-2026-137940) until a fixed version is available.

## Done

| Date | What | Verification |
|---|---|---|
| 2026-12-22 | Added `scripts/select_tests.py` and the per-task workflow | Compared with per-test coverage of one full run: no missed test files across 220 source files |
| 2026-12-22 | PR #313: six test files moved toward behavior checks, two cache sidecar tests, `TEST_AUDIT.md` | Old and new tests compared on broken code for selected safeguards; one lost check restored before merge |
