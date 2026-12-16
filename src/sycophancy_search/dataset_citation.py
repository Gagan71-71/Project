"""Citations for uploaded datasets, and a research note that cites them where they are used.

A dataset citation states only what was recorded: the title (or file name), format, upload
date, SHA-256, the licence as stated (or ``unknown``), the source URL/DOI as stated (marked
unverified), and each publication link with its ``confirmed``/``inferred`` label. It never
contains cell values.

:func:`render_research_output` builds a Markdown research note in which every statement that
draws on a dataset carries its citation marker (``[D1]``) at the point of use, followed by a
"Data cited" section with the full citation, validation status, licence and links.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence
import re

from .dataset_links import describe_link

CITATION_SCHEMA = "formidable-dataset-citation-v1"
_KEY_SAFE = re.compile(r"[^a-z0-9]+")


class CitationError(ValueError):
    """A citation or research note could not be built."""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def cite_dataset(profile: Mapping[str, Any], provenance: Mapping[str, Any], *,
                 terms: Mapping[str, Any] | None = None, links: Iterable[Mapping[str, Any]] = (),
                 validation: Mapping[str, Any] | None = None, title: str = "",
                 generated_at: str | None = None) -> dict[str, Any]:
    """Return ``{"key", "text", "csl_json", "bibtex", ...}`` for one dataset."""
    sha = str(profile.get("sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or provenance.get("sha256") != sha:
        raise CitationError("Citation needs a profiled dataset and its own provenance (SHA-256 must agree).")
    name = (title or profile.get("file_name") or "Untitled dataset").strip()
    fmt = str(profile.get("detected_format") or "data").upper()
    uploaded = str(profile.get("uploaded_at") or "")[:10] or "date not recorded"
    licence = (terms or {}).get("licence") or provenance.get("licence") or "unknown"
    licence_basis = (terms or {}).get("licence_basis") or provenance.get("licence_basis") or "not_stated"
    licence_text = licence if licence != "unknown" else "unknown (not stated)"
    if licence != "unknown" and licence_basis == "user_stated_unverified":
        licence_text += " (as stated, unverified)"
    source_url = provenance.get("source_url")
    source_doi = provenance.get("source_doi")
    link_rows = [describe_link(link) for link in links]
    parts = [f"{name} [Data set, {fmt}].", f"Uploaded {uploaded}.", f"SHA-256 {sha}.", f"Licence: {licence_text}."]
    if source_doi:
        parts.append(f"DOI: https://doi.org/{source_doi} (as stated, unverified).")
    if source_url:
        parts.append(f"Source: {source_url} (as stated, unverified).")
    if not source_doi and not source_url:
        parts.append("Source: not stated.")
    key = "D-" + sha[:12]
    csl = {"id": key, "type": "dataset", "title": name, "medium": fmt, "issued": {"raw": uploaded},
           "note": f"SHA-256 {sha}; licence: {licence_text}"}
    if source_doi:
        csl["DOI"] = source_doi
    if source_url:
        csl["URL"] = source_url
    bib_key = _KEY_SAFE.sub("_", name.lower()).strip("_")[:40] or "dataset"
    bib_fields = {"title": "{" + name.replace("{", "(").replace("}", ")") + "}", "howpublished": f"{fmt} data set",
                  "note": f"SHA-256 {sha}; licence: {licence_text}", "year": uploaded[:4] if uploaded[:4].isdigit() else ""}
    if source_doi:
        bib_fields["doi"] = source_doi
    if source_url:
        bib_fields["url"] = source_url
    bibtex = "@misc{" + bib_key + "_" + sha[:8] + ",\n" + ",\n".join(
        f"  {k} = {{{v}}}" if not str(v).startswith("{") else f"  {k} = {v}" for k, v in bib_fields.items() if v) + "\n}"
    return {"schema": CITATION_SCHEMA, "key": key, "dataset_sha256": sha, "title": name, "text": " ".join(parts),
            "csl_json": csl, "bibtex": bibtex, "licence": licence, "licence_basis": licence_basis,
            "validation_status": (validation or {}).get("status", "not_validated"),
            "links": link_rows, "generated_at": generated_at or _now()}


def render_research_output(title: str, statements: Sequence[Mapping[str, Any]],
                           citations: Sequence[Mapping[str, Any]], *, question: str = "") -> dict[str, Any]:
    """Build a research note citing datasets at the point of use.

    ``statements`` is a list of ``{"text": ..., "datasets": [dataset_sha256, ...]}``. A statement
    that names a dataset without a citation is refused, so no claim is left unattributed.
    """
    if not str(title or "").strip():
        raise CitationError("The research note needs a title.")
    by_sha = {c["dataset_sha256"]: c for c in citations}
    markers = {sha: f"D{n}" for n, sha in enumerate(by_sha, start=1)}
    lines = [f"# {title.strip()}", ""]
    if question.strip():
        lines += [f"**Question:** {question.strip()}", ""]
    used: set[str] = set()
    for n, statement in enumerate(statements, start=1):
        text = str(statement.get("text") or "").strip()
        if not text:
            raise CitationError(f"Statement {n} is empty.")
        refs = list(statement.get("datasets") or [])
        missing = [sha for sha in refs if sha not in by_sha]
        if missing:
            raise CitationError(f"Statement {n} uses a dataset that has no citation.")
        used.update(refs)
        tag = "".join(f" [{markers[sha]}]" for sha in refs)
        lines.append(f"- {text}{tag}")
    lines += ["", "## Data cited", ""]
    for sha, marker in markers.items():
        c = by_sha[sha]
        lines.append(f"[{marker}] {c['text']}")
        lines.append(f"  - Validation: {c['validation_status'].replace('_', ' ')}")
        for link in c.get("links", []):
            lines.append(f"  - Linked publication ({link['label']}): {link['target']}. {link['caution']}")
        if not c.get("links"):
            lines.append("  - Linked publication: none recorded")
        if sha not in used:
            lines.append("  - Not referenced by any statement above.")
    lines += ["", "Citations state what was recorded at upload; licences and links are as stated and unverified."]
    return {"record_type": "research_output", "title": title.strip(), "question": question.strip(),
            "markdown": "\n".join(lines) + "\n", "citations": [dict(c) for c in citations],
            "dataset_markers": markers, "generated_at": _now()}
