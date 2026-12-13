#!/usr/bin/env python3
"""Prepare and validate a DOI-held-out, independently adjudicated dataset.

Commands:
  freeze   Freeze DOI-grouped splits before model evaluation.
  packet   Export a blinded reviewer packet (never includes model predictions).
  evaluate Validate human reviews/adjudication and score only eligible test cases.

Inputs are human/source records. This tool never invents papers, labels, reviewers,
qualifications, confidence values, or adjudication decisions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.scientific_assurance import (
    adjudicate_reviewer_labels,
    assign_doi_heldout_splits,
    evaluate_adjudicated_cases,
    build_reproducibility_manifest,
    validate_claim_provenance,
    validate_doi_split_leakage,
    _canonical_doi,
)

LABELS = {
    "direct_causal", "empirical_effect", "causal_effect_estimate",
    "association", "association_correlation", "null_no_effect",
    "hypothesis_speculation", "reverse_direction", "insufficient_or_ambiguous",
}
REVIEW_FIELDS = [
    "case_id", "reviewer_id", "label", "confidence_0_to_1", "rationale",
    "qualified_expert", "qualification_basis", "independence_attested",
    "conflict_of_interest_declared", "conflict_details",
]
ADJUDICATION_FIELDS = [
    "case_id", "reviewer_id", "label", "confidence_0_to_1", "rationale",
    "qualified_expert", "qualification_basis", "independence_attested",
    "conflict_of_interest_declared", "conflict_details",
]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise SystemExit(f"{path}:{line_no}: each JSONL row must be an object")
            rows.append(row)
    return rows


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def truth(value: Any) -> bool:
    return str(value or "").strip().lower() in {"true", "yes", "y", "1"}


# Explicit "no conflict" statements. Anything else in conflict_details is a
# disclosed conflict. Free text is never echoed (it may hold personal data).
NO_CONFLICT_STATEMENTS = {"none", "no conflict", "no conflicts", "none declared"}


def validate_human_review_row(row: dict[str, str], *, label: str) -> dict[str, Any]:
    reviewer_id = str(row.get("reviewer_id") or "").strip()
    rationale = str(row.get("rationale") or "").strip()
    if not reviewer_id or not rationale:
        raise SystemExit(f"{label}: reviewer_id and rationale are required.")
    try:
        confidence = float(row.get("confidence_0_to_1", ""))
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"{label}: confidence_0_to_1 must be numeric.") from exc
    if not 0.0 <= confidence <= 1.0:
        raise SystemExit(f"{label}: confidence_0_to_1 must be in [0, 1].")
    for field in ("qualified_expert", "independence_attested", "conflict_of_interest_declared"):
        value = str(row.get(field) or "").strip().lower()
        if value not in {"true", "false", "yes", "no", "y", "n", "1", "0"}:
            raise SystemExit(f"{label}: {field} must be an explicit yes/no attestation.")
    # conflict_of_interest_declared means "a COI declaration was completed"; it
    # does not mean "no conflict". The declaration's content is conflict_details.
    # Previously that column was never read, so a reviewer who disclosed a real
    # conflict still counted as independent and could set the gold label.
    conflict_details = str(row.get("conflict_details") or "").strip()
    if truth(row.get("conflict_of_interest_declared")) and not conflict_details:
        raise SystemExit(f"{label}: conflict_details must say 'none' or describe the conflict "
                         "when conflict_of_interest_declared is true.")
    if conflict_details and conflict_details.lower() not in NO_CONFLICT_STATEMENTS:
        raise SystemExit(f"{label}: reviewer {reviewer_id} disclosed a conflict of interest and cannot "
                         "label this case. Assign a different, unconflicted reviewer "
                         "(details withheld from output).")
    qualified = truth(row.get("qualified_expert"))
    qualification_basis = str(row.get("qualification_basis") or "").strip()
    if qualified and not qualification_basis:
        raise SystemExit(f"{label}: qualification_basis is required when qualified_expert is true.")
    return {
        "reviewer_id": reviewer_id,
        "label": str(row.get("label") or "").strip(),
        "qualified_expert": qualified,
        "independence_attested": truth(row.get("independence_attested")),
        "conflict_of_interest_declared": truth(row.get("conflict_of_interest_declared")),
        "confidence_0_to_1": confidence,
        "rationale": rationale,
    }


def verify_split_manifest(split: dict[str, Any]) -> bool:
    supplied = split.get("manifest_sha256")
    if not supplied:
        return False
    payload = {key: value for key, value in split.items() if key != "manifest_sha256"}
    actual = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return actual == supplied


def verify_case_membership(cases: dict[str, dict[str, Any]], split: dict[str, Any]) -> bool:
    if split.get("case_count") != len(cases):
        return False
    digest = hashlib.sha256("\n".join(sorted(cases)).encode()).hexdigest()
    if digest != split.get("case_id_set_sha256"):
        return False
    frozen_dois = split.get("case_doi_map")
    current_dois = {case_id: _canonical_doi(row.get("doi")) for case_id, row in cases.items()}
    if not isinstance(frozen_dois, dict) or frozen_dois != current_dois:
        return False
    assignments = split.get("assignments", {})
    split_case_ids = split.get("case_ids_by_split", {})
    flattened_ids = [case_id for case_ids in split_case_ids.values() for case_id in case_ids]
    if len(flattened_ids) != len(cases) or len(set(flattened_ids)) != len(cases):
        return False
    mapped = {
        case_id: split_name
        for split_name, case_ids in split_case_ids.items()
        for case_id in case_ids
    }
    expected = {case_id: assignments.get(doi) for case_id, doi in frozen_dois.items()}
    return mapped == expected and all(value in {"train", "development", "test"} for value in expected.values())


def verify_evidence_snapshot(path: Path, split: dict[str, Any]) -> bool:
    return hashlib.sha256(path.read_bytes()).hexdigest() == split.get("evidence_input_sha256")


def unique_cases(cases: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in cases:
        case_id = str(row.get("case_id") or "").strip()
        if not case_id or case_id in by_id:
            raise SystemExit("Every case needs a unique, non-empty case_id.")
        by_id[case_id] = row
    return by_id


def freeze(args: argparse.Namespace) -> None:
    if args.output.exists():
        raise SystemExit(f"Refusing to overwrite frozen split manifest: {args.output}")
    cases = read_jsonl(args.cases)
    unique_cases(cases)
    evidence = read_jsonl(args.evidence)
    evidence_by_id = {str(row.get("evidence_id") or ""): row for row in evidence}
    if len(evidence_by_id) != len(evidence) or "" in evidence_by_id:
        raise SystemExit("Evidence records must have unique, non-empty evidence_id values.")
    for case in cases:
        evidence_id = str(case.get("evidence_id") or "")
        source = evidence_by_id.get(evidence_id)
        if not source:
            raise SystemExit(f"Case {case.get('case_id')}: source evidence {evidence_id!r} is missing.")
        provenance = validate_claim_provenance(
            case, {evidence_id: source},
            full_text_available=case.get("full_text_available") is True,
            analysis_scope=str(case.get("analysis_scope") or "full_text"),
        )
        if not provenance.get("valid"):
            raise SystemExit(f"Case {case.get('case_id')}: source provenance failed ({provenance.get('reason')}).")
    split = assign_doi_heldout_splits(cases, salt=args.salt or secrets.token_hex(16))
    if split.get("rejected_records"):
        raise SystemExit(json.dumps({"status": "SPLIT_REFUSED", "rejected_records": split["rejected_records"]}, indent=2))
    split["case_ids_by_split"] = {
        name: [str(cases[i]["case_id"]) for i in indices]
        for name, indices in split["records_by_split"].items()
    }
    split.pop("records_by_split", None)
    split["frozen_at_utc"] = datetime.now(timezone.utc).isoformat()
    split["case_count"] = len(cases)
    split["case_doi_map"] = {
        str(row["case_id"]): _canonical_doi(row.get("doi"))
        for row in cases
    }
    split["evidence_input_sha256"] = hashlib.sha256(args.evidence.read_bytes()).hexdigest()
    split["case_id_set_sha256"] = hashlib.sha256(
        "\n".join(sorted(str(row["case_id"]) for row in cases)).encode()
    ).hexdigest()
    split["leakage_audit"] = validate_doi_split_leakage(split)
    canonical = json.dumps(split, sort_keys=True, separators=(",", ":")).encode()
    split["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
    write_json(args.output, split)
    print(json.dumps({
        "status": "FROZEN",
        "manifest": str(args.output),
        "doi_group_count": len(split["assignments"]),
        "case_counts": {k: len(v) for k, v in split["case_ids_by_split"].items()},
        "manifest_sha256": split["manifest_sha256"],
        "warning": "Freeze and archive this manifest before generating or tuning model predictions.",
    }, indent=2))


def packet(args: argparse.Namespace) -> None:
    cases = unique_cases(read_jsonl(args.cases))
    evidence = read_jsonl(args.evidence)
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    if (not verify_split_manifest(split) or not validate_doi_split_leakage(split).get("valid")
            or not verify_case_membership(cases, split) or not verify_evidence_snapshot(args.evidence, split)):
        raise SystemExit("Blinded packet refused: split manifest, case membership or source snapshot failed integrity/leakage validation.")
    assignments = split.get("assignments", {})
    evidence_by_id = {str(x.get("evidence_id") or ""): x for x in evidence}
    rows = []
    for case_id, case in sorted(cases.items()):
        doi = _canonical_doi(case.get("doi"))
        if assignments.get(doi) != "test":
            continue
        evidence_id = str(case.get("evidence_id") or "")
        source = evidence_by_id.get(evidence_id)
        if not source or _canonical_doi(source.get("doi")) != doi:
            raise SystemExit(f"Case {case_id}: source evidence missing or DOI mismatch.")
        quote = str(case.get("exact_quote") or "")
        source_text = str(source.get("text") or "")
        provenance = validate_claim_provenance(
            case, {evidence_id: source},
            full_text_available=case.get("full_text_available") is True,
            analysis_scope=str(case.get("analysis_scope") or "full_text"),
        )
        if not provenance.get("valid"):
            raise SystemExit(f"Case {case_id}: source provenance failed ({provenance.get('reason')}).")
        if not quote or quote not in source_text:
            raise SystemExit(f"Case {case_id}: exact quote is not present in source evidence.")
        rows.append({
            "case_id": case_id,
            "doi": doi,
            "research_question": case.get("research_question", ""),
            "claim_text": case.get("claim_text", ""),
            "evidence_id": evidence_id,
            "exact_quote": quote,
            "source_text": source_text,
            "page": source.get("page", ""),
            "section": source.get("section", ""),
            "reviewer_id": "",
            "label": "",
            "confidence_0_to_1": "",
            "rationale": "",
            "qualified_expert": "",
            "qualification_basis": "",
            "independence_attested": "",
            "conflict_of_interest_declared": "",
            "conflict_details": "",
        })
    if not rows:
        raise SystemExit("No test-split cases with DOI-matched exact source quotations were found.")
    fields = list(rows[0])
    write_csv(args.output, fields, rows)
    print(json.dumps({
        "status": "BLINDED_PACKET_EXPORTED",
        "case_count": len(rows),
        "output": str(args.output),
        "excluded_fields": ["predicted_label", "model_confidence", "model_name", "system_identity"],
        "instruction": "Distribute identical packet copies independently; do not reveal model outputs or reviewer identities to other reviewers.",
    }, indent=2))


def evaluate(args: argparse.Namespace) -> None:
    cases = unique_cases(read_jsonl(args.cases))
    evidence = read_jsonl(args.evidence)
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    if (not verify_split_manifest(split) or not validate_doi_split_leakage(split).get("valid")
            or not verify_case_membership(cases, split) or not verify_evidence_snapshot(args.evidence, split)):
        raise SystemExit("Evaluation refused: split manifest, case membership or source snapshot failed integrity/leakage validation.")
    frozen_at = datetime.fromisoformat(str(split.get("frozen_at_utc", "")).replace("Z", "+00:00"))
    model_started = datetime.fromisoformat(args.model_run_started_at.replace("Z", "+00:00"))
    if frozen_at.tzinfo is None or model_started.tzinfo is None:
        raise SystemExit("Both split-freeze and model-run timestamps must include a timezone.")
    if model_started <= frozen_at:
        raise SystemExit("Held-out evaluation refused: model run must start after the DOI split was frozen.")
    assignments = split.get("assignments", {})
    test_cases = []
    for case_id, case in cases.items():
        doi = _canonical_doi(case.get("doi"))
        if assignments.get(doi) == "test":
            if case.get("dataset_type") != "real_adjudicated":
                raise SystemExit(f"Case {case_id}: dataset_type must be explicitly real_adjudicated.")
            test_cases.append(case)
    if not test_cases:
        raise SystemExit("No DOI-held-out test cases found.")
    test_ids = {str(row["case_id"]) for row in test_cases}

    reviews = []
    for row in read_csv(args.reviews):
        if row.get("case_id") not in test_ids:
            continue
        validated = validate_human_review_row(row, label=f"Review {row.get('case_id')}")
        label = validated["label"]
        if label not in LABELS:
            raise SystemExit(f"Invalid or missing reviewer label for case {row.get('case_id')}.")
        reviews.append({
            "case_id": row.get("case_id"),
            "reviewer_id": validated["reviewer_id"],
            "label": label,
            "qualified_expert": validated["qualified_expert"],
            "independence_attested": validated["independence_attested"],
            "conflict_of_interest_declared": validated["conflict_of_interest_declared"],
        })
    adjudications: dict[str, Any] = {}
    if args.adjudications.is_file():
        for row in read_csv(args.adjudications):
            if row.get("case_id") not in test_ids:
                continue
            validated = validate_human_review_row(row, label=f"Third-reviewer adjudication {row.get('case_id')}")
            label = validated["label"]
            if label not in LABELS:
                raise SystemExit(f"Invalid third-reviewer label for case {row.get('case_id')}.")
            if row["case_id"] in adjudications:
                raise SystemExit(f"Duplicate third-reviewer adjudication for case {row['case_id']}.")
            adjudications[row["case_id"]] = {
                "reviewer_id": validated["reviewer_id"], "label": label,
                "qualified_expert": validated["qualified_expert"],
                "independence_attested": validated["independence_attested"],
                "conflict_of_interest_declared": validated["conflict_of_interest_declared"],
            }
    primary_ids_by_case: dict[str, set[str]] = {}
    primary_labels_by_case: dict[str, list[str]] = {}
    seen_primary_submissions: set[tuple[str, str]] = set()
    for row in reviews:
        submission = (row["case_id"], row["reviewer_id"])
        if submission in seen_primary_submissions:
            raise SystemExit(f"Case {row['case_id']}: duplicate submission from reviewer {row['reviewer_id']}.")
        seen_primary_submissions.add(submission)
        primary_ids_by_case.setdefault(row["case_id"], set()).add(row["reviewer_id"])
        primary_labels_by_case.setdefault(row["case_id"], []).append(row["label"])
    for case_id, reviewer_ids in primary_ids_by_case.items():
        if len(reviewer_ids) > 2:
            raise SystemExit(f"Case {case_id}: exactly two primary reviewers are permitted.")
    for case_id, adjudication in adjudications.items():
        primary_ids = primary_ids_by_case.get(case_id, set())
        if len(primary_ids) != 2:
            raise SystemExit(f"Case {case_id}: third-reviewer adjudication requires two primary reviewers.")
        if adjudication["reviewer_id"] in primary_ids:
            raise SystemExit(f"Case {case_id}: third reviewer must be distinct from both primary reviewers.")
        if len(set(primary_labels_by_case.get(case_id, []))) == 1:
            raise SystemExit(f"Case {case_id}: third-reviewer adjudication is only permitted for a disagreement.")
    reviewer_result = adjudicate_reviewer_labels(reviews, adjudications=adjudications)
    gold_by_id = {row["case_id"]: row for row in reviewer_result["adjudicated"]}
    unresolved_ids = {str(row.get("case_id")) for row in reviewer_result.get("unresolved", [])}
    for case_id in sorted(test_ids - set(gold_by_id) - unresolved_ids):
        reviewer_result["unresolved"].append({
            "case_id": case_id,
            "reason": "no_reviewer_submissions",
        })
    scored_cases = []
    for case in test_cases:
        gold = gold_by_id.get(str(case["case_id"]))
        if not gold:
            continue
        scored = dict(case)
        scored.update({
            "gold_label": gold["gold_label"],
            "adjudication_status": gold["adjudication_status"],
        })
        scored_cases.append(scored)
    result = evaluate_adjudicated_cases(
        scored_cases,
        split_manifest=split,
        reviewer_adjudication=reviewer_result,
        evidence_records=evidence,
    )
    model_config_sha256 = hashlib.sha256(args.model_config.read_bytes()).hexdigest()
    prompt_text = args.prompt_file.read_text(encoding="utf-8")
    prompt_sha256 = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    if not args.model_id.strip() or not args.research_question.strip():
        raise SystemExit("model_id and research_question are required for reproducibility.")
    if len(args.code_revision) < 40 or any(ch not in "0123456789abcdef" for ch in args.code_revision.lower()):
        raise SystemExit("code_revision must be a full hexadecimal commit SHA.")
    paper_by_doi = {}
    for row in test_cases:
        doi = _canonical_doi(row.get("doi"))
        paper_by_doi.setdefault(doi, {"doi": doi, "title": row.get("paper_title", "")})
    source_documents = [{
        "doi": _canonical_doi(row.get("doi")),
        "sha256": row.get("source_sha256") or row.get("document_sha256"),
        "access_scope": "full_text" if row.get("page") else "unspecified",
    } for row in evidence]
    try:
        package_version = importlib.metadata.version("sycophancy-ai-research-search")
    except importlib.metadata.PackageNotFoundError:
        package_version = "unknown"
    reproducibility = build_reproducibility_manifest(
        research_question=args.research_question,
        papers=list(paper_by_doi.values()),
        evidence_rows=evidence,
        source_documents=source_documents,
        model={"model_id": args.model_id, "config_sha256": model_config_sha256},
        prompts={"evaluation_prompt": prompt_text},
        parameters={"model_run_started_at": args.model_run_started_at, "evaluation_scope": "doi_heldout_test"},
        software_versions={"python": sys.version.split()[0], "package": package_version},
        code_revision=args.code_revision,
        random_seed=args.random_seed,
    )
    all_test_cases_adjudicated = len(scored_cases) == len(test_cases)
    result["all_test_cases_adjudicated"] = all_test_cases_adjudicated
    result["test_case_count"] = len(test_cases)
    if not all_test_cases_adjudicated:
        result["scientific_acceptance_eligible"] = False
    args.output.mkdir(parents=True, exist_ok=True)
    write_json(args.output / "reviewer_adjudication.json", reviewer_result)
    write_jsonl(args.output / "heldout_adjudicated_cases.jsonl", scored_cases)
    write_json(args.output / "scientific_evaluation.json", result)
    write_json(args.output / "reproducibility_manifest.json", reproducibility)
    write_json(args.output / "dataset_manifest.json", {
        "schema_version": "formidable-scientific-adjudication-dataset-v1",
        "dataset_type": "real_adjudicated",
        "case_count": len(scored_cases),
        "test_doi_count": len({str(row.get("doi", "")).lower() for row in test_cases}),
        "split_manifest_sha256": split.get("manifest_sha256"),
        "model_run_started_at": args.model_run_started_at,
        "model_id": args.model_id,
        "model_config_sha256": model_config_sha256,
        "prompt_sha256": prompt_sha256,
        "code_revision": args.code_revision,
        "random_seed": args.random_seed,
        "reproducibility_manifest_sha256": reproducibility.get("manifest_sha256"),
        "review_input_sha256": hashlib.sha256(args.reviews.read_bytes()).hexdigest(),
        "case_input_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
        "evidence_input_sha256": hashlib.sha256(args.evidence.read_bytes()).hexdigest(),
        "scientific_acceptance_eligible": result.get("scientific_acceptance_eligible") is True,
        "limitations": [
            "Reviewer qualification, independence and conflict declarations are attestations, not externally verified credentials.",
            "A DOI split manifest does not prove absence of tuning leakage unless it was frozen before model evaluation.",
            "Only adjudicated cases with valid source provenance contribute to metrics.",
        ],
    })
    print(json.dumps({
        "status": result.get("status"),
        "case_count": result.get("case_count", 0),
        "unresolved_cases": len(reviewer_result.get("unresolved", [])),
        "scientific_acceptance_eligible": result.get("scientific_acceptance_eligible", False),
        "output": str(args.output),
    }, indent=2))
    if result.get("case_count", 0) == 0:
        raise SystemExit(3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_freeze = sub.add_parser("freeze", help="Freeze DOI-grouped splits before model evaluation")
    p_freeze.add_argument("--cases", type=Path, required=True)
    p_freeze.add_argument("--evidence", type=Path, required=True)
    p_freeze.add_argument("--output", type=Path, required=True)
    p_freeze.add_argument("--salt")
    p_freeze.set_defaults(func=freeze)
    p_packet = sub.add_parser("packet", help="Export a blinded human-review packet")
    p_packet.add_argument("--cases", type=Path, required=True)
    p_packet.add_argument("--evidence", type=Path, required=True)
    p_packet.add_argument("--split-manifest", type=Path, required=True)
    p_packet.add_argument("--output", type=Path, required=True)
    p_packet.set_defaults(func=packet)
    p_eval = sub.add_parser("evaluate", help="Validate adjudication and score held-out test cases")
    p_eval.add_argument("--cases", type=Path, required=True)
    p_eval.add_argument("--evidence", type=Path, required=True)
    p_eval.add_argument("--reviews", type=Path, required=True)
    p_eval.add_argument("--adjudications", type=Path, required=True)
    p_eval.add_argument("--split-manifest", type=Path, required=True)
    p_eval.add_argument("--model-run-started-at", required=True,
                        help="ISO-8601 timestamp of the model run; must be later than split freeze")
    p_eval.add_argument("--model-id", required=True)
    p_eval.add_argument("--model-config", type=Path, required=True,
                        help="Exact model configuration file; only its SHA-256 is recorded")
    p_eval.add_argument("--prompt-file", type=Path, required=True,
                        help="Exact evaluation prompt; only its SHA-256 is recorded")
    p_eval.add_argument("--research-question", required=True)
    p_eval.add_argument("--code-revision", required=True,
                        help="Full hexadecimal Git commit SHA for the evaluated system")
    p_eval.add_argument("--random-seed", type=int, required=True)
    p_eval.add_argument("--output", type=Path, required=True)
    p_eval.set_defaults(func=evaluate)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
