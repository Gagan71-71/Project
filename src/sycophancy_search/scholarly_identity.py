"""Scholarly identity resolution and provenance (roadmap RS-05 and section 3.6).

Normalises the persistent identifiers scholarly providers return and groups
provider records that describe the *same* record, without ever folding distinct
records together:

* DOI variants: ``doi:`` / ``DOI:`` / ``info:doi/`` prefixes, resolver URLs
  (``doi.org``, ``dx.doi.org``, ``http``/``https``, ``www``), percent-encoding,
  surrounding whitespace and trailing punctuation. DOIs compare case-insensitively
  (the DOI system is case-insensitive), so the identity key is lower case.
* PMID: bare digits, ``PMID:`` prefixes and PubMed URLs.
* PMCID: ``PMC123``, bare digits in a PMCID field, PMC / Europe PMC URLs, and a
  ``.N`` version suffix (kept as the version).
* arXiv: ``arXiv:`` prefixes, abs/pdf URLs (``.pdf`` suffix), new-style
  (``2101.00001``) and old-style (``hep-th/9901001``) identifiers, the arXiv DOI
  ``10.48550/arXiv.<id>``, and a ``vN`` version suffix (kept as the version).

Record kinds are kept distinct: a ``preprint``, the ``published`` article, a
``correction`` notice, a ``retraction`` notice and an ``expression_of_concern``
are never merged into one cluster, and neither are two different versions
(arXiv ``v1`` vs ``v2``, PMC ``.1`` vs ``.2``). When such records share an
identifier (for example an arXiv preprint that lists its journal DOI) the
resolver records a *relation* between the clusters instead of merging them.

Every cluster keeps per-source provenance: which provider supplied which member
and which identifiers, plus the licence/access classification per provider.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping
from urllib.parse import unquote

SCHEMA = "scholarly-identity/1"

# ---------------------------------------------------------------------------
# Identifier normalisation
# ---------------------------------------------------------------------------

_DOI_PREFIX = re.compile(
    r"^(?:(?:https?://)?(?:www\.)?(?:dx\.)?doi\.org/|info:doi/|doi\s*:\s*|doi\s+)", re.I)
_DOI_BODY = re.compile(r"^10\.\d{4,9}/\S+$")
_ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$", re.I)


def normalize_doi(value: Any) -> str | None:
    """Canonical lower-case DOI, or None when the value is not a DOI."""
    text = str(value or "").strip()
    if not text:
        return None
    for _ in range(3):  # tolerate "https://doi.org/doi:10..." style double prefixes
        stripped = _DOI_PREFIX.sub("", text).strip()
        if stripped == text:
            break
        text = stripped
    if "%" in text:
        text = unquote(text)
    text = text.strip().rstrip(".,;:)]}>\"'").strip()
    text = text.lower()
    return text if _DOI_BODY.match(text) else None


_PMID_PREFIX = re.compile(r"^(?:https?://(?:www\.)?(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/"
                          r"|pmid\s*:?\s*|pubmed\s*:?\s*)", re.I)


def normalize_pmid(value: Any) -> str | None:
    """PubMed ID as digits without leading zeros, or None."""
    text = _PMID_PREFIX.sub("", str(value or "").strip()).strip().strip("/").split("?")[0].strip("/")
    if not text.isdigit() or len(text) > 9:
        return None
    text = text.lstrip("0")
    return text or None


_PMCID_PREFIX = re.compile(
    r"^(?:https?://(?:www\.)?(?:ncbi\.nlm\.nih\.gov/pmc/articles/|pmc\.ncbi\.nlm\.nih\.gov/articles/|"
    r"europepmc\.org/(?:article/pmc/|articles?/))|pmcid\s*:?\s*)", re.I)


@dataclass(frozen=True)
class VersionedId:
    base: str
    version: str | None = None

    @property
    def text(self) -> str:
        return self.base + (self.version or "")


def normalize_pmcid(value: Any, *, bare_digits_ok: bool = True) -> VersionedId | None:
    """``PMC123`` (upper case) plus an optional ``.N`` version, or None."""
    text = _PMCID_PREFIX.sub("", str(value or "").strip()).strip().strip("/").split("?")[0].strip("/")
    match = re.fullmatch(r"(?i)(pmc)?(\d{1,10})(?:\.(\d+))?", text)
    if not match or (not match.group(1) and not bare_digits_ok):
        return None
    return VersionedId("PMC" + match.group(2), f".{match.group(3)}" if match.group(3) else None)


_ARXIV_PREFIX = re.compile(r"^(?:(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/|arxiv\s*:\s*)", re.I)
_ARXIV_NEW = re.compile(r"^(\d{4}\.\d{4,5})(v\d+)?$", re.I)
_ARXIV_OLD = re.compile(r"^([a-z][a-z-]*(?:\.[a-z]{2})?/\d{7})(v\d+)?$", re.I)


def normalize_arxiv_id(value: Any) -> VersionedId | None:
    """arXiv identifier (base, version). Old-style archives are lower case."""
    text = str(value or "").strip()
    doi = normalize_doi(text)
    if doi:  # only the arXiv DOI (10.48550/arXiv.<id>) names an arXiv record
        match = _ARXIV_DOI.match(doi)
        if not match:
            return None
        text = match.group(1)
    text = _ARXIV_PREFIX.sub("", text).strip().strip("/")
    text = re.sub(r"(?i)\.pdf$", "", text)
    match = _ARXIV_NEW.match(text)
    if match:
        return VersionedId(match.group(1), match.group(2).lower() if match.group(2) else None)
    match = _ARXIV_OLD.match(text)
    if match:
        archive, number = match.group(1).rsplit("/", 1)
        return VersionedId(f"{archive.lower()}/{number}", match.group(2).lower() if match.group(2) else None)
    return None


# ---------------------------------------------------------------------------
# Record kinds
# ---------------------------------------------------------------------------

PREPRINT, PUBLISHED, CORRECTION, RETRACTION, CONCERN = (
    "preprint", "published", "correction", "retraction", "expression_of_concern")
KINDS = (PREPRINT, PUBLISHED, CORRECTION, RETRACTION, CONCERN)

# DOI prefixes registered to preprint servers (a preprint DOI, not the journal version).
PREPRINT_DOI_PREFIXES = ("10.1101/", "10.48550/", "10.21203/", "10.20944/", "10.2139/ssrn", "10.31219/",
                         "10.31234/", "10.31235/", "10.31222/", "10.26434/", "10.36227/")

_TYPE_RULES = (
    (RETRACTION, re.compile(r"retraction of publication|^retraction$|retraction notice|\bretraction\b", re.I)),
    (CONCERN, re.compile(r"expression of concern", re.I)),
    (CORRECTION, re.compile(r"published erratum|\berratum\b|\bcorrection\b|corrigendum", re.I)),
    (PREPRINT, re.compile(r"\bpreprint\b|posted-content", re.I)),
)
# Notice titles: the keyword must be followed by "to" or a separator, so
# "Correction of vitamin D deficiency ..." stays an ordinary article.
_NOTICE_TAIL = r"(?:\s+to\b|\s*[:\-\u2013\u2014])"
_TITLE_RULES = (
    (RETRACTION, re.compile(r"^\s*(?:notice of\s+)?retraction(?:\s+notice|\s+note)?" + _NOTICE_TAIL, re.I)),
    (CONCERN, re.compile(r"^\s*(?:editorial\s+)?expression of concern" + _NOTICE_TAIL, re.I)),
    (CORRECTION, re.compile(r"^\s*(?:correction|erratum|corrigendum)" + _NOTICE_TAIL, re.I)),
)


def record_kind(record: Mapping[str, Any]) -> str:
    """Classify a provider record as preprint, published, correction, retraction or concern.

    A *retracted* article stays ``published`` (with ``retracted: True`` in its
    provenance); only the retraction *notice* is a ``retraction`` record.
    """
    types = str(record.get("publication_type") or "")
    for kind, rule in _TYPE_RULES:
        if rule.search(types.replace("Retracted Publication", "")):
            return kind
    title = str(record.get("title") or "")
    for kind, rule in _TITLE_RULES:
        if rule.search(title):
            return kind
    source = str(record.get("source") or record.get("provider") or "")
    if source == "arXiv" or str(record.get("europepmc_source") or "").upper() == "PPR":
        return PREPRINT
    doi = normalize_doi(record.get("doi"))
    if doi and doi.startswith(PREPRINT_DOI_PREFIXES):
        return PREPRINT
    return PUBLISHED


# ---------------------------------------------------------------------------
# Identity keys and resolution
# ---------------------------------------------------------------------------

def record_identifiers(record: Mapping[str, Any]) -> dict[str, Any]:
    """Normalised identifiers of one provider record, with versions where they exist."""
    ids: dict[str, Any] = {}
    doi = normalize_doi(record.get("doi"))
    arxiv = normalize_arxiv_id(record.get("arxiv_id")) if record.get("arxiv_id") else None
    if doi:
        match = _ARXIV_DOI.match(doi)
        if match and arxiv is None:
            arxiv = normalize_arxiv_id(match.group(1))
        ids["doi"] = doi
    if arxiv is None and str(record.get("source") or "") == "arXiv":
        arxiv = normalize_arxiv_id(record.get("url"))
    if arxiv:
        ids["arxiv"] = arxiv.base
        if arxiv.version:
            ids["arxiv_version"] = arxiv.version
    pmid = normalize_pmid(record.get("pmid"))
    if pmid:
        ids["pmid"] = pmid
    pmcid = normalize_pmcid(record.get("pmcid"))
    if pmcid:
        ids["pmcid"] = pmcid.base
        if pmcid.version:
            ids["pmcid_version"] = pmcid.version
    return ids


def record_version(identifiers: Mapping[str, Any]) -> str:
    """Version label used to keep versioned records apart ('' when unversioned)."""
    parts = []
    if identifiers.get("arxiv_version"):
        parts.append("arxiv" + identifiers["arxiv_version"])
    if identifiers.get("pmcid_version"):
        parts.append("pmc" + identifiers["pmcid_version"])
    return "+".join(parts)


def identity_keys(record: Mapping[str, Any]) -> list[str]:
    """Plain identifier keys (``doi:…``, ``pmid:…``, ``pmcid:…``, ``arxiv:…``) for one record."""
    ids = record_identifiers(record)
    return [f"{name}:{ids[name]}" for name in ("doi", "pmid", "pmcid", "arxiv") if ids.get(name)]


def primary_identity(record: Mapping[str, Any]) -> str:
    """One stable identity string for metrics: DOI, else PMID, PMCID, arXiv, provider id, title."""
    keys = identity_keys(record)
    if keys:
        return keys[0]
    for field in ("openalex_id", "semantic_scholar_id", "europepmc_id"):
        if record.get(field):
            return f"{field}:{str(record[field]).strip().lower()}"
    return "title:" + " ".join(re.findall(r"[a-z0-9]+", str(record.get("title") or "").lower()))


class _UnionFind:
    def __init__(self, size: int):
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


_NOTICE_RELATIONS = {CORRECTION: "corrects", RETRACTION: "retracts", CONCERN: "raises_concern_about"}
_CROSSREF_UPDATE = {"correction": CORRECTION, "erratum": CORRECTION, "corrigendum": CORRECTION,
                    "retraction": RETRACTION, "withdrawal": RETRACTION, "removal": RETRACTION,
                    "expression_of_concern": CONCERN, "expression-of-concern": CONCERN}
_PUBMED_RELATION = {"RetractionOf": "retracts", "ErratumFor": "corrects", "ExpressionOfConcernFor": "raises_concern_about",
                    "RetractionIn": "retracted_by", "ErratumIn": "corrected_by",
                    "ExpressionOfConcernIn": "concern_raised_by", "UpdateIn": "updated_by", "UpdateOf": "updates"}


def resolve_identities(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Group provider records into clusters of the same record; never merge distinct kinds or versions.

    Returns ``{"schema", "clusters", "relations", "record_cluster"}``. A cluster is
    ``(kind, version)`` plus every record sharing an identifier with it; records
    of another kind or version that share an identifier are linked by a relation.
    """
    from .licensing.source_access import source_access_by_provider

    rows = [dict(r) for r in records or () if isinstance(r, Mapping)]
    meta = []
    for row in rows:
        ids = record_identifiers(row)
        meta.append({"kind": record_kind(row), "version": record_version(ids), "ids": ids,
                     "keys": [f"{n}:{ids[n]}" for n in ("doi", "pmid", "pmcid", "arxiv") if ids.get(n)]})
    uf = _UnionFind(len(rows))
    owner: dict[tuple[str, str, str], int] = {}
    for index, item in enumerate(meta):
        for key in item["keys"]:
            scoped = (item["kind"], item["version"], key)
            if scoped in owner:
                uf.union(owner[scoped], index)
            else:
                owner[scoped] = index
    groups: dict[int, list[int]] = {}
    for index in range(len(rows)):
        groups.setdefault(uf.find(index), []).append(index)
    clusters, record_cluster = [], [""] * len(rows)
    for number, members in enumerate(sorted(groups.values(), key=lambda m: m[0]), start=1):
        cluster_id = f"C{number:04d}"
        identifiers: dict[str, list[str]] = {}
        for index in members:
            record_cluster[index] = cluster_id
            for name, value in meta[index]["ids"].items():
                if not name.endswith("_version"):
                    identifiers.setdefault(name, [])
                    if value not in identifiers[name]:
                        identifiers[name].append(value)
        provenance = [{"record_index": index, "provider": str(rows[index].get("source") or rows[index].get("provider") or ""),
                       "identifiers": meta[index]["ids"], "title": str(rows[index].get("title") or "")[:300],
                       "retracted": rows[index].get("is_retracted") is True or
                       "Retracted Publication" in str(rows[index].get("publication_type") or "")}
                      for index in members]
        clusters.append({"cluster_id": cluster_id, "kind": meta[members[0]]["kind"],
                         "version": meta[members[0]]["version"] or None,
                         "identifiers": identifiers, "members": provenance,
                         "providers": sorted({p["provider"] for p in provenance}),
                         "retracted": any(p["retracted"] for p in provenance),
                         "source_access": source_access_by_provider(rows[i] for i in members)})
    relations = _relations(rows, meta, record_cluster)
    return {"schema": SCHEMA, "clusters": clusters, "relations": relations, "record_cluster": record_cluster}


def _relations(rows: list[dict], meta: list[dict], record_cluster: list[str]) -> list[dict[str, Any]]:
    by_key: dict[str, set[str]] = {}
    for index, item in enumerate(meta):
        for key in item["keys"]:
            by_key.setdefault(key, set()).add(record_cluster[index])
    kind_of = {record_cluster[i]: meta[i]["kind"] for i in range(len(meta))}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(source: str, target: str, relation: str, evidence: str) -> None:
        if source and target and source != target and (source, target, relation) not in seen:
            seen.add((source, target, relation))
            out.append({"from": source, "to": target, "relation": relation, "evidence": evidence})

    # Shared identifier across different kinds or versions: linked, never merged.
    for key, clusters in sorted(by_key.items()):
        ordered = sorted(clusters)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                if kind_of[a] == kind_of[b]:
                    relation = "version_of"
                elif PREPRINT in (kind_of[a], kind_of[b]) and PUBLISHED in (kind_of[a], kind_of[b]):
                    a, b = (a, b) if kind_of[a] == PREPRINT else (b, a)
                    relation = "preprint_of"
                else:
                    relation = "shares_identifier"
                add(a, b, relation, f"shared identifier {key}")
    # Notices that name their target (Crossref update-to, PubMed CommentsCorrections).
    doi_cluster = {key[4:]: c for key, cs in by_key.items() if key.startswith("doi:") for c in cs
                   if kind_of[c] == PUBLISHED}
    pmid_cluster = {key[5:]: c for key, cs in by_key.items() if key.startswith("pmid:") for c in cs}
    for index, row in enumerate(rows):
        here = record_cluster[index]
        for update in row.get("crossref_update_to") or []:
            if not isinstance(update, Mapping):
                continue
            target = doi_cluster.get(normalize_doi(update.get("DOI")) or "")
            kind = _CROSSREF_UPDATE.get(str(update.get("type") or "").lower())
            if target and kind:
                add(here, target, _NOTICE_RELATIONS[kind], f"Crossref update-to {update.get('type')}")
        for item in row.get("pubmed_relations") or []:
            if not isinstance(item, Mapping):
                continue
            target = pmid_cluster.get(normalize_pmid(item.get("pmid")) or "")
            relation = _PUBMED_RELATION.get(str(item.get("relation") or ""))
            if target and relation:
                add(here, target, relation, f"PubMed CommentsCorrections {item.get('relation')}")
    return out
