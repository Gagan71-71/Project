"""Integrity benchmark across Engine, Consensus and Scopus exports.

The default mode is deliberately offline: it validates the benchmark input
shape and writes explicit not_tested decisions. Registry and URL checks only
run when the operator passes --live.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sycophancy_search.integrity import audit_record, classify_identifiers


INPUT_FILES = (
    ("engine_results_57.csv", "Engine"),
    ("consensus_50_enriched.csv", "Consensus"),
    ("scopus_133_screened.csv", "Scopus"),
)

# Each export must retain a recognizable title field and at least one
# supported identity field. Requiring a column group (rather than nonblank
# values in every row) preserves incomplete records for explicit auditing.
SCHEMA_COLUMN_GROUPS = {
    "Engine": {
        "title": ("title",),
        "identifier": (
            "doi", "url", "arxiv_id", "pmid", "pmcid",
            "openalex_id", "semantic_scholar_id",
        ),
    },
    "Consensus": {
        "title": ("Paper", "title"),
        "identifier": (
            "DOI", "doi", "Consensus URL", "URL", "url",
            "arxiv_id", "PMID", "pmid", "PMCID", "pmcid",
            "OpenAlex ID", "openalex_id",
        ),
    },
    "Scopus": {
        "title": ("Title", "title"),
        "identifier": ("DOI", "doi", "Link", "URL", "url"),
    },
}


def _first_value(row, *names):
    for name in names:
        value = row.get(name, "")
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _validate_export_schema(frame: pd.DataFrame, filename: str, platform: str) -> None:
    """Reject export schema drift that would silently erase titles or IDs."""
    requirements = SCHEMA_COLUMN_GROUPS[platform]
    missing = [
        f"{group} column (one of: {', '.join(aliases)})"
        for group, aliases in requirements.items()
        if not any(alias in frame.columns for alias in aliases)
    ]
    if missing:
        available = ", ".join(str(column) for column in frame.columns) or "<none>"
        raise ValueError(
            f"{platform} export {filename} is missing required column group(s): "
            f"{'; '.join(missing)}. Available columns: {available}"
        )


def records(input_dir: Path | str | None = None):
    """Load the three benchmark exports without modifying their source files."""
    directory = Path(input_dir) if input_dir is not None else ROOT / "benchmark" / "input"
    missing = [name for name, _ in INPUT_FILES if not (directory / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing benchmark input file(s): " + ", ".join(missing) +
            f" (input directory: {directory})"
        )

    engine = pd.read_csv(directory / "engine_results_57.csv", dtype="string").fillna("")
    consensus = pd.read_csv(directory / "consensus_50_enriched.csv", dtype="string").fillna("")
    scopus = pd.read_csv(directory / "scopus_133_screened.csv", dtype="string").fillna("")

    _validate_export_schema(engine, "engine_results_57.csv", "Engine")
    _validate_export_schema(consensus, "consensus_50_enriched.csv", "Consensus")
    _validate_export_schema(scopus, "scopus_133_screened.csv", "Scopus")

    output = []
    for _, row in engine.iterrows():
        output.append(("Engine", {
            "title": _first_value(row, "title"),
            "doi": _first_value(row, "doi"),
            "url": _first_value(row, "url"),
            "arxiv_id": _first_value(row, "arxiv_id"),
            "pmid": _first_value(row, "pmid"),
            "pmcid": _first_value(row, "pmcid"),
            "openalex_id": _first_value(row, "openalex_id"),
            "semantic_scholar_id": _first_value(row, "semantic_scholar_id"),
        }))

    for _, row in consensus.iterrows():
        doi = _first_value(row, "DOI", "doi")
        url = _first_value(row, "Consensus URL", "URL", "url")
        if not url and doi:
            url = "https://doi.org/" + doi
        output.append(("Consensus", {
            "title": _first_value(row, "Paper", "title"),
            "doi": doi,
            "url": url,
            "arxiv_id": _first_value(row, "arxiv_id"),
            "pmid": _first_value(row, "PMID", "pmid"),
            "pmcid": _first_value(row, "PMCID", "pmcid"),
            "openalex_id": _first_value(row, "OpenAlex ID", "openalex_id"),
        }))

    for _, row in scopus.iterrows():
        output.append(("Scopus", {
            "title": _first_value(row, "Title", "title"),
            "doi": _first_value(row, "DOI", "doi"),
            "url": _first_value(row, "Link", "URL", "url"),
        }))

    return output


def _summary_frame(audit_frame):
    return (
        audit_frame.groupby("platform", sort=True)
        .agg(
            records=("title", "size"),
            doi_supplied=("doi", lambda values: (values.astype(str).str.strip() != "").sum()),
            urls_supplied=("url", lambda values: (values.astype(str).str.strip() != "").sum()),
            publish=("publication_decision", lambda values: (values == "publish").sum()),
            reject=("publication_decision", lambda values: (values == "reject").sum()),
            quarantine=("publication_decision", lambda values: (values == "quarantine").sum()),
            manual_review=("publication_decision", lambda values: (values == "manual_review").sum()),
            not_tested=("publication_decision", lambda values: (values == "not_tested").sum()),
        )
        .reset_index()
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="Explicitly query registries and test URLs; requires managed public egress")
    parser.add_argument("--timeout", type=int, default=10,
                        help="Per-request timeout in seconds for --live mode")
    parser.add_argument("--input-dir", type=Path, default=ROOT / "benchmark" / "input",
                        help="Directory containing the Engine, Consensus and Scopus CSV exports")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "benchmark",
                        help="Directory for the audit and summary CSV outputs")
    args = parser.parse_args(argv)

    if args.timeout <= 0:
        parser.error("--timeout must be a positive integer")

    try:
        input_records = records(args.input_dir)
    except (FileNotFoundError, ValueError, pd.errors.EmptyDataError) as exc:
        parser.error(str(exc))

    if not input_records:
        parser.error("Benchmark input exports contain no records")

    rows = []
    for platform, record in input_records:
        identifiers = classify_identifiers(record)
        if args.live:
            result = audit_record(record, timeout=args.timeout, require_reachable=True)
        else:
            result = {
                "publication_decision": "not_tested",
                "integrity_status": "not_tested",
                "identifiers": identifiers,
                "identifier_checks": {},
                "link_check": {"status": "not_tested"},
                "link_checks": [],
                "verified_identifier_types": [],
                "mismatched_identifier_types": [],
            }

        rows.append({
            "platform": platform,
            "title": record.get("title", ""),
            "doi": record.get("doi", ""),
            "url": record.get("url", ""),
            "publication_decision": result["publication_decision"],
            "decision_reason": result.get("decision_reason", "not_tested"),
            "integrity_status": result["integrity_status"],
            "verified_identifier_types": ";".join(result.get("verified_identifier_types", [])),
            "mismatched_identifier_types": ";".join(result.get("mismatched_identifier_types", [])),
            "link_status": result.get("link_check", {}).get("status", "not_tested"),
            "identifier_checks_json": json.dumps(result.get("identifier_checks", {}), ensure_ascii=False),
            "link_checks_json": json.dumps(result.get("link_checks", []), ensure_ascii=False),
            "verified_identifier_count": len(result.get("verified_identifier_types", [])),
        })

    audit_frame = pd.DataFrame(rows)
    summary_frame = _summary_frame(audit_frame)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    # Pin encoding and record separators so identical offline inputs produce
    # byte-identical artifacts on Linux, macOS and Windows.
    audit_frame.to_csv(
        args.output_dir / "three_way_integrity_audit.csv",
        index=False,
        encoding="utf-8",
        lineterminator="\\n",
    )
    summary_frame.to_csv(
        args.output_dir / "three_way_integrity_summary.csv",
        index=False,
        encoding="utf-8",
        lineterminator="\\n",
    )

    print(summary_frame.to_string(index=False))
    print("Live registry and HTTP checks:", args.live)
    print("Audit output:", args.output_dir / "three_way_integrity_audit.csv")
    print("Summary output:", args.output_dir / "three_way_integrity_summary.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
