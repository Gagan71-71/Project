import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.engine import run_search

class EngineTests(unittest.TestCase):
    @patch("sycophancy_search.engine.search_all")
    def test_iterative_expansion_and_deduplication(self, search_all):
        first = [{"title":"Sycophancy in large language models", "doi":"10.1/a", "abstract":"We study LLM sycophancy, RLHF, preference optimization, truthfulness and user beliefs.", "source":"OpenAlex"}]
        second = [{"title":"Sycophancy benchmark for language models", "doi":"10.1/b", "abstract":"We evaluate LLM sycophancy under user pressure and preference optimization.", "source":"OpenAlex"}]
        search_all.side_effect = [(first, []), (second, [])]
        result = run_search(iterations=2, providers=["OpenAlex"], verify_records=False, use_research_dimensions=False)
        self.assertEqual(len(result["papers"]), 2)
        self.assertEqual(result["iterations_completed"], 2)
        self.assertEqual(search_all.call_count, 2)
        self.assertIn("optimization", " ".join(result["expansion_history"][0]))

    @patch("sycophancy_search.engine.search_all")
    def test_exact_query_only_does_not_execute_expansions(self, search_all):
        rows = [{"title":"Sycophancy in AI systems", "doi":"10.1/exact", "abstract":"A study of sycophancy in AI models.", "source":"OpenAlex"}]
        search_all.return_value = (rows, [], [{"provider":"OpenAlex","status":"success","records_returned":1,"http_statuses":[200],"cache_hits":0,"elapsed_ms":10}])
        result = run_search(query="Sycophancy in AI", iterations=5, providers=["OpenAlex"],
                            verify_records=False, use_embeddings=False, use_reranker=False,
                            use_llm_verifier=False, exact_query_only=True)
        self.assertEqual(search_all.call_count, 1)
        self.assertEqual(result["query_controls"]["executed_queries"], ["Sycophancy in AI"])
        self.assertEqual(result["expansion_history"], [[]])
        self.assertEqual(result["provider_summary"][0]["records_returned"], 1)
        self.assertEqual(result["engine_version"], "2.6.4-dev")

if __name__ == "__main__": unittest.main()


def test_candidate_search_text_includes_validated_causal_propositions():
    from sycophancy_search.engine import _candidate_search_text
    text = _candidate_search_text({
        "title": "Paper title",
        "abstract": "Abstract about sleep.",
        "causal_propositions": [{"normalized_text": "Caffeine intake disrupts sleep cycles."}],
    })
    assert "Caffeine intake disrupts sleep cycles." in text
