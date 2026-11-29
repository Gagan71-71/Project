import os, unittest
from unittest.mock import patch
from sycophancy_search.engine import plan_queries
from sycophancy_search.verifier import verify_relevance

class V2WorkflowTests(unittest.TestCase):
    def test_query_planner_creates_distinct_bounded_branches(self):
        docs=[
          {"title":"Sycophancy benchmark for language models","abstract":"Preference optimization and user belief calibration in LLMs.","relevance_band":"direct"},
          {"title":"Truthfulness under user pressure","abstract":"Model agreement and reinforcement learning from human feedback.","relevance_band":"direct"},
        ]
        queries=plan_queries("Sycophancy in AI",docs,max_branches=3)
        self.assertLessEqual(len(queries),3)
        self.assertTrue(all("sycophancy" in q and "language model" in q for q in queries))
        self.assertEqual(len(queries),len(set(queries)))

    @patch.dict(os.environ, {}, clear=True)
    def test_verifier_disables_cleanly_without_credentials(self):
        papers=[{"title":"Sycophancy in LLMs","relevance_score":80}]
        result,status=verify_relevance(papers,"sycophancy AI")
        self.assertFalse(status["enabled"])
        self.assertNotIn("llm_label",result[0])

if __name__=="__main__": unittest.main()
