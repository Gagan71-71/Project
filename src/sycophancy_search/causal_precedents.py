"""Retrieve worked precedents for a causal question and use them as a cautious second reader.

The rule-based verdict in ``causal_verdict`` reads each paper by fixed rules. This module looks up the
most similar worked cases in a precedent library (labelled examples with the correct verdict, the
reason and the usual mistake) and:

* attaches the closest precedents, with their reasons, to the verdict so a reader can check it;
* withholds a firm verdict (SUPPORTED or REFUTED) when the closest precedents agree that cases like
  this one do not support a firm verdict, and withholds a DIRECT_CONTRADICTION when they agree that
  such pairs are at most a possible contradiction.

Precedents can only make a verdict more cautious; they never create a causal claim. The library is
plain JSON lines, so new worked cases can be added without changing code. Retrieval is TF-IDF over
words that recur across precedents, so invented product names and other one-off words carry no weight.

Libraries are read from ``causal_knowledge/*.jsonl`` next to this file and from any paths listed in
the ``FORMIDABLE_PRECEDENTS`` environment variable (separated by the platform path separator).
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

FIRM = {"SUPPORTED", "REFUTED"}
CAUTIOUS = {"INSUFFICIENT_EVIDENCE", "ASSOCIATION_ONLY", "CONTEXT_DEPENDENT"}
_STOP = frozenset("""a an the and or of in on at to for with by from as is are was were be been being this that these those it its
than then there their they we our us he she his her them which who whom whose what when where while also not no nor but if so
such into over under after before during between among per each both all any more most less least other same only very can could
may might must should would will shall do does did done had has have having study studies trial trials participants patients
adults group groups arm arms year years month months week weeks day days""".split())
_TOKEN = re.compile(r"[a-z][a-z-]{2,}")
MIN_DOCUMENT_FREQUENCY = 3
TOP_K = 7
# Calibrated on the practice sets with leave-one-out (see benchmark notes): the closest precedent must
# be at least this similar, and the cautious share of the similarity-weighted votes at least this large.
MIN_SIMILARITY = 0.25
MIN_CAUTIOUS_SHARE = 0.85


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP]


def _library_paths() -> list[Path]:
    here = Path(__file__).with_name("causal_knowledge")
    paths = sorted(here.glob("*.jsonl")) if here.is_dir() else []
    extra = os.environ.get("FORMIDABLE_PRECEDENTS", "")
    paths += [Path(p) for p in extra.split(os.pathsep) if p.strip()]
    return paths


def _valid(row: Mapping[str, Any]) -> bool:
    return isinstance(row, Mapping) and isinstance(row.get("id"), str) and isinstance(row.get("text"), str) \
        and row.get("status") in FIRM | CAUTIOUS


@lru_cache(maxsize=4)
def _index(paths: tuple[str, ...]) -> dict[str, Any]:
    rows = []
    for p in paths:
        path = Path(p)
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if _valid(row):
                rows.append(row)
    docs = [Counter(_tokens(r["text"])) for r in rows]
    df = Counter(t for d in docs for t in d)
    n = max(len(docs), 1)
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items() if c >= MIN_DOCUMENT_FREQUENCY}
    vecs = []
    for d in docs:
        v = {t: (1 + math.log(c)) * idf[t] for t, c in d.items() if t in idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return {"rows": rows, "idf": idf, "vecs": vecs}


def library() -> dict[str, Any]:
    return _index(tuple(str(p) for p in _library_paths()))


def retrieve(query: str, *, k: int = TOP_K, exclude: Iterable[str] = (), lib: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The ``k`` most similar precedents, each with its similarity (cosine over shared recurring words)."""
    lib = lib or library()
    idf = lib["idf"]
    q = Counter(t for t in _tokens(query) if t in idf)
    qv = {t: (1 + math.log(c)) * idf[t] for t, c in q.items()}
    norm = math.sqrt(sum(x * x for x in qv.values())) or 1.0
    skip = set(exclude)
    scored = []
    for row, vec in zip(lib["rows"], lib["vecs"]):
        if row["id"] in skip or row.get("case_id") in skip:
            continue
        sim = sum(qv[t] * vec.get(t, 0.0) for t in qv) / norm
        if sim > 0:
            scored.append((sim, row))
    scored.sort(key=lambda x: -x[0])
    return [{"id": r["id"], "similarity": round(s, 3), "status": r["status"], "direction": r.get("direction"),
             "relationship": r.get("relationship"), "why": r.get("why", ""), "source": r.get("source", "")}
            for s, r in scored[:k]]


def query_text(proposition: Mapping[str, Any], records: Iterable[Mapping[str, Any]], verdict: Mapping[str, Any]) -> str:
    parts = [str(proposition.get(k) or "") for k in ("population", "exposure", "comparator", "outcome")]
    for r in records:
        parts += [str(r.get("study_design") or r.get("design") or ""), str(r.get("abstract") or "")]
    for s in verdict.get("studies", []):
        parts += [str(x).replace("_", " ") for x in s.get("reasons", [])]
    return " ".join(parts)


def review(verdict: dict[str, Any], proposition: Mapping[str, Any], records: Iterable[Mapping[str, Any]],
           *, exclude: Iterable[str] = ()) -> dict[str, Any]:
    """Attach the closest precedents and make the verdict more cautious when they clearly call for it."""
    records = list(records)
    lib = library()
    if not lib["rows"]:
        verdict["precedents"] = []
        return verdict
    hits = retrieve(query_text(proposition, records, verdict), exclude=exclude, lib=lib)
    verdict["precedents"] = hits[:3]
    close = [h for h in hits if h["similarity"] >= MIN_SIMILARITY]
    if not close:
        return verdict
    total = sum(h["similarity"] for h in close)
    if verdict["status"] in FIRM:
        votes = Counter()
        for h in close:
            votes[h["status"]] += h["similarity"]
        cautious = sum(v for s, v in votes.items() if s in CAUTIOUS)
        if cautious / total >= MIN_CAUTIOUS_SHARE and len(close) >= 3:
            target = max((s for s in votes if s in CAUTIOUS), key=lambda s: votes[s])
            if target == "ASSOCIATION_ONLY" and not any(st.get("use") == "association" for st in verdict.get("studies", [])):
                target = "INSUFFICIENT_EVIDENCE"  # association is a reading of observational designs only
            verdict["reasons"].append(f"closest worked precedents ({', '.join(h['id'] for h in close[:3])}) do not support a firm verdict")
            verdict["status"] = target
            if target != "ASSOCIATION_ONLY":
                verdict["direction"] = "unclear" if target == "CONTEXT_DEPENDENT" else verdict["direction"]
    if verdict.get("relationship") == "DIRECT_CONTRADICTION":
        rel = Counter()
        for h in close:
            if h.get("relationship"):
                rel[h["relationship"]] += h["similarity"]
        if rel and rel.get("POSSIBLE_CONTRADICTION", 0.0) / sum(rel.values()) >= MIN_CAUTIOUS_SHARE and len(close) >= 3:
            verdict["relationship"] = "POSSIBLE_CONTRADICTION"
            verdict["reasons"].append("closest worked precedents treat such pairs as a possible, not direct, contradiction")
    return verdict
