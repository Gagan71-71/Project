"""Auditable scholarly citation graph analytics.

Edges are directed from citing work to cited work. Graph analytics are descriptive;
they never modify relevance scores or imply research quality/causal influence.
"""
from __future__ import annotations
import json, sqlite3
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
from urllib.parse import unquote


def _norm_openalex(value: str) -> str:
    value = str(value or "").strip().rstrip("/")
    if not value:
        return ""
    value = value.replace("http://openalex.org/", "https://openalex.org/")
    if value.startswith("https://openalex.org/"):
        suffix = value.rsplit("/", 1)[-1]
        return "https://openalex.org/" + suffix if suffix else ""
    # OpenAlex work IDs have a stable W + digits shape. Do not turn arbitrary
    # identifiers (notably DOI strings) into fabricated OpenAlex URLs.
    if value.startswith("W") and value[1:].isdigit():
        return "https://openalex.org/" + value
    return ""


_DOI_PREFIXES = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/",
                 "https://www.doi.org/", "http://www.doi.org/", "doi.org/", "dx.doi.org/", "doi:")


def _norm_doi(value: Any) -> str:
    doi = str(value or "").strip().lower()
    if "%2f" in doi:
        doi = unquote(doi)
    for prefix in _DOI_PREFIXES:
        if doi.startswith(prefix):
            doi = doi[len(prefix):].strip()
            break
    return doi.strip().rstrip(".,; ")


def _reference_values(refs: Any) -> list[str]:
    if isinstance(refs, dict):
        refs = refs.get("ids") or refs.get("references") or []
    if isinstance(refs, str):
        refs = [refs]
    values = []
    for ref in refs or []:
        if isinstance(ref, dict):
            ref = ref.get("id") or ref.get("openalex_id") or ref.get("doi")
        value = str(ref or "").strip()
        if value:
            values.append(value)
    return values


def paper_key(paper: dict[str, Any]) -> str:
    # Records already reconciled by citation_intelligence.reconciliation carry an
    # explicit node ID; honoring it prevents re-merging deliberately separate works.
    explicit = str(paper.get("graph_node_id") or "").strip()
    if explicit:
        return explicit
    oid = _norm_openalex(paper.get("openalex_id") or paper.get("id"))
    if oid:
        return oid
    doi = _norm_doi(paper.get("doi"))
    if doi:
        return "doi:" + doi
    title = " ".join(str(paper.get("title") or "").lower().split())
    return "title:" + title if title else ""


def build_citation_graph(papers: list[dict[str, Any]]) -> dict[str, Any]:
    """Build induced citation graph, co-citation and bibliographic-coupling projections."""
    nodes: dict[str, dict[str, Any]] = {}
    aliases: dict[str, str] = {}
    for p in papers:
        key = paper_key(p)
        if not key:
            continue
        nodes.setdefault(key, {
            "id": key, "title": str(p.get("title") or "Untitled"),
            "doi": p.get("doi"), "year": p.get("year"),
            "cited_by_count": int(p.get("cited_by_count") or 0),
            "source": p.get("source"), "url": p.get("url"),
        })
        aliases.setdefault(key, key)
        if p.get("graph_node_id"):
            # Pre-resolved records: references already use node IDs; do not add
            # DOI/OpenAlex aliases that could re-link deliberately separate works.
            continue
        oid = _norm_openalex(p.get("openalex_id") or p.get("id"))
        if oid:
            aliases[oid] = key
            aliases[oid.rsplit("/", 1)[-1]] = key
        doi = _norm_doi(p.get("doi"))
        if doi:
            aliases["doi:" + doi] = key

    edges: set[tuple[str, str]] = set()
    refs_by_node: dict[str, set[str]] = defaultdict(set)
    observed_reference_entries: set[tuple[str, str]] = set()
    self_citations: set[tuple[str, str]] = set()
    resolved_entries: set[tuple[str, str]] = set()
    for p in papers:
        source = paper_key(p)
        if source not in nodes:
            continue
        refs = p.get("referenced_works") or p.get("references") or []
        for ref_str in _reference_values(refs):
            normalized_openalex = _norm_openalex(ref_str)
            normalized_doi = _norm_doi(ref_str)
            ref_alias = ("doi:" + normalized_doi) if normalized_doi.startswith("10.") else normalized_openalex
            if not ref_alias:
                ref_alias = ref_str
            observed_reference_entries.add((source, ref_alias))
            target = aliases.get(normalized_openalex) or aliases.get("doi:" + normalized_doi) or aliases.get(ref_str)
            if target:
                resolved_entries.add((source, ref_alias))
                if target == source:
                    self_citations.add((source, ref_alias))
                    continue
                edges.add((source, target))
                refs_by_node[source].add(target)

    indegree = defaultdict(int)
    outdegree = defaultdict(int)
    adjacency = defaultdict(set)
    for source, target in edges:
        outdegree[source] += 1
        indegree[target] += 1
        adjacency[source].add(target)
        adjacency[target].add(source)

    cocitation = defaultdict(int)
    for refs in refs_by_node.values():
        ordered = sorted(refs)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                cocitation[(a, b)] += 1

    # Inverted index avoids comparing every paper pair when the graph is sparse.
    # A pair is emitted only when at least one shared reference exists.
    coupling = defaultdict(int)
    citing_papers_by_reference: dict[str, list[str]] = defaultdict(list)
    for citing_paper, cited_works in refs_by_node.items():
        for cited_work in cited_works:
            citing_papers_by_reference[cited_work].append(citing_paper)
    for citing_papers in citing_papers_by_reference.values():
        ordered = sorted(set(citing_papers))
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                coupling[(a, b)] += 1

    # Weakly connected components; isolates count as components.
    components, unseen = [], set(nodes)
    while unseen:
        start = unseen.pop(); component = {start}; queue = deque([start])
        while queue:
            cur = queue.popleft()
            for nxt in adjacency[cur] & unseen:
                unseen.remove(nxt); component.add(nxt); queue.append(nxt)
        components.append(sorted(component))

    node_rows = []
    n = len(nodes)
    for key, node in nodes.items():
        node_rows.append({**node, "in_degree": indegree[key], "out_degree": outdegree[key],
                          "degree_centrality": ((indegree[key] + outdegree[key]) / (2 * (n - 1))) if n > 1 else 0.0})
    edge_rows = [{"source": a, "target": b, "relation": "cites"} for a, b in sorted(edges)]
    # Salton's cosine normalizes raw co-occurrence counts by each paper's own
    # in-snapshot citation (co-citation) or reference (coupling) count, so that
    # highly cited papers do not dominate purely by size (van Eck & Waltman 2009).
    def _cosine(count: int, x: int, y: int) -> float:
        return round(count / ((x * y) ** 0.5), 6) if x and y else 0.0
    cocit_rows = [{"paper_a": a, "paper_b": b, "shared_citers": count,
                   "salton_cosine": _cosine(count, indegree[a], indegree[b])}
                  for (a, b), count in sorted(cocitation.items(), key=lambda x: (-x[1], x[0]))]
    coupling_rows = [{"paper_a": a, "paper_b": b, "shared_references": count,
                      "salton_cosine": _cosine(count, len(refs_by_node[a]), len(refs_by_node[b]))}
                     for (a, b), count in sorted(coupling.items(), key=lambda x: (-x[1], x[0]))]
    reference_lists_by_node: dict[str, bool] = {key: False for key in nodes}
    for p in papers:
        key = paper_key(p)
        if key in reference_lists_by_node:
            refs = p.get("referenced_works") or p.get("references") or []
            if _reference_values(refs):
                reference_lists_by_node[key] = True
    papers_with_refs = sum(reference_lists_by_node.values())
    observed_count = len(observed_reference_entries)
    resolved_count = len(resolved_entries)
    return {
        "schema_version": "1.1", "direction": "citing_work_to_cited_work",
        "nodes": node_rows, "edges": edge_rows,
        "co_citation": cocit_rows, "bibliographic_coupling": coupling_rows,
        "components": components,
        "diagnostics": {
            "input_records": len(papers), "unique_nodes": n, "citation_edges_in_corpus": len(edge_rows),
            "papers_with_reference_lists": papers_with_refs,
            "reference_list_coverage": papers_with_refs / n if n else 0.0,
            "total_reference_entries_observed": observed_count,
            "in_corpus_reference_coverage": resolved_count / observed_count if observed_count else 0.0,
            "resolved_reference_entries": resolved_count,
            "self_citation_entries": len(self_citations),
            "unresolved_external_reference_entries": max(0, observed_count - resolved_count),
            "isolated_nodes": sum(1 for k in nodes if not adjacency[k]),
            "weak_component_count": len(components),
            # Backward-compatible alias; excludes resolved self-citations from external count.
            "external_references_not_in_graph": max(0, observed_count - resolved_count),
        },
        "coverage": {
            "reference_list_coverage": {"numerator": papers_with_refs, "denominator": n},
            "in_corpus_reference_coverage": {"numerator": resolved_count, "denominator": observed_count},
            "unresolved_external_reference_entries": max(0, observed_count - resolved_count),
            "papers_without_reference_lists": n - papers_with_refs,
            "note": "Missing reference lists and external references are unobserved edges, not absent citations.",
        },
        "limitations": [
            "Only references supplied in the input records are represented; missing reference lists create incomplete edges.",
            "Reference coverage counts unique source-reference pairs; unresolved external references and self-citations are reported separately.",
            "Co-citation and bibliographic coupling are computed only within this graph snapshot.",
            "Citation counts and centrality are descriptive, not measures of quality, truth, or causal influence.",
            "The graph does not alter retrieval relevance scores or ranking.",
        ],
    }


class CitationGraphStore:
    """SQLite snapshot store with atomic transaction semantics."""
    def __init__(self, path: str | Path = "data/citation_graphs.sqlite3"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS graph_snapshots (snapshot_id TEXT PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, payload TEXT NOT NULL)")

    def save(self, snapshot_id: str, graph: dict[str, Any]) -> None:
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO graph_snapshots(snapshot_id,payload) VALUES(?,?)",
                       (snapshot_id, json.dumps(graph, ensure_ascii=False)))

    def load(self, snapshot_id: str) -> dict[str, Any] | None:
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM graph_snapshots WHERE snapshot_id=?", (snapshot_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_snapshots(self) -> list[dict[str, str]]:
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT snapshot_id,created_at FROM graph_snapshots ORDER BY created_at DESC").fetchall()
        return [{"snapshot_id": r[0], "created_at": r[1]} for r in rows]
