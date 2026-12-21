"""Scopus-style "Search within" for the New Research page.

Replaces the Research Facets field picker. A search is a list of rows, each one
``{"op": None | "AND" | "OR" | "AND NOT", "field": <field id>, "terms": <text>}``,
plus an optional publication-year range. Rows are evaluated left to right, as
Scopus does in its basic document search. Within a row every word must appear
in the chosen field (stop words are ignored) and a "quoted phrase" must appear
as written.

The same structure can be written as an advanced query, for example
``TITLE-ABS-KEY(blood pressure) AND NOT AUTH(smith) AND PUBYEAR > 2015``.

This is metadata filtering on what each provider returned. It is not a
relevance or evidence score: a record whose provider did not supply a field
cannot match a row on that field, and the summary says how many were dropped
for that reason.

Standard library only, so it is unit tested without Streamlit.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

OPERATORS = ("AND", "OR", "AND NOT")

# field id -> (label, record keys searched, Scopus advanced-search code).
# Only fields that this workspace's providers can populate are offered.
FIELDS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "all": ("All fields", (), "ALL"),
    "title_abs_key": ("Article title, Abstract, Keywords", ("title", "abstract", "summary", "keywords"), "TITLE-ABS-KEY"),
    "authors": ("Authors", ("authors", "people"), "AUTH"),
    "first_author": ("First author", ("authors",), "FIRSTAUTH"),
    "source_title": ("Source title", ("venue", "source_title", "journal"), "SRCTITLE"),
    "article_title": ("Article title", ("title",), "TITLE"),
    "abstract": ("Abstract", ("abstract", "summary"), "ABS"),
    "keywords": ("Keywords", ("keywords",), "KEY"),
    "affiliation": ("Affiliation", ("affiliation", "affiliations", "organization", "organizations"), "AFFIL"),
    "funding": ("Funding information", ("funding", "funding_sponsor", "funding_acronym", "funding_number"), "FUND-ALL"),
    "funding_sponsor": ("Funding sponsor", ("funding_sponsor", "funding"), "FUND-SPONSOR"),
    "funding_acronym": ("Funding acronym", ("funding_acronym", "funding"), "FUND-ACR"),
    "funding_number": ("Funding number", ("funding_number", "funding"), "FUND-NO"),
    "language": ("Language", ("language",), "LANGUAGE"),
    "issn": ("ISSN", ("issn", "identifiers"), "ISSN"),
    "doi": ("DOI", ("doi",), "DOI"),
    "references": ("References", ("references", "referenced_works"), "REF"),
    "pmid": ("PubMed ID", ("pmid", "identifiers"), "PMID"),
    "orcid": ("ORCID", ("orcid", "authors", "people"), "ORCID"),
    # Fields of the other source types, offered when that type is selected.
    "patent_title": ("Patent title", ("title",), "PAT-TITLE"),
    "inventor": ("Inventor", ("inventors", "inventor", "people"), "INVENTOR"),
    "assignee": ("Assignee / Organization", ("assignee", "assignees", "organizations"), "ASSIGNEE"),
    "patent_number": ("Patent / IP number", ("patent_number", "ip_number", "publication_number", "application_number"), "PAT-NO"),
    "classification": ("IPC / CPC classification", ("classifications", "cpc_codes", "ipc_codes"), "PAT-CLASS"),
    "dataset_title": ("Dataset title", ("title",), "DATA-TITLE"),
    "creator": ("Dataset creator", ("creator", "creators", "authors"), "CREATOR"),
    "data_license": ("Data licence", ("license", "licence", "license_status"), "DATA-LICENSE"),
    "trial_id": ("Clinical trial identifier", ("nct_id", "trial_id", "identifiers"), "TRIAL-ID"),
    "condition": ("Condition", ("condition", "conditions"), "CONDITION"),
    "intervention": ("Intervention", ("intervention", "interventions"), "INTERVENTION"),
    "outcome": ("Outcome", ("outcome", "outcomes"), "OUTCOME"),
}
ARTICLE_FIELDS = ("all", "title_abs_key", "authors", "first_author", "source_title", "article_title", "abstract",
                  "keywords", "affiliation", "funding", "funding_sponsor", "funding_acronym", "funding_number",
                  "language", "issn", "doi", "references", "pmid", "orcid")
SOURCE_TYPE_FIELDS = {
    "articles": ARTICLE_FIELDS,
    "patents": ("patent_title", "inventor", "assignee", "patent_number", "classification"),
    "datasets": ("dataset_title", "creator", "data_license"),
    "clinical": ("trial_id", "condition", "intervention", "outcome"),
}
DEFAULT_FIELD = "title_abs_key"
CODE_TO_FIELD = {code: fid for fid, (_, _, code) in FIELDS.items()}
STOP_WORDS = frozenset("a an and are as at be by for from in into is of on or the to with without what which "
                       "how does do why when whether between among about".split())


def field_options(source_types: Iterable[str]) -> list[str]:
    """Field ids for the selected source types, articles first, no duplicates."""
    out: list[str] = ["all"]
    for source_type in ["articles", *[s for s in source_types if s != "articles"]]:
        if source_type == "articles" and "articles" not in source_types and source_types:
            continue
        for fid in SOURCE_TYPE_FIELDS.get(source_type, ()):
            if fid not in out:
                out.append(fid)
    return out or list(ARTICLE_FIELDS)


def label(field_id: str) -> str:
    return FIELDS.get(field_id, (field_id,))[0]


# --------------------------------------------------------------------------- matching
def _flatten(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        out: list[str] = []
        for v in value.values():
            out += _flatten(v)
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for v in value:
            out += _flatten(v)
        return out
    return [str(value)]


def field_text(record: dict[str, Any], field_id: str) -> str | None:
    """The text a row on ``field_id`` searches, or None when the provider supplied none."""
    if field_id == "all":
        parts = [s for k, v in record.items() if not str(k).startswith("_") for s in _flatten(v)]
    elif field_id == "first_author":
        authors = record.get("authors")
        first = authors[0] if isinstance(authors, (list, tuple)) and authors else \
            (str(authors).split(";")[0].split(",")[0] if authors else None)
        parts = _flatten(first)
    else:
        keys = FIELDS.get(field_id, ("", (field_id,), ""))[1]
        parts = [s for k in keys for s in _flatten(record.get(k))]
    text = " ".join(parts).strip()
    return text.casefold() if text else None


def parse_terms(terms: str) -> tuple[list[str], list[str]]:
    """("quoted phrases", words). Words drop stop words and one-letter tokens."""
    terms = terms or ""
    phrases = [p.strip().casefold() for p in re.findall(r'"([^"]+)"', terms) if p.strip()]
    rest = re.sub(r'"[^"]*"', " ", terms)
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9.\-/]*", rest.casefold())
             if len(w) > 1 and w not in STOP_WORDS]
    return phrases, list(dict.fromkeys(words))


def _words_of(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9][a-z0-9.\-/]*", text))


def row_matches(record: dict[str, Any], row: dict[str, Any]) -> bool | None:
    """True / False, or None when the record has no data for the row's field."""
    phrases, words = parse_terms(str(row.get("terms") or ""))
    if not phrases and not words:
        return True
    text = field_text(record, str(row.get("field") or DEFAULT_FIELD))
    if text is None:
        return None
    vocab = _words_of(text)
    return all(p in text for p in phrases) and all(w in vocab or w in text for w in words)


def active_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i, row in enumerate(rows or []):
        if not str(row.get("terms") or "").strip():
            continue
        op = str(row.get("op") or "AND").upper()
        out.append({"op": None if not out else (op if op in OPERATORS else "AND"),
                    "field": row.get("field") if row.get("field") in FIELDS else DEFAULT_FIELD,
                    "terms": str(row["terms"]).strip()})
    return out


def record_year(record: dict[str, Any]) -> int | None:
    for key in ("year", "publication_year", "publication_date", "published"):
        m = re.search(r"\b(1[89]\d\d|20\d\d|21\d\d)\b", str(record.get(key) or ""))
        if m:
            return int(m.group(1))
    return None


def apply_search_within(records: list[dict[str, Any]], rows: Iterable[dict[str, Any]],
                        year_from: int | None = None, year_to: int | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Filter ``records`` by the rows (left to right) and the year range. Returns (kept, summary)."""
    rows = active_rows(rows)
    kept: list[dict[str, Any]] = []
    missing_field: dict[str, int] = {}
    missing_year = outside_years = 0
    for record in records:
        state: bool | None = None
        for row in rows:
            hit = row_matches(record, row)
            if hit is None:
                missing_field[row["field"]] = missing_field.get(row["field"], 0) + 1
                hit = False
            if row["op"] is None:
                state = hit
            elif row["op"] == "AND":
                state = bool(state) and hit
            elif row["op"] == "OR":
                state = bool(state) or hit
            else:  # AND NOT
                state = bool(state) and not hit
        if rows and not state:
            continue
        if year_from is not None or year_to is not None:
            year = record_year(record)
            if year is None:
                missing_year += 1
                continue
            if (year_from is not None and year < year_from) or (year_to is not None and year > year_to):
                outside_years += 1
                continue
        kept.append(dict(record))
    summary = {"rows": rows, "year_from": year_from, "year_to": year_to, "input": len(records), "kept": len(kept),
               "rows_without_field_data": {label(k): v for k, v in missing_field.items()},
               "dropped_missing_year": missing_year, "dropped_outside_years": outside_years,
               "query": to_advanced_query(rows, year_from, year_to),
               "basis": "metadata filter on provider records; not a relevance or evidence score"}
    return kept, summary


def provider_query(question: str, rows: Iterable[dict[str, Any]]) -> str:
    """Text sent to the providers: the research question, else the positive rows' terms."""
    question = (question or "").strip()
    if question:
        return question
    return " ".join(r["terms"] for r in active_rows(rows) if r["op"] != "AND NOT").strip()


# --------------------------------------------------------------------------- advanced query
def to_advanced_query(rows: Iterable[dict[str, Any]], year_from: int | None = None, year_to: int | None = None) -> str:
    parts = []
    for row in active_rows(rows):
        clause = f"{FIELDS[row['field']][2]}({row['terms']})"
        parts.append(clause if row["op"] is None else f"{row['op']} {clause}")
    text = " ".join(parts)
    years = []
    if year_from is not None:
        years.append(f"PUBYEAR > {year_from - 1}")
    if year_to is not None:
        years.append(f"PUBYEAR < {year_to + 1}")
    if years:
        text = " AND ".join([text] + years) if text else " AND ".join(years)
    return text


_CLAUSE = re.compile(r"\s*(AND NOT|AND|OR)?\s*([A-Z][A-Z\-]*)\s*(?:\(\s*((?:[^()\"]|\"[^\"]*\")*?)\s*\)|"
                     r"(>=|<=|>|<|=)\s*(\d{4}))", re.I)


def parse_advanced_query(text: str) -> dict[str, Any]:
    """``FIELD(terms) AND|OR|AND NOT FIELD(terms) ... [AND PUBYEAR > 2015]`` -> rows and years.

    Unknown field codes and unparsed text are reported in ``errors``; nothing is guessed.
    """
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    year_from = year_to = None
    pos, text = 0, (text or "").strip()
    while pos < len(text):
        m = _CLAUSE.match(text, pos)
        if not m or m.end() == pos:
            errors.append(f"could not read from: {text[pos:pos + 40]!r}")
            break
        op, code, terms, cmp_op, year = m.group(1), m.group(2).upper(), m.group(3), m.group(4), m.group(5)
        op = op.upper() if op else None
        if code == "PUBYEAR" and cmp_op:
            y = int(year)
            if cmp_op in (">", ">="):
                year_from = y + (1 if cmp_op == ">" else 0)
            elif cmp_op in ("<", "<="):
                year_to = y - (1 if cmp_op == "<" else 0)
            else:
                year_from = year_to = y
        elif terms is not None and code in CODE_TO_FIELD:
            rows.append({"op": op if rows else None, "field": CODE_TO_FIELD[code], "terms": terms})
        else:
            errors.append(f"unknown field code: {code}")
        pos = m.end()
    return {"rows": rows, "year_from": year_from, "year_to": year_to, "errors": errors}
