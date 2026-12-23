"""Model-first ranking, on-topic follow-up searches, and the settings search (no downloads, no models)."""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from sycophancy_search.engine import plan_queries
from sycophancy_search.ranker import bm25_scores, model_first_scores, rerank_strength, score_papers

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "benchmark" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


upgrade = _load("ranking_upgrade_validation")
validation = _load("expert_labelled_validation")

QUESTION = "Does aspirin prevent heart attacks?"
SURVEY = {"paper_id": "survey", "title": "Aspirin and heart attacks: a patient survey",
          "abstract": "We surveyed patients about aspirin use and heart attacks."}
SYNONYM = {"paper_id": "synonym", "title": "Acetylsalicylic acid reduces myocardial infarction",
           "abstract": "In a randomised trial acetylsalicylic acid reduced first myocardial infarction."}
OFF_TOPIC = {"paper_id": "off", "title": "Rust garbage collection", "abstract": "Memory management in programming."}
PAPERS = [SURVEY, SYNONYM, OFF_TOPIC]


def _order(rows):
    return [r["paper_id"] for r in sorted(rows, key=lambda r: (r["rank_tier"], -r["relevance_score"]))]


def test_a_paper_in_other_words_can_win_when_the_models_say_so():
    rows = score_papers(PAPERS, QUESTION, semantic_scores=[0.6, 0.8, 0.0], rerank_scores=[0.05, 0.999, 0.0001])
    assert _order(rows) == ["synonym", "survey", "off"]
    best = next(r for r in rows if r["paper_id"] == "synonym")
    assert best["relevance_band"] != "irrelevant" and best["ranking_basis"] == "model_first"
    assert best["strict_relevance_label"] == "irrelevant"          # the word-only label stays visible
    assert "word overlap alone says irrelevant" in best["explanation"]


def test_word_groups_still_decide_without_models_and_on_request():
    without = score_papers(PAPERS, QUESTION)
    legacy = score_papers(PAPERS, QUESTION, semantic_scores=[0.6, 0.8, 0.0], rerank_scores=[0.05, 0.999, 0.0001], model_first=False)
    for rows in (without, legacy):
        assert _order(rows)[0] == "survey"
        assert all(r["ranking_basis"] == "word_groups" and r["relevance_band"] == r["strict_relevance_label"] for r in rows)


def test_sycophancy_topic_keeps_its_own_rules():
    papers = [{"title": "Sycophancy in large language models", "abstract": "We study sycophancy in AI language models."},
              {"title": "Neural correlates of social sycophancy", "abstract": "Human brain responses."}]
    rows = score_papers(papers, "Sycophancy in AI", semantic_scores=[0.1, 0.9], rerank_scores=[0.1, 0.99])
    assert rows == score_papers(papers, "Sycophancy in AI", semantic_scores=[0.1, 0.9], rerank_scores=[0.1, 0.99], model_first=False)
    assert rows[0]["relevance_band"] == "direct" and rows[1]["relevance_band"] == "irrelevant"


def test_labels_never_contradict_the_order():
    papers = [{"paper_id": str(i), "title": f"topic word{i}", "abstract": "aspirin heart " * (i % 4)} for i in range(40)]
    semantic = [(i * 7 % 40) / 40 for i in range(40)]
    rerank = [((i * 11 % 40) + 1) / 42 for i in range(40)]  # the reranker read all of them
    rows = score_papers(papers, QUESTION, semantic_scores=semantic, rerank_scores=rerank)
    by_tier = sorted(rows, key=lambda r: (r["rank_tier"], -r["relevance_score"]))
    scores = [r["relevance_score"] for r in by_tier]
    assert scores == sorted(scores, reverse=True)


def test_papers_the_reranker_did_not_read_stay_below_matching_ones_it_did():
    scored = model_first_scores([10.0, 10.0, 10.0], [0.5, 0.95, 0.5], [0.99, 0.0, 0.9999])
    assert scored[1][1] in {"adjacent", "irrelevant"}
    assert scored[1][0] <= min(scored[0][0], scored[2][0])


def test_rerank_strength_undoes_the_squeeze():
    assert rerank_strength(0.0) == 0.0 and rerank_strength(1.0) == 1.0
    assert rerank_strength(0.5) == pytest.approx(0.5)
    low, lower = (1 / (1 + math.exp(x)) for x in (6, 9))
    assert low - lower < 0.01 and rerank_strength(low) - rerank_strength(lower) > 0.1


def test_follow_up_searches_stay_on_the_users_topic():
    rows = score_papers(PAPERS, QUESTION)
    queries = plan_queries(QUESTION, rows)
    assert queries and all("sycophancy" not in q and "language model" not in q for q in queries)
    assert all("aspirin" in q and "heart" in q for q in queries)


def test_cached_keyword_scores_equal_the_products():
    expected = bm25_scores(QUESTION, PAPERS)
    assert upgrade.CachedBM25(PAPERS).scores(QUESTION) == pytest.approx(expected)


def test_weight_grid_and_tie_rule():
    grid = upgrade.weight_grid(("keyword", "semantic", "rerank"))
    assert len(grid) == 66 and all(sum(w.values()) == pytest.approx(1.0) for w in grid)
    lopsided, even, worse = {"a": 0.9, "b": 0.1}, {"a": 0.5, "b": 0.5}, {"a": 0.6, "b": 0.4}
    assert upgrade.pick([(lopsided, 0.800), (even, 0.799), (worse, 0.700)])[0] == even


class _Vectors:
    """Meaning model stand-in: knows that the synonym means the same as the question."""

    GROUPS = (("aspirin", "acetylsalicylic"), ("heart", "myocardial"), ("rust", "programming"))

    def encode(self, texts, **_):
        import numpy as np
        rows = np.array([[0.01 + sum(w in t.lower() for w in g) for g in self.GROUPS] for t in texts], dtype=float)
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def _scorer(_model, query, papers):
    return [0.999 if "Acetylsalicylic" in p["title"] else 0.2 for p in papers]


def test_settings_search_and_both_views_run_end_to_end():
    pytest.importorskip("numpy")
    reader = upgrade.Reader("minilm", _Vectors(), object(), {})
    index = upgrade.CachedBM25(PAPERS)
    train = [{"claim": QUESTION, "evidence": {"synonym": []}}]
    chosen = upgrade.choose_settings(reader, PAPERS, index, train, validation.ndcg_at_k, _scorer)
    assert chosen["train_ndcg@10"] == 1.0
    orders = upgrade.rank_query(reader, QUESTION, PAPERS, index.scores(QUESTION), chosen["settings"], top_k=3, scorer=_scorer)
    assert orders["new_minilm_collected"][0] == "synonym"
    assert orders["previous_shortlist"][0] == "survey"
    assert set(orders) == {"new_minilm_shortlist", "new_minilm_collected", "previous_shortlist", "previous_models_off"}


def test_shipped_settings_are_the_ones_chosen_on_train():
    from sycophancy_search import ranker
    assert ranker.MODEL_FUSION_WEIGHTS == {"keyword": 0.1, "semantic": 0.4, "rerank": 0.5}
    assert ranker.SEMANTIC_FUSION_WEIGHTS == {"keyword": 0.2, "semantic": 0.8}


def test_both_ranking_models_are_on_by_default_in_the_app():
    source = (ROOT / "app.py").read_text()
    assert '"embeddings": True, "reranker": True,' in source
    assert "exact_query_only=False" in source
    for label in ("Use local semantic embeddings", "Use local cross-encoder reranking", "Exact query baseline"):
        assert label not in source
