"""Cross-provider citation-edge reconciliation with per-edge provenance.

Inputs are provider records (OpenAlex, Semantic Scholar, Crossref, ...) that
carry reference lists, plus optional explicit reference observations (for
example from :mod:`.expansion`). Works are clustered with
:func:`.identity.resolve_identities`; references are resolved to those
clusters with the same conservative hierarchy. Every reference entry ends in
exactly one accounted bucket -- resolved edge, self-citation, ambiguous,
external, or unparseable -- so nothing is silently dropped.

Edge confidence is the weaker of (a) the best target-resolution basis and
(b) the identity confidence of the citing cluster. Provider agreement is
reported separately as ``k/n`` (providers asserting the edge / providers that
reported any references for the citing work). Providers are NOT treated as
independent votes: OpenAlex and Semantic Scholar both ingest Crossref data, so
agreement is a corroboration signal, not a probability.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from ..citation_graph import _norm_openalex, build_citation_graph
from .identity import (MATCH_SCORES, PROVIDER_ID_NAMESPACES, _record_year, metadata_key,
                       normalize_doi, normalize_title, resolve_identities, work_identifiers,
                       _content_hash, first_author_family)

SCHEMA_VERSION = "citation_reconciliation/1.0"
PROVIDER_PRIORITY = ("crossref", "openalex", "semantic_scholar")
_LIMITATIONS = [
    "Synthetic and unit tests validate logic only; real-world edge recall depends on provider reference coverage.",
    "Uncertain identity matches are never merged; they are reported as ambiguous and excluded from edges.",
    "Provider agreement (k/n) is corroboration, not independent confirmation: providers share upstream sources.",
    "Edges are an induced graph over supplied records; external references are counted, not materialized as nodes.",
    "Absence of an edge is not evidence of absence of a citation; see coverage denominators.",
]


def provider_name(record: dict[str, Any], default: str = "unknown") -> str:
    raw = str(record.get("provider") or record.get("source") or default).strip().lower()
    if raw.startswith("openalex"):
        return "openalex"
    if raw.startswith("semantic scholar") or raw.startswith("semantic_scholar") or raw == "s2":
        return "semantic_scholar"
    if raw.startswith("crossref"):
        return "crossref"
    return raw or default


def _reference_entries(record: dict[str, Any]) -> tuple[bool, list[Any]]:
    """Return (reference_list_supplied, entries). An explicit empty list counts as supplied."""
    for field in ("referenced_works", "references", "reference"):
        if field in record and record[field] is not None:
            refs = record[field]
            if isinstance(refs, dict):
                refs = refs.get("ids") or refs.get("references") or []
            if isinstance(refs, (str, dict)):
                refs = [refs]
            refs = list(refs) if isinstance(refs, (list, tuple)) else []
            return bool(refs), refs
    return False, []


def reference_descriptor(ref: Any) -> dict[str, Any]:
    """Normalize a provider reference entry (string or dict) to an identity-like dict."""
    if isinstance(ref, dict):
        inner = ref.get("citedPaper") or ref.get("citingPaper")
        if isinstance(inner, dict):
            ref = inner
        desc = {
            "doi": ref.get("DOI") or ref.get("doi") or (ref.get("externalIds") or {}).get("DOI"),
            "openalex_id": ref.get("openalex_id") or (ref.get("id") if _norm_openalex(ref.get("id")) else None),
            "paperId": ref.get("paperId") or ref.get("semantic_scholar_id"),
            "pmid": ref.get("pmid") or (ref.get("externalIds") or {}).get("PubMed"),
            "arxiv_id": ref.get("arxiv_id") or (ref.get("externalIds") or {}).get("ArXiv"),
            "title": ref.get("title") or ref.get("article-title") or ref.get("volume-title"),
            "year": ref.get("year") or ref.get("publication_year"),
            "first_author": ref.get("first_author") or (ref.get("author") if isinstance(ref.get("author"), str) else None),
            "authors": ref.get("authors") or ref.get("authorships")
                       or (ref.get("author") if isinstance(ref.get("author"), list) else None),
        }
        if not desc["doi"] and isinstance(ref.get("id"), str) and normalize_doi(ref.get("id")):
            desc["doi"] = ref["id"]
        desc = {k: v for k, v in desc.items() if v not in (None, "", [])}
        if ref.get("doi-asserted-by"):
            desc["doi_asserted_by"] = str(ref["doi-asserted-by"])
        if ref.get("unstructured"):
            desc["unstructured"] = str(ref["unstructured"])[:500]
        return desc
    text = str(ref or "").strip()
    if not text:
        return {}
    if normalize_doi(text) and (text.lower().startswith(("10.", "doi", "http://doi", "https://doi", "http://dx", "https://dx"))):
        return {"doi": text}
    if _norm_openalex(text):
        return {"openalex_id": text}
    low = text.lower()
    if low.startswith("s2:"):
        return {"paperId": low[3:]}
    if len(low) == 40 and all(c in "0123456789abcdef" for c in low):
        return {"paperId": low}
    if low.startswith("pmid:"):
        return {"pmid": low[5:]}
    return {"raw": text[:500]}


def _raw_key(desc: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(desc, sort_keys=True, default=str).encode()).hexdigest()[:16]


class _ClusterIndex:
    def __init__(self, records: list[dict[str, Any]], resolution: dict[str, Any]):
        self.by_id: dict[tuple[str, str], set[str]] = {}
        self.by_meta: dict[tuple, set[str]] = {}
        self.by_title: dict[str, set[str]] = {}
        self.cluster_ids: dict[str, dict[str, str]] = {}
        for c in resolution["clusters"]:
            self.cluster_ids[c["cluster_id"]] = c["identifiers"]
            for m in c["members"]:
                r = records[m]
                for ns, v in work_identifiers(r).items():
                    self.by_id.setdefault((ns, v), set()).add(c["cluster_id"])
                mk = metadata_key(r)
                if mk:
                    self.by_meta.setdefault(mk, set()).add(c["cluster_id"])
                t = normalize_title(r.get("title"))
                if t:
                    self.by_title.setdefault(t, set()).add(c["cluster_id"])

    def resolve(self, desc: dict[str, Any]) -> dict[str, Any]:
        ids = work_identifiers(desc)
        hits: set[str] = set()
        hit_ns = set()
        for ns, v in ids.items():
            found = self.by_id.get((ns, v), set())
            if found:
                hit_ns.add(ns)
            hits |= found
        if len(hits) > 1:
            return {"status": "ambiguous", "reason": "identifiers_point_to_multiple_works", "candidates": sorted(hits)}
        if len(hits) == 1:
            target = next(iter(hits))
            tid = self.cluster_ids[target]
            conflicts = [ns for ns in ids if tid.get(ns) and tid[ns] != ids[ns]]
            if conflicts:
                return {"status": "ambiguous", "reason": "reference_identifier_conflict", "candidates": [target],
                        "conflicting_namespaces": sorted(conflicts)}
            basis = "doi_exact" if "doi" in hit_ns else "provider_id_exact"
            return {"status": "resolved", "target": target, "basis": basis, "score": MATCH_SCORES[basis]}
        mk = metadata_key(desc)
        title = normalize_title(desc.get("title"))
        if mk and mk in self.by_meta:
            cands = self.by_meta[mk]
            if len(cands) > 1:
                return {"status": "ambiguous", "reason": "metadata_matches_multiple_works", "candidates": sorted(cands)}
            target = next(iter(cands))
            tid = self.cluster_ids[target]
            if ids.get("doi") and tid.get("doi") and ids["doi"] != tid["doi"]:
                return self._external(desc, ids)
            if ids:  # reference has an identifier the corpus does not know, but metadata matches
                return {"status": "ambiguous", "reason": "unmatched_identifier_but_metadata_matches", "candidates": [target]}
            basis = "title_year_first_author"
            return {"status": "resolved", "target": target, "basis": basis, "score": MATCH_SCORES[basis]}
        if title and title in self.by_title:
            return {"status": "ambiguous", "reason": "partial_metadata_match", "candidates": sorted(self.by_title[title])}
        return self._external(desc, ids)

    @staticmethod
    def _external(desc: dict[str, Any], ids: dict[str, str]) -> dict[str, Any]:
        if ids:
            ns = "doi" if "doi" in ids else sorted(ids)[0]
            return {"status": "external", "external_key": f"{ns}:{ids[ns]}"}
        title = normalize_title(desc.get("title"))
        raw = desc.get("raw") or desc.get("unstructured") or ""
        if not title and not raw:
            return {"status": "unparseable", "reason": "no_identifier_or_text"}
        payload = [title, _record_year(desc), first_author_family(desc), str(raw).strip().lower()]
        return {"status": "external",
                "external_key": "unresolved:" + hashlib.sha256(json.dumps(payload, default=str).encode()).hexdigest()[:16]}


def _merge_node(records: list[dict[str, Any]], cluster: dict[str, Any]) -> dict[str, Any]:
    members = [records[m] for m in cluster["members"]]

    def rank(r):
        p = provider_name(r)
        return (PROVIDER_PRIORITY.index(p) if p in PROVIDER_PRIORITY else len(PROVIDER_PRIORITY), p, _content_hash(r))

    ordered = sorted(members, key=rank)
    title = next((str(r.get("title")).strip() for r in ordered if str(r.get("title") or "").strip()), "Untitled")
    years = sorted({y for y in (_record_year(r) for r in members) if y})
    retraction_sources = sorted({provider_name(r) for r in members
                                 if r.get("is_retracted") is True or str(r.get("is_retracted")).lower() == "true"
                                 or any("retract" in str((u or {}).get("type", "")).lower()
                                        for u in (r.get("crossref_update_to") or r.get("update-to") or []) if isinstance(u, dict))})
    ids = cluster["identifiers"]
    node = {"cluster_id": cluster["cluster_id"], "title": title,
            "doi": ids.get("doi"), "openalex_id": ("https://openalex.org/" + ids["openalex"]) if ids.get("openalex") else None,
            "year": years[0] if len(years) == 1 else (years[0] if years else None),
            "providers": sorted({provider_name(r) for r in members}),
            "record_count": len(members), "identity_match_bases": cluster["match_bases"],
            "identity_confidence": cluster["identity_confidence"], "identity_flags": cluster["flags"],
            "is_retracted": bool(retraction_sources), "retraction_signal_providers": retraction_sources,
            "cited_by_count": max((int(r.get("cited_by_count") or 0) for r in members
                                   if str(r.get("cited_by_count") or "0").lstrip("-").isdigit()), default=0)}
    if len(years) > 1:
        node["year_disagreement"] = years
    return node


def reconcile_citation_edges(records: list[dict[str, Any]],
                             observations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Reconcile multi-provider reference edges into one auditable edge set."""
    if not isinstance(records, list):
        raise TypeError("records must be a list of provider record dicts")
    clean = [r if isinstance(r, dict) else {} for r in records]
    invalid_records = sum(1 for r in records if not isinstance(r, dict))
    resolution = resolve_identities(clean)
    index = _ClusterIndex(clean, resolution)
    cluster_by_id = {c["cluster_id"]: c for c in resolution["clusters"]}
    rec2c = resolution["record_to_cluster"]

    entries: dict[tuple[str, str, str], dict[str, Any]] = {}
    reporting: dict[str, set[str]] = {cid: set() for cid in cluster_by_id}
    provider_stats: dict[str, dict[str, int]] = {}
    unresolved_citing: list[dict[str, Any]] = []

    def stats(p):
        return provider_stats.setdefault(p, {"records": 0, "records_with_reference_lists": 0,
                                             "reference_entries": 0, "observations": 0})

    def add_entry(source, provider, desc, origin):
        key = (source, provider, _raw_key(desc))
        entries.setdefault(key, {"source": source, "provider": provider, "desc": desc, "origins": set()})
        entries[key]["origins"].add(origin)

    for i, r in enumerate(clean):
        p = provider_name(r)
        st = stats(p)
        st["records"] += 1
        if i not in rec2c:
            continue
        supplied, refs = _reference_entries(r)
        if supplied:
            st["records_with_reference_lists"] += 1
            reporting[rec2c[i]].add(p)
        for ref in refs:
            st["reference_entries"] += 1
            add_entry(rec2c[i], p, reference_descriptor(ref), "record_reference_list")

    for ob in observations or []:
        if not isinstance(ob, dict):
            unresolved_citing.append({"reason": "malformed_observation"})
            continue
        p = provider_name(ob)
        stats(p)["observations"] += 1
        citing = ob.get("citing")
        cdesc = citing if isinstance(citing, dict) else reference_descriptor(citing)
        res = index.resolve(cdesc)
        if res["status"] != "resolved":
            unresolved_citing.append({"provider": p, "reason": "citing_work_" + res["status"],
                                      "citing": json.dumps(cdesc, sort_keys=True, default=str)[:300]})
            continue
        reporting[res["target"]].add(p)
        cited = ob.get("cited")
        add_entry(res["target"], p, cited if isinstance(cited, dict) and "raw" in cited else reference_descriptor(cited),
                  "observation:" + str(ob.get("direction") or "unspecified"))

    edges: dict[tuple[str, str], dict[str, Any]] = {}
    ambiguous, external, self_cites, unparseable = [], {}, [], []
    for (source, provider, rk), e in sorted(entries.items()):
        desc = e["desc"]
        res = index.resolve(desc) if desc else {"status": "unparseable", "reason": "empty_reference"}
        prov = {"provider": provider, "raw_reference_hash": rk, "origins": sorted(e["origins"])}
        if desc.get("doi_asserted_by"):
            prov["doi_asserted_by"] = desc["doi_asserted_by"]
        if res["status"] == "resolved" and res["target"] == source:
            self_cites.append({"source": source, **prov})
        elif res["status"] == "resolved":
            edge = edges.setdefault((source, res["target"]), {"source": source, "target": res["target"],
                                                               "observations": []})
            edge["observations"].append({**prov, "match_basis": res["basis"], "match_score": res["score"]})
        elif res["status"] == "ambiguous":
            ambiguous.append({"source": source, "reason": res["reason"], "candidates": res.get("candidates", []), **prov})
        elif res["status"] == "external":
            ext = external.setdefault((source, res["external_key"]), {"source": source, "external_key": res["external_key"],
                                                                      "providers": set()})
            ext["providers"].add(provider)
        else:
            unparseable.append({"source": source, "reason": res.get("reason", "unparseable"), **prov})

    edge_rows = []
    for (source, target), e in sorted(edges.items()):
        providers = sorted({o["provider"] for o in e["observations"]})
        best = max(o["match_score"] for o in e["observations"])
        source_conf = cluster_by_id[source]["identity_confidence"]
        conf = round(min(best, source_conf), 4)
        reporters = sorted(reporting[source] | set(providers))
        edge_rows.append({
            "source": source, "target": target, "relation": "cites",
            "confidence": conf, "confidence_label": "high" if conf >= 0.95 else "medium",
            "match_bases": sorted({o["match_basis"] for o in e["observations"]}),
            "providers": providers, "provider_support": len(providers),
            "providers_reporting_source_references": reporters,
            "corroboration": f"{len(providers)}/{len(reporters)}",
            "provenance": sorted(e["observations"], key=lambda o: (o["provider"], o["raw_reference_hash"])),
        })

    nodes = [_merge_node(clean, c) for c in resolution["clusters"]]
    observed = len(entries)
    n_edges_obs = sum(len(e["observations"]) for e in edges.values())
    # External entries are deduplicated per (source, key) across providers; count per-provider entries.
    ext_entries = sum(len(v["providers"]) for v in external.values())
    accounted = n_edges_obs + len(self_cites) + len(ambiguous) + ext_entries + len(unparseable)
    if accounted != observed:
        raise RuntimeError("Reference accounting mismatch; refusing to emit a graph that silently drops entries")
    nodes_with_refs = sum(1 for cid in reporting if reporting[cid])
    coverage = {
        "input_records": len(records), "invalid_records": invalid_records,
        "unidentifiable_records": len(resolution["unidentifiable_records"]),
        "nodes": len(nodes), "nodes_merged_from_multiple_records": sum(1 for c in resolution["clusters"] if len(c["members"]) > 1),
        "nodes_with_any_reference_list": nodes_with_refs,
        "nodes_without_reference_list": len(nodes) - nodes_with_refs,
        "reference_list_coverage": {"numerator": nodes_with_refs, "denominator": len(nodes),
                                    "rate": nodes_with_refs / len(nodes) if nodes else 0.0},
        "reference_entries_observed": observed,
        "resolved_edge_entries": n_edges_obs, "self_citation_entries": len(self_cites),
        "ambiguous_reference_entries": len(ambiguous), "external_reference_entries": ext_entries,
        "unparseable_reference_entries": len(unparseable),
        "in_corpus_resolution": {"numerator": n_edges_obs + len(self_cites), "denominator": observed,
                                 "rate": (n_edges_obs + len(self_cites)) / observed if observed else 0.0},
        "accounting_balanced": True,
        "edges": len(edge_rows),
        "edges_single_provider": sum(1 for e in edge_rows if e["provider_support"] == 1),
        "edges_multi_provider": sum(1 for e in edge_rows if e["provider_support"] > 1),
        "edges_metadata_only": sum(1 for e in edge_rows if e["match_bases"] == ["title_year_first_author"]),
        "edges_not_reported_by_some_reporting_provider": sum(
            1 for e in edge_rows if e["provider_support"] < len(e["providers_reporting_source_references"])),
        "unresolved_citing_observations": len(unresolved_citing),
        "identity_conflicts": len(resolution["identifier_conflicts"]),
        "ambiguous_identity_groups": len(resolution["ambiguous"]),
        "retracted_nodes": sum(1 for nd in nodes if nd["is_retracted"]),
        "providers": dict(sorted(provider_stats.items())),
    }
    return {
        "schema_version": SCHEMA_VERSION, "direction": "citing_work_to_cited_work",
        "nodes": nodes, "edges": edge_rows,
        "ambiguous_references": sorted(ambiguous, key=lambda x: (x["source"], x["provider"], x["raw_reference_hash"])),
        "external_references": [{**v, "providers": sorted(v["providers"])} for _, v in sorted(external.items())],
        "self_citations": sorted(self_cites, key=lambda x: (x["source"], x["provider"], x["raw_reference_hash"])),
        "unparseable_references": unparseable,
        "unresolved_citing_observations": unresolved_citing,
        "identity": {k: resolution[k] for k in ("ambiguous", "identifier_conflicts", "unidentifiable_records")},
        "coverage": coverage, "limitations": list(_LIMITATIONS),
    }


def build_reconciled_citation_graph(records: list[dict[str, Any]],
                                    observations: list[dict[str, Any]] | None = None,
                                    min_confidence: float = 0.0) -> dict[str, Any]:
    """Reconcile edges, then run the existing graph analytics over the result.

    The returned dict is the standard :func:`build_citation_graph` output plus
    ``reconciliation`` (edge provenance) and ``coverage`` (denominators).
    Edges below ``min_confidence`` are excluded from analytics but counted.
    """
    if not (0.0 <= float(min_confidence) <= 1.0):
        raise ValueError("min_confidence must be within [0, 1]")
    rec = reconcile_citation_edges(records, observations)
    kept = [e for e in rec["edges"] if e["confidence"] >= min_confidence]
    refs: dict[str, list[str]] = {n["cluster_id"]: [] for n in rec["nodes"]}
    for e in kept:
        refs[e["source"]].append(e["target"])
    for x in rec["external_references"]:
        refs[x["source"]].append(x["external_key"])
    for x in rec["ambiguous_references"]:
        refs[x["source"]].append("ambiguous:" + x["raw_reference_hash"])
    graph_records = []
    for n in rec["nodes"]:
        graph_records.append({"graph_node_id": n["cluster_id"], "title": n["title"], "doi": n["doi"],
                              "year": n["year"], "cited_by_count": n["cited_by_count"],
                              "source": ",".join(n["providers"]), "url": None,
                              "referenced_works": sorted(set(refs[n["cluster_id"]]))})
    graph = build_citation_graph(graph_records)
    by_pair = {(e["source"], e["target"]): e for e in kept}
    for row in graph["edges"]:
        e = by_pair.get((row["source"], row["target"]))
        if e:
            row.update({k: e[k] for k in ("confidence", "confidence_label", "match_bases", "providers",
                                          "corroboration", "provenance")})
    node_meta = {n["cluster_id"]: n for n in rec["nodes"]}
    for row in graph["nodes"]:
        meta = node_meta.get(row["id"], {})
        row.update({k: meta.get(k) for k in ("providers", "identity_confidence", "identity_flags",
                                              "is_retracted", "identity_match_bases")})
    coverage = dict(rec["coverage"])
    coverage["edges_excluded_below_min_confidence"] = len(rec["edges"]) - len(kept)
    coverage["min_confidence"] = float(min_confidence)
    graph["coverage"] = {**graph.get("coverage", {}), "reconciliation": coverage}
    graph["reconciliation"] = {k: rec[k] for k in ("schema_version", "ambiguous_references", "external_references",
                                                    "self_citations", "unparseable_references",
                                                    "unresolved_citing_observations", "identity")}
    graph["limitations"] = list(graph["limitations"]) + rec["limitations"]
    return graph
