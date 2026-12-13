# Model-load diagnostics (2026-12-13)

Branch `feature/model-load-diagnostics-2026-12-13`, based on
`integration/formidable-roadmap-2026-12-13` @ 3ee9c66.

## Root cause

`engine._semantic_scores` and `engine._cross_encoder_scores` put model loading
(`ranker._load_semantic_model` / `_load_cross_encoder_model`) and inference
inside one broad `except Exception` that returned all-zero scores. All-zero is
also what a successful model produces for unrelated text, so the caller could not
tell "no semantic signal because the model failed" from "the model ran". The
only trace was `capability_status.semantic_model_loaded`, a heuristic
(`any(semantic_score > 0)`) that cannot tell failed from disabled from loaded with
low scores. A missing `sentence-transformers`, a failed download, a corrupt
cache or an OOM therefore ranked every search without the signal, and no
user, log or benchmark could see it.

The same function had two quieter faults that the broad `except` did not
catch, because no exception was raised:

* **Partial reranking.** `zip(indices, vals)` scored only the first
  `len(vals)` shortlist items when the model returned fewer scores than pairs.
* **NaN promoted to the top score.** `max(-20, min(20, nan))` evaluates to `20`,
  so a NaN logit became a reranker score of about 1.0, the best possible.
  Semantic NaN was silently turned into `0.0` by `max(0.0, nan)`.

The real-corpus benchmark (`benchmark/run_large_corpus_retrieval_ablation.py`)
already left out systems whose model failed to load, but it had these problems:
`import torch` at the top of `load_models()` crashed the whole run before any
report was written; error strings held a raw `str(exc)[:300]`, which can
contain Hugging Face cache paths under the user's home directory; an exception
during inference on any topic aborted the run; the reranker `zip` truncation
also applied there; and the report did not list which requested systems were
invalid or why.

## Design

New module `src/sycophancy_search/model_diagnostics.py`:

* Statuses: `loaded`, `disabled` (on purpose), `failed` (requested but
  unavailable), `not_run` (nothing to score), `not_requested`.
* `failure_diagnostic(component, model, exc, stage)` returns
  `{component, model, status, stage (load|inference), error_type, message, signal_available}`.
* `sanitize_text` removes the user's home directory, POSIX, `~` and Windows
  paths, UNC shares, URL credentials, bearer tokens, `hf_`, `sk-`, `gh*_` and
  `AKIA` tokens, and `token=`, `api_key=`, `password:` and similar values. It
  collapses whitespace and caps messages at 160 characters. It never raises,
  even when the exception's `__str__` raises.
* `sanitize_model_name` keeps hub IDs (`org/name`). For local paths it keeps
  only the final component (`<local-path>/my-model`).
* `warn_once` logs on the `sycophancy_search.models` logger once per
  (component, model) per process. `reset_warning_registry()` is a hook for tests.
* `summarize_component` collapses per-call diagnostics into one status per
  run. If any call failed, the component counts as `failed` for that run.
* `env_flag` accepts `1`, `true`, `yes` or `on`, ignoring case and surrounding
  whitespace.

Engine (`engine.py`), with additive and backward-compatible changes only:

* New `_semantic_scores_with_diagnostic` and
  `_cross_encoder_scores_with_diagnostic` return `(scores, diagnostic)`. The
  old `_semantic_scores` and `_cross_encoder_scores` wrap them and still return
  plain lists.
* Disabled on purpose: `DISABLE_EMBEDDINGS` (existing) and the new
  `DISABLE_RERANKER` produce `disabled` with no warning. `use_embeddings=False`
  and `use_reranker=False` are recorded as `disabled` with the matching reason.
  `DISABLE_EMBEDDINGS` still does not disable the reranker; that behaviour is
  unchanged.
* Load and inference stages are separate `try` blocks. Output is
  all-or-nothing: a wrong vector or score count, or any NaN or infinite value,
  gives all zeros plus a `failed` diagnostic rather than a partly scored set.
* An empty candidate list or empty shortlist returns `not_run` and does not
  load the model.
* The ranker caches are untouched, so failed loads are still not cached and
  are retried on the next call.
* `run_search` result has a new `model_diagnostics` key:
  `{semantic, reranker, warnings, degraded}`. `capability_status` gains
  `semantic_ranking_status`, `reranker_status`, `semantic_ranking_available`,
  `reranker_available` and `model_ranking_degraded`. Model failures are **not**
  added to `errors`, because benchmarks count `errors` as provider errors.

UI (`app.py`, 2 lines): shows each `model_diagnostics.warnings` entry with
`st.warning`, for example "Semantic ranking unavailable: ...".

Real-corpus benchmark (`benchmark/run_large_corpus_retrieval_ablation.py`):

* `load_models()` reports a torch or sentence-transformers import failure as
  `failed` with stage `import` for every requested model, instead of crashing.
  All error strings pass through `model_error()` (exception type plus a
  sanitized message).
* `invalid_systems_from_model_status()` fails closed. Every system that
  depends on a model that is not `loaded` is invalid.
* `checked_embed_scores` and `checked_rerank_scores` validate output count and
  finiteness. `rerank_scores` now raises on a short or non-finite output
  instead of applying it partially. An inference failure on **any** topic makes
  every system that depends on that model invalid for the whole run, which
  keeps the comparison paired. That system's rows are removed from
  `rankings.csv` (earlier topics included), and blind-pool records found only
  by invalid systems are removed.
* Report changes:
  * `systems[name]` gains `valid` and `status` (`VALID` or
    `INVALID_MODEL_UNAVAILABLE`), plus `invalid_reasons`. Invalid systems get
    `None` for every comparison metric.
  * New top-level `invalid_systems` and `model_comparison_status`
    (`COMPLETE` or `PARTIAL_MODEL_FAILURE`).
  * New `retrieval_design.requested_ranking_variants`.
  * `retrieval_design.ranking_variants` still lists only the systems that
    actually ranked, as before, so the shard-merge consistency check keeps its
    meaning.
* The run's overall `status` does not change: BM25 and any valid model
  systems are still eligible for adjudication.

`benchmark/score_large_corpus_adjudication.py` skips rankings for any system
listed in the run report's `invalid_systems`, as a second safeguard, and
records them in `excluded_invalid_systems`.

`benchmark/run_100_topic_baseline.py` records `model_diagnostics` and
`model_ranking_degraded` for each topic, and adds
`model_ranking_degraded_topics` to its final summary.

## Test coverage

`tests/test_model_load_diagnostics.py`: 226 collected cases. No real model is
ever loaded; `sentence_transformers` and `torch` are replaced through
monkeypatch.

| Type | Cases | What is covered |
|---|---:|---|
| unit | 38 | Load failures for each of 10 exception types (ImportError, ModuleNotFoundError, OSError, FileNotFoundError, PermissionError, ConnectionError, RuntimeError, MemoryError, ValueError, TypeError), times 2 components. Inference failures for 5 types, times 2 components. Missing package. 7 partial or mid-batch failures: short embedding batch, NaN embedding row, second batch OOM, short reranker output, NaN logit, inf logit, generator raising mid-batch. |
| edge | 34 | Empty paper list (model not loaded). Empty shortlist. Single paper. Model name changes between calls. 9 truthy and 7 falsy `DISABLE_EMBEDDINGS` values. 4 `DISABLE_RERANKER` values. `DISABLE_EMBEDDINGS` does not disable the reranker. 6 model-name sanitization cases. |
| property | 98 | `len(scores) == len(papers)` and every score finite and in [0, 1], over 6 sizes, 4 modes and 2 components. 12 injected secret or path strings never appear in diagnostics (2 components), in model names, in warning text, or in report JSON. Warning emitted once over 1, 2, 5 and 25 calls (2 components). One warning per distinct (component, model). No warning on success or disable. Messages bounded to one line. |
| determinism | 8 | Repeated calls give identical scores and diagnostics, over 4 modes and 2 components. |
| integration | 32 | `run_search` carries `model_diagnostics` and the new `capability_status` fields in 8 scenarios. Failure in one call marks the run failed. `run.json` serialization. Benchmark `invalid_systems_from_model_status` (6 cases). `load_models` without torch. Sanitized load errors. `checked_rerank_scores` and `checked_embed_scores` (9 cases). End-to-end benchmark `main()` in 4 cases: all loaded; failed load; inference failure on a later topic invalidating the whole system; all models failed leaving BM25 only. Scorer excludes invalid systems. |
| regression | 8 | Successful semantic and cross-encoder scores match the previous formula exactly. Legacy wrappers return lists. Failed load not cached and retried (2 components). Successful load cached (2 components). Existing `capability_status` keys kept. |
| gap | 8 | Regression tests for the gaps below. |

## Gaps found and fixed

| # | Symptom | Root cause | Fix | Regression test |
|---|---|---|---|---|
| 1 | Model load or inference failure gives silent all-zero scores | Broad `except Exception: return zeros` | Separate load and inference stages; structured `failed` diagnostic; warn once; surfaced in `model_diagnostics`, `capability_status` and UI | `test_unit_load_failure_is_recorded_with_exception_type`, `test_integration_search_result_carries_model_diagnostics` |
| 2 | Reranker scores only part of the shortlist when the model returns fewer scores | `zip(indices, vals)` truncates silently | Length check gives `RerankerShapeMismatch` and all zeros | `test_gap_short_reranker_output_is_not_partially_applied` |
| 3 | NaN reranker logit becomes the highest score (about 1.0) | `min(20, nan)` returns 20 | Finiteness check gives `NonFiniteScores` | `test_gap_nan_logit_is_not_promoted_to_top_rerank_score` |
| 4 | NaN embedding similarity silently becomes 0 | `max(0.0, nan)` returns 0.0 | Finiteness check | `test_unit_partial_failure_mid_batch_fails_closed_to_all_zero[NanEmbed]` |
| 5 | Search crashes when a model exception's `__str__` raises (found while testing) | Diagnostic built with `str(exc)` inside the handler | `_safe_str` | `test_gap_unprintable_exception_does_not_crash_search`, `test_gap_benchmark_model_error_survives_unprintable_exception` |
| 6 | Benchmark crashes before writing any report when torch or sentence-transformers is missing | Top-level `import torch` in `load_models` | Import failure marks every model `failed` with stage `import` | `test_integration_benchmark_load_models_without_package_marks_all_failed` |
| 7 | Benchmark report can leak home-directory cache paths or tokens | Raw `str(exc)[:300]` | `model_error()` with `sanitize_text` | `test_integration_benchmark_load_error_is_sanitised` |
| 8 | Benchmark inference failure on one topic aborts the run, and a short reranker output was applied partially | No per-system guard; `zip` truncation | `checked_*_scores`; fail closed for the system across all topics | `test_integration_benchmark_inference_failure_on_later_topic_invalidates_whole_system`, `test_gap_benchmark_rerank_scores_rejects_short_output` |
| 9 | `DISABLE_EMBEDDINGS=" 1 "` or `on` not honoured | No strip; truthy set lacked `on` | `env_flag` | `test_edge_disable_embeddings_truthy_variants` |
| 10 | An empty candidate list still loads, or tries to download, the model | No early return | `not_run` before load | `test_edge_empty_paper_list_does_not_load_model` |
| 11 | A local `EMBEDDING_MODEL` path would expose the home directory in diagnostics | Model name reported verbatim | `sanitize_model_name` | `test_property_secret_model_name_never_leaks` |

## Limitations

* Sanitization uses patterns. It covers the common token formats, home
  directories and absolute paths, but it cannot guarantee that an unusual
  secret format inside an exception message is removed. Only exception type,
  stage and a 160-character message are kept.
* The legacy `capability_status.semantic_model_loaded` and
  `cross_encoder_loaded` heuristics (`any(score > 0)`) are unchanged for
  compatibility. They can still report `False` for a model that loaded but
  scored everything 0. The new `*_status` fields are the authoritative ones.
* "Once per process" warning deduplication is keyed on the sanitized model
  name. Two different local paths with the same final directory name share
  one warning, although the diagnostics are still recorded for each call.
* `DISABLE_EMBEDDINGS` does not disable the reranker. Environments that want
  no model loads (CI, e2e) should also set `DISABLE_RERANKER=1`; until then a
  reranker that cannot load is recorded as `failed`, which is accurate.
* The benchmark fails closed per system, not per run. A run where every model
  failed is still `AWAITING_BLIND_HUMAN_ADJUDICATION` for BM25, with
  `model_comparison_status = PARTIAL_MODEL_FAILURE`. The merge step
  (`merge_large_corpus_shards.py`) already refuses shards whose model
  fingerprints differ; it does not yet read `invalid_systems` directly.
* The 100-topic baseline runner records degradation but does not change topic
  status.

## Defect fixes 2026-12-13

### DEFECT-2 (high): credential spellings reached `run.json`

* **Root cause.** The key/value pattern in `model_diagnostics._REDACTIONS` began
  with `\b(token|api[_-]?key|secret|...)`. In a snake_case or upper-case name
  (`access_token`, `HUGGING_FACE_HUB_TOKEN`, `OPENAI_API_KEY`, `client_secret`)
  the keyword is preceded by `_`, which is a word character, so there is no
  word boundary and nothing matched. For `Authorization: Basic X` the value
  group consumed only the scheme word `Basic` and kept the credential. The
  redactor was written against a handful of example strings and nothing
  enumerated the spellings real libraries print; separately, the
  systematic-review export had its own key-only redactor, so coverage drifted
  between the two.
* **Fix.** A single shared helper, `src/sycophancy_search/secret_redaction.py`
  (`redact_text`, `redact_secrets`, `is_secret_key`), now holds all secret
  rules. `sanitize_text` calls it before path scrubbing; `_REDACTIONS` keeps
  only the path patterns. Coverage:
  * `key=value` / `key: value` where the key *contains* a secret word, matched
    with a non-alphanumeric lookbehind so `_`/`-` prefixes work
    (`HUGGING_FACE_HUB_TOKEN=`, `client_secret=`, `aws_access_key_id=`,
    `passwd=`, `private-key=`, `Cookie=`). Colon pairs with a bare word value
    (`Secret: a survey of ...`) are left alone so prose survives.
  * `Authorization` / `Proxy-Authorization` headers: the scheme
    (Basic/Bearer/Digest/Token/...) *and* the credential are replaced.
  * URL userinfo, credential query parameters (`access_token`, `key`, `sig`,
    `X-Amz-Signature`, ...), bare `Bearer` tokens.
  * Observation O-5 is closed too: bare JWTs (`eyJ...`), `glpat-`, `xoxb-`/
    `xoxp-`, `github_pat_`, `sk_live_`/`sk_test_`, `AIza...`, `npm_`, `ASIA...`,
    in addition to the existing `hf_`, `sk-`, `gh?_` and `AKIA` prefixes.
    Prefix patterns require realistic lengths so `sk-learn` is not redacted.
* **Tests.** The five `test_defect2_secret_in_model_error_reaches_saved_run`
  cases in `tests/test_product_strength_cross_feature.py` now pass normally
  (strict xfail removed). `tests/test_secret_redaction_and_prisma_fixes.py`
  adds 27 secret formats checked through both `redact_text` and
  `sanitize_text`, 13 benign prose/ID/DOI strings that must be returned
  unchanged, key-name variants in both directions, and nesting.
* **Remaining limitation.** Redaction is still pattern-based: an unknown token
  format with no secret-named key next to it is not detected.
