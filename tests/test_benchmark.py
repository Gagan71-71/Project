import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.benchmark import evaluate

class BenchmarkTests(unittest.TestCase):
    def test_precision_recall_ndcg(self):
        system = [{"title":"Relevant A"},{"title":"Irrelevant X"},{"title":"Relevant B"}]
        gold = [{"title":"Relevant A","label":2},{"title":"Irrelevant X","label":0},{"title":"Relevant B","label":2},{"title":"Relevant C","label":2}]
        result = evaluate(system, gold, (3,))
        self.assertAlmostEqual(result["metrics"]["3"]["precision_at_k"], 2/3, places=4)
        self.assertAlmostEqual(result["metrics"]["3"]["recall_at_k_within_labelled_pool"], 2/3, places=4)
        self.assertGreater(result["metrics"]["3"]["ndcg_at_k"], 0.7)

if __name__ == "__main__": unittest.main()
