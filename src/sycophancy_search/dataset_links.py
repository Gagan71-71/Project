"""Dataset-to-publication links, labelled ``confirmed`` or ``inferred``.

* **confirmed** means an explicit identifier states the link: a DOI, PMID, PMCID or arXiv id
  the user typed, or a ``relatedIdentifiers`` entry in the dataset's own metadata (DataCite
  style, e.g. ``IsSupplementTo`` a DOI). The link is keyed on that identifier exactly.
* **inferred** means the link was suggested from text overlap (titles, keywords). It is a lead
  to check, carries its overlap score, and is never stored or shown as confirmed.

Inferred links are returned as ``link_suggestion`` records, never as typed relationships,
because :mod:`facets.schema` deliberately refuses similarity as a relationship origin.

Neither label proves that the publication analysed this exact file; "confirmed" describes how
the link was established, not a review of the publication.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping
import re

from .dataset_upload import InvalidIdentifierError, dataset_record_id, link_dataset_to_publication, \
    parse_publication_identifier
from .facets.schema import TypedRelationship

CONFIRMED = "confirmed"
INFERRED = "inferred"
# DataCite relation types that state a dataset/publication relationship.
# (relation, dataset is the source endpoint)
_RELATIONS = {"issupplementto": ("dataset_supplements_article", True),
              "isdescribedby": ("dataset_supplements_article", True),
              "isreferencedby": ("article_uses_dataset", False),
              "iscitedby": ("article_uses_dataset", False)}
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset("a an and the of in on for to with by from at as is are be data dataset datasets study "
                  "analysis results using".split())
INFERENCE_NOTE = ("Inferred from text overlap only. Check the publication before relying on this link; it is not "
                  "confirmed by any identifier.")


def confirmed_link_from_user(sha256: str, identifier: Any) -> dict[str, Any]:
    """A confirmed link from an exact identifier the user typed (refuses titles and malformed ids)."""
    return link_dataset_to_publication(sha256, identifier)


def confirmed_links_from_metadata(sha256: str, related_identifiers: Iterable[Mapping[str, Any]]) -> tuple[
        list[dict[str, Any]], list[dict[str, str]]]:
    """Confirmed links from DataCite-style ``relatedIdentifiers``; returns ``(links, skipped)``.

    Entries whose relation type is not a publication relation, or whose identifier is not an
    exact DOI/PMID/PMCID/arXiv id, are skipped with a reason, never guessed.
    """
    links, skipped = [], []
    for n, entry in enumerate(related_identifiers, start=1):
        relation = str(entry.get("relationType") or entry.get("relation_type") or "").replace(" ", "").lower()
        raw = entry.get("relatedIdentifier") or entry.get("identifier") or ""
        if relation not in _RELATIONS:
            skipped.append({"entry": str(n), "reason": "relation type does not state a publication link"})
            continue
        try:
            parsed = parse_publication_identifier(raw)
        except InvalidIdentifierError:
            skipped.append({"entry": str(n), "reason": "identifier is not an exact DOI, PMID, PMCID or arXiv id"})
            continue
        relation_type, dataset_first = _RELATIONS[relation]
        dataset_id = dataset_record_id(sha256)
        publication_id = f"{parsed['identifier_type']}:{parsed['identifier']}"
        rel = TypedRelationship(
            relation=relation_type, source_record_id=dataset_id if dataset_first else publication_id,
            target_record_id=publication_id if dataset_first else dataset_id, origin="source_declared",
            verification="source_declared_unverified",
            evidence={**parsed, "match_rule": "exact_identifier", "title_similarity_used": False,
                      "link_label": CONFIRMED, "link_basis": "explicit_identifier_in_dataset_metadata",
                      "metadata_relation_type": relation})
        links.append(rel.to_dict())
    return links, skipped


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(str(text or "").lower()) if t not in _STOP and len(t) > 2}


def infer_links(sha256: str, dataset_title: str, publications: Iterable[Mapping[str, Any]], *,
                min_overlap: float = 0.5, max_links: int = 5) -> list[dict[str, Any]]:
    """Suggest publication links by title-token overlap. Every result is labelled ``inferred``."""
    query = _tokens(dataset_title)
    if not query:
        return []
    scored = []
    for pub in publications:
        title = str(pub.get("title") or "")
        tokens = _tokens(title)
        if not tokens:
            continue
        overlap = len(query & tokens) / len(query | tokens)
        if overlap < min_overlap:
            continue
        target = (pub.get("record_id") or (f"doi:{pub['doi']}" if pub.get("doi") else "")
                  or "title:" + title.strip()[:200])
        scored.append((round(overlap, 4), str(target), title))
    scored.sort(key=lambda r: (-r[0], r[1]))
    # Similarity is never a relationship origin (see facets.schema), so these are suggestions with
    # the same shape as a relationship, not TypedRelationship records, and they cannot be saved as one.
    return [{"record_type": "link_suggestion", "relation": "dataset_possibly_related_to_article",
             "source_record_id": dataset_record_id(sha256), "target_record_id": target,
             "origin": "text_overlap_inference", "verification": "not_verified",
             "evidence": {"match_rule": "title_token_overlap", "title_similarity_used": True, "overlap": score,
                          "matched_title": title[:300], "link_label": INFERRED, "link_basis": "text_overlap",
                          "note": INFERENCE_NOTE}}
            for score, target, title in scored[:max_links]]


def link_label(link: Mapping[str, Any]) -> str:
    """``confirmed`` only for an exact-identifier link with no text similarity involved; else ``inferred``.

    A link that merely claims to be confirmed but lacks an exact identifier is read as inferred.
    """
    ev = link.get("evidence") or {}
    exact = (link.get("record_type") != "link_suggestion"
             and link.get("origin") in {"user_asserted", "source_declared", "identifier_match"}
             and ev.get("match_rule") == "exact_identifier" and str(ev.get("identifier") or "").strip()
             and ev.get("identifier_type") in {"doi", "pmid", "pmcid", "arxiv_id"}
             and ev.get("title_similarity_used") is False)
    return CONFIRMED if exact else INFERRED


def describe_link(link: Mapping[str, Any]) -> dict[str, Any]:
    """A display row: label, target, basis and the caution that applies."""
    ev = link.get("evidence") or {}
    label = link_label(link)
    return {"label": label, "relation": link.get("relation"), "target": link.get("target_record_id"),
            "basis": ev.get("link_basis") or ev.get("match_rule") or "unknown",
            "score": ev.get("overlap") if label == INFERRED else None,
            "caution": ("Keyed on an explicit identifier; whether the publication used this exact file is not "
                        "verified." if label == CONFIRMED else INFERENCE_NOTE)}
