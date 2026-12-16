"""Exportable lineage for one dataset: where it came from and every step applied to it.

The lineage is a hash-chained list of steps (upload, parse and profile, validate, link, terms,
cite). Each step records what it consumed and produced by SHA-256, and the hash of the step
before it, so an edited or reordered export fails :func:`verify_lineage`. The upload's
provenance manifest (:mod:`dataset_provenance`) is embedded and re-verified.

Exports: ``json`` (this module's own format), ``prov-json`` (W3C PROV-JSON entities,
activities and relations) and ``markdown`` (a readable summary). No export contains cell
values: profiles appear only as column names, types and counts.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
import hashlib
import json

from .dataset_links import describe_link
from .dataset_provenance import verify_dataset_provenance_manifest

LINEAGE_SCHEMA = "formidable-dataset-lineage-v1"
EXPORT_FORMATS = ("json", "prov-json", "markdown")
GENESIS = "0" * 64


class LineageError(ValueError):
    """Lineage could not be built or exported."""


def _sha(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _column_summary(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"name": c["name"], "inferred_type": c.get("inferred_type"),
             "missing_count": c.get("missing_count", c.get("null_count"))} for c in profile.get("columns", [])]


def build_lineage(profile: Mapping[str, Any], provenance: Mapping[str, Any], *,
                  terms: Mapping[str, Any] | None = None, validation: Mapping[str, Any] | None = None,
                  links: Iterable[Mapping[str, Any]] = (), citation: Mapping[str, Any] | None = None,
                  workspace_project_id: str | None = None, code_revision: str = "unknown",
                  exported_at: str | None = None) -> dict[str, Any]:
    """Assemble the lineage of one dataset from the records the workflow produced."""
    sha = profile.get("sha256")
    if provenance.get("sha256") != sha:
        raise LineageError("Provenance does not belong to this dataset (SHA-256 differs).")
    if validation is not None and validation.get("dataset_sha256") not in (None, sha):
        raise LineageError("Validation report does not belong to this dataset (SHA-256 differs).")
    manifest = provenance.get("manifest") or {}
    manifest_check = verify_dataset_provenance_manifest(manifest) if manifest else {"valid": False,
                                                                                      "errors": ["manifest_missing"]}
    profile_summary = {"format": profile.get("detected_format"), "rows_read": profile.get("row_count"),
                       "rows_seen": profile.get("row_count_seen"), "truncated": profile.get("truncated"),
                       "columns": _column_summary(profile), "warnings": list(profile.get("warnings", []))}
    steps: list[dict[str, Any]] = []

    def add(kind: str, at: Any, inputs: list[str], output: Any, details: Mapping[str, Any]) -> None:
        step = {"index": len(steps), "kind": kind, "at": at or None, "inputs_sha256": inputs,
                "output_sha256": _sha(output), "details": dict(details),
                "previous_step_sha256": steps[-1]["step_sha256"] if steps else GENESIS}
        step["step_sha256"] = _sha({k: v for k, v in step.items() if k != "step_sha256"})
        steps.append(step)

    add("upload", profile.get("uploaded_at"), [], {"sha256": sha},
        {"file_name": profile.get("file_name"), "size_bytes": profile.get("size_bytes"), "file_sha256": sha,
         "source_url": provenance.get("source_url"), "source_url_basis": provenance.get("source_url_basis"),
         "source_doi": provenance.get("source_doi"), "provenance_manifest_sha256": manifest.get("manifest_sha256")})
    add("parse_and_profile", profile.get("uploaded_at"), [sha], profile_summary,
        {"detected_format": profile.get("detected_format"), "encoding": profile.get("encoding"),
         "safety": dict(profile.get("safety", {}))})
    if terms:
        add("terms_recorded", terms.get("captured_at"), [sha], dict(terms),
            {"licence": terms.get("licence"), "licence_basis": terms.get("licence_basis"),
             "access_level": terms.get("access_level"), "terms_url": terms.get("terms_url")})
    if validation:
        add("validate", validation.get("validated_at"), [sha, validation.get("schema_sha256")],
            {k: validation.get(k) for k in ("status", "error_count", "rows_checked", "schema_sha256")},
            {"status": validation.get("status"), "schema_sha256": validation.get("schema_sha256"),
             "error_count": validation.get("error_count"), "rows_checked": validation.get("rows_checked"),
             "truncated": validation.get("truncated")})
    for link in links:
        row = describe_link(link)
        add("link_publication", link.get("created_at"), [sha], dict(link),
            {"label": row["label"], "relation": row["relation"], "target": row["target"], "basis": row["basis"]})
    if citation:
        add("cite", citation.get("generated_at"), [sha], dict(citation), {"citation_key": citation.get("key"),
                                                                           "text": citation.get("text")})
    lineage = {
        "schema": LINEAGE_SCHEMA,
        "dataset_sha256": sha,
        "file_name": profile.get("file_name"),
        "workspace_project_id": workspace_project_id,
        "code_revision": code_revision,
        "exported_at": exported_at or _now(),
        "provenance_manifest": manifest,
        "provenance_manifest_check": {"valid": manifest_check["valid"], "errors": manifest_check["errors"]},
        "steps": steps,
        "head_sha256": steps[-1]["step_sha256"],
        "contains_cell_values": False,
        "limitations": ["Hashes prove byte identity of what was recorded, not that a source is authentic.",
                        "Licence and link statements are as recorded; they are not verified."],
    }
    return lineage


def verify_lineage(lineage: Any) -> dict[str, Any]:
    """Re-check the step chain and the embedded provenance manifest. Fails closed."""
    errors: list[str] = []
    if not isinstance(lineage, Mapping) or lineage.get("schema") != LINEAGE_SCHEMA:
        return {"valid": False, "errors": ["not_a_lineage_record"]}
    steps = lineage.get("steps")
    if not isinstance(steps, list) or not steps:
        return {"valid": False, "errors": ["steps_missing"]}
    previous = GENESIS
    for n, step in enumerate(steps):
        if not isinstance(step, Mapping):
            errors.append(f"step[{n}]_not_object")
            break
        if step.get("index") != n:
            errors.append(f"step[{n}]_index_out_of_order")
        if step.get("previous_step_sha256") != previous:
            errors.append(f"step[{n}]_chain_broken")
        expected = _sha({k: v for k, v in step.items() if k != "step_sha256"})
        if step.get("step_sha256") != expected:
            errors.append(f"step[{n}]_hash_mismatch")
        previous = step.get("step_sha256")
    if steps and steps[0].get("kind") != "upload":
        errors.append("first_step_not_upload")
    if lineage.get("head_sha256") != previous:
        errors.append("head_hash_mismatch")
    manifest = lineage.get("provenance_manifest") or {}
    check = verify_dataset_provenance_manifest(manifest)
    if not check["valid"]:
        errors.append("provenance_manifest_invalid")
    elif manifest.get("final_dataset_sha256") != lineage.get("dataset_sha256"):
        errors.append("provenance_manifest_for_other_dataset")
    return {"valid": not errors, "errors": errors, "steps": len(steps)}


def _prov_json(lineage: Mapping[str, Any]) -> dict[str, Any]:
    sha = lineage["dataset_sha256"]
    doc: dict[str, Any] = {"prefix": {"fmd": "urn:formidable:", "sha256": "urn:sha256:"},
                           "entity": {f"sha256:{sha}": {"prov:type": "fmd:DatasetFile",
                                                        "prov:label": lineage.get("file_name")}},
                           "activity": {}, "agent": {"fmd:user": {"prov:type": "prov:Person",
                                                                  "prov:label": "workspace user (not named)"},
                                                     "fmd:formidable": {"prov:type": "prov:SoftwareAgent",
                                                                        "fmd:code_revision": lineage.get("code_revision")}},
                           "used": {}, "wasGeneratedBy": {}, "wasAssociatedWith": {}}
    for step in lineage["steps"]:
        act = f"fmd:step-{step['index']}-{step['kind']}"
        doc["activity"][act] = {"prov:type": f"fmd:{step['kind']}", "prov:startTime": step.get("at"),
                                "fmd:step_sha256": step["step_sha256"]}
        out = f"fmd:output-{step['index']}"
        doc["entity"][out] = {"prov:type": f"fmd:{step['kind']}_output", "fmd:sha256": step["output_sha256"],
                              "fmd:details": json.dumps(step["details"], sort_keys=True)}
        doc["wasGeneratedBy"][f"_:gen{step['index']}"] = {"prov:entity": out, "prov:activity": act}
        doc["wasAssociatedWith"][f"_:assoc{step['index']}"] = {
            "prov:activity": act, "prov:agent": "fmd:user" if step["kind"] in {"upload", "terms_recorded",
                                                                                "link_publication"} else "fmd:formidable"}
        if step["kind"] != "upload":
            doc["used"][f"_:use{step['index']}"] = {"prov:activity": act, "prov:entity": f"sha256:{sha}"}
    return doc


def _markdown(lineage: Mapping[str, Any]) -> str:
    lines = [f"# Dataset lineage: {lineage.get('file_name')}", "",
             f"- SHA-256: `{lineage['dataset_sha256']}`",
             f"- Workspace project: {lineage.get('workspace_project_id') or 'not saved to a project'}",
             f"- Exported: {lineage.get('exported_at')}",
             f"- Provenance manifest valid: {lineage['provenance_manifest_check']['valid']}",
             f"- Chain head: `{lineage['head_sha256']}`", "", "| # | Step | When | Details |", "|---|---|---|---|"]
    for step in lineage["steps"]:
        details = "; ".join(f"{k}: {v}" for k, v in step["details"].items()
                            if v not in (None, "", [], {}) and k != "safety")
        lines.append(f"| {step['index']} | {step['kind']} | {step.get('at') or 'not recorded'} | "
                     f"{details.replace('|', '/')} |")
    lines += ["", "Cell values are not included. " + " ".join(lineage.get("limitations", []))]
    return "\n".join(lines) + "\n"


def export_lineage(lineage: Mapping[str, Any], fmt: str = "json") -> str:
    """Serialise a verified lineage. Refuses to export one that does not verify."""
    if fmt not in EXPORT_FORMATS:
        raise LineageError("Export format must be one of: " + ", ".join(EXPORT_FORMATS) + ".")
    check = verify_lineage(lineage)
    if not check["valid"]:
        raise LineageError("Lineage does not verify: " + ", ".join(check["errors"]))
    if fmt == "json":
        return json.dumps(lineage, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if fmt == "prov-json":
        return json.dumps(_prov_json(lineage), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return _markdown(lineage)
