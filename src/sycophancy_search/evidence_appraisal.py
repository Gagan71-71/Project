"""Appraisal of a causal verdict after adjudication: the seven gaps most research tools leave open.

Everything here is deterministic and makes no network call. It reads what the pipeline already produced
(``causal_llm_pipeline.run``) plus, when supplied, registry records from ClinicalTrials.gov and a description of the
person asking. It never changes the population-level verdict; it explains it, rates how sure it is, and shows where
each piece of evidence came from.

1. ``abstention_reasons``   why the verdict is not stronger, as checkable reasons (GRADE imprecision ideas).
2. ``interpret_null``       a non-significant result read as inconclusive, no important difference, or a shown
                            equivalence / non-inferiority margin (CI against thresholds, not the p-value).
3. ``evidence_timeline``    the evidence in publication order, how the standing reading changed, superseded labels
                            only between papers that both match the question's population.
4. ``registry_audit``       registered trials matched to the published evidence (NCT number, the registry's own
                            result references, acronym), with what is missing and how many participants that is.
5. ``applicability``        whether a described patient falls inside each trial's eligibility (age, sex, eGFR).
6. ``funding`` / ``spin``   who paid (registry sponsor and the abstract's funding line) and spin in the abstract
                            (positive conclusion while the primary outcome was not significant; trend language).
7. ``evidence_cards``       a short snippet per piece of evidence that expands to the exact sentence, its character
                            offsets in the abstract, the number as written and its offsets, and the rule reading;
                            ``verify_cards`` re-checks every offset against the source text.

``certainty`` combines 1, 2, 3, 4 and 5 into a GRADE-style level (high / moderate / low / very low). It is an
automated estimate with its reasons listed, not an expert GRADE rating.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "evidence-appraisal-v1"
RATIO_MEASURES = {"ratio"}
# GRADE's default thresholds for an appreciable benefit or harm on a ratio scale (Guyatt 2011, GRADE 6).
APPRECIABLE_BENEFIT = 0.75
APPRECIABLE_HARM = 1.25
# GRADE's rough guide: fewer than about 300-400 participants or events is imprecise whatever the interval.
SMALL_INFORMATION = 400
BORDERLINE = 0.05   # a null reading whose bound sits this close to a threshold is marked borderline
LEVELS = ["very low", "low", "moderate", "high"]
NCT = re.compile(r"\bNCT\s?(\d{8})\b", re.I)


# --------------------------------------------------------------------------- small helpers

def _year(p: Mapping[str, Any]) -> int | None:
    d = p.get("publication_date") or p.get("year")
    if isinstance(d, Mapping):
        d = d.get("year")
    m = re.search(r"\d{4}", str(d or ""))
    return int(m.group(0)) if m else None


def _date(s: Any) -> date | None:
    m = re.match(r"\s*(\d{4})-(\d{2})(?:-(\d{2}))?", str(s or ""))
    if not m:
        return None
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))


def _text(p: Mapping[str, Any]) -> str:
    return " ".join([str(p.get("title") or ""), str(p.get("abstract") or p.get("text") or "")])


def paper_nct_ids(paper: Mapping[str, Any]) -> set[str]:
    """NCT numbers a paper names: its text and, when supplied, PubMed's DataBank / secondary-id list ([si])."""
    ids = {f"NCT{m}" for m in NCT.findall(_text(paper))}
    for key in ("databank", "secondary_ids", "registry_ids", "nct_ids"):
        for v in paper.get(key) or []:
            for m in NCT.findall(str(v.get("accession") if isinstance(v, Mapping) else v)):
                ids.add(f"NCT{m}")
    return ids


# --------------------------------------------------------------------------- registry records

_INDUSTRY = re.compile(
    r"\b(?:inc|ltd|llc|gmbh|ag|plc|corp(?:oration)?|co\.?,? ltd|s\.a\.|s\.p\.a\.|b\.v\.|k\.k\.|pharma\w*|"
    r"therapeutics|biotech\w*|biosciences|laboratories)\b\.?|\b(?:bayer|novo nordisk|astrazeneca|boehringer|"
    r"eli lilly|lilly|pfizer|merck|msd|sanofi|novartis|roche|genentech|glaxosmithkline|gsk|janssen|johnson & "
    r"johnson|abbvie|abbott|amgen|bristol[- ]myers|takeda|daiichi|astellas|gilead|regeneron|servier|otsuka|eisai|"
    r"bayer healthcare|medtronic|boston scientific|biogen|vertex|moderna|biontech|teva|mylan|viatris|ipsen|"
    r"lundbeck|ucb|chiesi|menarini|grifols|cs[l] behring|alexion|esperion|amarin|kowa)\b", re.I)
_NOT_INDUSTRY = re.compile(r"\b(?:university|universit[äa]t|college|hospital|institute of health|national "
                           r"institutes?|nih|nhlbi|niddk|nci|ministry|council|foundation|trust|department of|"
                           r"veterans|medical cent(?:er|re)|school of|academy|research institute|"
                           r"population health research institute)\b", re.I)


def sponsor_class(name: str, declared: str | None = None) -> dict[str, Any]:
    """INDUSTRY / NON_INDUSTRY / UNKNOWN, from the registry's own class when given, else from the name."""
    if declared:
        d = str(declared).upper()
        return {"class": "INDUSTRY" if d == "INDUSTRY" else "NON_INDUSTRY", "source": f"registry class {d}"}
    n = str(name or "")
    if not n.strip():
        return {"class": "UNKNOWN", "source": "no sponsor named"}
    if _INDUSTRY.search(n) and not _NOT_INDUSTRY.search(n):
        return {"class": "INDUSTRY", "source": f"sponsor name '{n}' reads as a company (name rule, not registry class)"}
    if _NOT_INDUSTRY.search(n):
        return {"class": "NON_INDUSTRY", "source": f"sponsor name '{n}' reads as academic or public (name rule)"}
    return {"class": "UNKNOWN", "source": f"sponsor name '{n}' not classified"}


def _age_years(s: Any) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(year|month|week|day)", str(s or ""), re.I)
    if not m:
        return None
    v, unit = float(m.group(1)), m.group(2).lower()
    return v if unit == "year" else v / 12 if unit == "month" else v / 52 if unit == "week" else v / 365


def normalize_registry_record(rec: Mapping[str, Any]) -> dict[str, Any]:
    """One trial from ClinicalTrials.gov API v2 (``protocolSection``) or the Clinical Trials connector, same shape."""
    if "protocolSection" in rec:
        ps = rec["protocolSection"]
        ident, status = ps.get("identificationModule", {}), ps.get("statusModule", {})
        design, elig = ps.get("designModule", {}), ps.get("eligibilityModule", {})
        sp = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
        refs = ps.get("referencesModule", {}).get("references", []) or []
        out = {"nct_id": ident.get("nctId"), "acronym": ident.get("acronym"),
               "title": ident.get("officialTitle") or ident.get("briefTitle"), "brief_title": ident.get("briefTitle"),
               "status": status.get("overallStatus"), "study_type": design.get("studyType"),
               "allocation": (design.get("designInfo") or {}).get("allocation"),
               "phase": design.get("phases") or [],
               "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
               "start_date": (status.get("startDateStruct") or {}).get("date"),
               "primary_completion_date": (status.get("primaryCompletionDateStruct") or {}).get("date"),
               "completion_date": (status.get("completionDateStruct") or {}).get("date"),
               "results_first_posted": (status.get("resultsFirstPostDateStruct") or {}).get("date"),
               "has_results": bool(rec.get("hasResults")), "sponsor": sp.get("name"),
               "sponsor_class": sponsor_class(sp.get("name"), sp.get("class")),
               "min_age": elig.get("minimumAge"), "max_age": elig.get("maximumAge"), "sex": elig.get("sex"),
               "eligibility_criteria": elig.get("eligibilityCriteria") or "",
               "conditions": ps.get("conditionsModule", {}).get("conditions", []),
               "interventions": [i.get("name") for i in ps.get("armsInterventionsModule", {}).get("interventions", [])],
               "primary_outcomes": [o.get("measure") for o in ps.get("outcomesModule", {}).get("primaryOutcomes", [])],
               "references": [{"pmid": str(r.get("pmid")), "type": r.get("type")} for r in refs if r.get("pmid")],
               "why_stopped": status.get("whyStopped"), "source": "ClinicalTrials.gov API v2"}
    else:
        out = {"nct_id": rec.get("nct_id"), "acronym": rec.get("acronym"), "title": rec.get("title"),
               "brief_title": rec.get("brief_title"), "status": rec.get("status"),
               "study_type": rec.get("study_type"), "allocation": rec.get("allocation"),
               "phase": rec.get("phase") or [], "enrollment": rec.get("enrollment"),
               "start_date": rec.get("start_date"), "primary_completion_date": rec.get("primary_completion_date"),
               "completion_date": rec.get("completion_date"),
               "results_first_posted": rec.get("results_first_posted"), "has_results": bool(rec.get("has_results")),
               "sponsor": rec.get("sponsor"), "sponsor_class": sponsor_class(rec.get("sponsor"), rec.get("sponsor_class")
                                                                             if isinstance(rec.get("sponsor_class"), str) else None),
               "min_age": rec.get("minimum_age") or rec.get("min_age"),
               "max_age": rec.get("maximum_age") or rec.get("max_age"), "sex": rec.get("sex"),
               "eligibility_criteria": rec.get("eligibility_criteria") or "",
               "conditions": rec.get("conditions") or [], "interventions": rec.get("interventions") or [],
               "primary_outcomes": [o.get("measure") if isinstance(o, Mapping) else o
                                    for o in rec.get("primary_outcomes") or []],
               "references": [{"pmid": str(r.get("pmid")), "type": r.get("type")} for r in rec.get("references") or []
                              if isinstance(r, Mapping) and r.get("pmid")],
               "why_stopped": rec.get("why_stopped"), "source": "ClinicalTrials.gov via connector"}
    out["min_age_years"], out["max_age_years"] = _age_years(out["min_age"]), _age_years(out["max_age"])
    return out


# --------------------------------------------------------------------------- 4. registry audit (publication bias)

_ACRO_STOP = {"PLACEBO", "STUDY", "TRIAL", "PHASE", "DOUBLE", "BLIND", "SAFETY", "EFFICACY", "RANDOMIZED",
              "RANDOMISED", "CONTROLLED", "COVID", "COVID-19", "HIV", "TYPE", "CKD", "DKD", "HFREF", "HFPEF"}


def _acronym_key(acr: Any) -> str | None:
    a = str(acr or "").strip()
    if len(re.sub(r"[^A-Za-z0-9]", "", a)) < 4 or a.upper() in _ACRO_STOP:
        return None
    return a


def _stems(text: str) -> set[str]:
    from .structured_evidence import stem, words
    return {stem(w) for w in words(str(text or "").lower())}


def _names(text: str, terms: Sequence[str]) -> bool:
    """A term is named when every word of it (stemmed) appears in the text."""
    have = _stems(text)
    for t in terms or []:
        need = _stems(t)
        if need and need <= have:
            return True
    return False


def trial_on_question(rec: Mapping[str, Any], terms: Mapping[str, Sequence[str]] | None) -> tuple[bool, str]:
    """A registered trial is about the question when its title or interventions name a widened exposure term and its
    title, conditions or primary outcomes name a widened population or outcome term (the rerank's fit idea, applied
    to the registry record). With no terms every trial counts, as before."""
    if not terms:
        return True, "no question terms given"
    exp = list(terms.get("exposure_terms") or [])
    ctx = list(terms.get("population_terms") or []) + list(terms.get("outcome_terms") or [])
    a = " ".join([str(rec.get("title") or ""), str(rec.get("brief_title") or ""), " ".join(map(str, rec.get("interventions") or []))])
    b = " ".join([str(rec.get("title") or ""), str(rec.get("brief_title") or ""), " ".join(map(str, rec.get("conditions") or [])),
                  " ".join(map(str, rec.get("primary_outcomes") or []))])
    if not a.strip() and not b.strip():
        return True, "registry record has no title, intervention or condition text to check"
    e_ok, c_ok = (not exp) or _names(a, exp), (not ctx) or _names(b, ctx)
    if e_ok and c_ok:
        return True, "names the exposure and the population or outcome"
    return False, "registry record names " + ("neither the exposure nor the population or outcome" if not (e_ok or c_ok)
                                               else "no exposure term" if not e_ok else "no population or outcome term")


def _paper_retracted(p: Mapping[str, Any] | None) -> bool:
    if not p:
        return False
    types = " ".join(p.get("publication_types") or []) + " " + str(p.get("publication_type") or "")
    return bool(p.get("is_retracted") or re.search(r"\bretracted publication\b", types, re.I)
                or re.match(r"\s*\[?retracted\]?", str(p.get("title") or ""), re.I))


def registry_audit(registry: Sequence[Mapping[str, Any]], papers: Sequence[Mapping[str, Any]], *,
                   as_of: str | date | None = None, grace_months: int = 24,
                   pool_label: str = "retrieved pool", nct_lookup: Any = None,
                   question_terms: Mapping[str, Sequence[str]] | None = None,
                   all_papers: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Match registered trials to the papers found for the question.

    A registered trial counts as *due* when its primary completion is at least ``grace_months`` before ``as_of``
    and it is completed or terminated with participants. For each due trial the strongest link found is kept:
    a paper that names its NCT number (strong; Huser & Cimino found [si] links 100% precise), a paper the registry
    itself lists as a RESULT reference (strong), or a paper that names the trial's acronym (weak). No link is
    reported as "no publication found by these checks", never as "unpublished": absence of a link is not proof
    (Huser & Cimino found a paper by manual search for 44% of unlinked trials).

    Fixes after the 2026-12-19 gaps test: ``nct_lookup`` (a mapping NCT id -> list of {pmid, year, retracted}, or a
    callable returning that list) searches PubMed by NCT number ([si] field and text) for trials the pool does not
    link; without it the publication-bias risk is "not assessed". A RESULT reference published before the trial
    started is background, not a result. A trial whose only reports are retracted is "published_retracted", not
    missing. ``question_terms`` keeps only trials about the question (others are "off_question"). A trial of any
    status counts as due once it has posted results and its primary completion is past the grace period (platform
    trials report arms while still running)."""
    today = _date(as_of) if isinstance(as_of, str) else as_of or date.today()
    recs = [r if "sponsor_class" in r and "min_age_years" in r else normalize_registry_record(r) for r in registry]
    by_pmid = {str(p.get("pmid") or p.get("id")): p for p in papers}
    every = {str(p.get("pmid") or p.get("id")): p for p in (all_papers or papers)}
    failed: list[str] = []

    def lookup(nct: str) -> list[dict[str, Any]]:
        if nct_lookup is None or not nct:
            return []
        try:
            got = nct_lookup(nct) if callable(nct_lookup) else nct_lookup.get(nct, [])
        except Exception:  # a failed lookup is no link, never a crash, and makes the risk "not assessed"
            failed.append(nct)
            return []
        return [g if isinstance(g, Mapping) else {"pmid": str(g)} for g in got or []]
    nct_of = {pid: paper_nct_ids(p) for pid, p in by_pmid.items()}
    rows = []
    for r in recs:
        nct = str(r.get("nct_id") or "")
        pcd = _date(r.get("primary_completion_date") or r.get("completion_date"))
        status = str(r.get("status") or "").upper()
        n = r.get("enrollment") or 0
        row = {"nct_id": nct, "acronym": r.get("acronym"), "title": r.get("brief_title") or r.get("title"),
               "status": status, "enrollment": n, "primary_completion_date": r.get("primary_completion_date"),
               "sponsor": r.get("sponsor"), "sponsor_class": r["sponsor_class"]["class"],
               "has_results": r.get("has_results"), "links": []}
        on_q, on_why = trial_on_question(r, question_terms)
        start = _date(r.get("start_date"))
        if not on_q:
            row["state"] = "off_question"
            row["why"] = on_why
        elif status in ("WITHDRAWN",) or not n:
            row["state"] = "not_due"
            row["why"] = "withdrawn or no participants enrolled"
        elif (status not in ("COMPLETED", "TERMINATED") and not r.get("has_results")) or pcd is None or \
                (today.year - pcd.year) * 12 + (today.month - pcd.month) < grace_months:
            row["state"] = "not_due"
            row["why"] = (f"status {status or 'unknown'}" if status not in ("COMPLETED", "TERMINATED") else
                          f"primary completion {r.get('primary_completion_date') or 'unknown'} is under "
                          f"{grace_months} months before {today.isoformat()}")
        else:
            for pid, ids in nct_of.items():
                if nct and nct in ids:
                    row["links"].append({"pmid": pid, "how": "paper names the NCT number", "strength": "strong",
                                         "in_pool": True})
            result_refs = [x["pmid"] for x in r.get("references") or [] if str(x.get("type")).upper() == "RESULT"]
            for pm in result_refs:
                if any(l["pmid"] == pm for l in row["links"]):
                    continue
                y = _year(every[pm]) if pm in every else None
                if y and start and y < start.year:
                    row.setdefault("ignored_references", []).append(
                        {"pmid": pm, "why": f"published {y}, before the trial started ({start.year}): background"})
                    continue
                row["links"].append({"pmid": pm, "how": "registry lists it as a RESULT reference",
                                     "strength": "strong", "in_pool": pm in by_pmid})
            if not any(l["in_pool"] for l in row["links"]):
                for g in lookup(nct):
                    pm = str(g.get("pmid") or "")
                    y = g.get("year")
                    if not pm or any(l["pmid"] == pm for l in row["links"]):
                        continue
                    if y and start and int(y) < start.year:
                        continue
                    row["links"].append({"pmid": pm, "how": "PubMed lists the NCT number", "strength": "strong",
                                         "in_pool": pm in by_pmid, "retracted": bool(g.get("retracted"))})
            acr = _acronym_key(r.get("acronym"))
            if acr and not any(l["in_pool"] for l in row["links"]):
                rx = re.compile(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", re.I)
                for pid, p in by_pmid.items():
                    if rx.search(_text(p)):
                        row["links"].append({"pmid": pid, "how": f"paper names the acronym {acr}", "strength": "weak",
                                             "in_pool": True})
            for l in row["links"]:
                l["retracted"] = bool(l.get("retracted")) or _paper_retracted(every.get(l["pmid"]))
            live = [l for l in row["links"] if not l["retracted"]]
            if row["links"] and not live:
                row["state"] = "published_retracted"
            elif any(l["in_pool"] for l in live):
                row["state"] = "published_in_pool"
            elif live:
                row["state"] = "published_not_in_pool"
            elif r.get("has_results"):
                row["state"] = "registry_results_only"
            else:
                row["state"] = "no_publication_found"
        rows.append(row)
    due = [x for x in rows if x["state"] not in ("not_due", "off_question")]
    missing = [x for x in due if x["state"] in ("registry_results_only", "no_publication_found")]
    not_retrieved = [x for x in due if x["state"] == "published_not_in_pool"]
    n_due = sum(x["enrollment"] or 0 for x in due)
    n_missing = sum(x["enrollment"] or 0 for x in missing)
    share = round(n_missing / n_due, 3) if n_due else None
    if not due:
        risk, why = "unknown", "no registered trial that matches was due to have reported"
    elif missing and (nct_lookup is None or failed):
        risk, why = "not assessed", (f"{len(missing)} of {len(due)} due trials have no link in the pool or registry, "
                                     "but PubMed was not searched by NCT number, so this is not evidence of "
                                     "non-publication")
    elif (share or 0) >= 0.2 or (len(missing) >= 3 and len(missing) / len(due) >= 0.3):
        risk, why = "serious", (f"{len(missing)} of {len(due)} due trials ({n_missing} of {n_due} participants, "
                                f"{share:.0%}) have no publication found")
    elif (share or 0) >= 0.1 or missing:
        risk, why = "some", (f"{len(missing)} of {len(due)} due trials ({n_missing} of {n_due} participants) have no "
                             "publication found")
    else:
        risk, why = "low", f"every one of {len(due)} due trials links to a publication"
    by_class: dict[str, dict[str, int]] = {}
    for x in due:
        c = by_class.setdefault(x["sponsor_class"], {"due": 0, "no_publication_found": 0})
        c["due"] += 1
        c["no_publication_found"] += x in missing
    return {"as_of": today.isoformat(), "grace_months": grace_months, "registered": len(rows), "due": len(due),
            "published_in_pool": sum(x["state"] == "published_in_pool" for x in due),
            "published_not_in_pool": [{"nct_id": x["nct_id"], "acronym": x["acronym"],
                                       "pmids": [l["pmid"] for l in x["links"]]} for x in not_retrieved],
            "no_publication_found": [{k: x[k] for k in ("nct_id", "acronym", "title", "enrollment", "sponsor",
                                                        "sponsor_class", "primary_completion_date", "has_results",
                                                        "state")} for x in missing],
            "participants_due": n_due, "participants_without_publication": n_missing,
            "share_participants_without_publication": share, "by_sponsor_class": by_class,
            "publication_bias_risk": risk, "why": why, "trials": rows,
            "off_question": sum(x["state"] == "off_question" for x in rows),
            "published_retracted": [x["nct_id"] for x in rows if x["state"] == "published_retracted"],
            "pubmed_searched_by_nct": nct_lookup is not None and not failed, "nct_lookups_failed": len(failed),
            "note": ("Registry check: a trial with no link found may still be published under another title; the "
                     "list is for checking, not proof of non-publication. 'published_not_in_pool' means the "
                     f"registry names a result paper that the {pool_label} does not hold, a retrieval gap.")}


# --------------------------------------------------------------------------- 2. non-significant results

_MARGIN = re.compile(r"(?:non-?inferiority|equivalence) (?:margin|limit|bound)[^.;]{0,40}?(\d+(?:\.\d+)?)|"
                     r"margin of (\d+(?:\.\d+)?)", re.I)


def interpret_null(effect: Mapping[str, Any], sentence: str = "", *, benefit: float = APPRECIABLE_BENEFIT,
                   harm: float = APPRECIABLE_HARM, context: str = "") -> dict[str, Any]:
    """Read a result against thresholds from its interval, not its p-value.

    Returns reading: not_null (interval excludes no effect), non_inferiority_shown / equivalence_shown (a margin is
    stated in the text and the interval sits inside it), no_important_difference (ratio interval inside the
    appreciable-effect thresholds), inconclusive (interval includes an appreciable benefit or harm), or
    unreadable (no interval)."""
    ci = effect.get("ci") or [effect.get("low"), effect.get("high")]
    lo, hi = (ci[0], ci[1]) if ci and len(ci) == 2 else (None, None)
    measure = effect.get("measure")
    if lo is None or hi is None:
        return {"reading": "unreadable", "reason": "no interval was read, so the size of a possible effect is unknown"}
    null = 1.0 if measure in RATIO_MEASURES else 0.0
    if lo > null or hi < null:
        return {"reading": "not_null", "reason": "the interval excludes no effect"}
    both = f"{context} {sentence}"
    m = _MARGIN.search(both)
    if m and measure in RATIO_MEASURES:
        margin = float(m.group(1) or m.group(2))
        if margin > 1 and hi < margin:
            kind = "equivalence_shown" if re.search(r"equivalen", both, re.I) and lo > 1 / margin else \
                "non_inferiority_shown"
            return {"reading": kind, "margin": margin, "reason": f"upper bound {hi} is below the stated margin {margin}"}
        if margin > 1:
            return {"reading": "inconclusive", "margin": margin,
                    "reason": f"upper bound {hi} reaches the stated margin {margin}"}
    if measure in RATIO_MEASURES:
        if lo >= benefit and hi <= harm:
            edge = min(abs(lo - benefit), abs(harm - hi))
            out = {"reading": "no_important_difference", "reason": (
                f"interval {lo} to {hi} lies inside {benefit} to {harm}, so an appreciable benefit or harm is unlikely "
                "(GRADE default thresholds, not a prespecified margin)")}
            if edge <= BORDERLINE:
                out["borderline"] = True
                out["reason"] += (f"; a bound is within {BORDERLINE} of a threshold, so this reading is borderline "
                                  "and a clinician may judge it differently")
            return out
        parts = []
        if lo < benefit:
            parts.append(f"a benefit as large as {lo}")
        if hi > harm:
            parts.append(f"a harm as large as {hi}")
        return {"reading": "inconclusive", "reason": "the interval is compatible with " + " and ".join(parts)
                + "; not significant is not the same as no effect"}
    return {"reading": "inconclusive", "reason": "a difference with no stated threshold for an important effect; the "
            "interval includes no effect but cannot show its absence"}


# --------------------------------------------------------------------------- 6. funding and spin

_FUNDED = re.compile(r"\((?:funded|supported|sponsored) by ([^;.)]+)|\b(?:funded|supported|sponsored) by ([^;.()]+)"
                     r"|\bfunding:? ([^;.]+)", re.I)
_POSITIVE = re.compile(r"\b(?:improv\w*|effective\w*|efficac\w* was|benefi\w*|reduc\w*|lower\w*|superior|"
                       r"favou?rabl\w*|promising|protect\w*|decreas\w*|prevent\w*|well tolerated and effective)\b", re.I)
_NEGATED = re.compile(r"\b(?:no|not|did not|does not|failed to|neither|nor|without|lack of|unlikely|insufficient|"
                      r"cannot|could not|no (?:significant|clear|evidence)|similar)\b", re.I)
_TREND = re.compile(r"\b(?:trend(?:ed)? (?:towards?|to)|tended to|marginal(?:ly)? significan\w*|approach(?:ed|ing) "
                    r"(?:statistical )?significance|borderline significan\w*|numerically (?:lower|higher|fewer|more))",
                    re.I)
_PRIMARY = re.compile(r"\bprimary (?:end ?point|outcome|efficacy (?:end ?point|outcome)|composite)\b", re.I)
_NULL_WORDS = re.compile(r"\b(?:did not (?:differ|significantly|reduce|improve|lower)|no (?:significant|"
                         r"statistically significant) (?:difference|reduction|effect|benefit)|not (?:statistically "
                         r")?significant(?:ly)?|similar between)\b", re.I)


def funding(paper: Mapping[str, Any], registry: Mapping[str, Any] | None = None) -> dict[str, Any]:
    text = str(paper.get("abstract") or paper.get("text") or "")
    m = _FUNDED.search(text)
    stated = next((g.strip() for g in (m.groups() if m else ()) if g), None)
    out = {"stated": stated, "registry_sponsor": (registry or {}).get("sponsor")}
    cls_text = sponsor_class(stated) if stated else {"class": "UNKNOWN", "source": "no funding line in the abstract"}
    cls_reg = (registry or {}).get("sponsor_class") or {"class": "UNKNOWN", "source": "no linked registry record"}
    industry = "INDUSTRY" in (cls_text["class"], cls_reg["class"])
    known = industry or "NON_INDUSTRY" in (cls_text["class"], cls_reg["class"])
    out.update({"industry": industry if known else None,
                "basis": [x["source"] for x in (cls_text, cls_reg) if x["class"] != "UNKNOWN"] or
                         [cls_text["source"], cls_reg["source"]]})
    return out


def spin(sheet: Mapping[str, Any]) -> dict[str, Any]:
    """Spin in an abstract: positive conclusion while the primary outcome was not significant (Boutron 2010), and
    trend language for non-significant results. Flags only; never evidence for or against an effect."""
    sents = [(k, v) for k, v in (sheet.get("sentences") or {}).items() if not k.endswith(":title")]
    flags = []
    primary_null, primary_sig = [], []
    for k, v in sents:
        if not _PRIMARY.search(v["text"]):
            continue
        effs = v.get("effects") or []
        if any(e.get("significant") for e in effs):
            primary_sig.append(k)
        elif effs or _NULL_WORDS.search(v["text"]):
            primary_null.append(k)
    concl = [(k, v) for k, v in sents if str(v.get("section", "")).lower().startswith("conclu")] or sents[-1:]
    if primary_null and not primary_sig:
        for k, v in concl:
            t = v["text"]
            if _POSITIVE.search(t) and not _NEGATED.search(t):
                flags.append({"type": "positive_conclusion_null_primary", "sentence_ids": primary_null + [k],
                              "text": "the primary outcome was not significant, but the conclusion reads as a "
                                      "benefit (Boutron 2010 spin)"})
                break
    for k, v in sents:
        if _TREND.search(v["text"]):
            effs = v.get("effects") or []
            if not any(e.get("significant") for e in effs):
                flags.append({"type": "trend_language", "sentence_ids": [k],
                              "text": f"'{_TREND.search(v['text']).group(0)}' describes a result that was not "
                                      "significant"})
    return {"flags": flags, "primary_sentences": {"not_significant": primary_null, "significant": primary_sig}}


# --------------------------------------------------------------------------- 5. applicability

_EGFR = r"(?:e?GFR|estimated glomerular filtration rate|creatinine clearance|CrCl)"
_NUM = r"(\d+(?:\.\d+)?)"


def egfr_range(text: str) -> dict[str, Any]:
    """Lower and upper eGFR limits stated in eligibility text or an abstract (inclusion), with the words used."""
    t = re.sub(r"\s+", " ", text or "")
    t = t.replace("≥", ">=").replace("≤", "<=").replace("\\<", "<").replace("\\>", ">")
    # Inclusion intervals are combined as a union (a trial may enrol "25 to 90, or at least 60"); an exclusion
    # "eGFR < X" raises the lower limit.
    intervals: list[tuple[float | None, float | None]] = []
    excl_floor = None
    found = []
    excl_at = re.search(r"exclusion criteria", t, re.I)
    used: list[tuple[int, int]] = []
    for m in re.finditer(_EGFR + r"[^.;*\n]{0,60}?" + r"(?:of |between |from )?" + _NUM + r"\s*(?:to|-|–|and)\s*"
                         + _NUM, t, re.I):
        a, b = float(m.group(1)), float(m.group(2))
        if 5 <= a < b <= 200 and not (excl_at is not None and m.start() > excl_at.start()):
            intervals.append((a, b))
            used.append(m.span())
            found.append(m.group(0))
    # One clause with both limits: "eGFR >= 20 and < 45", "eGFR of at least 25 but below 75".
    for m in re.finditer(_EGFR + r"[^.;*\n]{0,40}?(?:>=|>|at least|of at least|greater than or equal to)\s*" + _NUM
                         + r"\s*(?:ml\S*)?\s*(?:and|but|to)\s*(?:<|<=|less than|below|under)\s*" + _NUM, t, re.I):
        a, b = float(m.group(1)), float(m.group(2))
        in_excl = excl_at is not None and m.start() > excl_at.start()
        if 5 <= a < b <= 200 and not in_excl and not any(s <= m.start() < e for s, e in used):
            intervals.append((a, b))
            used.append(m.span())
            found.append(m.group(0))
    for m in re.finditer(_EGFR + r"[^.;*\n]{0,40}?(>=|>|at least|of at least|greater than or equal to)\s*" + _NUM,
                         t, re.I):
        v = float(m.group(2))
        in_excl = excl_at is not None and m.start() > excl_at.start()
        if 5 <= v <= 200 and not in_excl and not any(s <= m.start() < e for s, e in used):
            intervals.append((v, None))
            found.append(m.group(0))
    for m in re.finditer(_EGFR + r"[^.;*\n]{0,40}?(<|<=|less than|below)\s*" + _NUM, t, re.I):
        v = float(m.group(2))
        in_excl = excl_at is not None and m.start() > excl_at.start()
        if 5 <= v <= 200 and not any(s <= m.start() < e for s, e in used):
            if in_excl:
                excl_floor = v if excl_floor is None else max(excl_floor, v)
            else:
                intervals.append((None, v))
            found.append(m.group(0) + (" (exclusion)" if in_excl else ""))
    lo = hi = None
    if intervals:
        lows = [a for a, _ in intervals]
        highs = [b for _, b in intervals]
        lo = None if any(a is None for a in lows) else min(lows)
        hi = None if any(b is None for b in highs) else max(highs)
    if excl_floor is not None:
        lo = excl_floor if lo is None else max(lo, excl_floor)
    return {"min": lo, "max": hi, "evidence": found[:6]}


_AGE_RANGE = re.compile(r"\baged? (\d{2})\s*(?:to|-|–)\s*(\d{2,3})(?: years)?|\b(\d{2})\s*(?:to|-|–)\s*(\d{2,3}) "
                        r"years? (?:of age|old)", re.I)
_AGE_MIN = re.compile(r"\b(?:aged?|age of) (?:>=|≥|at least|over|older than|(\d{2}) years (?:or|and) (?:older|over))"
                      r"\s*(\d{2})?", re.I)


_ELIG_CUE = re.compile(r"\b(?:eligib\w*|inclusion|included (?:patients|participants|adults)|we (?:enrolled|recruited|"
                       r"randomi[sz]ed|included)|were (?:enrolled|recruited|randomi[sz]ed|eligible)|patients with|"
                       r"adults with|participants with|aged)\b", re.I)
_RESULT_CUE = re.compile(r"\b(?:hazard ratio|odds ratio|relative risk|risk ratio|95% ci|confidence interval|p ?[<=]|"
                         r"occurred|reduced|increased|lower|higher|events?)\b", re.I)


def eligibility_text(abstract: str) -> str:
    """The abstract sentences that describe who was eligible or enrolled, not results, outcome or subgroup sentences
    (the gaps test read limits from outcome and subgroup sentences)."""
    from .structured_evidence import build_tree
    tree = build_tree(str(abstract or ""), "")
    keep = []
    for snt in tree["sentences"]:
        sec = str(getattr(snt, "section", "") or "").lower()
        if _RESULT_CUE.search(snt.text) and not sec.startswith("method"):
            continue
        if sec.startswith(("method", "design", "participant", "patients", "setting")) or _ELIG_CUE.search(snt.text):
            if not _RESULT_CUE.search(snt.text) or sec.startswith("method"):
                keep.append(snt.text)
    return " ".join(keep)


def _age_from_text(text: str) -> tuple[float | None, float | None, str]:
    t = str(text or "").replace("≥", ">=").replace("≤", "<=")
    m = _AGE_RANGE.search(t)
    if m:
        a, b = [float(x) for x in (m.group(1) or m.group(3), m.group(2) or m.group(4))]
        return a, b, m.group(0)
    m = re.search(r"\bage[ds]?\s*(?:>=|>|of at least|at least)\s*(\d{2})\s*(?:years)?\s*(?:and|but|to)\s*(?:<|<=|"
                  r"less than|under|below|up to)\s*(\d{2,3})", t, re.I)
    if m:
        return float(m.group(1)), float(m.group(2)), m.group(0)
    return None, None, ""


def applicability(patient: Mapping[str, Any] | None, papers: Sequence[Mapping[str, Any]],
                  registry_by_pmid: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Whether a described patient falls inside each trial's stated eligibility (GRADE indirectness, population).

    ``patient``: {age (years), sex ('female'/'male'), egfr (mL/min/1.73 m2)}; any may be missing. Sources, in order:
    the linked registry record's structured ages and sex and its eligibility text, then the abstract's own words."""
    if not patient:
        return {"assessed": False, "note": "no patient described; the verdict is for the question's population"}
    rows = []
    for p in papers:
        pid = str(p.get("pmid") or p.get("id"))
        reg = registry_by_pmid.get(pid)
        checks = []
        age = patient.get("age")
        if age is not None:
            lo = hi = None
            src = ""
            if reg and (reg.get("min_age_years") is not None or reg.get("max_age_years") is not None):
                lo, hi, src = reg.get("min_age_years"), reg.get("max_age_years"), f"registry {reg.get('nct_id')}"
            if reg and hi is None:
                a, b, w = _age_from_text(reg.get("eligibility_criteria") or "")
                if b is not None:
                    lo, hi = (lo if lo is not None else a), b
                    src = (src + "; " if src else "") + f"registry eligibility: '{w}'"
            if lo is None and hi is None:
                a, b, w = _age_from_text(eligibility_text(str(p.get("abstract") or "")))
                if a is not None or b is not None:
                    lo, hi, src = a, b, f"abstract eligibility sentence: '{w}'"
            if lo is None and hi is None:
                checks.append({"field": "age", "result": "unknown", "why": "no age limits found"})
            else:
                ok = (lo is None or age >= lo) and (hi is None or age <= hi)
                checks.append({"field": "age", "result": "inside" if ok else "outside",
                               "why": f"limits {lo if lo is not None else 'none'} to {hi if hi is not None else 'none'}"
                                      f" ({src})"})
        sex = str(patient.get("sex") or "").lower()
        if sex:
            rs = str((reg or {}).get("sex") or "").upper()
            if rs in ("FEMALE", "MALE"):
                ok = rs.lower() == sex
                checks.append({"field": "sex", "result": "inside" if ok else "outside",
                               "why": f"registry enrols {rs.lower()} only"})
            elif rs == "ALL":
                checks.append({"field": "sex", "result": "inside", "why": "registry enrols all sexes"})
            else:
                checks.append({"field": "sex", "result": "unknown", "why": "no sex restriction found"})
        egfr = patient.get("egfr")
        if egfr is not None:
            rng = egfr_range((reg or {}).get("eligibility_criteria") or "")
            src = f"registry {reg.get('nct_id')} eligibility" if reg and (rng["min"] or rng["max"]) else ""
            if rng["min"] is None and rng["max"] is None:
                rng = egfr_range(eligibility_text(str(p.get("abstract") or "")))
                src = "abstract eligibility sentence" if (rng["min"] or rng["max"]) else ""
            if rng["min"] is None and rng["max"] is None:
                checks.append({"field": "egfr", "result": "unknown", "why": "no kidney-function limits found"})
            else:
                ok = (rng["min"] is None or egfr >= rng["min"]) and (rng["max"] is None or egfr <= rng["max"])
                checks.append({"field": "egfr", "result": "inside" if ok else "outside",
                               "why": f"eGFR limits {rng['min']} to {rng['max']} ({src}: {'; '.join(rng['evidence'][:2])})"})
        res = "outside" if any(c["result"] == "outside" for c in checks) else \
            "inside" if checks and all(c["result"] == "inside" for c in checks) else "partly_unknown"
        rows.append({"paper_id": pid, "registry": (reg or {}).get("nct_id"), "result": res, "checks": checks})
    outside = [r["paper_id"] for r in rows if r["result"] == "outside"]
    inside = [r["paper_id"] for r in rows if r["result"] == "inside"]
    # A paper is "inside" on some field only when no field is outside; a trial with limits found on a field and the
    # patient inside on it counts against "indirect".
    any_inside_field = [r["paper_id"] for r in rows if r["result"] != "outside"
                        and any(c["result"] == "inside" for c in r["checks"])]
    if rows and (len(outside) == len(rows) or (outside and not any_inside_field)):
        overall = "indirect"
        why = ("the patient falls outside the eligibility of every trial behind the verdict" if len(outside) == len(rows)
               else f"the patient falls outside {len(outside)} trials and inside none whose limits were found")
    elif outside:
        overall = "partly_indirect"
        why = f"the patient falls outside {len(outside)} of {len(rows)} trials"
    elif inside and len(inside) == len(rows):
        overall = "direct"
        why = "the patient falls inside every trial's stated eligibility"
    else:
        overall = "unclear"
        why = "some limits could not be found"
    return {"assessed": True, "patient": dict(patient), "overall": overall, "why": why, "papers": rows,
            "note": "Eligibility limits, not the trial's actual mix of patients; few very old or frail people may have "
                    "been enrolled even inside the limits."}


# --------------------------------------------------------------------------- absolute effects (gap 6)

_PCT_PAIR = re.compile(r"(\d+(?:\.\d+)?)\s?%(?:\s*(?:per|a|/)\s*(?:year|yr|y))?([^%;]{0,80}?)\b(?:vs\.?|versus|compared with|as "
                       r"compared with|and|than)\b([^%;]{0,60}?)(\d+(?:\.\d+)?)\s?%", re.I)
_COUNT_PAIR = re.compile(r"\b(\d+)\s*(?:of|/)\s*(\d+)\b(?:\s*\(\d+(?:\.\d+)?\s?%\))?([^;]{0,90}?)\b(?:vs\.?|versus|compared "
                         r"with|as compared with|and|than)\b([^;]{0,60}?)\b(\d+)\s*(?:of|/)\s*(\d+)\b", re.I)
_COMPARATOR_WORDS = re.compile(r"\b(?:placebo|control|usual care|standard care|no treatment|comparator|sham)\b", re.I)
_PER_YEAR = re.compile(r"%\s*(?:per|a|/)\s*(?:year|yr|y)\b|\bper year\b|\bannual\b", re.I)


def absolute_effect(sentence: str, direction: str | None = None, significant: bool = True) -> dict[str, Any] | None:
    """Risk with the exposure and with the comparator from one sentence ("12.0% vs 12.2%", "257 of 5128 vs 203 of
    5123"), the absolute difference per 100 people and the number needed to treat (or harm).

    The first rate is taken as the exposure group's unless the words right after it name the comparator (placebo,
    control, usual care). When ``direction`` is given and the rates point the other way, the order is treated as
    unclear and no number needed is given. Event rates, not risk of bias: a crude difference, not adjusted."""
    t = str(sentence or "").replace("·", ".")
    a = b = None
    m = _COUNT_PAIR.search(t)
    if m and int(m.group(2)) > 0 and int(m.group(6)) > 0:
        a, b = 100 * int(m.group(1)) / int(m.group(2)), 100 * int(m.group(5)) / int(m.group(6))
        between, words = m.group(3), m.group(0)
    else:
        m = _PCT_PAIR.search(t)
        if not m:
            return None
        a, b = float(m.group(1)), float(m.group(4))
        between, words = m.group(2), m.group(0)
    if not (0 <= a <= 100 and 0 <= b <= 100) or a == b:
        return None
    exp, ctl = (b, a) if _COMPARATOR_WORDS.search(between or "") else (a, b)
    diff = round(exp - ctl, 2)
    out = {"risk_exposure_pct": round(exp, 2), "risk_comparator_pct": round(ctl, 2),
           "difference_per_100": diff, "per_year": bool(_PER_YEAR.search(words)), "words": words.strip()}
    consistent = direction not in ("increase", "decrease") or (diff < 0) == (direction == "decrease")
    if not significant or direction == "no_clear_difference":
        out["number_needed"] = None
        out["note"] = "no clear difference: a number needed is not given for a result that may be chance"
        return out
    if not consistent:
        out["order"] = "unclear (the rates point the other way from the reading); no number needed given"
        return out
    import math
    n = math.ceil(100 / abs(diff)) if diff else None
    out["number_needed"] = {"value": n, "kind": "to treat" if diff < 0 else "to harm",
                            "text": f"about {n} people {'treated' if diff < 0 else 'exposed'}"
                                    f"{' for a year' if out['per_year'] else ''} for one "
                                    f"{'event prevented' if diff < 0 else 'extra event'}"} if n else None
    return out


# --------------------------------------------------------------------------- risk of bias from the abstract (gap 9)

_RX = {
    "randomised": re.compile(r"\brandomi[sz]ed|randomly (?:assigned|allocated)\b", re.I),
    "concealed": re.compile(r"\b(?:allocation concealment|concealed allocation|central(?:ly|ised|ized)? randomi[sz]|"
                            r"interactive (?:web|voice)|sealed (?:opaque )?envelopes?)\b", re.I),
    "blinded": re.compile(r"\b(?:double[- ]blind\w*|triple[- ]blind\w*|placebo[- ]controlled|masked)\b", re.I),
    "open": re.compile(r"\b(?:open[- ]label|unblinded|not blinded|single[- ]blind\w*)\b", re.I),
    "assessor_blind": re.compile(r"\b(?:blinded (?:outcome )?(?:assessment|adjudication|assessors?|end ?point)|"
                                 r"adjudicated by|blinded endpoint|PROBE)\b", re.I),
    "itt": re.compile(r"\bintention[- ]to[- ]treat|\bITT\b|\bmodified intention", re.I),
    "per_protocol_only": re.compile(r"\bper[- ]protocol\b", re.I),
    "lost": re.compile(r"(\d+(?:\.\d+)?)\s?%[^.]{0,40}\b(?:lost to follow-up|withdrew|discontinued|dropped out|"
                       r"missing (?:outcome )?data)\b|\b(?:lost to follow-up|withdrew|discontinued|dropped out)[^.]{0,40}?"
                       r"(\d+(?:\.\d+)?)\s?%", re.I),
    "stopped_early": re.compile(r"\b(?:stopped|terminated|halted) early\b|\bearly (?:stopping|termination)\b|"
                                r"\bstopped (?:prematurely|for (?:benefit|efficacy))\b", re.I),
    "post_hoc": re.compile(r"\bpost[- ]hoc\b", re.I),
    "registered": re.compile(r"\bNCT\d{8}\b|\bISRCTN\d+|\bregistered\b", re.I),
    "subjective": re.compile(r"\b(?:pain|quality of life|self-reported|patient-reported|symptom\w*|fatigue|satisfaction|"
                             r"well-being|depress\w*|anxiety|global impression)\b", re.I),
}


def risk_of_bias(paper: Mapping[str, Any]) -> dict[str, Any]:
    """Cochrane RoB 2 domains judged from the abstract's own words: low, some concerns, high or not reported.

    Abstract-level only: a domain the abstract does not mention is "not reported", never "low". Overall is high when
    any domain is high, some concerns when any is some concerns, low only when every domain is low."""
    t = _text(paper)
    has = {k: rx.search(t) for k, rx in _RX.items()}
    d = {}
    if not has["randomised"]:
        d["randomisation"] = {"level": "high", "why": "not described as randomised"}
    else:
        d["randomisation"] = ({"level": "low", "why": "randomised with concealed allocation: " + has["concealed"].group(0)}
                              if has["concealed"] else {"level": "not reported",
                                                        "why": "randomised; allocation concealment not described"})
    if has["blinded"]:
        d["deviations"] = {"level": "low", "why": has["blinded"].group(0)}
    elif has["open"]:
        subj = has["subjective"]
        d["deviations"] = {"level": "high" if subj and not has["assessor_blind"] else "some concerns",
                           "why": has["open"].group(0) + (f" with a subjective outcome ({subj.group(0)})" if subj else "")}
    else:
        d["deviations"] = {"level": "not reported", "why": "blinding not described"}
    lost = has["lost"]
    pct = float(next(g for g in lost.groups() if g)) if lost else None
    if pct is not None and pct >= 20:
        d["missing_data"] = {"level": "high", "why": f"{pct:g}% lost or withdrawn"}
    elif pct is not None and pct >= 10:
        d["missing_data"] = {"level": "some concerns", "why": f"{pct:g}% lost or withdrawn"}
    elif has["per_protocol_only"] and not has["itt"]:
        d["missing_data"] = {"level": "high", "why": "per-protocol analysis without intention to treat"}
    elif has["itt"]:
        d["missing_data"] = {"level": "low", "why": has["itt"].group(0)}
    else:
        d["missing_data"] = {"level": "not reported", "why": "follow-up and analysis set not described"}
    if has["blinded"] or has["assessor_blind"]:
        d["measurement"] = {"level": "low", "why": (has["assessor_blind"] or has["blinded"]).group(0)}
    elif has["open"] and has["subjective"]:
        d["measurement"] = {"level": "high", "why": "outcome judged by people who knew the treatment"}
    else:
        d["measurement"] = {"level": "not reported", "why": "outcome assessment not described"}
    if has["post_hoc"]:
        d["selective_reporting"] = {"level": "high", "why": "post hoc analysis"}
    elif has["registered"]:
        d["selective_reporting"] = {"level": "low", "why": "registered: " + has["registered"].group(0)}
    else:
        d["selective_reporting"] = {"level": "not reported", "why": "no registration or prespecified plan named"}
    levels = [v["level"] for v in d.values()]
    # Abstracts rarely report every domain. Overall: high if any domain is high; some concerns if any is; low when
    # blinding and outcome measurement are low, nothing is a concern and at most one domain goes unreported
    # (unreported domains are listed, not assumed); otherwise "not enough reported".
    if "high" in levels:
        overall = "high"
    elif "some concerns" in levels:
        overall = "some concerns"
    elif (d["deviations"]["level"] == "low" and d["measurement"]["level"] == "low"
          and levels.count("not reported") <= 1):
        overall = "low"
    else:
        overall = "not enough reported"
    notes = []
    if has["stopped_early"]:
        notes.append("stopped early: trials stopped early for benefit tend to overestimate the effect (Bassler 2010)")
        if overall in ("low", "not enough reported"):
            overall = "some concerns"
    return {"domains": d, "overall": overall, "notes": notes,
            "note": "Judged from the abstract only (Cochrane RoB 2 domains); a full paper may say more."}


# --------------------------------------------------------------------------- 7. evidence cards

def _find_value(sentence: str, value: str) -> tuple[int, int] | None:
    v = str(value or "").strip()
    if not v:
        return None
    i = sentence.find(v)
    if i >= 0:
        return i, i + len(v)
    m = re.search(r"(?<![\d.])" + re.escape(v).replace(r"\.", r"[.·]") + r"(?![\d])", sentence)
    return (m.start(), m.end()) if m else None


def snippet(sentence: str, span: tuple[int, int] | None, words: int = 12) -> dict[str, Any]:
    """A short window of the sentence around the number (or its start), with offsets into the sentence."""
    if span is None:
        toks = list(re.finditer(r"\S+", sentence))
        end = toks[min(len(toks), 2 * words) - 1].end() if toks else 0
        return {"text": sentence[:end] + (" …" if end < len(sentence) else ""), "start": 0, "end": end}
    toks = list(re.finditer(r"\S+", sentence))
    idx = next((i for i, t in enumerate(toks) if t.end() > span[0]), 0)
    a = max(0, idx - words)
    b = min(len(toks), idx + words)
    s, e = toks[a].start(), toks[b - 1].end()
    e = max(e, span[1])
    return {"text": ("… " if s > 0 else "") + sentence[s:e] + (" …" if e < len(sentence) else ""), "start": s, "end": e}


def evidence_cards(adjudication: Mapping[str, Any], sheets: Mapping[str, Mapping[str, Any]],
                   papers: Mapping[str, Mapping[str, Any]], verdict: Mapping[str, Any],
                   flags_by_paper: Mapping[str, list[dict]] | None = None,
                   want_direction: str | None = None) -> list[dict[str, Any]]:
    """One card per statement that was not rejected: snippet first; ``expand`` holds the underlying fact."""
    cards = []
    flags_by_paper = flags_by_paper or {}
    want = str(want_direction or verdict.get("direction") or "")
    for n, st in enumerate(adjudication.get("statements") or [], 1):
        if st.get("status") == "rejected":
            continue
        pid, sid = st["paper_id"], st["sentence_id"]
        sh, p = sheets.get(pid) or {}, papers.get(pid) or {}
        sent = (sh.get("sentences") or {}).get(sid) or {}
        text = sent.get("text") or st.get("quote") or ""
        value = str((st.get("claimed") or {}).get("value") or "")
        span = _find_value(text, value)
        if span is None and st.get("rule_reading"):
            # The cited value was a phrase ("a 24% reduction"); fall back to the number the rule parser read.
            pt = (st.get("rule_reading") or {}).get("point")
            for cand in ([f"{pt}", f"{pt:.2f}", f"{pt:.1f}"] if isinstance(pt, (int, float)) else []):
                span = _find_value(text, cand)
                if span:
                    value = text[span[0]:span[1]]
                    break
        snip = snippet(text, span)
        d = (st.get("claimed") or {}).get("direction")
        # Roles are relative to the question's claim, so they read the same whatever the verdict is.
        role = ("for the claim" if d == want else
                "no clear difference" if d == "no_clear_difference" else
                "against the claim" if d in ("increase", "decrease") else "context")
        doi = (p.get("identifiers") or {}).get("doi") or p.get("doi")
        cards.append({
            "card_id": f"E{n}", "paper_id": pid, "role": role, "claimed_direction": d, "snippet": snip["text"],
            "status": st.get("status"), "flags": flags_by_paper.get(pid, []),
            "expand": {
                "pmid": pid, "title": p.get("title"), "year": _year(p), "doi": doi,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pid}/" if pid.isdigit() else None,
                "doi_url": f"https://doi.org/{doi}" if doi else None,
                "sentence_id": sid, "section": sent.get("section"), "sentence": text,
                "sentence_span_in_abstract": [sent.get("start"), sent.get("end")] if sent.get("start") is not None else None,
                "snippet_span_in_sentence": [snip["start"], snip["end"]],
                "number": value or None, "number_span_in_sentence": list(span) if span else None,
                "rule_reading": {k: v for k, v in (st.get("rule_reading") or {}).items()
                                 if k in ("measure", "point", "ci", "p", "significant", "direction_read")} or None,
                "null_reading": st.get("null_reading"),
                "absolute": absolute_effect(text, d, bool((st.get("claimed") or {}).get("significant")))
                if d in ("increase", "decrease", "no_clear_difference") else None,
                "indirect": bool((st.get("claimed") or {}).get("indirect")),
                "check": st.get("floor"), "common_ground": (st.get("common_ground") or {}).get("state"),
                "claimed": st.get("claimed"), "superseded": st.get("superseded")}})
    return cards


def verify_cards(cards: Sequence[Mapping[str, Any]], papers: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Re-check every card against its source: sentence at its offsets, snippet inside the sentence, number at its
    offsets. A card that fails is listed; nothing is repaired silently."""
    bad = []
    for c in cards:
        e = c["expand"]
        p = papers.get(c["paper_id"]) or {}
        src = str(p.get("full_text") or p.get("text") or p.get("abstract") or "")
        sent = e["sentence"] or ""
        problems = []
        span = e.get("sentence_span_in_abstract")
        if not e["sentence_id"].endswith(":title"):
            if not span or src[span[0]:span[1]] != sent:
                problems.append("sentence not found at its offsets in the source")
        elif sent != str(p.get("title") or ""):
            problems.append("title does not match")
        s0, s1 = e["snippet_span_in_sentence"]
        core = c["snippet"].removeprefix("… ").removesuffix(" …")
        if sent[s0:s1] != core:
            problems.append("snippet is not the sentence text at its offsets")
        if e.get("number") and (not e.get("number_span_in_sentence") or
                                sent[e["number_span_in_sentence"][0]:e["number_span_in_sentence"][1]].replace("·", ".")
                                != str(e["number"]).replace("·", ".")):
            problems.append("number not at its offsets in the sentence")
        if problems:
            bad.append({"card_id": c["card_id"], "problems": problems})
    return {"cards": len(cards), "verified": len(cards) - len(bad), "failed": bad}


# --------------------------------------------------------------------------- 1. reasons, 3. timeline, certainty

def evidence_timeline(statements: Sequence[Mapping[str, Any]], sheets: Mapping[str, Mapping[str, Any]],
                      judged: Mapping[str, Any], want: str = "") -> dict[str, Any]:
    """Main reading of each adjudicated paper in publication order, and how the standing reading changed.

    Only rule-verified, direct statements from fully matched papers count, and a ratio reading is preferred over an
    absolute-risk sentence (the gaps test read an absolute-risk sentence as a reversal). The standing reading at a
    year is the reading of the strongest paper published by then (lowest ladder rung, then larger sample).
    Events, with both populations verified:
    - reversal: an earlier significant result is contradicted by a later significant result the other way;
    - not_confirmed: an earlier significant result, then a stronger paper finds no clear difference;
    - new_harm_signal / new_benefit_signal: no clear difference, then a stronger paper finds a significant effect
      against or for the question's claim (never called a reversal)."""
    by_paper: dict[str, list[Mapping[str, Any]]] = {}
    for st in statements:
        if st.get("status") != "verified" or (st.get("claimed") or {}).get("indirect"):
            continue
        if not (judged.get(st["paper_id"]) or {}).get("full_match"):
            continue
        by_paper.setdefault(st["paper_id"], []).append(st)
    main = {}
    for pid, sts in by_paper.items():
        ratio = [x for x in sts if (x.get("rule_reading") or {}).get("measure") == "ratio"]
        main[pid] = (ratio or sts)[0]
    items = []
    for pid, st in main.items():
        sh = sheets.get(pid) or {}
        d = ((sh.get("evidence") or {}).get("design") or {})
        pop = (((judged.get(pid) or {}).get("fits") or {}).get("population") or {}).get("verified")
        items.append({"paper_id": pid, "year": sh.get("year"), "rung": d.get("rank", 6), "design": d.get("label"),
                      "sample_size": d.get("sample_size"), "direction": st["claimed"].get("direction"),
                      "significant": bool(st["claimed"].get("significant")),
                      "population_matches": bool(pop), "sentence_id": st["sentence_id"]})
    items.sort(key=lambda x: (x["year"] or 9999, x["rung"]))
    standing, events, best = [], [], None

    def label(x):
        return f"{x['direction']}{' (significant)' if x['significant'] else ''}"

    for it in items:
        if it["year"] is None:
            continue
        if best is None or (it["rung"], -(it["sample_size"] or 0)) <= (best["rung"], -(best["sample_size"] or 0)):
            prev, best = best, it
            standing.append({"year": it["year"], "paper_id": it["paper_id"], "reading": label(it), "design": it["design"]})
            if not prev or (prev["significant"], prev["direction"]) == (it["significant"], it["direction"]):
                continue
            kind = None
            if prev["significant"] and it["significant"] and prev["direction"] != it["direction"]:
                kind = "reversal"
            elif prev["significant"] and not it["significant"]:
                kind = "not_confirmed"
            elif not prev["significant"] and it["significant"]:
                kind = "new_benefit_signal" if (want and it["direction"] == want) else "new_harm_signal" \
                    if want else "new_signal"
            if kind is None:
                continue
            if not (prev["population_matches"] and it["population_matches"]):
                kind = "change_different_population"
            events.append({"type": kind, "from": prev["paper_id"], "to": it["paper_id"],
                           "years": [prev["year"], it["year"]],
                           "text": f"{prev['design']} {prev['year']} read {label(prev)}; {it['design']} {it['year']} "
                                   f"reads {label(it)}"})
    return {"papers": items, "standing": standing, "events": events,
            "note": "Built from the adjudicated papers only (the top of the ranking), not every paper ever published."}


def abstention_reasons(adj: Mapping[str, Any], judged: Mapping[str, Any], top: Sequence[str],
                       sheets: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Checkable reasons the verdict is not stronger. Each names its sentences or papers."""
    from .structured_adjudication import RANDOMISED
    out = []
    v = adj.get("verdict") or {}
    st = [s for s in adj.get("statements") or []]
    usable = [s for s in st if s.get("status") == "verified" and not (s.get("claimed") or {}).get("indirect")
              and (judged.get(s["paper_id"]) or {}).get("full_match")]
    rct_full = [p for p in top if (judged.get(p) or {}).get("full_match") and (judged.get(p) or {}).get("tier") in RANDOMISED]
    if not rct_full:
        out.append({"code": "NO_MATCHING_TRIAL", "text": "no randomised trial in the top papers matches the question on "
                    "all four fields (population, exposure, comparator, outcome)", "papers": list(top)})
    if not usable:
        out.append({"code": "NO_CHECKED_NUMBER", "text": "no statement's number, direction and significance were "
                    "confirmed by the rule reading", "sentence_ids": [s["sentence_id"] for s in st]})
    nulls = [s for s in usable if (s.get("claimed") or {}).get("direction") == "no_clear_difference"]
    for s in nulls:
        nr = s.get("null_reading") or {}
        out.append({"code": "CI_INCLUDES_NO_EFFECT", "reading": nr.get("reading"), "sentence_ids": [s["sentence_id"]],
                    "text": f"{s['paper_id']}: interval includes no effect; {nr.get('reason', '')}"})
    sig_dirs = {(s.get("claimed") or {}).get("direction") for s in usable if (s.get("claimed") or {}).get("significant")}
    if {"increase", "decrease"} <= sig_dirs:
        out.append({"code": "INCONSISTENT", "text": "checked significant results point both ways",
                    "sentence_ids": [s["sentence_id"] for s in usable if (s.get("claimed") or {}).get("significant")]})
    if st and all((s.get("claimed") or {}).get("indirect") for s in st if s.get("status") != "rejected"):
        out.append({"code": "INDIRECT_ONLY", "text": "every statement is about a surrogate, subgroup or other outcome"})
    if v.get("source") == "floor_abstained":
        raw = adj.get("raw_verdict") or {}
        out.append({"code": "FLOOR_HELD_BACK", "text": f"the model proposed {raw.get('causal_status')}/"
                    f"{raw.get('direction')}, which the checks did not allow"})
    sizes = [((sheets.get(p) or {}).get("evidence") or {}).get("design", {}).get("sample_size") for p in
             {s["paper_id"] for s in usable}]
    known = [n for n in sizes if n]
    if usable and known and len(known) == len(sizes) and sum(known) < SMALL_INFORMATION:
        out.append({"code": "SMALL_INFORMATION", "text": f"{sum(known)} participants across the checked papers, "
                    f"under the {SMALL_INFORMATION} that GRADE's rough guide treats as enough (events not counted)"})
    return out


def certainty(verdict: Mapping[str, Any], reasons: Sequence[Mapping[str, Any]], *, randomised: bool,
              publication: Mapping[str, Any] | None, applic: Mapping[str, Any] | None,
              timeline: Mapping[str, Any] | None, bias: Mapping[str, Mapping[str, Any]] | None = None,
              reviews: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """GRADE-style level: start high for randomised evidence, low otherwise; down one level per serious domain."""
    if verdict.get("causal_status") == "INSUFFICIENT_EVIDENCE" and not any(
            r["code"] == "CI_INCLUDES_NO_EFFECT" for r in reasons):
        return {"level": "not rated", "why": "no usable estimate to rate", "domains": {}}
    level = 3 if randomised else 1
    domains = {}
    codes = {r["code"] for r in reasons}
    imprecise = codes & {"SMALL_INFORMATION"} or any(r.get("reading") == "inconclusive" for r in reasons)
    domains["imprecision"] = "serious" if imprecise else "not serious"
    domains["inconsistency"] = "serious" if "INCONSISTENT" in codes else "not serious"
    ind = (applic or {}).get("overall")
    domains["indirectness"] = ("serious" if ind == "indirect" or "INDIRECT_ONLY" in codes else
                               "some" if ind == "partly_indirect" else "not serious" if ind else "population level only")
    pb = (publication or {}).get("publication_bias_risk")
    domains["publication_bias"] = {"serious": "serious", "some": "some", "low": "not serious"}.get(pb, "not assessed")
    rob = [b.get("overall") for b in (bias or {}).values()]
    if not rob:
        domains["risk_of_bias"] = "not assessed (abstract only)"
    else:
        high = sum(x == "high" for x in rob)
        domains["risk_of_bias"] = ("serious" if high * 2 >= len(rob) else "some" if high or "some concerns" in rob
                                   else "not serious") + " (from abstracts)"
    if (reviews or {}).get("disagreeing"):
        domains["inconsistency"] = "serious"
        domains["inconsistency_note"] = f"systematic review(s) {reviews['disagreeing']} disagree with the verdict"
    if domains["publication_bias"] == "not assessed" and pb == "not assessed":
        domains["publication_bias"] = "not assessed (PubMed not searched by NCT number)"
    for k in ("imprecision", "inconsistency", "indirectness", "publication_bias", "risk_of_bias"):
        if str(domains[k]).startswith("serious"):
            level -= 1
    level = max(level, 0)
    caps = []
    if "FLOOR_HELD_BACK" in codes:
        # The checks did not allow the model's verdict: the evidence is not good enough to rate above low.
        level = min(level, 1)
        caps.append("the checks held back the model's verdict, so certainty is at most low")
    if verdict.get("source") == "observational_rated_up":
        level = min(level, 1)
        caps.append("observational evidence rated up for a large effect or dose-response: at most low")
    rev = [e for e in (timeline or {}).get("events", []) if e["type"] == "reversal"]
    about = (f"{verdict.get('causal_status')} / {verdict.get('direction')}" if verdict.get("causal_status") !=
             "INSUFFICIENT_EVIDENCE" else "the reading that the effect is not clear (no clear difference)")
    return {"level": LEVELS[level], "about": about, "start": "high (randomised)" if randomised else "low (non-randomised)",
            "domains": domains, "reversals_seen": len(rev), "caps": caps,
            "note": "Automated GRADE-style estimate from the abstracts and registry; not an expert GRADE rating."}


# --------------------------------------------------------------------------- all together

def appraise(result: Mapping[str, Any], papers: Sequence[Mapping[str, Any]], *,
             registry: Sequence[Mapping[str, Any]] | None = None, patient: Mapping[str, Any] | None = None,
             as_of: str | None = None, sheets: Mapping[str, Mapping[str, Any]] | None = None,
             nct_lookup: Any = None, question_terms: Mapping[str, Sequence[str]] | None = None,
             all_papers: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Run every appraisal on a pipeline result. ``sheets`` are the pipeline's sentence sheets by paper id."""
    from .structured_adjudication import RANDOMISED
    by_pid = {str(p.get("pmid") or p.get("id")): p for p in papers}
    adj = result["adjudication"]
    judged = result["rerank"]["judged"]
    top = list(result["final_top"])
    sheets = dict(sheets or {})
    # 2. null readings on every statement that the rules read
    for s in adj.get("statements") or []:
        rr = s.get("rule_reading")
        if rr and (s.get("claimed") or {}).get("direction") == "no_clear_difference":
            sent = ((sheets.get(s["paper_id"]) or {}).get("sentences") or {}).get(s["sentence_id"], {}).get("text", "")
            ctx = str((by_pid.get(s["paper_id"]) or {}).get("abstract") or "")
            s["null_reading"] = interpret_null(rr, sent, context=ctx)
    reasons = abstention_reasons(adj, judged, top, sheets)
    timeline = evidence_timeline(adj.get("statements") or [], sheets, judged,
                                 want=str((result.get("proposition") or {}).get("direction") or ""))
    regs = [normalize_registry_record(r) for r in registry or []]
    pub = registry_audit(regs, [by_pid[p] for p in result.get("candidates", []) if p in by_pid] or papers,
                         as_of=as_of, nct_lookup=nct_lookup,
                         question_terms=question_terms if question_terms is not None else result.get("expansion"),
                         all_papers=all_papers) if regs else None
    reg_by_pmid: dict[str, Mapping[str, Any]] = {}
    for r in regs:
        for pid, p in by_pid.items():
            if r["nct_id"] and r["nct_id"] in paper_nct_ids(p):
                reg_by_pmid.setdefault(pid, r)
        for ref in r.get("references") or []:
            if str(ref.get("type")).upper() == "RESULT" and ref["pmid"] in by_pid:
                reg_by_pmid.setdefault(ref["pmid"], r)
    support_ids = sorted({s["paper_id"] for s in adj.get("statements") or [] if s.get("status") != "rejected"}) or top
    applic = applicability(patient, [by_pid[p] for p in support_ids if p in by_pid], reg_by_pmid)
    fund = {pid: funding(by_pid[pid], reg_by_pmid.get(pid)) for pid in top if pid in by_pid}
    spins = {pid: spin(sheets[pid]) for pid in top if pid in sheets}
    flags: dict[str, list[dict]] = {}
    for pid in top:
        f = []
        if fund.get(pid, {}).get("industry"):
            f.append({"type": "industry_funded", "text": "industry-funded: " + "; ".join(fund[pid]["basis"])})
        for s in spins.get(pid, {}).get("flags", []):
            f.append({"type": f"spin:{s['type']}", "text": s["text"], "sentence_ids": s["sentence_ids"]})
        for r in applic.get("papers", []) if applic.get("assessed") else []:
            if r["paper_id"] == pid and r["result"] == "outside":
                f.append({"type": "patient_outside_eligibility",
                          "text": "; ".join(c["why"] for c in r["checks"] if c["result"] == "outside")})
        integ = ((sheets.get(pid) or {}).get("evidence") or {}).get("integrity") or {}
        for fl in integ.get("flags") or []:
            f.append({"type": f"integrity:{fl}", "text": "; ".join(integ.get("basis") or [])})
        flags[pid] = f
    verdict = result["final_verdict"]
    cards = evidence_cards(adj, sheets, by_pid, verdict, flags,
                           want_direction=str((result.get("proposition") or {}).get("direction") or "") or None)
    supporting = [c for c in cards if c["status"] == "verified" and verdict.get("direction") in ("increase", "decrease")
                  and (c["claimed_direction"] == verdict.get("direction"))]
    sup_papers = sorted({c["paper_id"] for c in supporting})
    industry_share = (sum(bool(fund.get(p, {}).get("industry")) for p in sup_papers) / len(sup_papers)
                      if sup_papers else None)
    funding_note = None
    if sup_papers and industry_share == 1:
        funding_note = ("every paper carrying the verdict is industry-funded; such trials report favourable results "
                        "more often (Lundh 2017, RR 1.27). Not a reason to discount them on its own.")
    randomised = any((judged.get(p) or {}).get("tier") in RANDOMISED for p in sup_papers or top)
    bias = {pid: risk_of_bias(by_pid[pid]) for pid in (sup_papers or top) if pid in by_pid}
    cert = certainty(verdict, reasons, randomised=randomised, publication=pub, applic=applic, timeline=timeline,
                     bias=bias, reviews=result.get("review_check"))
    # Absolute effects only from verified, direct statements of fully matched papers about the question's outcome
    # (the 2026-12-19 test showed cancer rates and an out-of-window stratum taken from other rows).
    out_terms = list((result.get("expansion") or {}).get("outcome_terms") or [])
    def on_outcome(c):
        from .causal_llm_pipeline import _names_any
        return not out_terms or _names_any(c["expand"]["sentence"] or "", out_terms)
    absolute = [{"paper_id": c["paper_id"], **c["expand"]["absolute"]} for c in cards
                if c["status"] == "verified" and c["expand"].get("absolute") and not c["expand"].get("indirect")
                and (judged.get(c["paper_id"]) or {}).get("full_match") and on_outcome(c)]
    seen_abs, unique_abs = set(), []
    for a in absolute:  # two statements citing one sentence give the same pair of risks once
        key = (a["paper_id"], a.get("risk_exposure_pct"), a.get("risk_comparator_pct"))
        if key not in seen_abs:
            seen_abs.add(key)
            unique_abs.append(a)
    absolute = unique_abs
    return {"schema_version": SCHEMA_VERSION, "reasons": reasons, "timeline": timeline, "registry_audit": pub,
            "applicability": applic, "funding": fund, "spin": spins, "industry_share_of_support": industry_share,
            "funding_note": funding_note, "certainty": cert, "cards": cards, "risk_of_bias": bias,
            "absolute_effects": absolute,
            "card_check": verify_cards(cards, by_pid)}
