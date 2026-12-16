"""Licence and terms-of-use capture for datasets, and the visibility rules that follow from them.

Nothing here decides what a licence permits. The record holds exactly what the user
stated, marks it unverified, and keeps ``unknown`` when nothing was stated. From the
stated access level it derives conservative visibility defaults:

* ``open`` / ``registered``: preview and sample values are shown and may appear in exports.
* ``restricted`` / ``confidential``: rows, previews and sample values are hidden by default,
  are never written into the workspace record, lineage or citations, and are shown in the
  current session only after an explicit per-session reveal.
* ``unknown``: the uploader may see the preview in the current session, but sample values
  stay out of anything saved or exported until an access level is stated.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlsplit
import copy
import re
import unicodedata

TERMS_SCHEMA = "formidable-dataset-terms-v1"
UNKNOWN = "unknown"
ACCESS_LEVELS = ("open", "registered", "restricted", "confidential", UNKNOWN)
RESTRICTED_LEVELS = frozenset({"restricted", "confidential"})
# Common licence identifiers, matched case-insensitively to their SPDX spelling. Matching
# a name normalises its spelling only; it is still a statement by the user, not a finding.
_SPDX = {s.lower(): s for s in (
    "CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0", "CC-BY-ND-4.0",
    "CC-BY-NC-ND-4.0", "CC-BY-3.0", "ODbL-1.0", "ODC-By-1.0", "PDDL-1.0", "MIT", "Apache-2.0",
    "GPL-3.0-only", "BSD-3-Clause", "OGL-UK-3.0")}
_SPDX_ALIASES = {"cc0": "CC0-1.0", "cc-by": "CC-BY-4.0", "cc by 4.0": "CC-BY-4.0", "cc-by 4.0": "CC-BY-4.0",
                 "public domain": "PDDL-1.0", "odbl": "ODbL-1.0"}
_RESTRICTIVE_WORDS = re.compile(r"\b(non[- ]?commercial|no redistribution|do not redistribute|not for redistribution|"
                                r"data use agreement|dua|confidential|embargo|proprietary|internal use)\b", re.I)


class TermsError(ValueError):
    """A stated term could not be recorded (bad URL, control characters, unknown access level)."""


def _clean(value: Any, field: str, max_len: int) -> str:
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    if len(text) > max_len:
        raise TermsError(f"{field} is longer than {max_len} characters.")
    if any(unicodedata.category(ch) == "Cc" for ch in text):
        raise TermsError(f"{field} contains control characters.")
    return text


def _clean_url(value: Any) -> str:
    text = _clean(value, "Terms URL", 2048)
    if not text:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme != "https" or not parsed.netloc or " " in text or parsed.username or parsed.password:
        raise TermsError("Terms URL must be a full https:// address without a user name or password.")
    return text


def normalise_licence(stated: str) -> str | None:
    """Return the SPDX spelling of a recognised licence name, else ``None``."""
    key = stated.strip().lower()
    return _SPDX.get(key) or _SPDX_ALIASES.get(key)


def capture_terms(*, licence: str = "", terms_url: str = "", access_level: str = "", conditions: str = "",
                  attribution: str = "", captured_at: str | None = None) -> dict[str, Any]:
    """Record licence and terms exactly as stated; blanks stay ``unknown``."""
    stated_licence = _clean(licence, "Licence", 200)
    level = _clean(access_level, "Access level", 40).lower() or UNKNOWN
    if level not in ACCESS_LEVELS:
        raise TermsError("Access level must be one of: " + ", ".join(ACCESS_LEVELS) + ".")
    text_conditions = _clean(conditions, "Conditions", 2000)
    flags = []
    if text_conditions and _RESTRICTIVE_WORDS.search(text_conditions):
        flags.append("conditions_mention_restrictions")
    if stated_licence and _RESTRICTIVE_WORDS.search(stated_licence):
        flags.append("licence_mentions_restrictions")
    if level == UNKNOWN:
        flags.append("access_level_not_stated")
    if not stated_licence:
        flags.append("licence_not_stated")
    return {
        "schema": TERMS_SCHEMA,
        "licence": stated_licence or UNKNOWN,
        "licence_spdx": normalise_licence(stated_licence) if stated_licence else None,
        "licence_basis": "user_stated_unverified" if stated_licence else "not_stated",
        "terms_url": _clean_url(terms_url) or None,
        "access_level": level,
        "access_level_basis": "user_stated_unverified" if level != UNKNOWN else "not_stated",
        "conditions": text_conditions or None,
        "attribution": _clean(attribution, "Attribution", 500) or None,
        "flags": flags,
        "captured_at": captured_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "note": "Recorded as stated by the user and not verified. This is not a legal determination of what "
                "the licence or terms permit.",
    }


def visibility(terms: Mapping[str, Any] | None) -> dict[str, Any]:
    """Default visibility for a dataset with these terms (missing terms count as unknown)."""
    level = (terms or {}).get("access_level") or UNKNOWN
    restricted = level in RESTRICTED_LEVELS
    open_like = level in {"open", "registered"}
    return {
        "access_level": level,
        "restricted": restricted,
        "preview_in_session": not restricted,
        "requires_reveal": restricted,
        "values_in_saved_records": open_like,
        "values_in_exports": open_like,
        "listed_in_workspace_by_default": not restricted,
        "explanation": ("Restricted data: rows, previews and sample values are hidden unless you reveal them for "
                        "this session, and are never saved or exported." if restricted else
                        "Access level not stated: values are shown to you here but are not saved or exported."
                        if level == UNKNOWN else "Stated as openly available: previews may be saved and exported."),
    }


def redact_profile(profile: Mapping[str, Any], terms: Mapping[str, Any] | None, *, purpose: str,
                   reveal: bool = False) -> dict[str, Any]:
    """Return a copy of a profile with cell values removed where the terms say they must not appear.

    ``purpose`` is ``"session"`` (on-screen for the uploader), ``"saved"`` (workspace record) or
    ``"export"`` (lineage, citation, research output). ``reveal`` only affects ``"session"``.
    """
    if purpose not in {"session", "saved", "export"}:
        raise ValueError("purpose must be session, saved or export")
    rules = visibility(terms)
    if purpose == "session":
        keep = rules["preview_in_session"] or reveal
    elif purpose == "saved":
        keep = rules["values_in_saved_records"]
    else:
        keep = rules["values_in_exports"]
    out = copy.deepcopy(dict(profile))
    if keep:
        return out
    out["preview"] = []
    for column in out.get("columns", []):
        if "sample_values" in column:
            column["sample_values"] = []
    out["values_redacted"] = {"reason": rules["access_level"], "purpose": purpose}
    return out
