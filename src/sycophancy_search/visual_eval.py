"""Evaluation harness for visual patent search (roadmap PT-06).

This module measures how well a drawing index ranks drawings that a labeller said are relevant. It
does not contain or invent any labels. Real evaluation needs two things the repository does not
have: a licensed corpus of real patent drawings, and relevance labels made by people (patent
professionals, or examiner citations). Until those exist, the only runs possible are synthetic smoke
tests, and the report says so in its ``evidence_class``.

A label set is a JSON file::

    {
      "label_set_name": "...",
      "label_source": {"kind": "human_expert" | "examiner_citations" | "owner_reviewed" | "synthetic",
                        "labelled_by": "who made the labels", "description": "how they were made"},
      "corpus_sha256": "<the corpus_sha256 of the index the labels were made for>",
      "queries": [
        {"query_id": "q1", "query_file": "queries/q1.png",          # relative to the label set file
         "relevant": [{"patent_number": "US...", "figure_id": "FIG. 2"}]},
        {"query_id": "q2", "query_index_item": "US... · FIG. 1",    # a drawing already in the index
         "relevant": [...]}
      ]
    }

Refusals (``LabelSetError``): no label source, an unknown kind, no labeller named, no queries, a query
with no relevant labels, labels made for a different corpus digest, or a query file outside the label
set's folder. A run is reportable as a real evaluation only when the label kind is a human one AND the
indexed corpus does not look synthetic; otherwise ``assert_reportable_as_real`` raises.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sycophancy_search.visual_index import DrawingIndex, corpus_digest, rank_features
from sycophancy_search.visual_patent import VisualInputError
from sycophancy_search.visual_preprocess import EXTRACTOR_VERSION, extract_features
from sycophancy_search.visual_upload import UploadLimits, ValidatedDrawing, validate_drawing_bytes

REAL_LABEL_KINDS = ("human_expert", "examiner_citations", "owner_reviewed")
SYNTHETIC_LABEL_KINDS = ("synthetic",)
LABEL_KINDS = REAL_LABEL_KINDS + SYNTHETIC_LABEL_KINDS
EVIDENCE_REAL = "real_labelled_evaluation"
EVIDENCE_SYNTHETIC = "synthetic_smoke_test_not_real_evaluation"
CUTOFFS = (1, 5, 10)
SMALL_SAMPLE = 30
MAX_QUERIES = 5000
MAX_LABEL_SET_BYTES = 5_000_000
_SYNTHETIC_HOST_MARKERS = (".invalid", ".test", ".example", "example.com", "example.org", "localhost")


class LabelSetError(ValueError):
    """The label set cannot be used for evaluation."""


class NotRealEvaluationError(RuntimeError):
    """A synthetic or unlabelled run was about to be reported as a real evaluation."""


def _key(patent_number: Any, figure_id: Any) -> tuple[str, str]:
    return (str(patent_number).strip(), str(figure_id).strip())


def _label_key_text(key: tuple[str, str]) -> str:
    return f"{key[0]} · {key[1]}"


def validate_label_set(data: Any) -> dict[str, Any]:
    """Check a parsed label set; return a normalised copy or raise ``LabelSetError``."""
    if not isinstance(data, dict):
        raise LabelSetError("A label set must be a JSON object.")
    source = data.get("label_source")
    if not isinstance(source, dict) or not source:
        raise LabelSetError("The label set has no label_source; say who made the relevance labels and how.")
    kind = str(source.get("kind", "")).strip()
    if kind not in LABEL_KINDS:
        raise LabelSetError(f"label_source.kind must be one of {', '.join(LABEL_KINDS)}; got {kind or 'nothing'}.")
    labelled_by = str(source.get("labelled_by", "")).strip()
    if not labelled_by:
        raise LabelSetError("label_source.labelled_by is required: name the person, team or process that made the labels.")
    corpus_sha = str(data.get("corpus_sha256", "")).strip()
    if len(corpus_sha) != 64:
        raise LabelSetError("corpus_sha256 is required: the corpus digest of the index these labels were made for.")
    queries = data.get("queries")
    if not isinstance(queries, list) or not queries:
        raise LabelSetError("The label set has no queries.")
    if len(queries) > MAX_QUERIES:
        raise LabelSetError(f"The label set has {len(queries)} queries; the limit is {MAX_QUERIES}.")
    seen, out = set(), []
    for n, q in enumerate(queries, start=1):
        if not isinstance(q, dict):
            raise LabelSetError(f"Query {n} must be an object.")
        qid = str(q.get("query_id", "")).strip()
        if not qid or qid in seen:
            raise LabelSetError(f"Query {n} needs a unique query_id.")
        seen.add(qid)
        has_file, has_item = bool(q.get("query_file")), bool(q.get("query_index_item"))
        if has_file == has_item:
            raise LabelSetError(f"Query {qid} needs exactly one of query_file or query_index_item.")
        relevant = q.get("relevant")
        if not isinstance(relevant, list) or not relevant:
            raise LabelSetError(f"Query {qid} has no relevance labels; unlabelled queries cannot be scored.")
        keys = []
        for r in relevant:
            if not isinstance(r, dict) or not str(r.get("patent_number", "")).strip() \
                    or not str(r.get("figure_id", "")).strip():
                raise LabelSetError(f"Query {qid}: each relevant entry needs patent_number and figure_id.")
            keys.append(_key(r["patent_number"], r["figure_id"]))
        out.append({"query_id": qid, "query_file": str(q.get("query_file", "")),
                    "query_index_item": str(q.get("query_index_item", "")), "relevant": sorted(set(keys))})
    return {"label_set_name": str(data.get("label_set_name", "")).strip() or "unnamed label set",
            "label_source": {"kind": kind, "labelled_by": labelled_by,
                             "description": str(source.get("description", "")).strip()},
            "corpus_sha256": corpus_sha, "queries": out}


def load_label_set(path: str | Path) -> tuple[dict[str, Any], str]:
    """Read and validate a label set file; returns ``(label_set, sha256_of_file)``."""
    p = Path(path)
    if p.suffix.lower() != ".json" or not p.is_file():
        raise LabelSetError("The label set must be an existing .json file.")
    raw = p.read_bytes()
    if len(raw) > MAX_LABEL_SET_BYTES:
        raise LabelSetError("The label set file is too large.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LabelSetError(f"The label set is not valid UTF-8 JSON: {exc}") from None
    return validate_label_set(data), hashlib.sha256(raw).hexdigest()


def corpus_looks_synthetic(index: DrawingIndex) -> bool:
    """True when the indexed corpus is plainly test material (placeholder hosts or a 'synthetic' licence)."""
    for item in index.items:
        url = str(item.get("source_url", "")).lower()
        host = url.split("://", 1)[-1].split("/", 1)[0]
        if any(host.endswith(m) or m in host for m in _SYNTHETIC_HOST_MARKERS):
            return True
        if "synthetic" in str(item.get("licence", "")).lower():
            return True
    name = str(index.manifest.get("corpus", {}).get("name", "")).lower()
    return "synthetic" in name


def _safe_query_file(base: Path, rel: str, qid: str) -> Path:
    candidate = (base / rel)
    if candidate.is_symlink() or base.resolve() not in candidate.resolve().parents:
        raise LabelSetError(f"Query {qid}: query_file must be inside the label set's folder.")
    if not candidate.is_file():
        raise LabelSetError(f"Query {qid}: query_file {rel} does not exist.")
    return candidate


def _rank_query(index: DrawingIndex, q: dict[str, Any], base: Path | None,
                upload_limits: UploadLimits | None) -> tuple[list[tuple[str, str]], tuple[str, str] | None]:
    """Return the full ranked list of index keys for one query and the key to exclude (index queries)."""
    exclude = None
    if q["query_file"]:
        if base is None:
            raise LabelSetError(f"Query {q['query_id']}: query_file needs the label set's folder.")
        path = _safe_query_file(base, q["query_file"], q["query_id"])
        arr, drawing = validate_drawing_bytes(path.read_bytes(), upload_limits or UploadLimits())
        features = extract_features(arr)
    else:
        item = next((it for it in index.items
                     if _label_key_text(_key(it["patent_number"], it["figure_id"])) == q["query_index_item"].strip()),
                    None)
        if item is None:
            raise LabelSetError(f"Query {q['query_id']}: {q['query_index_item']} is not in the index.")
        features = item["features"]
        exclude = _key(item["patent_number"], item["figure_id"])
        drawing = ValidatedDrawing(kind="index", width=0, height=0, source_sha256=item["sha256"], clean_png=b"",
                                   clean_sha256=item["clean_sha256"], frames_in_source=1, notes=())
    ranked = rank_features(index, features, drawing, top_k=len(index.items))["candidates"]
    keys = [_key(c["patent_number"], c["figure_id"]) for c in ranked]
    return [k for k in keys if k != exclude], exclude


def evaluate_index(index: DrawingIndex, label_set: dict[str, Any], *, label_set_sha256: str = "",
                   base_dir: str | Path | None = None, upload_limits: UploadLimits | None = None,
                   evaluated_at: str | None = None) -> dict[str, Any]:
    """Score ``index`` against a validated label set. Raises ``LabelSetError`` on unusable input."""
    if index.manifest.get("feature_extractor_version") != EXTRACTOR_VERSION:
        raise LabelSetError("The index was built with another feature extractor; rebuild it before evaluating.")
    index_corpus = index.manifest.get("corpus_sha256") or corpus_digest(index.items)
    if label_set["corpus_sha256"] != index_corpus:
        raise LabelSetError("These labels were made for a different corpus (corpus_sha256 differs from the index).")
    indexed = {_key(it["patent_number"], it["figure_id"]) for it in index.items}
    base = Path(base_dir) if base_dir is not None else None
    rows, missing_labels = [], []
    for q in label_set["queries"]:
        try:
            ranking, exclude = _rank_query(index, q, base, upload_limits)
        except VisualInputError as exc:
            raise LabelSetError(f"Query {q['query_id']}: drawing refused: {exc}") from None
        relevant = [k for k in q["relevant"] if k != exclude]
        if not relevant:
            raise LabelSetError(f"Query {q['query_id']}: its only relevant label is the query drawing itself.")
        absent = [k for k in relevant if k not in indexed]
        missing_labels.extend({"query_id": q["query_id"], "label": _label_key_text(k)} for k in absent)
        positions = sorted(ranking.index(k) + 1 for k in relevant if k in ranking)
        row = {"query_id": q["query_id"], "relevant": len(relevant), "found_ranks": positions,
               "reciprocal_rank": round(1.0 / positions[0], 6) if positions else 0.0}
        for k in CUTOFFS:
            row[f"recall@{k}"] = round(sum(1 for p in positions if p <= k) / len(relevant), 6)
        rows.append(row)
    n = len(rows)
    metrics = {f"recall@{k}": round(sum(r[f"recall@{k}"] for r in rows) / n, 6) for k in CUTOFFS}
    metrics["mrr"] = round(sum(r["reciprocal_rank"] for r in rows) / n, 6)
    metrics["hit_rate@10"] = round(sum(1 for r in rows if r["found_ranks"] and r["found_ranks"][0] <= 10) / n, 6)
    synthetic_corpus = corpus_looks_synthetic(index)
    kind = label_set["label_source"]["kind"]
    real = kind in REAL_LABEL_KINDS and not synthetic_corpus
    reasons = []
    if kind in SYNTHETIC_LABEL_KINDS:
        reasons.append("the labels are synthetic")
    if synthetic_corpus:
        reasons.append("the indexed corpus is synthetic test material")
    warnings = []
    if n < SMALL_SAMPLE:
        warnings.append(f"Only {n} labelled queries; treat the figures as indicative, not as a benchmark.")
    if missing_labels:
        warnings.append(f"{len(missing_labels)} relevance label(s) name drawings that are not in the index; "
                        "they count as misses.")
    return {
        "record_type": "visual_search_evaluation",
        "evidence_class": EVIDENCE_REAL if real else EVIDENCE_SYNTHETIC,
        "reportable_as_real": real,
        "not_real_because": reasons,
        "label_set_name": label_set["label_set_name"],
        "label_source": dict(label_set["label_source"]),
        "label_set_sha256": label_set_sha256,
        "index": {"items": len(index.items), "corpus": index.manifest.get("corpus", {}).get("name", ""),
                  "corpus_sha256": index_corpus, "config_sha256": index.manifest.get("config_sha256", ""),
                  "items_sha256": index.manifest.get("items_sha256", ""),
                  "feature_extractor_version": index.manifest.get("feature_extractor_version", "")},
        "queries": n, "metrics": metrics, "per_query": rows, "labels_missing_from_index": missing_labels,
        "warnings": warnings,
        "evaluated_at": evaluated_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "note": ("Retrieval metrics only. They say how often labelled-relevant drawings rank near the top; they "
                 "are not an infringement, novelty or validity measure."),
    }


def assert_reportable_as_real(report: dict[str, Any]) -> None:
    """Raise unless the report comes from human labels on a non-synthetic corpus."""
    if report.get("evidence_class") != EVIDENCE_REAL or not report.get("reportable_as_real"):
        why = "; ".join(report.get("not_real_because") or ["it is not marked as a real labelled evaluation"])
        raise NotRealEvaluationError(f"This run cannot be reported as a real evaluation: {why}.")


def format_report(report: dict[str, Any]) -> str:
    """Markdown summary whose first line states the evidence class."""
    head = ("REAL LABELLED EVALUATION" if report["reportable_as_real"]
            else "SYNTHETIC SMOKE TEST - NOT A REAL EVALUATION")
    lines = [f"# {head}", "",
             f"Label set: {report['label_set_name']} (labels: {report['label_source']['kind']}, "
             f"by {report['label_source']['labelled_by']})",
             f"Index: {report['index']['corpus']} · {report['index']['items']} drawings · "
             f"corpus digest {report['index']['corpus_sha256'][:12]}",
             f"Queries: {report['queries']}", ""]
    if report["not_real_because"]:
        lines += [f"Not a real evaluation because {' and '.join(report['not_real_because'])}.", ""]
    lines += ["| metric | value |", "|---|---|"]
    lines += [f"| {k} | {v:.3f} |" for k, v in report["metrics"].items()]
    if report["warnings"]:
        lines += [""] + [f"- {w}" for w in report["warnings"]]
    lines += ["", report["note"]]
    return "\n".join(lines) + "\n"
