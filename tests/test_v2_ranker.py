import unittest
from sycophancy_search.ranker import bm25_scores, score_papers

class V2RankerTests(unittest.TestCase):
    def test_bm25_uses_corpus_document_frequency(self):
        docs=[{"title":"sycophancy language model","abstract":"sycophancy"},
              {"title":"sycophancy language model","abstract":"sycophancy"},
              {"title":"unrelated astronomy","abstract":"stars"}]
        scores=bm25_scores("sycophancy",docs)
        self.assertEqual(len(scores),3)
        self.assertGreater(scores[0],0)
        self.assertEqual(scores[0],scores[1])
        self.assertEqual(scores[2],0)

    def test_direct_requires_both_ai_and_sycophancy(self):
        docs=[
          {"title":"Sycophancy in large language models","abstract":"We study LLM sycophancy."},
          {"title":"Sycophancy in human relationships","abstract":"Human social behavior and conformity."}]
        out=score_papers(docs,"sycophancy AI")
        self.assertEqual(out[0]["relevance_band"],"direct")
        self.assertNotEqual(out[1]["relevance_band"],"direct")

    def test_scores_are_bounded_and_have_explanations(self):
        docs=[{"title":"LLM sycophancy benchmark","abstract":"We evaluate sycophancy in language models."}]
        out=score_papers(docs,"sycophancy in AI")
        self.assertGreaterEqual(out[0]["relevance_score"],0)
        self.assertLessEqual(out[0]["relevance_score"],100)
        self.assertTrue(out[0]["explanation"])

if __name__=="__main__": unittest.main()
