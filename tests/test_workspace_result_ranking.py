"""The workspace keeps the engine's final ordering and ranks facet records with the article records."""
import ast
from pathlib import Path

from sycophancy_search.engine import rank_merged_records
from sycophancy_search.universal_intelligence import diversify_rank

QUERY = "sleep deprivation memory consolidation"


def _row(title, abstract="", **extra):
    return {"title": title, "abstract": abstract, "keywords": [], "sources": ["x"], **extra}


def test_near_duplicate_is_moved_down_within_its_band():
    same = "sleep memory consolidation rats hippocampus replay"
    rows = [_row("A", same, rank_tier=0, relevance_score=90),
            _row("A copy", same, rank_tier=0, relevance_score=89),
            _row("B", "adolescent school timetable attention cohort", rank_tier=0, relevance_score=85),
            _row("C", same, rank_tier=1, relevance_score=99)]
    ranked, top = rank_merged_records(rows, QUERY, top_k=10)
    assert [r["title"] for r in ranked] == ["A", "A copy", "B", "C"]
    assert [r["title"] for r in top] == ["A", "B", "A copy", "C"]
    assert all(any(listed is stored for stored in ranked) for listed in top)
    assert [r["title"] for r in top] == [r["title"] for r in diversify_rank(ranked, top_k=10)]


def test_records_from_other_sources_are_ranked_against_the_articles():
    off = _row("Medieval trade routes", "salt caravans and tariffs", rank_tier=0, relevance_score=95)
    facet = _row("Sleep deprivation and memory consolidation",
                 "Sleep deprivation impaired memory consolidation.",
                 relevance_score=0.4, access_level="registry_record", access_status="registry_record")
    ranked, top = rank_merged_records([off, facet], QUERY, top_k=1, rescore=True)
    assert top[0]["title"] == facet["title"]
    assert top[0]["access_level"] == top[0]["access_status"] == "registry_record"
    assert all("rank_tier" in r and "licence_summary" in r for r in ranked)
    assert len(ranked) == 2 and len(top) == 1


def test_app_shows_the_ranked_list():
    tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_workspace_search")
    facet_hit = {"title": "Sleep deprivation and memory consolidation", "abstract": "Sleep deprivation impaired memory consolidation."}
    articles = [_row("Medieval trade routes", "salt caravans", rank_tier=0, relevance_score=95)]

    class Item:
        access_status, license_status, provider = "open", "unknown", "registry"

        def to_model_record(self):
            return _row(**facet_hit)

    import sycophancy_search.facets.search as facets
    namespace = {"run_search": lambda *a, **k: {"papers": [dict(r) for r in articles]},
                 "generate_recommendations": lambda *a, **k: [], "field_scoped_records": lambda rows, *a: rows}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "app.py", "exec"), namespace)
    original = facets.run_facet_search
    facets.run_facet_search = lambda *a, **k: {"results": [{"item": Item(), "relevance": {}}]}
    try:
        result, _ = namespace["run_workspace_search"](QUERY, {
            "run_articles": True, "provider_facets": ["primary_sources"], "iterations": 1, "per_provider": 1,
            "embeddings": False, "reranker": False, "exact": True, "top_k": 5})
    finally:
        facets.run_facet_search = original
    assert result["top_results"][0]["title"] == facet_hit["title"]
