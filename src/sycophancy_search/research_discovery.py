"""Research facet definitions and conservative post-search discovery helpers."""
from __future__ import annotations

import re
from typing import Any, Iterable

from .facets.schema import RESTRICTED_ACCESS_CLASSES


FACET_TREE: tuple[dict[str, Any], ...] = (
    {"id": "articles", "label": "Articles", "provider_facets": (), "fields": (
        ("article_title", "Article title"), ("abstract", "Abstract"), ("keywords", "Keywords"),
        ("authors", "Authors"), ("doi", "DOI"), ("references", "References"),
        ("publication_date", "Publication date"), ("funding", "Funding information"),
    )},
    {"id": "patents", "label": "Patents", "provider_facets": ("patents_ip",), "fields": (
        ("patent_title", "Patent title"), ("ip_number", "IP number"),
        ("application_number", "Application number"), ("publication_number", "Publication number"),
        ("inventor", "Inventor"), ("assignee", "Assignee / Organization"),
        ("classification", "IPC / CPC classification"), ("priority_date", "Priority date"),
    )},
    {"id": "datasets", "label": "Datasets", "provider_facets": ("datasets",), "fields": (
        ("dataset_title", "Dataset title"), ("dataset_doi", "Dataset DOI"),
        ("creator", "Creator"), ("data_license", "Data licence"),
    )},
    {"id": "clinical", "label": "Clinical / Biomedical", "provider_facets": ("primary_sources",), "fields": (
        ("trial_id", "Clinical trial identifier"), ("condition", "Condition"),
        ("intervention", "Intervention"), ("outcome", "Outcome"),
    )},
    {"id": "citations", "label": "Citations & Evidence", "provider_facets": (), "fields": (
        ("references", "References"), ("cited_by", "Cited-by records"),
        ("evidence_claims", "Evidence claims"), ("contradictions", "Contradictory evidence"),
    )},
    {"id": "funding", "label": "Funding", "provider_facets": (), "fields": (
        ("funding_sponsor", "Funding sponsor"), ("funding_acronym", "Funding acronym"),
        ("funding_number", "Funding number"),
    )},
    {"id": "identifiers", "label": "Identifiers", "provider_facets": (), "fields": (
        ("doi", "DOI"), ("issn", "ISSN"), ("orcid", "ORCID"),
        ("pmid", "PMID"), ("patent_number", "Patent / IP number"),
    )},
    {"id": "other", "label": "Other sources", "provider_facets": ("journals",), "fields": (
        ("source_title", "Source title"), ("organization", "Organization"),
        ("language", "Language"), ("source_type", "Source type"),
    )},
)
FACET_BY_ID = {row["id"]: row for row in FACET_TREE}
ARTICLE_DEFAULT_FIELDS = ("article_title", "abstract", "keywords", "authors")
ALL_PROVIDER_FACETS = ("datasets", "journals", "patents_ip", "primary_sources")


def selected_provider_facets(selected: Iterable[str], *, all_facets: bool = False) -> list[str]:
    """Map UI categories to real provider facet adapters without inventing adapters."""
    if all_facets:
        return list(ALL_PROVIDER_FACETS)
    result: list[str] = []
    for facet_id in selected:
        for provider_facet in FACET_BY_ID.get(facet_id, {}).get("provider_facets", ()):
            if provider_facet not in result:
                result.append(provider_facet)
    return result


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return " ".join(_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(_text(item) for item in value.values())
    return str(value)


def field_scoped_records(papers: list[dict[str, Any]], query: str, fields: Iterable[str],
                         *, all_fields: bool = False) -> list[dict[str, Any]]:
    """Keep records whose selected metadata fields contain at least one query term.

    This is an explicit field-scope filter, not a semantic relevance or evidence score.
    """
    selected = set(fields)
    if all_fields or not selected:
        return [dict(p) for p in papers]
    tokens = list(dict.fromkeys(re.findall(r"[a-z0-9]+", (query or "").casefold())))
    tokens = [t for t in tokens if len(t) > 1]
    if not tokens:
        return [dict(p) for p in papers]
    mapping = {
        "article_title": ("title",), "abstract": ("abstract", "summary"),
        "keywords": ("keywords",), "authors": ("authors", "people"),
        "doi": ("doi",), "references": ("references", "referenced_works"),
        "publication_date": ("year", "publication_date", "published"),
        "funding": ("funding", "funding_sponsor", "funding_acronym", "funding_number"),
        "patent_title": ("title",), "ip_number": ("patent_number", "ip_number"),
        "application_number": ("application_number",), "publication_number": ("publication_number",),
        "inventor": ("inventors", "inventor", "people"), "assignee": ("assignee", "assignees", "organizations"),
        "classification": ("classifications", "cpc_codes", "ipc_codes"), "priority_date": ("priority_date",),
        "dataset_title": ("title",), "dataset_doi": ("dataset_doi", "doi"),
        "creator": ("creator", "creators", "authors"), "data_license": ("license", "licence", "license_status"),
        "trial_id": ("nct_id", "trial_id", "identifiers"), "condition": ("condition", "conditions"),
        "intervention": ("intervention", "interventions"), "outcome": ("outcome", "outcomes"),
        "cited_by": ("cited_by_count", "cited_by"), "evidence_claims": ("causal_propositions", "claims"),
        "contradictions": ("contradictions", "contradictory_evidence"),
        "funding_sponsor": ("funding_sponsor", "funding"), "funding_acronym": ("funding_acronym", "funding"),
        "funding_number": ("funding_number", "funding"),
        "issn": ("issn", "identifiers"), "orcid": ("orcid", "authors", "people"),
        "pmid": ("pmid", "identifiers"), "patent_number": ("patent_number", "ip_number"),
        "source_title": ("venue", "source_title", "journal"), "organization": ("organization", "organizations", "affiliation"),
        "language": ("language",), "source_type": ("record_type", "type", "facet"),
    }
    output = []
    for paper in papers:
        values = []
        for field in selected:
            for key in mapping.get(field, (field,)):
                if paper.get(key) not in (None, "", [], {}):
                    values.append(_text(paper.get(key)))
        joined = " ".join(values).casefold()
        matched = [token for token in tokens if token in joined]
        coverage = len(matched) / len(tokens)
        if matched:
            row = dict(paper)
            row["field_scope"] = sorted(selected)
            row["field_scope_matched_terms"] = matched
            row["field_scope_coverage"] = round(coverage, 3)
            output.append(row)
    output.sort(key=lambda row: (-row.get("field_scope_coverage", 0),
                                 -float(row.get("relevance_score") or 0)))
    return output


def _access_status(paper: dict[str, Any]) -> str:
    for key in ("access_status", "access_level"):
        value = str(paper.get(key) or "").strip().casefold()
        if value in RESTRICTED_ACCESS_CLASSES:
            return value
    source_access = paper.get("source_access") or {}
    if isinstance(source_access, dict):
        for record in source_access.values():
            if not isinstance(record, dict):
                continue
            value = str(record.get("access_status") or record.get("status") or "").strip().casefold()
            if value in RESTRICTED_ACCESS_CLASSES:
                return value
    return ""


def worth_looking_papers(papers: Iterable[dict[str, Any]], *, limit: int = 10) -> list[dict[str, Any]]:
    """Return only abstract-bearing, directly relevant, explicitly restricted papers.

    Unknown access is not treated as paywalled. Abstract-only candidates are ranked
    using the application's existing relevance score and direct-match classification.
    """
    candidates = []
    for paper in papers:
        access = _access_status(paper)
        abstract = str(paper.get("abstract") or paper.get("summary") or "").strip()
        band = str(paper.get("relevance_band") or "").casefold()
        score = paper.get("relevance_score")
        if not access or len(abstract) < 200 or band != "direct":
            continue
        try:
            numeric_score = float(score)
        except (TypeError, ValueError):
            numeric_score = 0.0
        confidence = paper.get("discovery_assessment_confidence")
        try:
            confidence = float(confidence) if confidence is not None else None
        except (TypeError, ValueError):
            confidence = None
        candidates.append((paper, access, numeric_score, confidence))
    if not candidates:
        return []
    max_score = max((row[2] for row in candidates), default=0.0)
    selected = []
    for paper, access, score, confidence in candidates:
        high_relevance = confidence is not None and confidence >= 0.80
        if confidence is None:
            high_relevance = score > 0 and (max_score <= 0 or score >= max_score * 0.85)
        if high_relevance:
            row = dict(paper)
            row["worth_looking_access_status"] = access
            selected.append(row)
    selected.sort(key=lambda row: -float(row.get("relevance_score") or 0))
    return selected[:max(0, min(int(limit), 10))]


def suggested_search_rows(pri: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Flatten PRI's dimension-level suggestions while preserving their rationale."""
    rows = []
    for recommendation in (pri or {}).get("recommendations", []):
        queries = recommendation.get("suggested_queries") or []
        for index, query in enumerate(queries):
            if str(query).strip():
                rows.append({
                    "dimension": recommendation.get("label") or recommendation.get("recommendation_id") or "Research direction",
                    "description": recommendation.get("description") or "",
                    "rationale": recommendation.get("rationale") or "",
                    "query": str(query).strip(),
                    "recommendation_id": recommendation.get("recommendation_id"),
                    "branch_id": f"{recommendation.get('recommendation_id', 'direction')}:{index + 1}",
                    "coverage_status": recommendation.get("coverage_status"),
                })
    return rows
