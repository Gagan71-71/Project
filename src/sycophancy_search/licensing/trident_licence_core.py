"""Licence triage for dataset records (J17 research spike; version in VERSION below). Not product code. Not legal advice.

Input: the licence *evidence* found for one dataset (every declaration with where it was found,
an optional access-terms link, and evidence notes supplied by other checks or by the user), plus
the uses the user intends. Output: one of four states, the flags behind it, the conditions that
apply, and a plain-language message.

States (RN-4001 / ChatGPT package section 8, renamed so no colour implies legal clearance):
  NO_KNOWN_BLOCKER   a recognised licence covers the intended uses; conditions listed. Not clearance.
  REVIEW             a licence exists but scope, version, custom terms, authority or other rights need a person.
  NOT_PERMITTED      an intended use conflicts with a restriction in the identified licence.
  UNKNOWN_HOLD       no licence, only access terms, or declarations that disagree. Never read as permission.

Rules (fixed before the real-record run):
  * No licence found = UNKNOWN_HOLD. Public availability is not permission.
  * Declarations that normalise to different licences = UNKNOWN_HOLD; never pick the permissive one.
  * Compound SPDX expressions (AND / OR / WITH) are kept whole and sent to REVIEW.
  * Software licences on data (anything recognised that is not a data/content licence) go to REVIEW.
  * NOT_PERMITTED needs a single identified licence; with conflicting declarations the state stays
    UNKNOWN_HOLD and the message names the restrictive declaration.
Stdlib only. Deterministic: no clock, no randomness, sorted outputs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

VERSION = "0.2.3"  # 0.2.3: r3 N8 any-script leftover text, N9 repeated CC name, N5r licence-file restriction words; 0.2.2: r2 N1 leftover text and more separators, N2 negated non-commercial, slow-regex guard; 0.2.1: M3 message says the README body was not read; 0.1.1 trial fetch: availability text, gfdl; 0.1.2 run 1: Zenodo aliases; 0.2.0: validator H1-H2, M1-M2, M4, M6-M7
SPDX_PATH = (
    Path(__file__).resolve().parent / "licenses-3.25.0.json"
)
SPDX_SHA256 = "22cfe1da6dc1c2751373651f8d2ebfdd97ea5e1039730733cdfb9d168734a898"

USES = (
    "inspect",
    "clean",
    "train",
    "publish_results",
    "redistribute_raw",
    "redistribute_derivative",
    "commercial",
)
DEFAULT_USES = ("inspect", "clean", "train")
NOTES = {
    "third_party_content": "THIRD_PARTY_RIGHTS_UNVERIFIED",
    "source_terms_conflict": "SOURCE_TERMS_OR_COLLECTION_AUTHORITY_CONFLICT",
    "personal_data": "PRIVACY_BASIS_NOT_ESTABLISHED_BY_LICENCE",
    "attribution_missing_in_export": "ATTRIBUTION_COMPLIANCE_GAP",
    "scope_records_differ": "LICENCE_SCOPE_UNCLEAR",
}
STATE_ORDER = ("NO_KNOWN_BLOCKER", "REVIEW", "UNKNOWN_HOLD", "NOT_PERMITTED")
MAX_TEXT = 20_000  # characters of any one declaration that are examined

_spdx_cache: dict[str, str] | None = None


def spdx_ids() -> dict[str, str]:
    """lower-case id -> canonical id, from the pinned SPDX list (checked against its SHA-256)."""
    global _spdx_cache
    if _spdx_cache is None:
        import hashlib

        raw = SPDX_PATH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != SPDX_SHA256:
            raise RuntimeError(f"pinned SPDX list changed: {SPDX_PATH}")
        _spdx_cache = {
            lic["licenseId"].lower(): lic["licenseId"]
            for lic in json.loads(raw)["licenses"]
        }
    return _spdx_cache


DATA_FAMILIES = re.compile(r"^(CC-|CC0-|ODbL-|ODC-By-|PDDL-|CDLA-|OGL-|CC-PDDC$)")
DATABASE_FAMILIES = re.compile(r"^(ODbL-|ODC-By-|PDDL-)")

# Free-text names seen on dataset platforms -> SPDX ids. A name without a version maps to
# "<family>?" so the version gap is flagged instead of guessed.
_CC_PARTS = {"by": "BY", "nc": "NC", "nd": "ND", "sa": "SA"}
ALIASES = {
    "cc0": "CC0-1.0",
    "cc-zero": "CC0-1.0",  # Zenodo vocabulary, added in 0.1.2
    "mit-license": "MIT",  # Zenodo vocabulary, added in 0.1.2
    "cc0 1.0": "CC0-1.0",
    "cc0-1.0": "CC0-1.0",
    "cc-0": "CC0-1.0",
    "public domain dedication cc0": "CC0-1.0",
    "cc0 1.0 universal": "CC0-1.0",
    "odbl": "ODbL-1.0",
    "odbl 1.0": "ODbL-1.0",
    "odbl-1.0": "ODbL-1.0",
    "open database license": "ODbL-1.0?",
    "odc-by": "ODC-By-1.0",
    "odc-by 1.0": "ODC-By-1.0",
    "odc-by-1.0": "ODC-By-1.0",
    "pddl": "PDDL-1.0",
    "pddl 1.0": "PDDL-1.0",
    "mit license": "MIT",
    "the mit license": "MIT",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "apache": "Apache-?",
    "cdla-permissive-1.0": "CDLA-Permissive-1.0",
    "cdla-permissive-2.0": "CDLA-Permissive-2.0",
    "cdla-sharing-1.0": "CDLA-Sharing-1.0",
    "gpl": "GPL-?",
    "gpl-3.0": "GPL-3.0-only",
    "gpl-2.0": "GPL-2.0-only",
    "agpl-3.0": "AGPL-3.0-only",
    "lgpl-3.0": "LGPL-3.0-only",
    "gfdl": "GFDL-?",
    "bsd": "BSD-?",
}
NO_LICENCE_WORDS = re.compile(
    r"^\W*(unknown|none|n/?a|not specified|no licen[cs]e\w*|unspecified|-)?\W*$",
    re.IGNORECASE,
)
# Text that only says who can get the data ("Public" on OpenML), not what may be done with it.
AVAILABILITY_ONLY = re.compile(
    r"^\W*(public(ly available)?|open access|open|free(ly available)?|available)\W*$",
    re.IGNORECASE,
)
CUSTOM_WORDS = re.compile(
    r"\b(other|custom|research[- ]only|research use|academic use|non[- ]?commercial use only|"
    r"proprietary|all rights reserved|see (the )?(terms|licen[cs]e))\b|licenseref-",
    re.IGNORECASE,
)
CC_NAME = re.compile(
    r"\b(?:cc|creative\s+commons)[\s-]*((?:by|attribution)(?:[\s-]+(?:nc|non[\s-]?commercial|nd|no[\s-]?deriv\w*|"
    r"sa|share[\s-]?alike))*)(?:[\s-]+(?:international|license|licence|public))*[\s-]*v?(\d\.\d)?\b",
    re.IGNORECASE,
)
_CC_WORD = {
    "attribution": "BY",
    "noncommercial": "NC",
    "non-commercial": "NC",
    "sharealike": "SA",
    "share-alike": "SA",
    "noderivatives": "ND",
    "noderivs": "ND",
    "no-derivatives": "ND",
}
FILE_FINGERPRINTS = (  # first match wins; for LICENSE files whose text is a licence body
    (
        re.compile(r"attribution-noncommercial-sharealike 4\.0", re.IGNORECASE),
        "CC-BY-NC-SA-4.0",
    ),
    (
        re.compile(r"attribution-noncommercial-noderivatives 4\.0", re.IGNORECASE),
        "CC-BY-NC-ND-4.0",
    ),
    (re.compile(r"attribution-noncommercial 4\.0", re.IGNORECASE), "CC-BY-NC-4.0"),
    (re.compile(r"attribution-noderivatives 4\.0", re.IGNORECASE), "CC-BY-ND-4.0"),
    (re.compile(r"attribution-sharealike 4\.0", re.IGNORECASE), "CC-BY-SA-4.0"),
    (
        re.compile(r"creative commons attribution 4\.0 international", re.IGNORECASE),
        "CC-BY-4.0",
    ),
    (re.compile(r"cc0 1\.0 universal", re.IGNORECASE), "CC0-1.0"),
    (re.compile(r"open data commons open database license", re.IGNORECASE), "ODbL-1.0"),
    (re.compile(r"apache license\s+version 2\.0", re.IGNORECASE), "Apache-2.0"),
    (
        re.compile(
            r"^\W*mit license|permission is hereby granted, free of charge",
            re.IGNORECASE,
        ),
        "MIT",
    ),
    (
        re.compile(r"gnu general public license\s+version 3", re.IGNORECASE),
        "GPL-3.0-only",
    ),
    (
        re.compile(r"redistribution and use in source and binary forms", re.IGNORECASE),
        "BSD-?",
    ),
)


def _cc_id(parts: str, version: str | None) -> str:
    words = [w for w in re.split(r"[\s-]+", parts.lower()) if w]
    codes: list[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("non", "no", "share") and i + 1 < len(
            words
        ):  # "non commercial", "no derivatives"
            w = w + "-" + words[i + 1]
            i += 1
        code = _CC_PARTS.get(w) or _CC_WORD.get(w) or _CC_WORD.get(w.replace("-", ""))
        if code and code not in codes:
            codes.append(code)
        i += 1
    order = [c for c in ("BY", "NC", "ND", "SA") if c in codes]
    return "CC-" + "-".join(order) + "-" + (version or "?")


# Words that may sit beside a licence name without changing it; anything else left over goes to review (r2 N1).
_FILLER = re.compile(
    r"\b(?:licen[cs]e[sd]?|under|the|international|public|deed|version|of|a|an|is|this|dataset|data|v)\b",
    re.IGNORECASE,
)


def _leftover(text: str, span: tuple[int, int], cid: str) -> bool:
    """True if anything other than filler words, punctuation or a repeat of the same CC name is left.
    Letters and digits in any script and symbols such as emoji count (r3 N8)."""
    import unicodedata

    rest = text[: span[0]] + " " + text[span[1] :]
    rest = CC_NAME.sub(  # r3 N9: "Creative Commons Attribution 4.0 International (CC BY 4.0)"
        lambda m: " " if _cc_id(m.group(1), m.group(2)) == cid else m.group(0), rest
    )
    rest = _FILLER.sub(" ", unicodedata.normalize("NFKC", rest))
    return any(c.isalnum() or unicodedata.category(c).startswith("S") for c in rest)


def _non_latin_letters(text: str) -> bool:
    """Letters outside the Latin script: the triage reads only English wording, so a person must (r3 N8)."""
    import unicodedata

    return any(
        c.isalpha() and not c.isascii() and "LATIN" not in unicodedata.name(c, "")
        for c in text
    )


# Restriction wording in a licence file that a recognised permissive licence does not contain (r3 N5r)
_RESTRICT = re.compile(
    r"not\s+for\s+commercial|no\s+commercial|commercial\s+use\s+(?:is\s+)?(?:prohibited|forbidden|not\s+(?:permitted|allowed))"
    r"|(?:research|academic|personal|educational)\s+(?:use|purposes?)\s+only",
    re.IGNORECASE,
)


_NC = re.compile(r"non[\s-]?commercial|-nc\b", re.IGNORECASE)
_NC_BOTH = re.compile(
    r"\bcommercial\s*(?:and|or|&|/)\s*non[\s-]?commercial|non[\s-]?commercial\s*(?:and|or|&|/)\s*commercial",
    re.IGNORECASE,
)


def nc_mention(text: str) -> str:
    """'restricts' if the text names a non-commercial limit, 'both' if it names commercial and
    non-commercial together (often permission for both; r2 N2), else ''."""
    if _NC_BOTH.search(text):
        return "restricts" if _NC.search(_NC_BOTH.sub(" ", text)) else "both"
    return "restricts" if _NC.search(text) else ""


def normalise_term(term: str) -> tuple[str, str]:
    """One licence name -> (kind, value). kind: spdx | versionless | custom | none | availability | unrecognised."""
    t = term.strip().strip("\"'`[]*\u2022- \t\r\n").strip()
    low = t.lower()
    if (
        len(t) > 200
    ):  # long free text is never a bare licence name; skip the anchored regexes (security L1)
        return (
            ("custom", t[:200])
            if CUSTOM_WORDS.search(t[:MAX_TEXT])
            else ("unrecognised", t[:200])
        )
    if NO_LICENCE_WORDS.match(t):
        return "none", ""
    if AVAILABILITY_ONLY.match(t):
        return "availability", t[:200]
    ids = spdx_ids()
    if low in ids:
        return "spdx", ids[low]
    if low.startswith("licenseref-"):
        return "custom", t
    if low in ALIASES:
        v = ALIASES[low]
        return ("versionless", v) if v.endswith("?") else ("spdx", v)
    if low in ("cc", "creative commons", "cc-by", "cc by"):
        return "versionless", "CC-BY-?" if "by" in low else "CC-?"
    m = CC_NAME.search(t)
    if (
        m
        and len(t) < 120
        and not _leftover(t, m.span(), _cc_id(m.group(1), m.group(2)))
    ):
        cid = _cc_id(m.group(1), m.group(2))
        if cid.endswith("?"):
            return "versionless", cid
        return (
            ("spdx", ids[cid.lower()]) if cid.lower() in ids else ("unrecognised", cid)
        )
    if CUSTOM_WORDS.search(t):
        return "custom", t[:200]
    return "unrecognised", t[:200]


def identify_file(text: str) -> tuple[str, str]:
    """Text of a LICENSE/COPYING file -> (kind, value) using fixed fingerprints, else short-name rules."""
    head = text[:MAX_TEXT]
    for rx, lid in FILE_FINGERPRINTS:
        if rx.search(head):
            return ("versionless", lid) if lid.endswith("?") else ("spdx", lid)
    first = next((ln for ln in head.splitlines() if ln.strip()), "")
    if len(first) < 120:
        kind, val = normalise_term(first)
        if kind in ("spdx", "versionless"):
            return kind, val
    return (
        ("none", "")
        if not head.strip()
        else ("custom", "licence file text not recognised")
    )


_TOKEN = re.compile(
    r"\(|\)|\bAND\b|\bOR\b|\bWITH\b|[^()\s]+(?:\s+(?!AND\b|OR\b|WITH\b)[^()\s]+)*"
)


def parse_declaration(text: str) -> dict:
    """Declared text -> {terms: [(kind, value)], operators: [...]}. Keeps AND/OR/WITH structure."""
    t = text[:MAX_TEXT].strip()
    ops = sorted(set(re.findall(r"\b(AND|OR|WITH)\b", t)))
    if not ops and re.search(r"\b(and|or|with)\b|[;,/&+|\n]", t, re.IGNORECASE):
        # free text such as "cc-by-4.0 or cc-by-nc-4.0" or "CC BY 4.0; CC BY-NC 4.0" (validator H1)
        pieces = [
            p
            for p in re.split(
                r"\s*(?:\b(?:and|or|with)\b|[;,/&+|\n])\s*", t, flags=re.IGNORECASE
            )
            if p.strip()
        ]
        terms = [normalise_term(p) for p in pieces]
        if sum(k in ("spdx", "versionless") for k, _ in terms) > 1:
            found = sorted(
                {o.upper() for o in re.findall(r"\b(and|or|with)\b", t, re.IGNORECASE)}
            ) or ["LIST"]
            return {"terms": terms, "operators": found}
    if ops:
        pieces = [
            p for p in _TOKEN.findall(t) if p not in ("(", ")", "AND", "OR", "WITH")
        ]
        return {"terms": [normalise_term(p) for p in pieces], "operators": ops}
    return {"terms": [normalise_term(t)], "operators": []}


def _key(decl: dict) -> str:
    return (
        " ".join(sorted(f"{k}:{v}" for k, v in decl["terms"]))
        + "|"
        + ",".join(decl["operators"])
    )


def triage(evidence: dict, uses: tuple[str, ...] | list[str] = DEFAULT_USES) -> dict:
    """Evidence -> {state, flags, conditions, licences, message}. See module docstring for the rules."""
    bad = sorted(set(uses) - set(USES))
    if bad:  # validator M6: a misspelt use must not silently disappear
        raise ValueError(f"unknown intended use(s): {bad}; allowed: {USES}")
    uses = tuple(u for u in USES if u in set(uses))
    unknown = sorted(set(evidence.get("intended_uses_unknown", [])))
    flags: set[str] = set()
    conditions: set[str] = set()
    decls = []
    for d in evidence.get("declarations", []):
        if d.get("where") == "licence_file":
            kind, val = identify_file(d.get("text", ""))
            parsed = {"terms": [(kind, val)], "operators": []}
            if nc_mention(
                d.get("text", "")[:MAX_TEXT]
            ) == "restricts" and "NC" not in val.split("-"):
                # r2 N5: a licence file that adds a non-commercial note to a permissive licence
                flags.update(
                    {"NONCOMMERCIAL_RESTRICTION", "CUSTOM_TERMS_REQUIRE_REVIEW"}
                )
            elif (
                _RESTRICT.search(d.get("text", "")[:MAX_TEXT])
                or _non_latin_letters(d.get("text", "")[:MAX_TEXT])
            ) and "NC" not in val.split("-"):
                # r3 N5r: "Research use only." or "Not for commercial use." added to a licence file
                flags.update(
                    {"FIELD_OF_USE_RESTRICTION", "CUSTOM_TERMS_REQUIRE_REVIEW"}
                )
        else:
            parsed = parse_declaration(d.get("text", ""))
        parsed["where"] = d.get("where", "unknown")
        raw = d.get("text", "")[:MAX_TEXT]
        if d.get("where") != "licence_file":
            nc = nc_mention(raw)
            if nc == "restricts":
                flags.add("NONCOMMERCIAL_RESTRICTION")
            elif nc == "both":  # r2 N2: may be a permission, so a person reads it
                flags.add("CUSTOM_TERMS_REQUIRE_REVIEW")
        if any(t[0] == "availability" for t in parsed["terms"]):
            flags.add("AVAILABILITY_STATEMENT_NOT_LICENCE")
        parsed["terms"] = [
            t for t in parsed["terms"] if t[0] not in ("none", "availability")
        ]
        if parsed["terms"]:
            decls.append(parsed)
    for note in evidence.get("notes", []):
        if note in NOTES:
            flags.add(NOTES[note])
    distinct = {_key(d) for d in decls}
    licences = sorted({v for d in decls for _, v in d["terms"]})

    if not decls and "AVAILABILITY_STATEMENT_NOT_LICENCE" not in flags:
        flags.add(
            "TERMS_OF_ACCESS_NOT_REUSE_LICENCE"
            if evidence.get("terms_url")
            else "NO_LICENCE_EVIDENCE"
        )
    if len(distinct) > 1:
        flags.add("CONFLICTING_LICENCE_DECLARATIONS")
    for d in decls:
        if d["operators"]:
            flags.add("COMPOUND_LICENCE_EXPRESSION")
        for kind, val in d["terms"]:
            if kind in ("custom", "unrecognised"):
                flags.add("CUSTOM_TERMS_REQUIRE_REVIEW")
                if nc_mention(val) == "restricts":
                    flags.add("NONCOMMERCIAL_RESTRICTION")
                if re.search(r"research|academic", val, re.IGNORECASE):
                    flags.add("FIELD_OF_USE_RESTRICTION")
            if kind == "versionless":
                flags.add("LICENCE_VERSION_AMBIGUOUS")
            if kind in ("spdx", "versionless"):
                if not DATA_FAMILIES.match(val):
                    flags.add("SOFTWARE_LICENCE_SCOPE_REVIEW_FOR_DATA")
                if DATABASE_FAMILIES.match(val):
                    flags.add("DATABASE_RIGHTS_AND_CONTENTS_SCOPE_REVIEW")
                if val.startswith(("CC0-", "PDDL-", "CC-PDDC")):
                    conditions.add("VERIFY_DEDICATOR_AUTHORITY_AND_THIRD_PARTY_RIGHTS")
                parts = set(val.split("-"))
                if (
                    val.startswith("CC-")
                    and "BY" in parts
                    or val.startswith(("ODbL", "ODC-By", "CDLA-Sharing"))
                ):
                    conditions.add("ATTRIBUTION_REQUIRED")
                if "NC" in parts:
                    flags.add("NONCOMMERCIAL_RESTRICTION")
                if "ND" in parts:
                    flags.add("NO_DERIVATIVES_PUBLIC_SHARING_RESTRICTION")
                if "SA" in parts or val.startswith(("ODbL", "CDLA-Sharing", "GPL")):
                    conditions.add("SHAREALIKE_ON_SHARED_ADAPTATIONS")
    if evidence.get("access_agreement") and decls:
        # validator H2: a gate can forbid training or redistribution whatever the licence says
        flags.add("ACCESS_AGREEMENT_TERMS_REQUIRE_REVIEW")
    elif evidence.get("terms_url") and decls:
        conditions.add("ACCESS_TERMS_ALSO_APPLY")

    blockers = []
    if "NONCOMMERCIAL_RESTRICTION" in flags and "commercial" in uses:
        blockers.append("commercial use under a non-commercial licence")
    if (
        "NO_DERIVATIVES_PUBLIC_SHARING_RESTRICTION" in flags
        and "redistribute_derivative" in uses
    ):
        blockers.append("sharing an adapted version under a no-derivatives licence")
    if "ATTRIBUTION_COMPLIANCE_GAP" in flags and {
        "redistribute_raw",
        "redistribute_derivative",
    } & set(uses):
        blockers.append("redistributing without the required attribution")

    if flags & {
        "NO_LICENCE_EVIDENCE",
        "TERMS_OF_ACCESS_NOT_REUSE_LICENCE",
        "AVAILABILITY_STATEMENT_NOT_LICENCE",
        "CONFLICTING_LICENCE_DECLARATIONS",
        "SOURCE_TERMS_OR_COLLECTION_AUTHORITY_CONFLICT",
    }:
        state = "UNKNOWN_HOLD"
    elif (
        blockers
        and len(decls) == 1
        and not decls[0]["operators"]
        and all(k == "spdx" for k, _ in decls[0]["terms"])
        and "CUSTOM_TERMS_REQUIRE_REVIEW"
        not in flags  # r2 N5: the restriction is in extra text, not the licence
    ):
        state = "NOT_PERMITTED"
    elif blockers:
        state = "REVIEW"  # validator M1: restriction found but the licence is not a single identified one
    elif (
        flags
        - {"NONCOMMERCIAL_RESTRICTION", "NO_DERIVATIVES_PUBLIC_SHARING_RESTRICTION"}
        or unknown
    ):
        state = "REVIEW"
    else:
        state = "NO_KNOWN_BLOCKER"
    if state == "NO_KNOWN_BLOCKER" and "NONCOMMERCIAL_RESTRICTION" in flags:
        conditions.add("NONCOMMERCIAL_ONLY")
    if (
        state == "NO_KNOWN_BLOCKER"
        and "NO_DERIVATIVES_PUBLIC_SHARING_RESTRICTION" in flags
    ):
        conditions.add("NO_SHARING_OF_ADAPTED_VERSIONS")
    return {
        "state": state,
        "flags": sorted(flags),
        "conditions": sorted(conditions),
        "licences": licences,
        "blockers": blockers,
        "uses": list(uses),
        "message": message(state, flags, conditions, licences, blockers),
        "version": VERSION,
    }


_PLAIN = {
    "NO_LICENCE_EVIDENCE": "no licence was found in the declared metadata or a root licence file (the README text and other files were not read, so check them by hand); being downloadable is not permission to reuse",
    "AVAILABILITY_STATEMENT_NOT_LICENCE": "the record only says the data is public or available, which is not a licence to reuse it",
    "ACCESS_AGREEMENT_TERMS_REQUIRE_REVIEW": "downloading needs an access agreement whose terms can restrict use beyond the licence",
    "FIELD_OF_USE_RESTRICTION": "the terms limit the field of use (for example research only); that is not the same as non-commercial",
    "TERMS_OF_ACCESS_NOT_REUSE_LICENCE": "only access terms were found, which say who may download, not what you may do with the data",
    "CONFLICTING_LICENCE_DECLARATIONS": "different places declare different licences, and Trident will not pick one for you",
    "CUSTOM_TERMS_REQUIRE_REVIEW": "the licence is custom or not a standard one, so its exact text needs reading",
    "LICENCE_VERSION_AMBIGUOUS": "the licence version is not stated, so the exact terms are not pinned",
    "COMPOUND_LICENCE_EXPRESSION": "several licences are combined (AND/OR/WITH); which parts apply to what needs checking",
    "SOFTWARE_LICENCE_SCOPE_REVIEW_FOR_DATA": "a software licence is declared; it may cover only the code, not the data",
    "DATABASE_RIGHTS_AND_CONTENTS_SCOPE_REVIEW": "a database licence may cover the database but not every record in it",
    "THIRD_PARTY_RIGHTS_UNVERIFIED": "it contains third-party material whose rights are not documented",
    "SOURCE_TERMS_OR_COLLECTION_AUTHORITY_CONFLICT": "the original source's terms may conflict with the licence the uploader declared",
    "PRIVACY_BASIS_NOT_ESTABLISHED_BY_LICENCE": "it contains personal data; a licence does not give a privacy or legal basis to process it",
    "ATTRIBUTION_COMPLIANCE_GAP": "the attribution the licence requires is missing from what would be shared",
    "LICENCE_SCOPE_UNCLEAR": "individual records may carry rights different from the dataset licence",
    "NONCOMMERCIAL_RESTRICTION": "the licence restricts commercial use",
    "NO_DERIVATIVES_PUBLIC_SHARING_RESTRICTION": "the licence does not allow sharing adapted versions",
}
_HEAD = {
    "NO_KNOWN_BLOCKER": "No licence blocker found for the uses you named",
    "REVIEW": "A licence was found, but a person should review it before you rely on it",
    "NOT_PERMITTED": "The identified licence does not allow what you plan",
    "UNKNOWN_HOLD": "Reuse rights are unknown: hold until someone checks",
}


def message(
    state: str,
    flags: set[str],
    conditions: set[str],
    licences: list[str],
    blockers: list[str],
) -> str:
    parts = [
        _HEAD[state] + (f" (declared: {', '.join(licences)})" if licences else "") + "."
    ]
    if blockers:
        parts.append("Blocked: " + "; ".join(blockers) + ".")
    reasons = [_PLAIN[f] for f in sorted(flags) if f in _PLAIN]
    if reasons:
        parts.append("Why: " + "; ".join(reasons) + ".")
    if conditions:
        parts.append(
            "Conditions: "
            + ", ".join(c.lower().replace("_", " ") for c in sorted(conditions))
            + "."
        )
    parts.append("This is a risk check, not legal advice.")
    return " ".join(parts)
