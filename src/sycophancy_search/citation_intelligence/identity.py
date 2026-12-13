"""Conservative scholarly work identity resolution.

Matching hierarchy (strongest first):

1. ``doi_exact`` -- normalized DOI equality (DOIs are case-insensitive).
2. ``provider_id_exact`` -- same-namespace provider identifier equality
   (OpenAlex work ID, Semantic Scholar paper ID, PMID, arXiv ID).
3. ``title_year_first_author`` -- normalized title AND publication year AND
   first-author family name all equal, the title is not generic/too short and
   no hard identifier conflicts.

Anything weaker (title only, year mismatch, missing first author, conflicting
DOIs) is never merged; it is reported as ambiguous so a reviewer can decide.
The resolution is order-independent: clusters and their IDs depend only on the
multiset of input records, never on their order.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any
from urllib.parse import unquote

from ..citation_graph import _norm_openalex

MATCH_SCORES = {"doi_exact": 0.98, "provider_id_exact": 0.95, "title_year_first_author": 0.70}
HARD_BASES = {"doi_exact", "provider_id_exact"}
PROVIDER_ID_NAMESPACES = ("openalex", "s2", "pmid", "arxiv")
# Records whose normalized title is one of these (or shorter than three tokens)
# are never merged by metadata: editorials, errata and replies routinely share
# titles, years and authors with unrelated items.
GENERIC_TITLES = {
    "introduction", "editorial", "erratum", "correction", "corrigendum", "reply",
    "response", "commentary", "preface", "foreword", "index", "contents",
    "letter to the editor", "book review", "abstracts", "in this issue",
    "retraction", "retraction notice", "notice of retraction", "editorial board",
    "expression of concern", "author index", "subject index", "front matter",
    "back matter", "untitled", "news", "acknowledgments", "acknowledgements",
}
_DOI_PREFIXES = (
    "https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/",
    "https://www.doi.org/", "http://www.doi.org/", "doi.org/", "dx.doi.org/", "doi:", "doi ",
)
_DOI_RX = re.compile(r"^10\.[0-9]+(?:\.[0-9]+)*/\S+$")
_S2_RX = re.compile(r"^[0-9a-f]{40}$")
_ARXIV_RX = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[a-z]{2})?/\d{7})$")
_TAG_RX = re.compile(r"<[^>]{0,200}>")


def normalize_doi(value: Any) -> str:
    """Return a lower-cased bare DOI, or "" when the value is not a DOI.

    Handles resolver URL prefixes, ``doi:`` labels, percent-encoding, case and
    trailing punctuation (the common Crossref prefix/suffix error classes).
    Never guesses: a string that does not look like ``10.<registrant>/<suffix>``
    after cleaning yields "".
    """
    if value is None or isinstance(value, bool):
        return ""
    doi = unquote(str(value)).strip().strip("<>\"' ").lower()
    changed = True
    while changed:
        changed = False
        for prefix in _DOI_PREFIXES:
            if doi.startswith(prefix):
                doi = doi[len(prefix):].strip()
                changed = True
    doi = doi.rstrip(".,;:)]}>\"' ")
    return doi if _DOI_RX.match(doi) else ""


def normalize_title(value: Any) -> str:
    text = _TAG_RX.sub(" ", str(value or ""))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = re.sub(r"[^\w]+", " ", text).replace("_", " ")
    return " ".join(text.split())


def title_is_mergeable(title_key: str) -> bool:
    return bool(title_key) and title_key not in GENERIC_TITLES and len(title_key.split()) >= 3


def _norm_name_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return " ".join(re.sub(r"[^\w,]+", " ", text).replace("_", " ").split())


def split_person_name(name: Any) -> tuple[str, tuple[str, ...]]:
    """Return (family, given_tokens) from "Given Family" or "Family, Given"."""
    text = _norm_name_text(name)
    if not text:
        return "", ()
    if "," in text:
        family, _, given = text.partition(",")
        family = " ".join(family.replace(",", " ").split())
        given_tokens = tuple(given.replace(",", " ").split())
    else:
        tokens = text.replace(",", " ").split()
        family, given_tokens = tokens[-1], tuple(tokens[:-1])
    return family, given_tokens


def _author_names(authors: Any) -> list[str]:
    if isinstance(authors, str):
        return [a.strip() for a in authors.split(";") if a.strip()]
    names = []
    for item in authors or []:
        if isinstance(item, dict):
            inner = item.get("author") if isinstance(item.get("author"), dict) else {}
            name = (item.get("display_name") or item.get("name") or inner.get("display_name")
                    or " ".join(filter(None, [item.get("given"), item.get("family")])))
            if not name and item.get("family"):
                name = item["family"]
        else:
            name = item
        if name and str(name).strip():
            names.append(str(name).strip())
    return names


def first_author_family(record: dict[str, Any]) -> str:
    if record.get("first_author"):
        return split_person_name(record["first_author"])[0]
    for field in ("authorships", "authors", "author"):
        names = _author_names(record.get(field))
        if names:
            return split_person_name(names[0])[0]
    return ""


def _year(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        year = int(str(value).strip()[:4])
    except (TypeError, ValueError):
        return None
    return year if 1000 <= year <= 2999 else None


def _record_year(record: dict[str, Any]) -> int | None:
    for field in ("year", "publication_year"):
        y = _year(record.get(field))
        if y:
            return y
    issued = record.get("issued") or record.get("published")
    if isinstance(issued, dict):
        parts = issued.get("date-parts") or [[None]]
        if parts and parts[0]:
            return _year(parts[0][0])
    return None


def _s2_id(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if _S2_RX.match(v) else ""


def work_identifiers(record: dict[str, Any]) -> dict[str, str]:
    """Extract normalized identifiers; unknown or malformed values are omitted."""
    ids: dict[str, str] = {}
    nested = record.get("ids") if isinstance(record.get("ids"), dict) else {}
    ext = record.get("externalIds") if isinstance(record.get("externalIds"), dict) else {}
    doi = ""
    for candidate in (record.get("doi"), record.get("DOI"), nested.get("doi"), ext.get("DOI")):
        doi = normalize_doi(candidate)
        if doi:
            break
    if not doi:
        # Some reference lists carry a DOI or DOI URL in the generic id field.
        doi = normalize_doi(record.get("id")) if "doi" in str(record.get("id") or "").lower() else ""
    if doi:
        ids["doi"] = doi
    oa = ""
    for candidate in (record.get("openalex_id"), nested.get("openalex"), record.get("id")):
        oa = _norm_openalex(candidate) if candidate else ""
        if oa:
            break
    if oa:
        ids["openalex"] = oa.rsplit("/", 1)[-1].upper()
    s2 = _s2_id(record.get("semantic_scholar_id") or record.get("paperId"))
    if s2:
        ids["s2"] = s2
    pmid = str(record.get("pmid") or nested.get("pmid") or ext.get("PubMed") or "").strip()
    pmid = pmid.rsplit("/", 1)[-1]
    if pmid.isdigit() and pmid != "0":
        ids["pmid"] = pmid
    arxiv = str(record.get("arxiv_id") or ext.get("ArXiv") or "").strip().lower()
    arxiv = re.sub(r"v\d+$", "", arxiv.removeprefix("arxiv:"))
    if _ARXIV_RX.match(arxiv):
        ids["arxiv"] = arxiv
    return ids


def metadata_key(record: dict[str, Any]) -> tuple[str, int, str] | None:
    """(title, year, first-author family) or None when any part is missing/unsafe."""
    title = normalize_title(record.get("title") or record.get("article-title"))
    year = _record_year(record)
    author = first_author_family(record)
    if not (title_is_mergeable(title) and year and author):
        return None
    return title, year, author


def _content_hash(record: dict[str, Any]) -> str:
    payload = {"ids": work_identifiers(record), "title": normalize_title(record.get("title")),
               "year": _record_year(record), "author": first_author_family(record)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def compare_works(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Pairwise verdict: same / different / ambiguous, with basis and score."""
    ia, ib = work_identifiers(a), work_identifiers(b)
    if ia.get("doi") and ib.get("doi"):
        if ia["doi"] == ib["doi"]:
            conflicts = [ns for ns in PROVIDER_ID_NAMESPACES if ia.get(ns) and ib.get(ns) and ia[ns] != ib[ns]]
            if conflicts:
                return {"verdict": "ambiguous", "basis": "doi_match_with_provider_id_conflict",
                        "score": None, "conflicts": conflicts}
            return {"verdict": "same", "basis": "doi_exact", "score": MATCH_SCORES["doi_exact"]}
        return {"verdict": "different", "basis": "doi_conflict", "score": None}
    for ns in PROVIDER_ID_NAMESPACES:
        if ia.get(ns) and ib.get(ns):
            if ia[ns] == ib[ns]:
                return {"verdict": "same", "basis": "provider_id_exact", "score": MATCH_SCORES["provider_id_exact"],
                        "namespace": ns}
            return {"verdict": "different", "basis": f"{ns}_conflict", "score": None}
    ka, kb = metadata_key(a), metadata_key(b)
    if ka and kb and ka == kb:
        return {"verdict": "same", "basis": "title_year_first_author",
                "score": MATCH_SCORES["title_year_first_author"]}
    ta, tb = normalize_title(a.get("title")), normalize_title(b.get("title"))
    if ta and ta == tb:
        return {"verdict": "ambiguous", "basis": "title_match_without_full_metadata_agreement", "score": None}
    return {"verdict": "different", "basis": "no_matching_evidence", "score": None}


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)

    def groups(self, members) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for m in members:
            out.setdefault(self.find(m), []).append(m)
        return out


def _identifier_conflicts(id_sets: list[dict[str, str]]) -> list[str]:
    conflicts = []
    for ns in ("doi",) + PROVIDER_ID_NAMESPACES:
        values = {ids[ns] for ids in id_sets if ids.get(ns)}
        if len(values) > 1:
            conflicts.append(ns)
    return conflicts


def _cluster_id(id_sets: list[dict[str, str]], meta: tuple | None, hashes: list[str]) -> str:
    merged: dict[str, str] = {}
    for ids in id_sets:
        for k, v in ids.items():
            merged.setdefault(k, v)
    if merged.get("doi"):
        return "doi:" + merged["doi"]
    for ns in PROVIDER_ID_NAMESPACES:
        if merged.get(ns):
            return f"{ns}:{merged[ns]}"
    if meta:
        return "meta:" + hashlib.sha256(json.dumps(list(meta)).encode()).hexdigest()[:16]
    return "record:" + min(hashes)


def resolve_identities(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Cluster records that denote the same work; never merge uncertain matches.

    Returns clusters (with member indices, match bases and flags), ambiguous
    candidate pairs, identifier conflicts and unidentifiable record indices.
    Output does not depend on input order.
    """
    n = len(records)
    ids = [work_identifiers(r) if isinstance(r, dict) else {} for r in records]
    metas = [metadata_key(r) if isinstance(r, dict) else None for r in records]
    hashes = [_content_hash(r) if isinstance(r, dict) else "invalid" for r in records]
    titles = [normalize_title(r.get("title")) if isinstance(r, dict) else "" for r in records]
    unidentifiable = sorted(i for i in range(n) if not ids[i] and not titles[i])
    usable = [i for i in range(n) if i not in set(unidentifiable)]

    # Stage 1: hard identifier links.
    uf = _UnionFind(n)
    index: dict[tuple[str, str], int] = {}
    for i in usable:
        for ns, value in sorted(ids[i].items()):
            j = index.setdefault((ns, value), i)
            if j != i:
                uf.union(i, j)
    groups = uf.groups(usable)
    conflicts, flags_by_member = [], {}
    hard_clusters: list[list[int]] = []
    for members in groups.values():
        bad = _identifier_conflicts([ids[m] for m in members])
        if bad and len(members) > 1:
            # Fail closed: identifiers disagree, so nothing in this group is merged.
            conflicts.append({"member_content_hashes": sorted(hashes[m] for m in members),
                              "conflicting_namespaces": bad})
            for m in members:
                hard_clusters.append([m])
                flags_by_member.setdefault(m, set()).add("identifier_conflict_kept_separate")
        else:
            hard_clusters.append(sorted(members))

    # Stage 2: metadata links between conflict-free hard clusters.
    uf2 = _UnionFind(len(hard_clusters))
    by_meta: dict[tuple, list[int]] = {}
    for ci, members in enumerate(hard_clusters):
        if any("identifier_conflict_kept_separate" in flags_by_member.get(m, ()) for m in members):
            continue
        keys = {metas[m] for m in members if metas[m]}
        if len(keys) == 1:
            by_meta.setdefault(next(iter(keys)), []).append(ci)
    ambiguous_pairs = []
    metadata_merged: set[int] = set()
    for key, cis in by_meta.items():
        if len(cis) < 2:
            continue
        all_ids = [ids[m] for ci in cis for m in hard_clusters[ci]]
        if _identifier_conflicts(all_ids):
            for ci in cis:
                for m in hard_clusters[ci]:
                    flags_by_member.setdefault(m, set()).add("metadata_match_blocked_by_identifier_conflict")
            ambiguous_pairs.append({"reason": "metadata_match_blocked_by_identifier_conflict",
                                    "member_content_hashes": sorted(hashes[m] for ci in cis for m in hard_clusters[ci])})
            continue
        for ci in cis[1:]:
            uf2.union(cis[0], ci)
        metadata_merged.update(cis)

    # Report same-title pairs that were not merged (year/author disagreement, generic title...).
    title_groups: dict[str, set[int]] = {}
    for ci, members in enumerate(hard_clusters):
        for m in members:
            if titles[m]:
                title_groups.setdefault(titles[m], set()).add(uf2.find(ci))
    for title, roots in sorted(title_groups.items()):
        if len(roots) > 1:
            ambiguous_pairs.append({"reason": "same_normalized_title_not_merged", "title": title,
                                    "cluster_count": len(roots)})
            for ci, members in enumerate(hard_clusters):
                if uf2.find(ci) in roots:
                    for m in members:
                        if titles[m] == title:
                            flags_by_member.setdefault(m, set()).add("possible_duplicate_unmerged")

    final = uf2.groups(range(len(hard_clusters)))
    clusters, seen_ids = [], {}
    raw = []
    for root, cis in final.items():
        members = sorted(m for ci in cis for m in hard_clusters[ci])
        bases = set()
        if len(members) > 1:
            for ci in cis:
                if len(hard_clusters[ci]) > 1:
                    member_ids = [ids[m] for m in hard_clusters[ci]]
                    bases.add("doi_exact" if sum(bool(x.get("doi")) for x in member_ids) > 1 else "provider_id_exact")
            if len(cis) > 1:
                bases.add("title_year_first_author")
        meta_keys = {metas[m] for m in members if metas[m]}
        cid = _cluster_id([ids[m] for m in members], next(iter(meta_keys)) if len(meta_keys) == 1 else None,
                          [hashes[m] for m in members])
        flags = sorted(set().union(*(flags_by_member.get(m, set()) for m in members)))
        if "identifier_conflict_kept_separate" in flags:
            cid = "conflict:" + min(hashes[m] for m in members)
        raw.append((cid, members, bases, flags))
    # Deterministic disambiguation of colliding IDs (identical content duplicates
    # that could not be merged, e.g. conflict singletons with identical payloads).
    raw.sort(key=lambda x: (x[0], sorted(hashes[m] for m in x[1])))
    for cid, members, bases, flags in raw:
        count = seen_ids.get(cid, 0)
        seen_ids[cid] = count + 1
        final_id = cid if count == 0 else f"{cid}#{count + 1}"
        score = min((MATCH_SCORES[b] for b in bases), default=1.0)
        merged_ids: dict[str, str] = {}
        for m in members:
            for k, v in ids[m].items():
                merged_ids.setdefault(k, v)
        clusters.append({"cluster_id": final_id, "members": members,
                         "member_content_hashes": sorted(hashes[m] for m in members),
                         "match_bases": sorted(bases),
                         "identity_confidence": score, "identifiers": dict(sorted(merged_ids.items())),
                         "flags": flags})
    clusters.sort(key=lambda c: c["cluster_id"])
    record_to_cluster = {m: c["cluster_id"] for c in clusters for m in c["members"]}
    return {"clusters": clusters, "record_to_cluster": record_to_cluster,
            "ambiguous": sorted(ambiguous_pairs, key=lambda x: json.dumps(x, sort_keys=True)),
            "identifier_conflicts": sorted(conflicts, key=lambda x: json.dumps(x, sort_keys=True)),
            "unidentifiable_records": unidentifiable}
