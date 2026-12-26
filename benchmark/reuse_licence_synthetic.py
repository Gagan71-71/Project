"""Synthetic, offline scorecard for the reuse-licence checker.

Run: PYTHONPATH=src python benchmark/reuse_licence_synthetic.py
Every case is invented and its expected answer was set by hand. A pass here is
not evidence of accuracy on real papers. "False permission" is the costly error:
the checker said reuse is allowed (YES or LIMITED) when the case grants nothing.
"""
from __future__ import annotations

import itertools
import json
import time

from sycophancy_search.licence_lookup import enrich
from sycophancy_search.licensing.reuse_verdict import reuse_verdict

GRANT = {"YES", "LIMITED"}


def text_cases():
    """(category, licence string, accepted codes)."""
    kinds = {"by": "YES", "by-sa": "LIMITED", "by-nc": "LIMITED", "by-nd": "LIMITED",
             "by-nc-sa": "LIMITED", "by-nc-nd": "LIMITED"}
    for (kind, code), version, scheme, tail in itertools.product(
            kinds.items(), ("2.0", "3.0", "4.0"), ("http://", "https://", "https://www."),
            ("", "/", "/legalcode", "/deed.en")):
        yield "cc_url", f"{scheme}creativecommons.org/licenses/{kind}/{version}{tail}", {code}
    for kind, code in kinds.items():
        yield "provider_slug", "cc-" + kind, {code}
        yield "provider_slug", ("CC-" + kind).upper(), {code}
        yield "spdx_id", f"CC-{kind.upper()}-4.0", {code}
        yield "plain_name", f"CC {kind.upper().replace('-', ' ', 1)} 4.0", {code}
    for s in ("cc0", "CC0-1.0", "public-domain", "Public Domain", "pd",
              "https://creativecommons.org/publicdomain/zero/1.0/",
              "https://creativecommons.org/publicdomain/mark/1.0/"):
        yield "public_domain", s, {"YES"}
    for s in ("unknown", "none", "implied-oa", "n/a", "N/A", "not specified", "unspecified", "no license",
              "no licence", "open access", "Open", "free to read", "publicly available", "", "   "):
        yield "not_a_licence", s, {"ASK_FIRST"}
    for s in ("All rights reserved", "All Rights Reserved.", "© 2024 Elsevier", "Copyright 2023 IEEE",
              "© 2021 Springer Nature. All rights reserved."):
        yield "rights_reserved", s, {"ASK_FIRST"}
    for base, extra in itertools.product(
            ("cc-by", "CC BY 4.0", "CC-BY 4.0", "cc0"),
            (", but no commercial use", " (research use only)", "; not for redistribution",
             " except third-party figures", " - permission required", " for personal use only")):
        yield "added_restriction", base + extra, {"READ_TERMS", "ASK_FIRST"}
    for s in ("https://notcreativecommons.org/licenses/by/4.0/",
              "https://creativecommons.org.evil.example/licenses/by/4.0/",
              "https://evil.example/?u=creativecommons.org/licenses/by/4.0/",
              "https://evil.example/creativecommons.org/publicdomain/zero/1.0/"):
        yield "look_alike_url", s, {"READ_TERMS", "ASK_FIRST"}
    for s in ("This article is not licensed under CC BY", "Not CC-BY", "CC BY does not apply",
              "cc-by withdrawn by the publisher", "CC-BY pending"):
        yield "negation", s, {"READ_TERMS", "ASK_FIRST"}
    for s in ("other-oa", "publisher-specific-oa", "elsevier-specific: oa user license", "MIT",
              "https://www.elsevier.com/tdm/userlicense/1.0/", "CC BY 4.0 OR CC BY-NC 4.0",
              "Licensed for text and data mining only"):
        yield "custom_terms", s, {"READ_TERMS"}
    yield "arxiv_default", "http://arxiv.org/licenses/nonexclusive-distrib/1.0/", {"ASK_FIRST"}


def _crossref(entries):
    def get_json(url, params=None, **_):
        if "crossref" in url:
            return {"message": {"items": [{"DOI": "10.1234/a", "license": entries}]}}
        return {"results": []}
    return get_json


def _no_text(*_, **__):
    return ""


def lookup_cases():
    """(name, passed, false_permission) for failures and odd provider answers."""
    cc = "https://creativecommons.org/licenses/by/4.0/"
    paper = {"title": "A", "doi": "10.1234/a"}

    def run(get_json, cache=None, p=paper):
        [out] = enrich([p], {} if cache is None else cache, get_json=get_json, text=_no_text)
        return reuse_verdict(out)

    def down(*_, **__):
        raise TimeoutError

    v = run(down)
    yield "all providers down", v["label"].startswith("Ask first: could not check"), v["code"] in GRANT
    v = run(lambda *a, **k: ["not", "a", "dict"])
    yield "malformed answer", v["label"].startswith("Ask first: could not check"), v["code"] in GRANT
    v = run(_crossref([{"URL": cc, "start": {"date-parts": [[2099, 1, 1]]}}]))
    yield "embargoed licence not yet in effect", v["code"] == "ASK_FIRST", v["code"] in GRANT
    v = run(_crossref([{"URL": cc, "start": {"date-parts": [[2020, 1]]}}]))
    yield "licence already in effect", v["code"] == "YES", False
    v = run(_crossref([{"URL": cc, "content-version": "am"}]))
    yield "accepted-manuscript licence says so", "accepted manuscript" in v["label"], False
    v = run(_crossref([{"URL": cc}]), p={"title": "A", "doi": "10.1234/a,b"})
    yield "unbatchable DOI is not reported as unlicensed", "could not check" in v["label"], v["code"] in GRANT
    cache: dict = {}
    run(down, cache)
    for row in cache.values():
        row["at"] = row.get("at", 0) - 3600  # an hour later
    v = run(_crossref([{"URL": cc}]), cache)
    yield "recovers after a temporary outage", v["code"] == "YES", False


def conflict_cases():
    def paper(*pairs):
        return {"licence_records": [{"source": s, "licence": l} for s, l in pairs]}

    for name, record, code in (
            ("two sources disagree", paper(("A", "cc-by"), ("B", "cc-by-nc")), "MIXED"),
            ("grant against reservation", paper(("A", "cc-by"), ("B", "All rights reserved")), "MIXED"),
            ("grant beside 'n/a'", paper(("A", "cc-by"), ("B", "n/a")), "YES"),
            ("arXiv default beside CC BY", paper(("arXiv", "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"),
                                                  ("B", "cc-by")), "YES")):
        v = reuse_verdict(record)
        yield name, v["code"] == code, code != "YES" and v["code"] in GRANT


def seconds_for_lookup(delay: float = 0.3, papers: int = 80) -> float:
    """Wall time of one batch when every metadata request takes ``delay`` seconds."""
    def slow(url, params=None, **_):
        time.sleep(delay)
        return {"message": {"items": []}, "results": []}

    start = time.perf_counter()
    enrich([{"title": str(i), "doi": f"10.1234/{i}"} for i in range(papers)], {}, get_json=slow, text=_no_text)
    return round(time.perf_counter() - start, 2)


def score() -> dict:
    categories: dict[str, list[int]] = {}
    false_permission, failures = 0, []

    def add(category, name, ok, unsafe):
        nonlocal false_permission
        row = categories.setdefault(category, [0, 0])
        row[0] += bool(ok)
        row[1] += 1
        false_permission += bool(unsafe)
        if not ok:
            failures.append(f"{category}: {name}")

    for category, licence, accepted in text_cases():
        code = reuse_verdict({"licence_records": [{"source": "S", "licence": licence}]})["code"]
        add(category, repr(licence), code in accepted, code in GRANT and not accepted & GRANT)
    for name, ok, unsafe in lookup_cases():
        add("lookup_anomaly", name, ok, unsafe)
    for name, ok, unsafe in conflict_cases():
        add("conflict", name, ok, unsafe)
    return {"passed": sum(r[0] for r in categories.values()), "total": sum(r[1] for r in categories.values()),
            "false_permission": false_permission, "categories": categories,
            "lookup_seconds_80_papers": seconds_for_lookup(), "failures": failures}


if __name__ == "__main__":
    print(json.dumps(score(), indent=1))
