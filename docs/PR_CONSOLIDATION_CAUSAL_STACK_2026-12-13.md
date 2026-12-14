# Causal PR stack consolidation — 2026-12-13

Branch `integrate/causal-stack-2026-12-13`, based on integration commit `2f6ea11`
(`integration/formidable-roadmap-2026-12-13`). Stack examined:

| PR | Head | Base | PR-only commits vs `2f6ea11` (no merges) |
|----|------|------|------------------------------------------|
| #20 Causal retrieval first slice | `fb4235c` | `feature/causal-evidence-intelligence` | 29 |
| #26 Causal study synthesis CI recovery | `4868220` | #20 branch | +36 on top of #20 |
| #27 Causal multi-study CI final | `4868220` (same commit as #26) | #20 branch | identical to #26 |
| #28 Release orchestration | `1c5f4d2` | #20 branch (contains #26) | +15 on top of #26 |
| #30 Release candidate | `f483ecb` | #20 branch (contains #28) | +64 on top of #28 |

All five heads share merge base `00aa8f9` with the current integration line. Only 6 of the
144 PR commits are patch-identical in `2f6ea11` (`git cherry`), but the content of the
others arrived through the "integrate causal release candidate onto updated feature base"
commits (`138f74e`, `eca3113`, `e35b742`, `bb98f1a`) and was extended afterwards
(causal_graph, causal_structure, evidence_chain, hierarchical_evidence, scientific
assurance, model diagnostics, citation-neutral ranking).

## Method

1. `git log --no-merges 2f6ea11..refs/pr/N` and `git diff <merge-base> refs/pr/N` per PR.
2. For every code/test/workflow file the PRs touch, `git diff refs/pr/N 2f6ea11` was
   inspected for lines present only in the PR (the `-` side). Every such line was traced
   to the commit in the current line that replaced it (`git log -S`).
3. Every `def test_*` in every PR head's test files was checked to exist in the current
   `tests/` tree (all do). Where a PR test body differs, the difference was checked
   (it is always a later stack commit tightening the fixture — see below).
4. Behaviour was checked by running the current tests that exercise each item.

Classification key: **(a)** already present, **(b)** superseded by a better current
implementation, **(c)** missing and valuable (ported here), **(d)** obsolete/harmful.

Documentation-only commits (ARCHITECTURE, CHANGELOG, GAP_REGISTER, HANDOFF,
IMPLEMENTATION_STATUS, MASTER_REQUIREMENTS, SECURITY_REVIEW, TEST_EVIDENCE, TEST_PLAN,
`docs/CAUSAL_EVIDENCE_PROJECT_STATUS.md`) are **(b)**: all were rewritten later and the
current versions describe the current architecture. They are not listed per commit.
`tests/tmp_api_workspace/.workspace.lock` (committed by several stack commits) is **(d)**:
a gitignored runtime artefact.

## PR #20 — Causal retrieval first slice

| PR change (commits) | Class | Where it lives now / why dropped | Tests |
|---|---|---|---|
| Source-grounded causal proposition primitives (`d16fcc6`) | a | `src/sycophancy_search/causal_propositions.py` (extended: negation-aware triage `556d3d2`) | `tests/test_causal_propositions.py` (all PR tests present) |
| Explicit causal query parser + claim alignment (`5511125`, `aab5d1a`, `1816781`) | a | `causal_propositions.parse_causal_query` / `causal_claim_alignment_score` | `test_explicit_causal_query_parser_is_narrow_and_directional`, `test_structured_claim_alignment_never_uses_keyword_cooccurrence` |
| Directional ranking in hybrid ranker and generic ranking (`8f8388b`, `aaded46`, `0f66c91`, `b1e0146`) | a | `ranker.score_papers` `causal_component` (gated on Gatekeeper-reviewed propositions since #30 `1766fe6`) | `tests/test_ranker.py` directional cases |
| PR fixtures using untyped/unreviewed claims that expected a directional boost (`test_ranker.py`, `test_causal_propositions.py` at #20 head) | d | Fail-closed policy (#30 `1766fe6`) intentionally denies boosts to untyped or unreviewed claims; the current tests use reviewed fixtures and add explicit "no boost when unreviewed" cases | `test_unreviewed_structured_claim_does_not_get_causal_direction_boost`, `test_gatekeeper_hedged_negated_or_reverse_ambiguous_claims_do_not_rank_causally` |
| Quote-validated causal paper ingestion adapter (`e9bb0be`, `2736664`) | a | `causal_ingestion.extract_causal_propositions` | `tests/test_causal_ingestion.py` |
| Validated propositions in BM25 corpus (`889ce22`, `314fd6d`) | a | `ranker._paper_text` | `test_propositions_are_included_in_bm25_search_text` |
| Propositions in semantic and cross-encoder input (`ee93bec`, `2585419`) | a/b | `engine._candidate_search_text`; model loading now cached and diagnosed (`_semantic_scores_with_diagnostic`, `_cross_encoder_scores_with_diagnostic`) | `tests/test_engine.py` |
| `venue`/`publication_type` in BM25 text and `_quality()` citation-velocity score added to relevance (#20 `ranker.py`) | d | Removed in `1b69a23` "keep citations contextual": citation counts must not be relevance/validity signals. Citation velocity is now exposed only as `citation_velocity_context` | `tests/test_ranker_model_cache_policy.py` (citation velocity is context only) |
| PDF-to-causal ingestion entry point reusing page extraction (`6e7f97e`, `0f1d87a`) | a | `causal_ingestion.ingest_pdf_causal_evidence` | `test_pdf_ingestion_entry_point_uses_existing_page_extractor` |
| Ingestion schema hardening and source hashes (`baacc51`, `47c4777`) | a | `causal_ingestion` validation | malformed-metadata tests |
| Citable `page-N` IDs for ID-less pages (`dee5c68`) | a + **c (gap)** | `causal_ingestion._derived_evidence_id` is present. **Gap found:** the PDF workspace's scientific-assurance block (added after the stack) re-derived IDs itself as `page-N` for every chunk, so two chunks of one page collided (`assess_causal_claims` is last-wins by ID) and the claim was checked against the wrong text; it also referenced `causal_paper_id`, which is only bound inside the button branch, so a rerun with a page lacking a page number raised `NameError`. **Fixed:** new `causal_ingestion.assign_source_evidence_ids` is the single derivation, used by `adjudicate_causal_propositions` and `app.py`; `causal_paper_id` is bound before the button | 4 new tests (below) |
| Provenance-checked proposition extraction in PDF workspace (`aa599cf`), recreate temp PDF (`3d2a11b`), reuse extracted pages (`fb4235c`) | b | `app.py` New Research PDF section: extraction + page-local Gatekeeper on `extracted["pages"]` (no temp file), DOI binding, deterministic assurance policy, graph projection | `tests/test_phase14_app_integration.py`, `test_gatekeeper_receives_the_exact_source_page_for_each_pdf_claim` |
| CI: causal focused job and regression matrix on GitHub-hosted runners (`8fe5bc7`, `17b7289`); Research Workspace CI on repair branches with setup-python (`bd35c53`) | b | `research-workspace-ci.yml` (`causal-slice-tests`, 3.11–3.13 matrix, `ubuntu-24.04`); `feature/**`/`repair/**` deliberately moved to `causal-engine-autonomous-qa.yml` (`a0a142c`) to avoid duplicate runs | n/a |
| Codex agent retargeted at causal branch (`74957e3`, `bfc7ef7`) | a/b | `.github/codex/roadmap-agent.md` (current wording newer) | n/a |

## PR #26 / #27 — Study-level synthesis and design-aware appraisal (same head `4868220`)

| PR change (commits) | Class | Where it lives now | Tests |
|---|---|---|---|
| Study-level synthesis with cohort safeguards (`d7679fb`, `281d687`) | a | `disagreement_engine.synthesize_study_findings` (file identical to PR) | `tests/test_causal_study_synthesis.py` (identical) |
| Map validated extraction into synthesis contract (`30c9708`, `fc29a30`) | a | `disagreement_engine.study_finding_from_extraction` | same |
| Direction validation and accounting (`1dcccc7`, `03b6f87`); within-study descriptor disagreement (`798ba1e`, `36a0dc8`) | a | same module | same |
| Conservative design-aware RoB routing (`ca5d3e3`, `d2930c1`, `f161f41`, `67a11f0`) | a | `study_appraisal.py` (identical) | `tests/test_study_appraisal.py` (identical) |
| Evidence Lab reviewer-confirmed synthesis UI, RoB guidance, PDF digest for stable identity, multi-paper corpus (`157692d`, `61d2a56`, `db17325`, `4769261`) | a | `app.py` Evidence Lab "Study-level synthesis (reviewer-confirmed)" | `tests/test_streamlit_navigation.py` (`df3a6ea`, `865a29a`, `68dac5b` tests all present) |
| Navigation smoke asserting 8 sections | b | Current app has 9 sections (adds Scientific Assurance); test updated accordingly | `tests/test_streamlit_navigation.py` |

## PR #28 — Release orchestration

| PR change (commits) | Class | Where it lives now / why dropped | Tests |
|---|---|---|---|
| Query-time bounded abstract extraction before reranking; app toggle (`57fbdc6`, `9a22083`, `4f3922a`) | a | `engine.run_search(causal_extraction_client=…, causal_extraction_limit=…)`; New Research "Extract causal relationships from retrieved abstracts" | `tests/test_engine.py` |
| Association/hypothesis claims get no direction boost (`59680c7`, `16c7bba`) | a | `causal_claim_alignment_score` | `test_association_and_hypothesis_claims_do_not_satisfy_causal_direction_queries` |
| Contextual Gatekeeper adjudication and gating of directional ranking (`4ff0a4d`, `928a616`, `1e0721f`, `08eae73`, `97b1421`, `84e117f`, `ed3a051`) | a/b | `causal_ingestion.adjudicate_causal_propositions` (now page-local and also emits `causal_graph`/`causal_structure`). #28's `if claim_type:` gate (untyped claims still boosted) is superseded by #30's fail-closed gate | `tests/test_causal_ingestion.py` gatekeeper tests |
| Display Gatekeeper verdicts in app (`1c5f4d2`) | a | `app.py` result expanders (shipped without a test) | new `test_research_search_saves_gatekeeper_summary_and_displays_verdicts` |
| `formidable-build-ci.yml` (focused, 3.11–3.13 regression, app integration + native browser smoke, static/security, package smoke, debugger, gate) (`fe8a998`) | b | Removed in `a0a142c` and replaced by `causal-engine-autonomous-qa.yml` (resolve + focused + regression matrix + app-integration + native-browser + static-security with pip-audit/bandit + package + ci-selfcheck + summary, all `ubuntu-24.04`) and `causal-engine-failure-responder.yml` + `.github/ci/failure_debugger.py` for the debugger. Re-adding it would duplicate CI; not added | n/a |
| `.github/codex/formidable-debugger.md` (`7626672`) | a | present, identical | n/a |

## PR #30 — Release candidate

| PR change (commits) | Class | Where it lives now / why dropped | Tests |
|---|---|---|---|
| Preserve Gatekeeper summary when saving papers (`a250dcb`) | a | `app.py` save-to-project key list includes `causal_gatekeeper_summary` (shipped without a test) | new `test_research_search_saves_gatekeeper_summary_and_displays_verdicts` |
| Hedged/negated/ambiguous and failed verdicts cannot rank (`049a1c8`, `244381a`) | a | `causal_claim_alignment_score` | `test_failed_gatekeeper_verdict_remains_pending_and_cannot_affect_ranking` |
| Gatekeeper fixtures use generated evidence IDs (`68295f3`) | a | tests | present |
| Uploaded-PDF Gatekeeper, page-local context, metrics split (`3ef4875`, `c1afa7c`, `b33e01d`, `7aa2a4e`, `a179108`, `58cbabb`) | a | `adjudicate_causal_propositions` source lookup (now via `assign_source_evidence_ids`); app metrics "Quote-validated claims" / "Gatekeeper reviewed" | `test_gatekeeper_receives_the_exact_source_page_for_each_pdf_claim` |
| Fail closed for untyped/unreviewed propositions (`1766fe6`, `fbf1eac`, `cede237`, `5a30e47`) | a | `causal_claim_alignment_score` | present |
| Abstain on mixed forward+reverse evidence, explain in ranker (`879a495`, `c000e3d`, `20f5168`, `bf867bf`) | a | `causal_propositions` / `ranker` | `test_mixed_forward_and_reverse_causal_claims_abstain_from_directional_ranking` + ranker case |
| Native browser smoke for causal search and Evidence Lab (`1ed9863`, `1ff448e`) | b | `tests/e2e/test_causal_research_browser.py`; current version opens the collapsed "Search controls" expander (the PR's visibility assertion could never pass and was masked by a skip) and asserts the toggle is opt-in | runs in `research-workspace-ci.yml` `native-browser` and autonomous QA |
| CI: pin `ubuntu-24.04`, native Playwright job, schedule targets application branch, expression-safe job IDs (`5c14fca`, `5fca1c3`, `0de3008`, `6ac284c`, `510a033`, `81f1439`, `153e085`) | b | `causal-engine-autonomous-qa.yml` (`resolve` job targets `vars.QA_TARGET_BRANCH`; `RUN_NATIVE_BROWSER_E2E=1` only in the browser job) and `research-workspace-ci.yml` | n/a |

## Ported in this consolidation

* `src/sycophancy_search/causal_ingestion.py`: new public
  `assign_source_evidence_ids(pages, paper_id)` — the single evidence-ID derivation
  (explicit `evidence_id`/`chunk_id`, else `page-N`, else deterministic content hash;
  empty pages skipped exactly as extraction skips them). `adjudicate_causal_propositions`
  now uses it for page lists (behaviour unchanged). `extract_causal_propositions` keeps its
  own loop because it must still fail closed on duplicate explicit IDs; a test pins the two
  derivations together.
* `app.py`: the PDF workspace's assurance pages use the shared derivation, and
  `causal_paper_id` is bound before the extraction button. Side effect: whitespace-only pages
  are no longer counted as text pages, so `full_text_available` is `False` for a PDF with a
  blank page — the conservative direction (previously such a page counted as "text").

New tests (`tests/test_causal_ingestion.py`):

* `test_assigned_source_ids_match_the_ids_shown_to_the_extraction_model`
* `test_gatekeeper_source_lookup_uses_the_same_ids_as_extraction`
* `test_pdf_assurance_resolves_a_claim_on_the_second_chunk_of_a_page` (also asserts that
  valid provenance alone does not make an unreviewed claim eligible)
* `test_pdf_workspace_uses_shared_evidence_id_derivation`
* `test_research_search_saves_gatekeeper_summary_and_displays_verdicts` (pins #28/#30 app wiring that had no test)

No reason codes, Gatekeeper semantics, fail-closed provenance or citation-neutral ranking
were changed. No workflows were added or modified.

## Recording

#20, #26, #28 and #30 are recorded as integrated with `git merge -s ours` (in that
order): no valuable PR content remains unported. #27 has the same head commit as #26
(`4868220`), so recording #26 makes #27's head an ancestor of this branch; a separate
merge for #27 was a no-op ("Already up to date").
