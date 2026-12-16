"""Typed cross-facet research record and lightweight native-source adapters.

The canonical envelope provides interface parity, not identical native schemas.
It intentionally preserves unknown native fields and never invents identifiers,
licences, relationships or evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping
import hashlib
import json


FACETS = frozenset({"datasets", "articles", "journals", "patents_ip", "primary_sources"})
IDENTIFIER_KEYS = (
    "doi", "pmid", "pmcid", "arxiv_id", "openalex_id", "semantic_scholar_id",
    "patent_number", "application_number", "docket_id", "foia_id",
    "document_id", "dataset_doi", "url",
)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _stable_id(facet: str, provider: str, identifiers: Mapping[str, Any], title: str) -> str:
    identity = {k: _text(v) for k, v in identifiers.items() if _text(v)}
    seed = json.dumps([facet, provider, identity, title], sort_keys=True, ensure_ascii=False)
    return "uri_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]


@dataclass(frozen=True)
class UnifiedResearchItem:
    """Shared interface consumed by ranking, evidence reasoning and saved maps."""

    record_id: str
    facet: str
    record_type: str
    provider: str
    title: str
    summary: str = ""
    full_text: str = ""
    identifiers: dict[str, str] = field(default_factory=dict)
    people: list[dict[str, Any]] = field(default_factory=list)
    organizations: list[dict[str, Any]] = field(default_factory=list)
    dates: dict[str, Any] = field(default_factory=dict)
    classifications: list[str] = field(default_factory=list)
    source_url: str = ""
    access_status: str = "unknown"
    license_status: str = "unknown"
    license_evidence: dict[str, Any] = field(default_factory=dict)
    citation_edges: list[dict[str, Any]] = field(default_factory=list)
    entity_edges: list[dict[str, Any]] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    evidence_chunks: list[dict[str, Any]] = field(default_factory=list)
    native_payload: dict[str, Any] = field(default_factory=dict)
    # Typed facet-specific extension (dataset files/version, journal ISSNs,
    # patent kind codes, primary-source class). Kept separate so patents,
    # journals and datasets are not forced into article-only fields.
    extension: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_native(cls, record: Mapping[str, Any], *, facet: str | None = None,
                    provider: str | None = None) -> "UnifiedResearchItem":
        if not isinstance(record, Mapping):
            raise TypeError("Native research record must be a mapping.")
        raw = dict(record)
        selected_facet = _text(facet or raw.get("facet") or raw.get("record_facet")).lower()
        if selected_facet not in FACETS:
            raise ValueError("facet must be one of: " + ", ".join(sorted(FACETS)))
        source = _text(provider or raw.get("provider") or raw.get("source") or "unknown")
        title = _text(raw.get("title") or raw.get("name") or raw.get("label"))
        if not title:
            raise ValueError("Research records require a non-empty title.")
        identifiers = dict(raw.get("identifiers") or {})
        for key in IDENTIFIER_KEYS:
            if raw.get(key) not in (None, ""):
                identifiers.setdefault(key, _text(raw[key]))
        record_id = _text(raw.get("record_id") or raw.get("id")) or _stable_id(
            selected_facet, source, identifiers, title
        )
        summary = _text(raw.get("summary") or raw.get("abstract") or raw.get("description"))
        full_text = _text(raw.get("full_text") or raw.get("text"))
        evidence_chunks = raw.get("evidence_chunks") or []
        if not isinstance(evidence_chunks, list):
            raise ValueError("evidence_chunks must be a list.")
        return cls(
            record_id=record_id, facet=selected_facet,
            record_type=_text(raw.get("record_type") or raw.get("type") or selected_facet),
            provider=source, title=title, summary=summary, full_text=full_text,
            identifiers={str(k): _text(v) for k, v in identifiers.items() if _text(v)},
            people=list(raw.get("people") or raw.get("authors") or []),
            organizations=list(raw.get("organizations") or []),
            dates=dict(raw.get("dates") or ({"published": raw.get("publication_date")} if raw.get("publication_date") else {})),
            classifications=list(raw.get("classifications") or raw.get("cpc_codes") or []),
            source_url=_text(raw.get("source_url") or raw.get("url")),
            access_status=_text(raw.get("access_status") or "unknown"),
            license_status=_text(raw.get("license_status") or raw.get("license") or "unknown"),
            license_evidence=dict(raw.get("license_evidence") or {}),
            citation_edges=list(raw.get("citation_edges") or []),
            entity_edges=list(raw.get("entity_edges") or []),
            provenance=dict(raw.get("provenance") or {"provider": source}),
            verification=dict(raw.get("verification") or {}),
            evidence_chunks=[dict(x) for x in evidence_chunks if isinstance(x, Mapping)],
            native_payload=raw,
            extension=dict(raw.get("extension") or {}),
        )

    def to_model_record(self) -> dict[str, Any]:
        """Loss-minimizing paper-shaped view for existing ranker/PRI/IASR APIs."""
        row = dict(self.native_payload)
        row.update({
            "id": self.record_id, "record_id": self.record_id,
            "facet": self.facet, "record_type": self.record_type,
            "source": self.provider, "title": self.title,
            "abstract": self.summary, "full_text": self.full_text,
            "keywords": list(row.get("keywords") or self.classifications),
            "url": self.source_url or row.get("url", ""),
            "identifiers": dict(self.identifiers),
            "people": list(self.people), "organizations": list(self.organizations),
            "dates": dict(self.dates), "classifications": list(self.classifications),
            "access_status": self.access_status, "license_status": self.license_status,
            "license_evidence": dict(self.license_evidence),
            "citation_edges": list(self.citation_edges), "entity_edges": list(self.entity_edges),
            "provenance": dict(self.provenance), "verification": dict(self.verification),
            "evidence_chunks": list(self.evidence_chunks),
            "extension": dict(self.extension),
        })
        for key, value in self.identifiers.items():
            row.setdefault(key, value)
        if not row.get("year") and self.dates.get("published"):
            row["year"] = str(self.dates["published"])[:4]
        return row

    def to_map_payload(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id, "facet": self.facet, "record_type": self.record_type,
            "provider": self.provider, "title": self.title, "summary": self.summary,
            "identifiers": dict(self.identifiers), "people": list(self.people),
            "organizations": list(self.organizations), "dates": dict(self.dates),
            "classifications": list(self.classifications), "source_url": self.source_url,
            "access_status": self.access_status, "license_status": self.license_status,
            "license_evidence": dict(self.license_evidence), "provenance": dict(self.provenance),
            "verification": dict(self.verification), "citation_edges": list(self.citation_edges),
            "entity_edges": list(self.entity_edges), "extension": dict(self.extension),
        }


def adapt_records(records: list[Mapping[str, Any]], *, facet: str,
                  provider: str | None = None) -> list[UnifiedResearchItem]:
    """Convert a provider batch while failing closed on malformed individual records."""
    if not isinstance(records, list):
        raise TypeError("records must be a list.")
    return [UnifiedResearchItem.from_native(row, facet=facet, provider=provider) for row in records]


def ranking_records(items: list[UnifiedResearchItem]) -> list[dict[str, Any]]:
    return [item.to_model_record() for item in items]
