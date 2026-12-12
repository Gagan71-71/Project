import argparse
import csv
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmark/prepare_scientific_adjudication_dataset.py"
SPEC = importlib.util.spec_from_file_location("scientific_dataset_kit", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _case(case_id, doi, evidence_id, quote):
    return {
        "case_id": case_id,
        "doi": doi,
        "dataset_type": "real_adjudicated",
        "research_question": "Does intervention X reduce outcome Y?",
        "claim_text": "Intervention X reduced outcome Y.",
        "predicted_label": "direct_causal",
        "confidence": 0.82,
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
        "evidence_id": evidence_id,
        "exact_quote": quote,
        "source_sha256": "a" * 64,
        "page": 4,
        "section": "results",
        "char_start": 0,
        "char_end": len(quote),
        "full_text_available": True,
        "analysis_scope": "full_text",
    }


def test_freeze_and_blind_packet_omit_model_outputs(tmp_path):
    quote = "A randomized trial found that intervention X reduced outcome Y by 12%."
    cases, evidence = [], []
    for index in range(30):
        doi = f"10.1000/{index + 1}"
        eid = f"evidence-{index + 1}"
        cases.append(_case(f"case-{index + 1}", doi, eid, quote))
        evidence.append({
            "evidence_id": eid,
            "doi": doi,
            "text": quote,
            "source_sha256": "a" * 64,
            "document_sha256": "a" * 64,
            "page": 4,
            "section": "results",
        })
    cases_path, evidence_path = tmp_path / "cases.jsonl", tmp_path / "evidence.jsonl"
    split_path, packet_path = tmp_path / "split.json", tmp_path / "packet.csv"
    _jsonl(cases_path, cases)
    _jsonl(evidence_path, evidence)
    mod.freeze(argparse.Namespace(cases=cases_path, evidence=evidence_path, output=split_path, salt="test-salt-v1"))
    split = json.loads(split_path.read_text())
    assert split["leakage_audit"]["valid"] is True
    assert split["manifest_sha256"] == mod.hashlib.sha256(
        mod.json.dumps({k: v for k, v in split.items() if k != "manifest_sha256"},
                       sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    mod.packet(argparse.Namespace(
        cases=cases_path, evidence=evidence_path,
        split_manifest=split_path, output=packet_path,
    ))
    with packet_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    assert all("predicted_label" not in row and "confidence" not in row for row in rows)
    assert all(row["reviewer_id"] == "" and row["label"] == "" for row in rows)


def test_split_manifest_tampering_is_detected(tmp_path):
    quote = "A randomized trial found that intervention X reduced outcome Y by 12%."
    cases_path, split_path = tmp_path / "cases.jsonl", tmp_path / "split.json"
    _jsonl(cases_path, [_case("case-1", "10.1000/1", "e1", quote)])
    evidence_path = tmp_path / "evidence.jsonl"
    _jsonl(evidence_path, [{
        "evidence_id": "e1", "doi": "10.1000/1", "text": quote,
        "source_sha256": "a" * 64, "document_sha256": "a" * 64,
        "page": 4, "section": "results",
    }])
    mod.freeze(argparse.Namespace(cases=cases_path, evidence=evidence_path, output=split_path, salt="tamper-test"))
    split = json.loads(split_path.read_text())
    split["assignments"]["10.1000/1"] = "test"
    assert not mod.verify_split_manifest(split)



def test_frozen_case_membership_rejects_added_removed_or_reassigned_cases():
    cases = {"case-1": {"doi": "10.1000/a"}}
    frozen = {
        "case_count": 1,
        "case_id_set_sha256": mod.hashlib.sha256(b"case-1").hexdigest(),
        "case_doi_map": {"case-1": "10.1000/a"},
        "assignments": {"10.1000/a": "test"},
        "case_ids_by_split": {"train": [], "development": [], "test": ["case-1"]},
    }
    assert mod.verify_case_membership(cases, frozen)
    assert not mod.verify_case_membership({"case-1": {"doi": "10.1000/b"}}, frozen)
    assert not mod.verify_case_membership({"case-1": {}, "case-2": {}}, frozen)
    assert not mod.verify_case_membership({}, frozen)
