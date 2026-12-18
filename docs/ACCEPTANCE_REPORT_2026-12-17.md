# Acceptance report, 2026-12-17

Covers issues #213 to #217 and a status review of #218. Baseline: `main` at `4c46782d`.
The owner authorised merging on 2026-12-17. All nine pull requests below are merged. Statuses: PASS, FAIL, BLOCKED, NOT RUN, NOT IMPLEMENTED, PARTIAL.

**Decision: `PARTIALLY READY — SPECIFIC BLOCKERS REMAIN`.** The software for #213, #214 and #215 is built, joined up and
passes its tests. Its scientific accuracy on full papers has not been measured. The 25-case programme has no human labels.

> Superseded for the current programme (2026-12-17): human adjudication is no longer a required gate; see `docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md`.

## 1. Pull requests

All are merged. The heads below are the ones first reviewed. #228 and #229 were later updated with `main`; their files did not change.

| Order | PR | Issue | Head | Depends on | Hosted CI on that head |
|---|---|---|---|---|---|
| 1 | #226 Contextual reasoning | #214 | `b02aa9dc` | | 31 passed |
| 2 | #227 Causal evidence | #215 | `c5cb5bb8` | #226 | 31 passed |
| 3 | #225 Saved collections | #213 | `8e37fe31` | | 20 passed |
| 4 | #228 Analysis and exports | #213 | `4404d72b` | #225, #227 | 31 passed |
| 5 | #229 REST routes **(owner approval)** | #213 | `70dee7a4` | #228 | 20 passed |
| after #227 | #234 Group comparisons, tested on doctor-labelled trials | #215 | `1f6dcf03` | #227 | 20 passed |
| any | #230 Benchmarks | #217 | `2c545b24` | #226 | 21 passed, including the expert scoring job |
| any | #231 Facet suggestions | #216 | `95133db5` | | 31 passed |

One branch-audit job is skipped on every pull request by design. Counts include repeated runs of the same workflow.

**Combined result.** All seven, plus the open #209 and #211, were merged into a throwaway local copy with no conflicts. Full
suite: 5,678 passed, 8 failed, 79 skipped. The same 8 fail on `main` in that environment, which lacks PyMuPDF and runs as
root. #206 and #207 were not included. #234 came later; it was merged with #225 to #231 and had no new failures.

## 2. Acceptance gates

| Gate | Status | Evidence or blocker |
|---|---|---|
| Repository integrity | PASS | No commit to `main` or `party`. The only protected file touched is in #229, kept separate for approval |
| Saved collections | PASS | Create to reopen to export, tested through the app and on disk |
| Contextual reasoning | PARTIAL | Built and used by the claim checker. Weak recall on expert labels (section 4) |
| Causal evidence | PARTIAL | Built and traceable. On doctor-labelled trials, about 1 in 9 real effects it reads point the wrong way (#234) |
| Multi-facet research | PARTIAL | Articles, datasets and primary sources have live providers. Journals are partial. **No patent provider works live** |
| Provider quality | PARTIAL | 14 sources answered on the PR #207 branch; Europe PMC did not (HTTP 503) |
| Provenance | PASS | Quotes are checked against offsets; access and licence are kept; unknown stays unknown |
| Benchmark integrity | PARTIAL | Pinned data and leakage checks. Yu 2019 can only be split by sentence |
| Scientific metrics | BLOCKED | nDCG and label accuracy need human labels: 0 of 150 cases exist |
| Security | PASS | Symlink, traversal, injection, restricted-text and cross-workspace tests pass |
| Integration | PASS | Search, save, reopen, read, judge, synthesise, export |
| Regression | PASS | No new failures against `main` |
| CI | PASS | Green on all heads |
| Documentation | PASS | One guide per feature, plus this report |
| Delivery | PASS | Merged with the owner's permission. No workflow deployed anything |

## 3. Workstreams

### #213 Saved collections

| Requirement | Status |
|---|---|
| Lifecycle, organising, duplicates, concurrency, damaged files, failed writes | PASS |
| Structured extraction and cross-paper synthesis | PASS for software; accuracy not measured |
| Study guide, executive brief, evidence report, narration script | PASS |
| Editable PowerPoint | PASS in `python-pptx` and LibreOffice. Microsoft PowerPoint and Keynote: NOT RUN |
| Audio | PARTIAL. Uses `say` or `espeak` if installed. Never run with a real speech program |
| REST endpoints | Waiting for approval in #229 |

The first version of #225 had five defects, now fixed. The most serious: a workspace holding a collection made a backup that
could not be restored.

### #214 and #215

Software requirements are met, with two exceptions: tables and figures are not read, and calibration is not reported because
confidence is a rule, not a probability. #215 has now been tested on held-out articles for reading direction (#234). Contradiction
between studies and synthesis on real papers are NOT RUN.

### #216 Facets

Already on `main`: adapters for five facets, duplicate handling, ranking, access and licence classes, and the capability
matrix in `RESEARCH_SOURCE_INVENTORY.md`. Added: facet suggestions and provider contribution.

Not implemented: paging beyond one request of up to 50 results for facets other than articles.

### #217 Benchmarks

See `SCIENTIFIC_BENCHMARK_REPORT.md` in #230.

## 4. What the scientific evidence says

| Kind of evidence | Result |
|---|---|
| Expert labels, 3,061 sentences | Contextual reader macro-F1 0.576. The existing triage scores 0.695 and a published trained model 0.883 |
| Expert labels, safety | It accepted 2 of 2,354 non-causal sentences as causal evidence |
| Expert labels, trial direction (#234) | 1,215 unseen prompts: answers 55%, right 88.6% of the time when it answers, wrong direction 37 of 320 |
| Synthetic, context | 19 of 20 holdout cases |
| Synthetic, propositions | 18 of 19 holdout cases; no false support or false contradiction |
| Live providers | Metadata search works for 14 sources. Relevance was not judged |
| LLM judges | NOT RUN |

It does **not** show that a synthesis is correct on full papers, that contradictions are detected reliably in real
literature, or that participant overlap is found when papers share no identifier.

## 5. Issue #218: cloud autonomous engineering

Reviewed only. Nothing was changed or switched on.

| Part | Status | Evidence |
|---|---|---|
| Failure detection across all workflows | PASS | The responder listens to every workflow and has a 3-hour catch-up sweep. Ten incidents are open |
| Log collection, classification, duplicate handling | PASS | `docs/ci/REPO_WIDE_FAILURE_INTAKE.md`. Several incidents are still "unclassified" |
| Claude subscription sign-in | FAIL | Latest smoke test, run 49832022480, failed. The repo records a usage limit until 2026-12-18 01:00 Phoenix |
| Automatic repair | NOT RUN | Off by default behind two settings. The settings' current values could not be read in this review |
| Controlled failure test, end to end | NOT RUN | |
| Works with the Mac off | PARTIAL | Detection runs on GitHub. The Ollama gateway and the Mac proxy fallback need the Mac on. PR #207 reduces that |

**Recommendation:** do not turn on automatic repair yet. It needs a passing sign-in test and a controlled failure test first.

## 6. Open items

| Priority | Item | Blocker | Who |
|---|---|---|---|
| P1 | Label the acceptance cases. The owner asked for AI labels first; those are reported as LLM-judge results and do not meet the human-label gate | Retrieval output file, then human reviewers | Owner |
| P1 | Reduce wrong-direction readings in #215 | Engineering. Needs new unseen data to confirm, because the test split has been used | Engineering |
| P2 | One working patent provider | `USPTO_ODP_API_KEY` or EPO credentials (free registration) | Owner |
| P2 | Improve causal recall | Engineering; tune on development rows only | Engineering |
| P3 | Paging for the other facets | Engineering | Engineering |
| P3 | Open a slide export in PowerPoint and make one audio file on a Mac | A Mac with PowerPoint | Owner |
| P3 | Re-run the Claude sign-in test after the limit resets | Time | Owner |

## 7. How the parts connect

```
query -> facet suggestion -> providers -> duplicates removed -> ranking
      -> saved collection (research_maps/<project>/collections)
      -> scientific_context      reads each claim in its paper
      -> proposition_evidence    labels, compares and groups studies
      -> collection_analysis     extraction, differences, gaps
      -> collection_exports      guide, brief, report, slides, narration
```

One definition of each idea is used throughout: records come from `UnifiedResearchItem`, identity from
`scholarly_identity`, access and licence from `facets/schema.py`, and graphs from the existing causal-graph schema.

## 8. Reproduce

```bash
python -m pip install -e ".[app,test,pdf,ocr,browser]" -r requirements.txt
DISABLE_EMBEDDINGS=1 DISABLE_RERANKER=1 python -m pytest -q
python benchmark/contextual_reasoning_benchmark.py
python benchmark/causal_evidence_benchmark.py
python benchmark/expert_labelled_validation.py --datasets yu2019,scifact,trec_covid
```

Local runs in this report used Python 3.13 and a small stand-in for `filelock`, which could not be installed there. Hosted
CI used the real package on Python 3.11, 3.12 and 3.13.
