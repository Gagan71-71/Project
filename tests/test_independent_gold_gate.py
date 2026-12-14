import hashlib
import json
import os
from unittest.mock import patch
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.benchmark import compare, evaluate, load_independent_gold


class IndependentGoldGateTests(unittest.TestCase):
    def _write_fixture(self, root):
        gold = root / "gold.csv"
        gold.write_text(
            "title,doi,label\n"
            "Relevant paper,10.1234/relevant,2\n"
            "Irrelevant paper,10.1234/irrelevant,0\n",
            encoding="utf-8",
        )
        manifest = {
            "schema_version": 1,
            "independent_blind_adjudication": True,
            "blinded_to_platform_rank_and_model_scores": True,
            "adjudication_complete": True,
            "independent_annotator_ids": ["reviewer-a", "reviewer-b"],
            "protocol_version": "test-protocol-v1",
            "adjudication_method": "independent_double_review_with_adjudication",
            "label_scale": {"0": "irrelevant", "1": "adjacent", "2": "direct"},
            "dataset_sha256": hashlib.sha256(gold.read_bytes()).hexdigest(),
        }
        manifest_path = root / "gold.manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return gold, manifest_path, manifest

    def test_no_gold_inputs_withhold_all_relevance_metrics(self):
        rows, metadata = load_independent_gold(None, None)
        self.assertIsNone(rows)
        self.assertEqual(metadata["status"], "unavailable_no_independent_blind_gold_manifest")
        self.assertFalse(metadata["metrics_emitted"])

    def test_valid_checksum_bound_manifest_loads_unique_complete_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            gold, manifest_path, _ = self._write_fixture(Path(directory))
            rows, metadata = load_independent_gold(gold, manifest_path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(metadata["status"], "available_manifest_checked")
        self.assertEqual(metadata["independent_annotator_count"], 2)
        self.assertIn("not authenticated", metadata["limitation"])

    def test_manifest_rejects_duplicate_json_keys_and_boolean_schema_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            raw = manifest_path.read_text(encoding="utf-8")
            raw = raw.replace('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,', 1)
            manifest_path.write_text(raw, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                load_independent_gold(gold, manifest_path)

            manifest["schema_version"] = True
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "schema_version 1"):
                load_independent_gold(gold, manifest_path)

    def test_manifest_rejects_duplicate_or_malformed_annotator_ids_and_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            manifest["independent_annotator_ids"] = ["reviewer-a", "reviewer-a"]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "two distinct"):
                load_independent_gold(gold, manifest_path)

            manifest["independent_annotator_ids"] = ["reviewer-a", "reviewer-b"]
            manifest["dataset_sha256"] = "z" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "64 lowercase hexadecimal"):
                load_independent_gold(gold, manifest_path)

    def test_gold_rows_are_parsed_from_the_exact_checksum_verified_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            gold, manifest_path, _ = self._write_fixture(Path(directory))
            original_read_bytes = Path.read_bytes
            gold_reads = 0

            def mutate_after_gold_read(path):
                nonlocal gold_reads
                payload = original_read_bytes(path)
                if path == gold:
                    gold_reads += 1
                    gold.write_text(
                        "title,doi,label\n"
                        "Relevant paper,10.1234/relevant,0\n"
                        "Irrelevant paper,10.1234/irrelevant,2\n",
                        encoding="utf-8",
                    )
                return payload

            with patch.object(Path, "read_bytes", new=mutate_after_gold_read):
                rows, _ = load_independent_gold(gold, manifest_path)

        self.assertEqual(gold_reads, 1)
        self.assertEqual(rows[0]["label"], "2")

    def test_loader_rejects_symlinked_gold_and_manifest_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, _ = self._write_fixture(root)
            gold_link = root / "gold-link.csv"
            manifest_link = root / "manifest-link.json"
            os.symlink(gold, gold_link)
            os.symlink(manifest_path, manifest_link)

            with self.assertRaisesRegex(ValueError, "regular non-symlink"):
                load_independent_gold(gold_link, manifest_path)
            with self.assertRaisesRegex(ValueError, "regular non-symlink"):
                load_independent_gold(gold, manifest_link)

    def test_gold_csv_rejects_duplicate_headers_and_ragged_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            gold.write_text(
                "title,title,label\n"
                "Relevant paper,Duplicate title,2\n",
                encoding="utf-8",
            )
            manifest["dataset_sha256"] = hashlib.sha256(gold.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unique, non-empty"):
                load_independent_gold(gold, manifest_path)

            gold.write_text(
                "title,doi,label\n"
                "Relevant paper,10.1234/relevant,2,extra\n",
                encoding="utf-8",
            )
            manifest["dataset_sha256"] = hashlib.sha256(gold.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inconsistent column counts"):
                load_independent_gold(gold, manifest_path)

    def test_manifest_rejects_nan_and_untrimmed_annotator_ids(self):
        # Ported from PR #16 semantics: annotator IDs must be exact, not trimmed
        # into a match, and non-finite JSON constants are not valid manifests.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            manifest["independent_annotator_ids"] = ["reviewer-a", " reviewer-b"]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "trimmed"):
                load_independent_gold(gold, manifest_path)

            manifest["independent_annotator_ids"] = ["reviewer-a", "reviewer-b"]
            raw = json.dumps(manifest).replace('"schema_version": 1', '"schema_version": 1, "x": NaN', 1)
            manifest_path.write_text(raw, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                load_independent_gold(gold, manifest_path)

    def test_missing_inputs_keep_existing_error_message(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, _ = self._write_fixture(root)
            with self.assertRaisesRegex(ValueError, "must both exist"):
                load_independent_gold(root / "absent.csv", manifest_path)
            with self.assertRaisesRegex(ValueError, "regular non-symlink"):
                load_independent_gold(root, manifest_path)

    def test_manifest_validated_gold_is_immutable_and_raw_lists_stay_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            gold_path, manifest_path, _ = self._write_fixture(Path(directory))
            validated, _ = load_independent_gold(gold_path, manifest_path)
            with self.assertRaises(TypeError):
                validated.rows[0]["label"] = "0"
            with self.assertRaises(AttributeError):
                validated._rows = ()

        raw = [{"title": "Relevant paper", "doi": "10.1234/relevant", "label": 2}]
        result = evaluate([{"title": "Relevant paper", "doi": "10.1234/relevant"}], raw, ks=(1,))
        self.assertEqual(result["metric_status"], "unavailable_unverified_gold_labels")
        self.assertEqual(result["metrics"], {})

    def test_manifest_rejects_single_reviewer_and_unblinded_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            manifest["independent_annotator_ids"] = ["reviewer-a"]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "two distinct"):
                load_independent_gold(gold, manifest_path)

            manifest["independent_annotator_ids"] = ["reviewer-a", "reviewer-b"]
            manifest["blinded_to_platform_rank_and_model_scores"] = False
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "blinding"):
                load_independent_gold(gold, manifest_path)

    def test_manifest_rejects_incomplete_adjudication_and_checksum_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            manifest["adjudication_complete"] = False
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "completed adjudication"):
                load_independent_gold(gold, manifest_path)

            manifest["adjudication_complete"] = True
            manifest["dataset_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                load_independent_gold(gold, manifest_path)

    def test_manifest_rejects_duplicate_identity_or_unlabelled_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold, manifest_path, manifest = self._write_fixture(root)
            gold.write_text(
                "title,doi,label\n"
                "Relevant paper,10.1234/relevant,2\n"
                "Duplicate paper,10.1234/relevant,0\n",
                encoding="utf-8",
            )
            manifest["dataset_sha256"] = hashlib.sha256(gold.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unique"):
                load_independent_gold(gold, manifest_path)

            gold.write_text(
                "title,doi,label\n"
                "Relevant paper,10.1234/relevant,2\n"
                "Unlabelled paper,10.1234/unlabelled,\n",
                encoding="utf-8",
            )
            manifest["dataset_sha256"] = hashlib.sha256(gold.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid explicit"):
                load_independent_gold(gold, manifest_path)

    def test_compare_requires_manifest_before_emitting_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ours = root / "ours.csv"
            baseline = root / "baseline.csv"
            ours.write_text("title,doi\nRelevant paper,10.1234/relevant\n", encoding="utf-8")
            baseline.write_text("title,doi\nRelevant paper,10.1234/relevant\n", encoding="utf-8")
            result = compare(str(ours), str(baseline), None)
            self.assertEqual(result["ours"]["metrics"], {})
            self.assertEqual(
                result["ours"]["metric_status"],
                "unavailable_no_independent_blind_gold_manifest",
            )
            gold, _, _ = self._write_fixture(root)
            with self.assertRaisesRegex(ValueError, "Both an independent gold CSV and its manifest"):
                compare(str(ours), str(baseline), str(gold))

    def test_compare_uses_only_manifest_checked_gold(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ours = root / "ours.csv"
            baseline = root / "baseline.csv"
            ours.write_text("title,doi\nRelevant paper,10.1234/relevant\n", encoding="utf-8")
            baseline.write_text("title,doi\nIrrelevant paper,10.1234/irrelevant\n", encoding="utf-8")
            gold, manifest_path, _ = self._write_fixture(root)
            result = compare(
                str(ours),
                str(baseline),
                str(gold),
                ks=(1,),
                gold_manifest_path=str(manifest_path),
            )
        self.assertEqual(result["independent_gold_evaluation"]["status"], "available_manifest_checked")
        self.assertEqual(result["ours"]["metrics"]["1"]["precision_at_k"], 1.0)
        self.assertEqual(result["baseline"]["metrics"]["1"]["precision_at_k"], 0.0)


if __name__ == "__main__":
    unittest.main()
