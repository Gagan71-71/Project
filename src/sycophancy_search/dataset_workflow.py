"""The whole dataset path in one call: upload -> parse -> profile -> validate -> link -> cite.

Each stage is its own module; this one runs them in order, stops at the first refusal, and
returns every record the stages produced so the UI, the CLI and the tests exercise one path.
Saving to a workspace happens only when a registry and a project are given.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from . import dataset_upload as du
from .dataset_citation import cite_dataset, render_research_output
from .dataset_limits import ProcessLimits, bounded_process_upload_table
from .dataset_lineage import build_lineage
from .dataset_links import confirmed_link_from_user, confirmed_links_from_metadata
from .dataset_registry import DatasetRegistry
from .dataset_terms import capture_terms, redact_profile
from .dataset_validation import infer_schema, validate_upload_table


def run_dataset_workflow(data: bytes, file_name: str, *, schema: Any = None, publication_identifier: str = "",
                         related_identifiers: Iterable[Mapping[str, Any]] = (), licence: str = "",
                         terms_url: str = "", access_level: str = "", conditions: str = "", source_url: str = "",
                         source_doi: str = "", title: str = "", question: str = "",
                         statements: Sequence[Mapping[str, Any]] | None = None,
                         registry: DatasetRegistry | None = None, project_id: str | None = None,
                         upload_limits: du.UploadLimits | None = None, process_limits: ProcessLimits | None = None,
                         isolate: bool | None = None, uploaded_at: str | None = None) -> dict[str, Any]:
    """Run the dataset workflow. ``schema="infer"`` validates against the inferred schema.

    Raises :class:`dataset_upload.DatasetUploadError` (or a subclass) when the file is refused,
    :class:`dataset_validation.SchemaError` for an unusable schema, and the terms/registry errors
    of those modules. Nothing is saved unless ``registry`` and ``project_id`` are both given.
    """
    table = bounded_process_upload_table(data, file_name, upload_limits=upload_limits, process_limits=process_limits,
                                         isolate=isolate)
    profile = table["profile"]
    if uploaded_at:
        profile["uploaded_at"] = uploaded_at
    terms = capture_terms(licence=licence, terms_url=terms_url, access_level=access_level, conditions=conditions,
                          captured_at=profile["uploaded_at"])
    provenance = du.build_upload_provenance(profile, source_url=source_url, source_doi=source_doi,
                                            licence=licence)
    validation = None
    if schema is not None:
        chosen = infer_schema(profile) if schema == "infer" else schema
        validation = validate_upload_table(table, chosen)
    links: list[dict[str, Any]] = []
    if str(publication_identifier or "").strip():
        links.append(confirmed_link_from_user(profile["sha256"], publication_identifier))
    metadata_links, skipped = confirmed_links_from_metadata(profile["sha256"], related_identifiers)
    links.extend(metadata_links)
    citation = cite_dataset(profile, provenance, terms=terms, links=links, validation=validation, title=title)
    note_statements = list(statements) if statements else [
        {"text": f"This note draws on the uploaded dataset {citation['title']}.", "datasets": [profile["sha256"]]}]
    research_output = render_research_output(title or f"Research note: {citation['title']}", note_statements,
                                             [citation], question=question)
    record = None
    if registry is not None and project_id:
        record = registry.register(project_id, profile, provenance, terms, validation=validation, links=links)
    lineage = build_lineage(profile, provenance, terms=terms, validation=validation, links=links,
                            citation=citation, workspace_project_id=project_id if record else None)
    return {
        "profile": profile,
        "session_profile": redact_profile(profile, terms, purpose="session"),
        "limits": table.get("limits"),
        "terms": terms,
        "provenance": provenance,
        "validation": validation,
        "links": links,
        "skipped_related_identifiers": skipped,
        "citation": citation,
        "research_output": research_output,
        "record": record,
        "lineage": lineage,
    }
