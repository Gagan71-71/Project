"""Transparent dataset representation, skew and missingness audit (P3).

Only supplied labels are analysed; this module never infers sensitive attributes,
never imputes missing metadata and never reweights a corpus on its own.

Design rules (see docs/REPRESENTATION_AUDIT_2026-12-13.md):

* Every dimension reports its denominator. ``not reported`` and ``invalid value``
  are explicit categories, so ``observed + missing + invalid == records`` always.
* Proportions carry Wilson score intervals; flags are withheld below
  ``min_n_for_flags`` observed records (small-sample caution).
* Source concentration is summarised with the Herfindahl-Hirschman index (HHI),
  its normalised form, the effective number of strata and top-k shares.
* Sensitivity analyses (leave-one-source-out / leave-one-stratum-out) show how
  descriptive conclusions shift when one group of records is removed.
* Reweighting is refused unless the caller explicitly supplies both a target
  population and an approved method; even then weights are returned, never applied.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import math
import re
import unicodedata
from typing import Any, Iterable, Mapping

NOT_REPORTED = "not reported"
INVALID = "invalid value"
MULTIPLE = "multiple"
CONFLICTING = "conflicting metadata"
DEFAULT_Z = 1.959963984540054  # two-sided 95%
HHI_HIGH_CONCENTRATION = 0.18  # 1,800 on the 0-10,000 antitrust scale (2023 US Merger Guidelines)
APPROVED_REWEIGHTING_METHODS = frozenset({"post_stratification"})

_MISSING_TOKENS = frozenset({
    "", "na", "n/a", "n.a.", "nr", "not reported", "not_reported", "notreported", "unreported",
    "unknown", "none", "null", "nil", "nan", "-", "--", "?", "not stated", "not available",
    "missing", "unspecified", "not specified",
})

# Canonical dimension key -> record fields consulted (first is canonical).
STANDARD_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "discipline": ("discipline", "field", "subject_area"),
    "geography": ("geography", "country", "countries"),
    "language": ("language",),
    "population": ("population",),
    "age": ("age", "age_group"),
    "sex_gender_reporting": ("sex_gender_reporting", "sex_gender"),
    "socioeconomic_context": ("socioeconomic_context", "income_group", "ses"),
    "study_design": ("study_design", "design"),
    "year": ("year", "publication_year", "publication_date"),
    "venue": ("venue", "journal"),
    "access_status": ("access_status", "is_oa", "open_access", "oa_status"),
    "provider": ("provider", "providers", "sources", "source"),
    "finding_direction": ("finding_direction", "result_direction"),
}
STANDARD_DIMENSION_KEYS: tuple[str, ...] = tuple(STANDARD_DIMENSIONS)
_UNION_DIMENSIONS = frozenset({"provider"})  # several fields legitimately add values


def _alias_table(groups: Mapping[str, Iterable[str]]) -> dict[str, str]:
    table: dict[str, str] = {}
    for canonical, aliases in groups.items():
        for alias in (canonical, *aliases):
            table[_fold(alias)] = canonical
    return table


def _strip_format_chars(text: str) -> str:
    """Remove invisible format characters (zero-width space/joiners, BOM, bidi marks)."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def _unwrap_scalar(value: Any) -> Any:
    """Convert numpy/pandas scalars to Python scalars without importing numpy."""
    if type(value).__module__.split(".")[0] in {"numpy", "pandas"} and hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            return value
    return value


def _fold(text: str) -> str:
    """Grouping key: NFKC, accent-stripped, case-folded, whitespace/punctuation-collapsed."""
    text = _strip_format_chars(unicodedata.normalize("NFKC", text))
    decomposed = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    text = text.casefold().replace("’", "'")
    text = re.sub(r"[\s_]+", " ", text).strip()
    return re.sub(r"\s*([./,-])\s*", r"\1", text)


_ALIASES: dict[str, dict[str, str]] = {
    "geography": _alias_table({
        "United States": ("us", "u.s.", "usa", "u.s.a.", "united states of america", "america"),
        "United Kingdom": ("uk", "u.k.", "gb", "great britain", "britain"),
        "Germany": ("de", "deutschland"),
        "Spain": ("españa", "es"),
        "Mexico": ("méxico", "mx"),
        "China": ("中国", "prc", "people's republic of china", "cn"),
        "Japan": ("日本", "jp"),
        "Brazil": ("brasil", "br"),
        "India": ("भारत", "in"),
        "Côte d'Ivoire": ("cote d'ivoire", "ivory coast", "ci"),
        "Türkiye": ("turkey", "turkiye", "tr"),
        "South Korea": ("republic of korea", "korea, republic of", "korea (south)", "kr"),
        # DEFECT-8: ISO 3166-1 codes that collide with generic missing tokens. In the
        # geography dimension the country code wins ("NA" is Namibia, "NR" is Nauru);
        # callers mark missing geography with "N/A", "n.a.", "not reported", "unknown", ...
        "Namibia": ("na", "nam"),
        "Nauru": ("nr", "nru"),
        "multinational": ("multi-country", "multicountry", "international", "global", "worldwide"),
    }),
    "language": _alias_table({
        "English": ("en", "eng"), "Spanish": ("es", "spa", "español"),
        "Chinese": ("zh", "zho", "chi", "中文"), "German": ("de", "deu", "ger", "deutsch"),
        "French": ("fr", "fra", "fre", "français"), "Portuguese": ("pt", "por", "português"),
        "Japanese": ("ja", "jpn", "日本語"),
        # DEFECT-8 audit: ISO 639 "no"/"nb"/"nn"/"nor"/"nob"/"nno" are Norwegian (not a missing or
        # negating token). ISO 639-1 "na" (Nauruan) is deliberately NOT aliased: in a
        # language column bare NA overwhelmingly means "not available"; see
        # MISSING_TOKEN_DECISIONS.
        "Norwegian": ("no", "nb", "nn", "nor", "nob", "nno", "norsk", "norwegian bokmal", "norwegian nynorsk",
                      "bokmal", "nynorsk"),
    }),
    "sex_gender_reporting": _alias_table({
        "sex and gender reported": ("both", "sex and gender", "sex & gender", "sex+gender"),
        "sex only": ("sex", "biological sex"),
        "gender only": ("gender",),
        "sex/gender conflated": ("conflated", "sex/gender", "sex or gender"),
    }),
    "access_status": _alias_table({
        "open": ("oa", "open access", "gold", "green", "hybrid", "bronze", "diamond", "true", "free"),
        "closed": ("paywalled", "subscription", "closed access", "false", "restricted"),
    }),
    "finding_direction": _alias_table({
        "positive": ("supported", "significant positive", "beneficial", "hypothesis supported"),
        "negative": ("opposite direction", "harmful", "significant negative"),
        "null": ("no effect", "non-significant", "nonsignificant", "not significant", "ns",
                 "no difference", "no significant difference"),
        "mixed": ("inconclusive", "partially supported", "mixed results"),
    }),
    "study_design": _alias_table({
        "randomized controlled trial": ("rct", "randomised controlled trial", "randomized trial",
                                        "randomised trial"),
        "cohort": ("cohort study", "prospective cohort", "retrospective cohort"),
        "case-control": ("case control", "case-control study"),
        "cross-sectional": ("cross sectional", "cross-sectional study", "survey"),
        "systematic review": ("systematic-review",),
        "meta-analysis": ("meta analysis", "metaanalysis"),
        "qualitative": ("qualitative study", "interview study"),
        "benchmark evaluation": ("benchmark", "model evaluation"),
    }),
}

# DEFECT-8: generic missing tokens are dimension-aware. A dimension's alias table is
# consulted before _MISSING_TOKENS, so an alias that equals a missing token is a
# deliberate override. Every such collision is listed here (and pinned by a test);
# tokens not listed stay "not reported" in every dimension.
MISSING_TOKEN_DECISIONS: dict[str, dict[str, str]] = {
    "geography": {
        "na": "Namibia (ISO 3166-1 alpha-2 NA): a country code wins over the generic missing token",
        "nr": "Nauru (ISO 3166-1 alpha-2 NR): a country code wins over the generic missing token",
    },
    "finding_direction": {
        "null": "a null finding is a substantive result, not missing metadata",
    },
}
# Collisions considered and deliberately left as missing (documented, not aliased):
#   language "na" (ISO 639-1 Nauruan) - bare NA in a language column means "not available";
#   "none"/"nil"/"nan" in every dimension - serialisations of Python None / pandas NaN;
#   finding_direction "none" - ambiguous between "no effect" and a serialised None, so it
#   is not guessed to be a null finding.

# --------------------------------------------------------------------------- finding direction
# DEFECT-9: finding-direction wording beyond the alias table is normalised by explicit,
# anchored phrase patterns (whole value, after folding and punctuation removal). Order
# matters: negated forms ("no positive effect", "not significant") are tested first so a
# positive or negative word inside a negation is never read at face value. Wording that
# matches no pattern keeps its own (unclassified) category; wording that names an effect
# without a direction ("significant", "an association was found", "trend") is the
# explicit category "ambiguous". Neither is ever counted as positive.
FINDING_DIRECTION_CANONICAL = ("positive", "negative", "null", "mixed")
AMBIGUOUS_DIRECTION = "ambiguous"
_FD_NOUN = (r"(?:associations?|effects?|differences?|relationships?|correlations?|changes?|impacts?|"
            r"benefits?|improvements?|links?|harms?|outcomes?|results?|findings?|evidence|signals?|"
            r"interactions?)")
_FD_RESULT = r"(?:results?|findings?|outcomes?|effects?|associations?|correlations?|relationships?|studies|study|trials?|evidence)"
_FD_FOUND = r"(?: (?:was |were )?(?:found|observed|detected|shown|demonstrated|reported|seen))?"
_FD_SIG = r"(?:non ?|not |in)(?:statistically )?significant"
_FD_PATTERNS: tuple[tuple[str, str], ...] = (
    ("null", rf"null(?: {_FD_RESULT})?"),
    ("null", rf"(?:statistically )?{_FD_SIG}(?: {_FD_NOUN})?"),
    ("null", rf"{_FD_NOUN} (?:was |were |is |are )?(?:not |non ?)(?:statistically )?significant"),
    ("null", rf"(?:no|none|lack of|absence of|without(?: an?)?|did not find(?: an?)?|found no) "
             rf"(?:(?:statistically |clinically )?(?:significant|clear|meaningful|detectable|observable|"
             rf"discernible|consistent|reliable|positive|negative|adverse|beneficial|harmful|protective) )*"
             rf"(?:evidence (?:of|for) (?:an? )?(?:(?:significant|positive|negative|adverse|beneficial) )?)?"
             rf"{_FD_NOUN}{_FD_FOUND}"),
    ("null", r"(?:did not|does not|do not|failed to|fails to) (?:differ|change|improve|reach (?:statistical )?"
             r"significance|show (?:an? )?(?:(?:significant|clear) )?(?:effect|difference|association|benefit|improvement))"),
    ("null", r"not (?:associated|correlated|related|different|effective)|unrelated|no relation(?:ship)?"),
    ("negative", rf"negative(?: {_FD_RESULT})?"),
    ("negative", rf"(?:significant(?:ly)? )?(?:negative|inverse|adverse|detrimental|harmful|deleterious)"
                 rf"(?: {_FD_RESULT})?"),
    ("negative", r"opposite(?: direction)?|reversed?(?: direction| effect)?|hypothesis (?:rejected|refuted|contradicted)"),
    ("positive", rf"(?:significant(?:ly)? )?(?:positive|beneficial)(?: {_FD_RESULT})?"),
    ("positive", r"(?:hypothesis |prediction )?(?:supported|confirmed)|significant improvements?|"
                 r"significantly improved"),
    ("mixed", rf"(?:mixed|conflicting|contradictory|inconsistent|equivocal|heterogeneous)(?: {_FD_RESULT})?|"
              r"inconclusive|partial(?:ly)? support(?:ed)?|partly supported"),
    (AMBIGUOUS_DIRECTION, rf"(?:statistically )?significant(?: {_FD_NOUN})?{_FD_FOUND}|"
                          rf"(?:an? |some )?(?:{_FD_NOUN}){_FD_FOUND}|"
                          r"(?:marginal(?:ly)?|borderline)(?: (?:statistically )?significan(?:t|ce))?(?: \w+)?|"
                          r"(?:a )?trend(?: towards?(?: significance)?)?|non ?inferior(?:ity)?(?: \w+)?|"
                          r"equivalen(?:t|ce)(?: \w+)?|not applicable"),
)
_FD_COMPILED = tuple((label, re.compile(pattern)) for label, pattern in _FD_PATTERNS)


def classify_finding_direction_phrase(text: str) -> str | None:
    """Canonical direction for free-text wording, ``"ambiguous"``, or ``None`` if unrecognised."""
    if not isinstance(text, str):
        return None
    folded = _fold(text)
    alias = _ALIASES["finding_direction"].get(folded)
    if alias is not None:
        return alias
    words = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", folded.replace("-", " "))).strip()
    for label, pattern in _FD_COMPILED:
        if pattern.fullmatch(words):
            return label
    return None


LIMITATIONS = [
    "Results depend on metadata actually supplied; missing demographics cannot be inferred.",
    "Group proportions do not establish representativeness without a target-population denominator.",
    "Small groups are flagged for review; suppression is not deletion of underlying records.",
    "No automatic reweighting or sensitive-attribute inference is performed.",
    "Flags are descriptive screening signals with Wilson intervals, not hypothesis tests of bias.",
    "Concentration thresholds are borrowed heuristics (antitrust HHI); they are not field-specific norms.",
    "In the geography dimension the bare codes NA and NR are read as Namibia and Nauru (ISO 3166-1), "
    "not as missing; mark missing geography as 'N/A', 'not reported' or 'unknown'.",
    "Finding directions are recognised from a fixed phrase list; other wording is reported as an "
    "unclassified category and blocks the 'no null or negative findings' signal rather than counting as positive.",
    "Duplicate identity is systematic_review.deduplicate_records (DOI / title+year auto-merges only); "
    "pairs it flags for human review are reported, never collapsed.",
]


# --------------------------------------------------------------------------- statistics
def wilson_interval(successes: int, n: int, z: float = DEFAULT_Z) -> tuple[float, float] | None:
    """Wilson score interval for a binomial proportion; ``None`` when ``n == 0``."""
    successes, n = _unwrap_scalar(successes), _unwrap_scalar(n)
    if isinstance(successes, bool) or isinstance(n, bool):
        raise TypeError("counts must be integers")
    if not isinstance(successes, int) or not isinstance(n, int):
        raise TypeError("counts must be integers")
    if n < 0 or successes < 0 or successes > n:
        raise ValueError("require 0 <= successes <= n")
    if not (isinstance(z, (int, float)) and math.isfinite(z) and z > 0):
        raise ValueError("z must be a positive finite number")
    if n == 0:
        return None
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    lo = 0.0 if successes == 0 else max(0.0, centre - half)
    hi = 1.0 if successes == n else min(1.0, centre + half)
    return (lo, hi)


def concentration_indices(counts: Mapping[str, int]) -> dict[str, Any]:
    """HHI (0-1 and 0-10,000), normalised HHI, effective number, top-1/top-3 shares."""
    values = [int(v) for v in counts.values() if v]
    if any(v < 0 for v in values):
        raise ValueError("counts must be non-negative")
    total = sum(values)
    k = len(values)
    if total == 0:
        return {"strata": 0, "total": 0, "hhi": None, "hhi_10000": None, "normalized_hhi": None,
                "effective_number_of_strata": None, "top_share": None, "top3_share": None,
                "top_label": None}
    shares = sorted((v / total for v in values), reverse=True)
    hhi = sum(s * s for s in shares)
    normalized = 1.0 if k == 1 else max(0.0, (hhi - 1 / k) / (1 - 1 / k))
    top_label = sorted(counts.items(), key=lambda x: (-x[1], x[0]))[0][0]
    return {"strata": k, "total": total, "hhi": hhi, "hhi_10000": round(hhi * 10000, 6),
            "normalized_hhi": normalized, "effective_number_of_strata": 1 / hhi,
            "top_share": shares[0], "top3_share": sum(shares[:3]), "top_label": top_label}


# --------------------------------------------------------------------------- normalisation
def _year_label(value: Any, bin_width: int) -> tuple[str, str]:
    year: int | None = None
    if isinstance(value, bool):
        return ("invalid", INVALID)
    if isinstance(value, int):
        year = value
    elif isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            return ("invalid", INVALID)
        year = int(value)
    elif isinstance(value, str):
        span = re.fullmatch(r"\s*(\d{4})\s*[-–]\s*(\d{4})\s*", value)
        if span and bin_width > 1:
            # Accept the audit's own bin labels (e.g. in reference shares) when aligned.
            start, end = int(span.group(1)), int(span.group(2))
            if start % bin_width == 0 and end - start + 1 == bin_width and 1500 <= start <= 2100:
                return ("reported", f"{start}-{end}")
            return ("invalid", INVALID)
        m = re.fullmatch(r"\s*(\d{4})(?:[-/.]\d{1,2}(?:[-/.]\d{1,2})?(?:[T ].*)?)?\s*", value)
        if not m:
            return ("invalid", INVALID)
        year = int(m.group(1))
    else:
        return ("invalid", INVALID)
    if not 1500 <= year <= 2100:
        return ("invalid", INVALID)
    if bin_width <= 1:
        return ("reported", str(year))
    start = year - (year % bin_width)
    return ("reported", f"{start}-{start + bin_width - 1}")


def _is_missing_scalar(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and _fold(value) in _MISSING_TOKENS


def normalize_category(dimension: str, value: Any, *, year_bin_width: int = 5) -> tuple[str, str, str]:
    """Return ``(status, grouping_key, display_label)`` for one scalar value.

    status is ``reported``, ``not_reported`` or ``invalid``. Unknown categories
    keep their supplied spelling for display; grouping uses a folded key so
    case/accent/whitespace variants are counted together.
    """
    value = _unwrap_scalar(value)
    # A dimension's own vocabulary wins over generic missing tokens: "null" is a
    # substantive finding direction, not missing metadata.
    if isinstance(value, str) and _fold(value) in _ALIASES.get(dimension, {}):
        canonical = _ALIASES[dimension][_fold(value)]
        return ("reported", _fold(canonical), canonical)
    if _is_missing_scalar(value):
        return ("not_reported", NOT_REPORTED, NOT_REPORTED)
    if dimension == "year":
        status, label = _year_label(value, year_bin_width)
        return (status, label, label)
    if isinstance(value, bool):
        value = "true" if value else "false"
        if dimension != "access_status":
            return ("reported", value, value)
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return ("invalid", INVALID, INVALID)
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # 65.0 and 65 are the same category
        value = str(value)
    elif not isinstance(value, str):
        return ("invalid", INVALID, INVALID)
    display = re.sub(r"\s+", " ", _strip_format_chars(unicodedata.normalize("NFKC", value))).strip()
    key = _fold(display)
    canonical = _ALIASES.get(dimension, {}).get(key)
    if canonical is None and dimension == "finding_direction":
        canonical = classify_finding_direction_phrase(display)
    if canonical is not None:
        return ("reported", _fold(canonical), canonical)
    return ("reported", key, display)


def _record_values(record: Mapping[str, Any], dimension: str) -> list[tuple[str, Any, bool]]:
    """Collect (field, value, from_list) pairs for a dimension from a record."""
    fields = STANDARD_DIMENSIONS.get(dimension, (dimension,))
    out: list[tuple[str, Any, bool]] = []
    for field in fields:
        if field not in record:
            continue
        value = record[field]
        if isinstance(value, (list, tuple, set, frozenset)):
            items = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else list(value)
            for item in items:
                out.append((field, item, True))
            if not items:
                out.append((field, None, True))
        else:
            out.append((field, value, False))
    return out


def classify_record(record: Mapping[str, Any], dimension: str, *, year_bin_width: int = 5) -> dict[str, Any]:
    """Classify one record on one dimension into exactly one stratum.

    Returns ``{"status", "key", "display", "values"}`` where ``values`` is the set of
    reported grouping keys (useful for multi-valued provider coverage).
    """
    if not isinstance(record, Mapping):
        return {"status": "invalid", "key": INVALID, "display": INVALID, "values": {}}
    reported: dict[str, str] = {}
    fields_with_values: dict[str, set[str]] = defaultdict(set)
    listed_fields: dict[str, bool] = {}
    from_list = False
    saw_invalid = False
    for field, value, listed in _record_values(record, dimension):
        status, key, display = normalize_category(dimension, value, year_bin_width=year_bin_width)
        if status == "reported":
            reported.setdefault(key, display)
            fields_with_values[field].add(key)
            listed_fields[field] = listed_fields.get(field, False) or listed
            from_list = from_list or listed
        elif status == "invalid":
            saw_invalid = True
    if not reported:
        if saw_invalid:
            return {"status": "invalid", "key": INVALID, "display": INVALID, "values": {}}
        return {"status": "not_reported", "key": NOT_REPORTED, "display": NOT_REPORTED, "values": {}}
    if len(reported) == 1:
        key, display = next(iter(reported.items()))
        return {"status": "reported", "key": key, "display": display, "values": reported}
    # More than one distinct value.
    if dimension in _UNION_DIMENSIONS:
        return {"status": "reported", "key": MULTIPLE, "display": MULTIPLE, "values": reported}
    # Multi-valued only when one list-valued field already contains every reported
    # value (e.g. country="US", countries=["US","UK"]); otherwise fields disagree.
    union = set(reported)
    if from_list and any(listed_fields.get(f) and vals == union for f, vals in fields_with_values.items()):
        return {"status": "reported", "key": MULTIPLE, "display": MULTIPLE, "values": reported}
    return {"status": "reported", "key": CONFLICTING, "display": CONFLICTING, "values": reported}


# --------------------------------------------------------------------------- duplicates
# DEFECT-10: one source of truth for record identity. The audit no longer has its own DOI
# or title rules; it runs systematic_review.deduplicate_records (DOI normalisation incl.
# %2F decoding and trailing punctuation, title+year auto-merge, DOI-less twins) and
# collapses exactly the clusters SR auto-merges. Pairs SR flags for a human decision
# (e.g. same title, different year) are reported as uncertain, never collapsed.
# One deliberate extension, outside SR's scope: records with neither a DOI nor a title are
# "unidentified" to SR (only byte-identical rows merge); for those alone the audit also
# merges an exact supplied ``record_id``/``id``. SR never compares such records on
# bibliographic identity, so this cannot contradict any SR merge or uncertain pair.
_DEDUP_METHOD = "systematic_review.deduplicate_records (+ exact record_id/id for records with no DOI and no title)"


def _json_safe(value: Any) -> Any:
    """JSON-safe copy for SR's identity hash: NaN/inf -> None, sets sorted, objects -> repr."""
    value = _unwrap_scalar(value)
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_json_safe(v) for v in value), key=repr)
    return repr(value)


def _supplied_id(record: Mapping[str, Any]) -> str | None:
    for field in ("record_id", "id"):
        rid = record.get(field)
        if isinstance(rid, (str, int)) and not isinstance(rid, bool) and str(rid).strip():
            return str(rid).strip()
    return None


def _dedup_units(records: list[Any]) -> dict[str, Any]:
    """Unit key per input index (``None`` = not a mapping, never merged) plus SR's verdicts."""
    from .systematic_review import deduplicate_records

    positions = [i for i, r in enumerate(records) if isinstance(r, Mapping)]
    proxies = [_json_safe(records[i]) for i in positions]
    sr = deduplicate_records(proxies)
    keys: list[str | None] = [None] * len(records)
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for row in sr["dedup_log"]:
        pos = row["input_index"]
        keys[positions[pos]] = row["record_id"]
        find(row["record_id"])
        if row["normalized_doi"] is None and row["normalized_title"] is None:
            rid = _supplied_id(proxies[pos])
            if rid is not None:
                a, b = find(row["record_id"]), find("id:" + rid)
                if a != b:
                    lo, hi = sorted((a, b))
                    parent[hi] = lo
    # Representative = smallest key in the component (order independent).
    keys = [None if k is None else find(k) for k in keys]
    members: dict[str, list[int]] = defaultdict(list)
    for i, k in enumerate(keys):
        if k is not None:
            members[k].append(i)
    by_sr_id: dict[str, list[int]] = defaultdict(list)
    for row in sr["dedup_log"]:
        by_sr_id[row["record_id"]].append(positions[row["input_index"]])
    uncertain = []
    for pair in sr["uncertain_duplicates"]:
        a, b = (sorted(by_sr_id[rid]) for rid in pair["record_ids"])
        if keys[a[0]] == keys[b[0]]:
            continue
        uncertain.append({"input_indices": sorted((a, b)), "reasons": list(pair["reasons"]),
                          "status": "reported_not_collapsed"})
    uncertain.sort(key=lambda u: u["input_indices"])
    return {"keys": keys, "members": members, "uncertain": uncertain,
            "identity_conflicts": sr["identity_conflicts"]}


def find_duplicates(records: list[Any], *, _units: dict[str, Any] | None = None) -> dict[str, Any]:
    units = _units if _units is not None else _dedup_units(records)
    dup = {k: v for k, v in units["members"].items() if len(v) > 1}
    return {"duplicate_groups": len(dup), "redundant_records": sum(len(v) - 1 for v in dup.values()),
            "identities": sorted(dup), "uncertain_duplicates": units["uncertain"],
            "identity_conflicts": units["identity_conflicts"], "method": _DEDUP_METHOD}


def _collapse(records: list[Any], dimensions: list[str], year_bin_width: int,
              units: dict[str, Any] | None = None) -> list[dict[str, dict[str, Any]]]:
    """One classification per unique identity; duplicate disagreement becomes CONFLICTING."""
    units = units if units is not None else _dedup_units(records)
    groups: list[list[Any]] = [[records[i] for i in units["members"][k]] for k in sorted(units["members"])]
    groups += [[records[i]] for i, k in enumerate(units["keys"]) if k is None]
    out = []
    for unit in groups:
        classes = {}
        for dim in dimensions:
            parts = [classify_record(r, dim, year_bin_width=year_bin_width) for r in unit]
            reported = [p for p in parts if p["status"] == "reported"]
            if not reported:
                classes[dim] = parts[0] if all(p["status"] == parts[0]["status"] for p in parts) else (
                    next(p for p in parts if p["status"] == "invalid"))
                continue
            keys = {p["key"] for p in reported}
            if len(keys) == 1:
                classes[dim] = min(reported, key=lambda p: p["display"])
                continue
            merged_values: dict[str, str] = {}
            for p in reported:
                for k, v in p["values"].items():
                    merged_values.setdefault(k, v)
            label = MULTIPLE if dim in _UNION_DIMENSIONS else CONFLICTING
            classes[dim] = {"status": "reported", "key": label, "display": label, "values": merged_values}
        out.append(classes)
    return out


def _classify_all(records: list[Any], dimensions: list[str], *, deduplicate: bool,
                  year_bin_width: int, units: dict[str, Any] | None = None) -> list[dict[str, dict[str, Any]]]:
    if deduplicate:
        return _collapse(records, dimensions, year_bin_width, units)
    return [{d: classify_record(r, d, year_bin_width=year_bin_width) for d in dimensions} for r in records]


# --------------------------------------------------------------------------- per-dimension audit
def _validate_common(min_group_n: int, min_n_for_flags: int, z: float, year_bin_width: int) -> None:
    for name, value in (("min_group_n", min_group_n), ("min_n_for_flags", min_n_for_flags),
                        ("year_bin_width", year_bin_width)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
    if min_group_n < 1:
        raise ValueError("min_group_n must be >= 1")
    if min_n_for_flags < 1:
        raise ValueError("min_n_for_flags must be >= 1")
    if year_bin_width < 1:
        raise ValueError("year_bin_width must be >= 1")
    if isinstance(z, bool) or not isinstance(z, (int, float)) or not math.isfinite(z) or z <= 0:
        raise ValueError("z must be a positive finite number")


def _normalize_reference(dimension: str, shares: Mapping[str, Any], year_bin_width: int) -> dict[str, tuple[str, float]]:
    if not isinstance(shares, Mapping) or not shares:
        raise ValueError(f"reference_shares[{dimension!r}] must be a non-empty mapping")
    out: dict[str, tuple[str, float]] = {}
    for label, share in shares.items():
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not math.isfinite(share) or not 0 <= share <= 1:
            raise ValueError(f"reference share for {label!r} must be in [0, 1]")
        status, key, display = normalize_category(dimension, label, year_bin_width=year_bin_width)
        if status != "reported":
            raise ValueError(f"reference category {label!r} is not a reportable category")
        if key in out:
            raise ValueError(f"reference categories {label!r} collide after normalisation")
        out[key] = (display, float(share))
    total = sum(s for _, s in out.values())
    if total > 1 + 1e-9:
        raise ValueError(f"reference_shares[{dimension!r}] sum to more than 1")
    return out


def _summarise_dimension(dimension: str, classes: list[dict[str, Any]], *, min_group_n: int,
                         min_n_for_flags: int, z: float, reference: dict[str, tuple[str, float]] | None,
                         expected: list[str] | None, high_missing_threshold: float,
                         year_bin_width: int) -> dict[str, Any]:
    n = len(classes)
    counts: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    missing = invalid = 0
    for c in classes:
        if c["status"] == "not_reported":
            missing += 1
        elif c["status"] == "invalid":
            invalid += 1
        else:
            counts[c["key"]] += 1
            spellings[c["key"]][c["display"]] += 1
    observed = sum(counts.values())
    # Display label: most frequent supplied spelling, ties -> lexicographically smallest (order invariant).
    display = {k: sorted(v.items(), key=lambda x: (-x[1], x[0]))[0][0] for k, v in spellings.items()}
    flags_enabled = observed >= min_n_for_flags
    k = len(counts)
    parity_floor = (0.5 / k) if k >= 2 else None
    groups = []
    flags: list[dict[str, Any]] = []
    for key, count in sorted(counts.items(), key=lambda x: (-x[1], display[x[0]], x[0])):
        share_obs = count / observed if observed else 0.0
        ci_obs = wilson_interval(count, observed, z)
        row = {"label": display[key], "count": count,
               "share_of_all_records": count / n if n else 0.0,
               "share_of_observed_records": share_obs,
               "wilson_share_of_all_records": wilson_interval(count, n, z),
               "wilson_share_of_observed_records": ci_obs,
               "small_group_suppressed": count < min_group_n,
               "flags": []}
        if reference is not None and key in reference:
            row["reference_share"] = reference[key][1]
        if flags_enabled and key not in (MULTIPLE, CONFLICTING):
            if reference is not None and key in reference:
                ref = reference[key][1]
                if ci_obs[1] < ref:
                    row["flags"].append("underrepresented_vs_reference")
                elif ci_obs[0] > ref:
                    row["flags"].append("overrepresented_vs_reference")
            elif reference is None and parity_floor is not None and ci_obs[1] < parity_floor:
                row["flags"].append("underrepresented_vs_parity_heuristic")
        for f in row["flags"]:
            flags.append({"flag": f, "label": row["label"], "count": count, "observed": observed})
        groups.append(row)
    absent = []
    absent_candidates: dict[str, str] = {}
    if reference is not None:
        absent_candidates.update({key: disp for key, (disp, share) in reference.items() if share > 0})
    for label in expected or []:
        status, key, disp = normalize_category(dimension, label, year_bin_width=year_bin_width)
        if status == "reported":
            absent_candidates.setdefault(key, disp)
    for key, disp in sorted(absent_candidates.items(), key=lambda x: x[1]):
        if key not in counts:
            entry = {"label": disp, "count": 0, "observed": observed,
                     "wilson_share_of_observed_records": wilson_interval(0, observed, z)}
            if reference is not None and key in reference:
                entry["reference_share"] = reference[key][1]
            absent.append(entry)
            if flags_enabled:
                flags.append({"flag": "expected_category_absent", "label": disp, "count": 0, "observed": observed})
    conc = concentration_indices(counts)
    if flags_enabled and conc["hhi"] is not None:
        if k == 1:
            flags.append({"flag": "single_stratum", "label": display[conc["top_label"]], "count": observed, "observed": observed})
        elif conc["hhi"] >= HHI_HIGH_CONCENTRATION:
            flags.append({"flag": "highly_concentrated", "label": display[conc["top_label"]],
                          "count": counts[conc["top_label"]], "observed": observed})
    missing_ci = wilson_interval(missing, n, z)
    if n >= min_n_for_flags and missing / n >= high_missing_threshold:
        flags.append({"flag": "high_missingness", "label": NOT_REPORTED, "count": missing, "observed": n})
    largest = max(counts.values(), default=0)
    smallest = min(counts.values(), default=0)
    if conc["top_label"] is not None:
        conc["top_label"] = display[conc["top_label"]]
    return {
        "records": n, "denominator": n, "observed": observed, "missing": missing, "invalid": invalid,
        "missing_rate": missing / n if n else 0.0,
        "wilson_missing_rate": missing_ci,
        "invalid_rate": invalid / n if n else 0.0,
        "not_reported": {"label": NOT_REPORTED, "count": missing,
                         "share_of_all_records": missing / n if n else 0.0, "wilson": missing_ci},
        "denominator_check": {"observed_plus_missing_plus_invalid": observed + missing + invalid,
                              "equals_denominator": observed + missing + invalid == n},
        "unique_categories": k,
        "largest_to_smallest_group_ratio": (largest / smallest) if smallest else None,
        "groups": groups,
        "absent_expected_categories": absent,
        "concentration": conc,
        "flag_status": "evaluated" if flags_enabled else "insufficient_sample",
        "flags": flags,
        "comparison_basis": "caller_reference_shares" if reference is not None else "parity_heuristic_only",
        "interpretation": "Descriptive representation only; category absence is not proof of population absence. Labels are not inferred.",
    }


def audit_representation(records: list[dict[str, Any]], dimensions: list[str] | None = None, *,
                         min_group_n: int = 5, min_n_for_flags: int = 20, z: float = DEFAULT_Z,
                         reference_shares: Mapping[str, Mapping[str, float]] | None = None,
                         expected_categories: Mapping[str, list[str]] | None = None,
                         deduplicate: bool = False, year_bin_width: int = 5,
                         high_missing_threshold: float = 0.5) -> dict[str, Any]:
    """Audit representation across dimensions with explicit denominators and missingness.

    ``reference_shares`` are used for *comparison only* (flagging); they never
    reweight anything. ``deduplicate`` collapses exactly what systematic_review.deduplicate_records
    auto-merges (see ``find_duplicates``); uncertain pairs are reported, not collapsed;
    duplicates are always reported either way.
    """
    _validate_common(min_group_n, min_n_for_flags, z, year_bin_width)
    if not isinstance(records, list):
        raise TypeError("records must be a list")
    if isinstance(high_missing_threshold, bool) or not isinstance(high_missing_threshold, (int, float)) \
            or not 0 < high_missing_threshold <= 1:
        raise ValueError("high_missing_threshold must be in (0, 1]")
    dims = list(STANDARD_DIMENSION_KEYS if dimensions is None else dimensions)
    if any(not isinstance(d, str) or not d.strip() for d in dims):
        raise ValueError("dimension names must be non-empty strings")
    dims = list(dict.fromkeys(dims))
    references = {}
    for dim, shares in (reference_shares or {}).items():
        if dim not in dims:
            raise ValueError(f"reference_shares given for unaudited dimension {dim!r}")
        references[dim] = _normalize_reference(dim, shares, year_bin_width)
    units = _dedup_units(records)
    classified = _classify_all(records, dims, deduplicate=deduplicate, year_bin_width=year_bin_width, units=units)
    output = {dim: _summarise_dimension(
        dim, [row[dim] for row in classified], min_group_n=min_group_n, min_n_for_flags=min_n_for_flags,
        z=z, reference=references.get(dim), expected=(expected_categories or {}).get(dim),
        high_missing_threshold=float(high_missing_threshold), year_bin_width=year_bin_width) for dim in dims}
    return {
        "record_count": len(classified),
        "supplied_record_count": len(records),
        "deduplicated": bool(deduplicate),
        "duplicates": find_duplicates(records, _units=units),
        "dimensions": output,
        "settings": {"min_group_n": min_group_n, "min_n_for_flags": min_n_for_flags, "z": z,
                     "year_bin_width": year_bin_width, "high_missing_threshold": high_missing_threshold,
                     "hhi_high_concentration": HHI_HIGH_CONCENTRATION},
        "reweighting": {"status": "not_performed",
                        "reason": "No target population and approved method supplied; descriptive audit only."},
        "limitations": list(LIMITATIONS),
    }


# --------------------------------------------------------------------------- provider coverage
def provider_coverage(records: list[dict[str, Any]], *, z: float = DEFAULT_Z,
                      min_n_for_flags: int = 20) -> dict[str, Any]:
    """Multi-label provider coverage: share of records each provider returned.

    Shares can sum to more than 1 because one record may come from several
    providers. ``unique_contribution`` counts records only that provider found.
    """
    _validate_common(1, min_n_for_flags, z, 5)
    n = len(records)
    found: Counter[str] = Counter()
    unique: Counter[str] = Counter()
    display: dict[str, str] = {}
    none = 0
    sizes: Counter[int] = Counter()
    for row in records:
        c = classify_record(row, "provider")
        values = c["values"] if c["status"] == "reported" else {}
        sizes[len(values)] += 1
        if not values:
            none += 1
        for key, disp in values.items():
            found[key] += 1
            display[key] = min(display.get(key, disp), disp)
        if len(values) == 1:
            unique[next(iter(values))] += 1
    providers = [{"provider": display[k], "records": v, "share_of_all_records": v / n if n else 0.0,
                  "wilson": wilson_interval(v, n, z), "unique_contribution": unique[k]}
                 for k, v in sorted(found.items(), key=lambda x: (-x[1], display[x[0]]))]
    single_source = sizes.get(1, 0)
    conc = concentration_indices({display[k]: v for k, v in found.items()})
    flags = []
    if n >= min_n_for_flags and providers:
        top = providers[0]
        if top["unique_contribution"] / n >= 0.5:
            flags.append({"flag": "single_provider_dependence", "provider": top["provider"],
                          "unique_contribution": top["unique_contribution"], "records": n})
    return {"records": n, "providers": providers, "records_without_provider": none,
            "providers_per_record": {str(k): v for k, v in sorted(sizes.items())},
            "single_provider_records": single_source, "concentration_of_hits": conc,
            "flag_status": "evaluated" if n >= min_n_for_flags else "insufficient_sample", "flags": flags,
            "interpretation": "Provider shares are multi-label (may sum > 1); coverage is not completeness."}


# --------------------------------------------------------------------------- publication-bias signal
def finding_direction_signal(records: list[dict[str, Any]], *, z: float = DEFAULT_Z, min_n_for_flags: int = 20,
                             positive_share_threshold: float = 0.8) -> dict[str, Any]:
    """Share of positive vs negative/null/mixed findings among records that report a direction.

    A high positive share is a *signal for review* (possible publication or
    retrieval bias), never proof of bias. Formal small-study tests (e.g. Egger)
    need effect sizes and >=10 studies and are out of scope here.
    """
    _validate_common(1, min_n_for_flags, z, 5)
    if isinstance(positive_share_threshold, bool) or not isinstance(positive_share_threshold, (int, float)) \
            or not 0 < positive_share_threshold < 1:
        raise ValueError("positive_share_threshold must be in (0, 1)")
    classes = [classify_record(r, "finding_direction") for r in records]
    n = len(classes)
    counts = Counter(c["key"] for c in classes if c["status"] == "reported")
    missing = sum(c["status"] == "not_reported" for c in classes)
    invalid = sum(c["status"] == "invalid" for c in classes)
    reported = sum(counts.values())
    pos = counts.get("positive", 0)
    # A record counts as non-positive when any of its reported values is negative or null
    # (a list ["positive", "null"] is MULTIPLE but still reports a null finding).
    nonpos = sum(1 for c in classes if c["status"] == "reported" and set(c["values"]) & {"negative", "null"})
    # DEFECT-9: categories that are not one of the four canonical directions (free text the
    # phrase patterns do not recognise, or the explicit "ambiguous" category) may hide null or
    # negative findings, so their presence forbids asserting that none exist.
    unclassified = Counter()
    for c in classes:
        if c["status"] != "reported":
            continue
        for key, disp in c["values"].items():
            if key not in FINDING_DIRECTION_CANONICAL:
                unclassified[disp] += 1
    ci = wilson_interval(pos, reported, z)
    signals = []
    status = "insufficient_sample" if reported < min_n_for_flags else "evaluated"
    if status == "evaluated":
        if ci[0] > positive_share_threshold:
            signals.append("positive_share_exceeds_threshold")
        if nonpos == 0 and not unclassified:
            signals.append("no_null_or_negative_findings_reported")
        elif nonpos == 0:
            signals.append("unclassified_finding_directions_present")
    if n and missing / n >= 0.5:
        status_note = "Most records do not report a finding direction; the signal describes a minority."
    else:
        status_note = None
    return {"records": n, "reported": reported, "not_reported": missing, "invalid": invalid,
            "counts": {k: counts.get(k, 0) for k in ("positive", "negative", "null", "mixed")} |
                      {k: v for k, v in sorted(counts.items()) if k not in ("positive", "negative", "null", "mixed")},
            "non_positive_records": nonpos,
            "unclassified_categories": dict(sorted(unclassified.items())),
            "positive_share_of_reported": (pos / reported) if reported else None,
            "wilson_positive_share": ci, "threshold": positive_share_threshold,
            "status": status, "signals": signals, "note": status_note,
            "interpretation": "Screening signal only; not a test of publication bias. Retrieval and "
                              "extraction choices can also produce skew."}


# --------------------------------------------------------------------------- sensitivity
def _modal(counts: Mapping[str, int]) -> list[str]:
    if not counts:
        return []
    top = max(counts.values())
    return sorted(k for k, v in counts.items() if v == top)


def representation_sensitivity(records: list[dict[str, Any]], target_dimension: str, *,
                               leave_out_dimension: str = "provider", shift_tolerance: float = 0.10,
                               min_n_for_flags: int = 20, year_bin_width: int = 5, z: float = DEFAULT_Z,
                               reference_shares: Mapping[str, float] | None = None) -> dict[str, Any]:
    """Leave-one-group-out sensitivity of the ``target_dimension`` distribution.

    For ``leave_out_dimension == "provider"`` removing provider P drops only the
    records P alone returned (what if P had not been queried). For any other
    dimension, all records in that stratum (including ``not reported``) are dropped.
    """
    _validate_common(1, min_n_for_flags, z, year_bin_width)
    if not isinstance(target_dimension, str) or not isinstance(leave_out_dimension, str):
        raise TypeError("dimension names must be strings")
    if target_dimension == leave_out_dimension:
        raise ValueError("target_dimension and leave_out_dimension must differ")
    if isinstance(shift_tolerance, bool) or not isinstance(shift_tolerance, (int, float)) or not 0 < shift_tolerance < 1:
        raise ValueError("shift_tolerance must be in (0, 1)")
    ref = {target_dimension: reference_shares} if reference_shares else None
    target_cls = [classify_record(r, target_dimension, year_bin_width=year_bin_width) for r in records]
    group_cls = [classify_record(r, leave_out_dimension, year_bin_width=year_bin_width) for r in records]

    def summary(indices: list[int]) -> dict[str, Any]:
        subset = [records[i] for i in indices]
        audit = audit_representation(subset, [target_dimension], min_n_for_flags=min_n_for_flags, z=z,
                                     reference_shares=ref, year_bin_width=year_bin_width)["dimensions"][target_dimension]
        counts = Counter(target_cls[i]["key"] for i in indices if target_cls[i]["status"] == "reported")
        observed = sum(counts.values())
        shares = {k: v / observed for k, v in counts.items()} if observed else {}
        return {"records": len(indices), "observed": observed, "shares": shares, "modal": _modal(counts),
                "flags": sorted({(f["flag"], f["label"]) for f in audit["flags"]}),
                "hhi": audit["concentration"]["hhi"], "flag_status": audit["flag_status"]}

    all_idx = list(range(len(records)))
    base = summary(all_idx)
    labels: dict[str, str] = {}
    membership: dict[str, set[int]] = defaultdict(set)
    for i, c in enumerate(group_cls):
        if leave_out_dimension in _UNION_DIMENSIONS and c["status"] == "reported":
            for key, disp in c["values"].items():
                membership[key].add(i)
                labels[key] = min(labels.get(key, disp), disp)
        else:
            membership[c["key"]].add(i)
            labels[c["key"]] = min(labels.get(c["key"], c["display"]), c["display"])
    display_target: dict[str, str] = {}
    for c in target_cls:
        if c["status"] == "reported":
            display_target[c["key"]] = min(display_target.get(c["key"], c["display"]), c["display"])
    runs = []
    for key in sorted(membership, key=lambda k: labels[k]):
        if leave_out_dimension in _UNION_DIMENSIONS and key in labels and key != NOT_REPORTED and key != INVALID:
            dropped = {i for i in membership[key]
                       if group_cls[i]["status"] == "reported" and set(group_cls[i]["values"]) == {key}}
        else:
            dropped = membership[key]
        keep = [i for i in all_idx if i not in dropped]
        res = summary(keep)
        cats = set(base["shares"]) | set(res["shares"])
        shifts = {k: res["shares"].get(k, 0.0) - base["shares"].get(k, 0.0) for k in cats}
        max_shift = max((abs(v) for v in shifts.values()), default=0.0)
        modal_changed = res["modal"] != base["modal"]
        flags_changed = res["flags"] != base["flags"]
        runs.append({
            "left_out": labels[key], "records_removed": len(dropped), "records_remaining": res["records"],
            "observed_remaining": res["observed"],
            "share_shift": {display_target.get(k, k): v for k, v in sorted(shifts.items(), key=lambda x: display_target.get(x[0], x[0]))},
            "max_abs_share_shift": max_shift,
            "modal_category": [display_target.get(k, k) for k in res["modal"]],
            "modal_changed": modal_changed, "flags_changed": flags_changed,
            "flags_added": [list(f) for f in sorted(set(res["flags"]) - set(base["flags"]))],
            "flags_removed": [list(f) for f in sorted(set(base["flags"]) - set(res["flags"]))],
            "hhi": res["hhi"], "flag_status": res["flag_status"],
            "conclusion_shift": modal_changed or flags_changed or max_shift > shift_tolerance,
        })
    influential = None
    if runs:
        top = max(r["max_abs_share_shift"] for r in runs)
        influential = min(r["left_out"] for r in runs if r["max_abs_share_shift"] == top)
    return {
        "target_dimension": target_dimension, "leave_out_dimension": leave_out_dimension,
        "method": "leave_one_source_out" if leave_out_dimension in _UNION_DIMENSIONS else "leave_one_stratum_out",
        "baseline": {"records": base["records"], "observed": base["observed"],
                     "shares": {display_target.get(k, k): v for k, v in sorted(base["shares"].items(), key=lambda x: display_target.get(x[0], x[0]))},
                     "modal_category": [display_target.get(k, k) for k in base["modal"]],
                     "flags": [list(f) for f in base["flags"]], "hhi": base["hhi"]},
        "runs": runs, "shift_tolerance": shift_tolerance,
        "most_influential_group": influential,
        "robust": all(not r["conclusion_shift"] for r in runs),
        "interpretation": "Shows how descriptive conclusions move when one group is removed; it does not "
                          "identify which group is correct.",
    }


# --------------------------------------------------------------------------- reweighting gate
def request_reweighting(records: list[dict[str, Any]], dimension: str, *,
                        target_population: Mapping[str, float] | None = None,
                        method: str | None = None, year_bin_width: int = 5) -> dict[str, Any]:
    """Explicit-request-only post-stratification weights; refuses otherwise.

    Returns weights per category for the caller to review. Records are never
    modified and no audit output is reweighted by this function.
    """
    reasons: list[str] = []
    if target_population is None:
        reasons.append("target_population_not_supplied")
    if method is None:
        reasons.append("method_not_supplied")
    elif method not in APPROVED_REWEIGHTING_METHODS:
        reasons.append(f"method_not_approved:{method}")
    target: dict[str, tuple[str, float]] = {}
    if target_population is not None:
        try:
            target = _normalize_reference(dimension, target_population, year_bin_width)
        except ValueError as exc:
            reasons.append(f"target_population_invalid:{exc}")
        else:
            total = sum(s for _, s in target.values())
            if abs(total - 1.0) > 1e-6:
                reasons.append("target_population_shares_must_sum_to_1")
    refusal_text = ("Reweighting refused: automatic reweighting requires an explicitly supplied target "
                    "population and an approved method; reweighting toward an unstated or invented target "
                    "would hide skew rather than correct it.")
    if reasons:
        return {"status": "refused", "reasons": reasons, "explanation": refusal_text, "weights": None,
                "approved_methods": sorted(APPROVED_REWEIGHTING_METHODS)}
    classes = [classify_record(r, dimension, year_bin_width=year_bin_width) for r in records]
    counts = Counter(c["key"] for c in classes if c["status"] == "reported")
    observed = sum(counts.values())
    empty = sorted(target[k][0] for k, (_, s) in target.items() if s > 0 and counts.get(k, 0) == 0)
    uncovered = sorted(k for k in counts if k not in target)
    if observed == 0:
        reasons.append("no_records_report_this_dimension")
    if empty:
        reasons.append("target_categories_with_no_sample:" + ",".join(empty))
    if uncovered:
        reasons.append("sample_categories_not_in_target:" + ",".join(uncovered))
    if reasons:
        return {"status": "refused", "reasons": reasons, "explanation":
                "Post-stratification cannot weight empty or unmatched cells; collect data or revise the "
                "target rather than extrapolating.", "weights": None,
                "approved_methods": sorted(APPROVED_REWEIGHTING_METHODS)}
    weights = {target[k][0]: target[k][1] / (counts[k] / observed) for k in sorted(counts)}
    per_record = [target[k][1] / (counts[k] / observed) for k in counts for _ in range(counts[k])]
    s1, s2 = sum(per_record), sum(w * w for w in per_record)
    kish = (s1 * s1) / s2 if s2 else 0.0
    return {"status": "computed_on_explicit_request", "method": method, "dimension": dimension,
            "weights": weights, "observed_records": observed,
            "unweighted_not_reported_or_invalid": len(classes) - observed,
            "kish_effective_sample_size": kish, "design_effect": (observed / kish) if kish else None,
            "applied": False,
            "explanation": "Weights are returned for review only; records and audit outputs are unchanged. "
                           "Records without a reported category receive no weight."}


# --------------------------------------------------------------------------- composite
def build_representation_audit(records: list[dict[str, Any]], dimensions: list[str] | None = None, *,
                               sensitivity_targets: Iterable[str] = ("finding_direction",),
                               leave_out_dimensions: Iterable[str] = ("provider",),
                               **audit_kwargs: Any) -> dict[str, Any]:
    """Dimension audit + provider coverage + finding-direction signal + sensitivity runs."""
    audit = audit_representation(records, dimensions, **audit_kwargs)
    z = audit_kwargs.get("z", DEFAULT_Z)
    min_n = audit_kwargs.get("min_n_for_flags", 20)
    ybw = audit_kwargs.get("year_bin_width", 5)
    sensitivity = []
    for target in sensitivity_targets:
        for leave in leave_out_dimensions:
            if target != leave:
                sensitivity.append(representation_sensitivity(records, target, leave_out_dimension=leave,
                                                               min_n_for_flags=min_n, z=z, year_bin_width=ybw))
    audit["provider_coverage"] = provider_coverage(records, z=z, min_n_for_flags=min_n)
    audit["publication_bias_signal"] = finding_direction_signal(records, z=z, min_n_for_flags=min_n)
    audit["sensitivity"] = sensitivity
    audit["supplementary_basis"] = ("Provider coverage, publication-bias signal and sensitivity runs use the "
                                    "records as supplied (duplicates included) even when deduplicate=True.")
    return audit
