"""What a paper's checks mean for the person reading it.

``verified``     identity confirmed, nothing to show
``warning``      identity found, but details clash or a notice exists
``not_checked``  the lookup could not run; says nothing about the paper
``unverified``   the lookups ran and no identifier holds up (dropped from search)

Only blank fields are ever filled automatically, and each fill is recorded.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from .evidence_quality import integrity as record_integrity

RECHECK_DAYS = 7
_NOTICE = {"retraction": "retracted", "withdrawal": "retracted", "removal": "retracted",
           "expression_of_concern": "concern", "expression-of-concern": "concern",
           "correction": "corrected", "erratum": "corrected", "corrigendum": "corrected"}
_NOTICE_TEXT = {"retracted": "This paper has been retracted or withdrawn. Do not rely on it.",
                "concern": "An expression of concern has been published about this paper.",
                "corrected": "A correction has been published. Read the corrected version."}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def notices(paper: Mapping[str, Any], audit: Mapping[str, Any] | None = None, signals=()) -> list[str]:
    """Which of retracted / concern / corrected any source reports."""
    found = set()
    meta = (audit or {}).get("doi_metadata") or {}
    for row in [*(meta.get("update_notices") or []), *signals]:
        kind = _NOTICE.get(str(row.get("type") or "").lower().replace(" ", "_"))
        if kind:
            found.add(kind)
    flags = record_integrity(paper)["flags"]
    for flag, kind in (("retracted", "retracted"), ("retraction_notice", "retracted"),
                       ("expression_of_concern", "concern"), ("corrected", "corrected")):
        if flag in flags:
            found.add(kind)
    return [k for k in ("retracted", "concern", "corrected") if k in found]


def build_check(paper: Mapping[str, Any], audit: Mapping[str, Any], signals=()) -> dict[str, Any]:
    meta = audit.get("doi_metadata") or {}
    checks = audit.get("identifier_checks") or {}
    verified = audit.get("verified_identifier_types") or []
    transient = audit.get("transient_identifier_types") or []
    warnings: list[dict[str, Any]] = []

    def warn(code: str, text: str, **extra: Any) -> None:
        warnings.append({"id": code, "text": text, **extra})

    for kind in notices(paper, audit, signals):
        warn(kind, _NOTICE_TEXT[kind])
    dropped = ""
    if not verified and not transient:
        status = "unverified"
        if not checks:
            dropped = "No DOI or other identifier"
        elif any(c.get("status") == "title_mismatch" for c in checks.values()):
            dropped = "The identifier belongs to a different title"
        else:
            dropped = "The identifier is not registered or is malformed"
        warn("unverified", f"Could not verify this paper. {dropped}.")
    elif not verified:
        status = "not_checked"
    else:
        for name in audit.get("mismatched_identifier_types") or []:
            if name == "doi_metadata":
                continue
            check = checks.get(name) or {}
            label = name.replace("_id", "").replace("_", " ").upper()
            other = check.get("registry_title")
            warn(f"id_{name}", f"{label} does not match this paper" + (f": it is registered as “{other}”." if other else "."))
        if meta.get("year_match") is False:
            years = " / ".join(str(y) for y in meta.get("registered_years") or [meta.get("registered_year")])
            warn("year", f"Publication year differs: saved details say {paper.get('year')}, Crossref says {years}.",
                 field="year", suggestion=meta.get("registered_year"))
        if meta.get("authors_match") is False:
            names = "; ".join(n.title() for n in (meta.get("registered_authors") or [])[:8])
            warn("authors", f"Authors differ: Crossref lists {names}.", field="authors", suggestion=names)
        status = "warning" if warnings else "verified"
    if status == "not_checked" and warnings:
        status = "warning"
    return {"status": status, "warnings": warnings, "dropped_reason": dropped, "checked_at": _now()}


def apply_check(paper: dict[str, Any], audit: Mapping[str, Any], signals=()) -> dict[str, Any]:
    """Fill a blank year from the registry, then attach the check to the paper."""
    meta = audit.get("doi_metadata") or {}
    fixes = []
    if meta.get("registered_title_match") is True and not paper.get("year") and meta.get("registered_year"):
        paper["year"] = meta["registered_year"]
        fixes.append({"field": "year", "old": "", "new": meta["registered_year"], "source": "Crossref"})
    check = build_check(paper, audit, signals)
    check["auto_fixes"] = fixes
    if any(w["id"] == "retracted" for w in check["warnings"]):
        paper["is_retracted"] = True  # evidence weighting excludes it
    paper["paper_check"] = check
    return check


def open_warnings(item: Mapping[str, Any]) -> list[dict[str, Any]]:
    resolved = item.get("resolved_warnings") or {}
    check = item.get("paper_check")
    found = (check or {}).get("warnings") or []
    if not check and not any(item.get(k) for k in ("doi", "arxiv_id", "pmid", "pmcid", "openalex_id")):
        found = [{"id": "unverified", "text": "Could not verify this paper. No DOI or other identifier."}]
    return [w for w in found
            if resolved.get(w["id"]) != w["text"]]


def is_retracted(item: Mapping[str, Any]) -> bool:
    return any(w["id"] == "retracted" for w in (item.get("paper_check") or {}).get("warnings") or [])


def status_line(paper: Mapping[str, Any]) -> str:
    """One short line for a search result."""
    check = paper.get("paper_check")
    if not check:
        return "Not checked"
    if check["warnings"]:
        return "⚠️ " + " ".join(w["text"] for w in check["warnings"])
    return "✓ Identity verified" if check["status"] == "verified" else "Not checked yet (the registry could not be reached)"


def is_stale(item: Mapping[str, Any], *, now: datetime | None = None) -> bool:
    stamp = (item.get("paper_check") or {}).get("checked_at")
    if not stamp:
        return False
    age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(stamp)
    return age.days >= RECHECK_DAYS or (item["paper_check"]["status"] == "not_checked" and age.total_seconds() > 3600)


def recheck(item: Mapping[str, Any], *, audit_fn=None, currency_fn=None) -> dict[str, Any]:
    """Run the checks again for a saved paper. Returns the changes to store on it.

    A failed lookup never clears warnings found earlier.
    """
    from .integrity import audit_record
    from .research_currency import check_paper_currency
    paper = dict(item)
    audit = (audit_fn or audit_record)(paper, require_reachable=False)
    signals = []
    if paper.get("doi"):
        try:
            signals = (currency_fn or check_paper_currency)(paper).get("signals") or []
        except Exception:
            signals = []
    old = item.get("paper_check") or {}
    check = apply_check(paper, audit, signals)
    if check["status"] == "not_checked" and old.get("warnings"):
        check.update(status="warning", warnings=old["warnings"])
    else:
        # A retraction is never withdrawn just because one source stopped reporting it.
        kept = [w for w in old.get("warnings") or [] if w["id"] == "retracted"]
        if kept and not any(w["id"] == "retracted" for w in check["warnings"]):
            check["warnings"] = kept + check["warnings"]
            check["status"] = "warning"
    changes = {"paper_check": check, "integrity_audit": audit}
    for fix in check["auto_fixes"]:
        changes[fix["field"]] = fix["new"]
    return changes
