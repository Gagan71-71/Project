import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.benchmark import _evaluate_rows, evaluate

class BenchmarkTests(unittest.TestCase):
    def test_precision_recall_ndcg(self):
        system = [{"title":"Relevant A"},{"title":"Irrelevant X"},{"title":"Relevant B"}]
        gold = [{"title":"Relevant A","label":2},{"title":"Irrelevant X","label":0},{"title":"Relevant B","label":2},{"title":"Relevant C","label":2}]
        result = _evaluate_rows(system, gold, (3,), gold_verified=True)
        self.assertAlmostEqual(result["metrics"]["3"]["precision_at_k"], 2/3, places=4)
        self.assertAlmostEqual(result["metrics"]["3"]["recall_at_k_within_labelled_pool"], 2/3, places=4)
        self.assertGreater(result["metrics"]["3"]["ndcg_at_k"], 0.7)

    def test_evaluation_rejects_invalid_or_empty_cutoffs(self):
        for invalid in ((0,), (-1,), (1.5,), (True,), ("10",), ()):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    evaluate([], [], invalid)

    def test_duplicate_cutoffs_are_evaluated_once(self):
        # A non-empty, explicit gold label is required before metrics are emitted.
        # Keep this fixture valid so the assertion tests cutoff deduplication,
        # not the separate fail-closed behavior for an unlabelled gold pool.
        system = [{"title": "Relevant"}]
        gold = [{"title": "Relevant", "label": 2}]
        result = _evaluate_rows(system, gold, (5, 5, 10), gold_verified=True)
        self.assertEqual(set(result["metrics"]), {"5", "10"})
        self.assertEqual(len(result["metrics"]), 2)

    def test_unverified_gold_labels_do_not_emit_metrics(self):
        result = evaluate([{"title": "Relevant"}], [{"title": "Relevant", "label": 2}], (1,))
        self.assertEqual(result["metric_status"], "unavailable_unverified_gold_labels")
        self.assertEqual(result["metrics"], {})

    def test_missing_or_invalid_labels_never_become_irrelevant_metrics(self):
        result = evaluate([{"title": "Candidate"}], [{"title": "Candidate"}, {"title": "Other", "label": "many"}], (1,))
        self.assertEqual(result["metric_status"], "unavailable_no_validated_labels")
        self.assertEqual(result["metrics"], {})
        self.assertEqual(result["invalid_or_unlabelled_gold_rows"], 2)

    def test_public_evaluator_rejects_boolean_verification_bypass(self):
        raw_gold = [{"title": "Relevant", "label": 2}]
        with self.assertRaises(TypeError):
            evaluate([{"title": "Relevant"}], raw_gold, (1,), gold_verified=True)

        result = evaluate([{"title": "Relevant"}], raw_gold, (1,))
        self.assertEqual(result["metric_status"], "unavailable_unverified_gold_labels")
        self.assertEqual(result["metrics"], {})

    def test_doi_url_and_doi_field_deduplicate(self):
        from sycophancy_search.benchmark import key
        self.assertEqual(key({"doi": "10.1000/ABC"}), key({"url": "https://doi.org/10.1000/ABC"}))

    def test_labels_outside_supported_scale_are_not_scored(self):
        result = evaluate([{"title": "Candidate"}], [{"title": "Candidate", "label": 5}], (1,))
        self.assertEqual(result["metric_status"], "unavailable_no_validated_labels")

    def test_fractional_and_conflicting_duplicate_labels_are_quarantined(self):
        result=evaluate([], [{"title":"Fractional","label":1.5},
                             {"doi":"10.1000/conflict","title":"Same","label":2},
                             {"url":"https://doi.org/10.1000/conflict","title":"Same version","label":0}], (1,))
        self.assertEqual(result["gold_pool_size"],0)
        self.assertEqual(result["conflicting_duplicate_gold_identities"],1)
        self.assertEqual(result["invalid_or_unlabelled_gold_rows"],3)

    def test_identifier_without_title_is_valid_but_unidentified_rows_are_excluded(self):
        result=_evaluate_rows([{"doi":"10.1000/a"},{"title":" "}], [{"doi":"10.1000/a","label":2}], (1,), gold_verified=True)
        self.assertEqual(result["gold_pool_size"],1)
        self.assertEqual(result["metrics"]["1"]["precision_at_k"],1.0)
        self.assertEqual(result["unidentifiable_returned_rows"],1)

    def test_malformed_doi_url_falls_back_without_crashing(self):
        from sycophancy_search.benchmark import key
        self.assertEqual(key({"title":"Fallback title","doi":"not-a-doi","url":"https://[invalid"}),"title:fallbacktitle")

    def test_unjudged_retrieved_rows_are_not_counted_as_irrelevant(self):
        result=_evaluate_rows([{"title":"Unjudged result"},{"title":"Relevant","label":2}],
                        [{"title":"Relevant","label":2},{"title":"Irrelevant","label":0}], (2,), gold_verified=True)
        metrics=result["metrics"]["2"]
        self.assertEqual(metrics["precision_at_k"],1.0)
        self.assertEqual(metrics["judged_count_at_k"],1)
        self.assertEqual(metrics["unjudged_count_at_k"],1)
        self.assertEqual(metrics["judged_coverage_at_k"],0.5)
        self.assertIsNone(metrics["ndcg_at_k"])
        self.assertEqual(metrics["ndcg_status"],"unavailable_unjudged_or_empty_top_k_or_no_relevant_gold")


    def test_doi_resolver_aliases_share_identity_across_doi_and_dx_hosts(self):
        from sycophancy_search.benchmark import key
        expected = key({"doi": "10.1000/ABC"})
        resolver_urls = (
            "https://doi.org/10.1000/ABC",
            "http://doi.org/10.1000/ABC",
            "https://dx.doi.org/10.1000/ABC",
            "http://dx.doi.org/10.1000/ABC",
            "https://www.dx.doi.org/10.1000%2FABC?utm_source=fixture#section",
            "https://doi.org:443/10.1000/ABC",
            "http://dx.doi.org:80/10.1000/ABC",
        )
        for resolver_url in resolver_urls:
            with self.subTest(resolver_url=resolver_url):
                self.assertEqual(key({"url": resolver_url}), expected)

    def test_doi_field_accepts_dx_resolver_url_and_doi_prefix(self):
        from sycophancy_search.benchmark import key
        expected = key({"doi": "10.1000/ABC"})
        self.assertEqual(
            key({"doi": "https://dx.doi.org/10.1000/ABC?source=fixture#ref"}),
            expected,
        )
        self.assertEqual(key({"doi": "DOI: 10.1000/ABC"}), expected)

    def test_lookalike_userinfo_and_nondefault_port_urls_are_not_doi_resolvers(self):
        from sycophancy_search.benchmark import key
        expected = key({"doi": "10.1000/ABC"})
        invalid_resolvers = (
            "https://doi.org.evil.example/10.1000/ABC",
            "https://user@doi.org/10.1000/ABC",
            "https://doi.org:8443/10.1000/ABC",
            "ftp://doi.org/10.1000/ABC",
        )
        for resolver_url in invalid_resolvers:
            with self.subTest(resolver_url=resolver_url):
                self.assertNotEqual(
                    key({"url": resolver_url, "title": "A separate record"}),
                    expected,
                )

if __name__ == "__main__": unittest.main()
