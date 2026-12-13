"""Run the standard research search for all 100 benchmark topics.

This script creates a reproducible baseline run and blind human-judgement pool.
It never creates gold relevance labels automatically. Provider failures are stored
as errors, not interpreted as zero relevant papers.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sycophancy_search.engine import run_search  # noqa: E402
from sycophancy_search.link_validation import verify_doi  # noqa: E402

TOPIC_FILE = ROOT / "benchmark/topic_suite/topic_suite_100_v1.csv"
DEFAULT_OUT = ROOT / "benchmark/large_scale_v1/baseline"


def read_topics(path: Path = TOPIC_FILE) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 100:
        raise ValueError(f"Expected exactly 100 topics, found {len(rows)}")
    ids = [r["topic_id"] for r in rows]
    queries = [r["query"] for r in rows]
    if len(set(ids)) != 100 or len(set(queries)) != 100:
        raise ValueError("Topic IDs and queries must each be unique")
    return rows


def blind_id(topic_id: str, paper: dict[str, Any]) -> str:
    identity = str(paper.get("doi") or paper.get("openalex_id") or paper.get("title") or "unknown").lower().strip()
    return hashlib.sha256(f"{topic_id}|{identity}".encode()).hexdigest()[:16]


def flat_record(topic: dict[str, str], rank: int, paper: dict[str, Any]) -> dict[str, Any]:
    return {
        "topic_id": topic["topic_id"], "topic": topic["query"], "rank": rank,
        "title": paper.get("title", ""), "doi": paper.get("doi", ""),
        "year": paper.get("year", ""), "authors": paper.get("authors", ""),
        "venue": paper.get("venue", ""), "source": paper.get("source", ""),
        "sources": paper.get("sources", []), "url": paper.get("url", ""),
        "abstract": paper.get("abstract", ""),
        "relevance_band": paper.get("relevance_band", ""),
        "relevance_score": paper.get("relevance_score", ""),
        "rank_tier": paper.get("rank_tier", ""),
        "verification_status": paper.get("verification_status", ""),
        "integrity_status": (paper.get("integrity_audit") or {}).get("integrity_status", ""),
        "discovery_queries": paper.get("discovery_queries", []),
        "discovery_dimensions": paper.get("discovery_dimensions", []),
        "blind_paper_id": blind_id(topic["topic_id"], paper),
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})


def run_one(topic: dict[str, str], out: Path, args: argparse.Namespace) -> dict[str, Any]:
    started = time.time()
    topic_dir = out / topic["topic_id"]
    try:
        result = run_search(
            query=topic["query"], iterations=args.iterations,
            per_provider=args.per_provider, use_citations=args.use_citations,
            providers=args.providers, output_dir=str(topic_dir),
            use_embeddings=not args.disable_embeddings, use_reranker=not args.disable_reranker,
            use_llm_verifier=False, verify_records=False,
            exact_query_only=False, use_research_dimensions=True, top_k=50,
        )
        top = result.get("top_results", [])[:50]
        flat = [flat_record(topic, i, paper) for i, paper in enumerate(top, 1)]
        # DOI registry audit is recorded separately and never changes ranking.
        doi_audit = []
        for row in flat:
            check = verify_doi(row.get("doi", ""), row.get("title", "")) if row.get("doi") else {
                "doi_status": "missing", "doi": ""}
            doi_audit.append({"topic_id": topic["topic_id"], "blind_paper_id": row["blind_paper_id"],
                              "title": row["title"], "input_doi": row.get("doi", ""), **check})
        write_csv(topic_dir / "top50.csv", flat)
        write_csv(topic_dir / "doi_audit.csv", doi_audit)
        # Adjudication sheet deliberately excludes engine rank, source and model score.
        blind = [{"topic_id": topic["topic_id"], "topic": topic["query"],
                  "blind_paper_id": row["blind_paper_id"], "title": row["title"],
                  "year": row["year"], "abstract": row["abstract"], "doi": row["doi"],
                  "human_relevance_label_0_1_2": "", "adjudicator_id": "",
                  "adjudication_notes": ""} for row in flat]
        write_csv(topic_dir / "blind_adjudication.csv", blind)
        status = "completed_with_results" if top else ("provider_errors" if result.get("errors") else "completed_empty")
        summary = {
            "topic_id": topic["topic_id"], "query": topic["query"], "status": status,
            "elapsed_seconds": round(time.time() - started, 2),
            "returned_top50": len(top), "total_unique_records": result.get("retrieval_counts", {}).get("final_records", 0),
            "provider_errors": result.get("errors", []), "provider_summary": result.get("provider_summary", []),
            "capability_status": result.get("capability_status", {}),
            # Requested semantic/reranker signal that failed to load is explicit.
            "model_diagnostics": result.get("model_diagnostics", {}),
            "model_ranking_degraded": bool((result.get("model_diagnostics") or {}).get("degraded")),
            "ranking_policy": result.get("ranking_policy", {}),
            "run_json": str(topic_dir / "run.json"), "top50_csv": str(topic_dir / "top50.csv"),
            "blind_adjudication_csv": str(topic_dir / "blind_adjudication.csv"),
            "doi_audit_csv": str(topic_dir / "doi_audit.csv"),
        }
    except Exception as exc:  # isolate one topic failure; continue suite
        summary = {"topic_id": topic["topic_id"], "query": topic["query"],
                   "status": "runner_exception", "elapsed_seconds": round(time.time() - started, 2),
                   "returned_top50": 0, "provider_errors": [f"{type(exc).__name__}: {exc}"]}
        topic_dir.mkdir(parents=True, exist_ok=True)
        (topic_dir / "failure.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--iterations", type=int, default=4)
    parser.add_argument("--per-provider", type=int, default=50)
    parser.add_argument("--providers", nargs="+", default=["OpenAlex", "Crossref", "Semantic Scholar"])
    parser.add_argument("--disable-embeddings", action="store_true", help="Force lexical-only baseline")
    parser.add_argument("--disable-reranker", action="store_true", help="Disable cross-encoder reranking")
    parser.add_argument("--use-citations", action="store_true")
    parser.add_argument("--limit", type=int, default=100, help="Use a smaller number only for a pilot")
    args = parser.parse_args()
    topics = read_topics()[:args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    for index, topic in enumerate(topics, 1):
        print(f"[{index}/{len(topics)}] {topic['topic_id']} {topic['query']}", flush=True)
        summaries.append(run_one(topic, args.out, args))
        write_csv(args.out / "run_manifest.csv", summaries)
        (args.out / "run_manifest.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    all_top = []
    all_blind = []
    all_doi = []
    for topic in topics:
        td = args.out / topic["topic_id"]
        for filename, target in (("top50.csv", all_top), ("blind_adjudication.csv", all_blind), ("doi_audit.csv", all_doi)):
            path = td / filename
            if path.exists() and path.stat().st_size:
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    target.extend(csv.DictReader(handle))
    write_csv(args.out / "all_topics_top50.csv", all_top)
    write_csv(args.out / "all_topics_blind_adjudication.csv", all_blind)
    write_csv(args.out / "all_topics_doi_audit.csv", all_doi)
    print(json.dumps({"topics_attempted": len(topics),
                      "completed_with_results": sum(s["status"] == "completed_with_results" for s in summaries),
                      "provider_or_runner_failures": sum(s["status"] in ("provider_errors", "runner_exception") for s in summaries),
                      "model_ranking_degraded_topics": sum(bool(s.get("model_ranking_degraded")) for s in summaries),
                      "top50_rows": len(all_top), "gold_labels_created": 0,
                      "note": "Human gold labels must be independently adjudicated; no automatic labels were generated."}, indent=2))


if __name__ == "__main__":
    main()
