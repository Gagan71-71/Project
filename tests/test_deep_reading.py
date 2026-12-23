from __future__ import annotations

from types import SimpleNamespace

from sycophancy_search import causal_llm_pipeline as clp
from sycophancy_search import deep_reading as dr

XML = b"""<article><body>
<sec><title>Introduction</title><p>Others reported that zelvoratide cuts stroke by 90% (hazard ratio 0.10).</p></sec>
<sec><title>Methods</title><p>We randomised 900 adults to zelvoratide or placebo. Allocation was concealed.</p>
<p>Coffee was served in the waiting room.</p></sec>
<sec><title>Results</title><sec><title>Primary outcome</title><p>Stroke was less frequent with zelvoratide (hazard ratio 0.61, 95% CI 0.48 to 0.78). This difference persisted at two years.</p></sec></sec>
<sec><title>Discussion</title><p>Zelvoratide may also prevent dementia.</p></sec>
</body></article>"""


def get_stub(open_access="Y"):
    calls = []

    def get(url, params=None):
        calls.append(url)
        if url.endswith("/search"):
            return SimpleNamespace(json=lambda: {"resultList": {"result": [{"pmcid": "PMC1", "isOpenAccess": open_access}]}})
        return SimpleNamespace(content=XML)
    return get, calls


def test_linked_passages_keep_results_and_safeguards_and_drop_other_peoples_findings():
    get, _ = get_stub()
    text = dr.open_access_text({"pmid": "5"}, get)
    out = dr.linked_snippets(text, ["zelvoratide", "stroke"])
    for kept in ("Allocation was concealed.", "hazard ratio 0.61", "This difference persisted at two years."):
        assert kept in out
    for dropped in ("cuts stroke by 90%", "prevent dementia", "Coffee"):
        assert dropped not in out
    for block in out.split("\n\n"):
        for sentence in block.split("\n", 1)[1].split(". "):
            assert sentence.rstrip(".") in text


def test_only_open_access_copies_are_fetched():
    get, calls = get_stub(open_access="N")
    assert dr.open_access_text({"pmid": "5"}, get) == ""
    assert len(calls) == 1
    assert dr.open_access_text({"title": "no identifier"}, get) == ""


def test_an_entity_declaration_is_refused():
    assert dr.parse_article(b"<!DOCTYPE a [<!ENTITY x 'y'>]><article><body><p>&x;</p></body></article>") == ""


def test_the_pipeline_shows_the_model_the_full_text_passages_of_the_top_papers_only():
    paper = {"pmid": "1", "title": "Zelvoratide and stroke", "abstract": "Zelvoratide and stroke were studied.",
             "publication_types": ["Randomized Controlled Trial"]}
    other = dict(paper, pmid="2", title="Zelvoratide and stroke again")
    seen = []

    class Client:
        def complete_json(self, system, payload):
            seen.append(payload)
            if "order" not in str(system) and any("fit" in p for p in payload.get("papers", [])):
                return {"statements": [], "causal_status": "INSUFFICIENT_EVIDENCE", "direction": "unclear"}
            return {"papers": [], "order": ["1", "2"]}

    read = []

    def deepen(p):
        read.append(p["pmid"])
        return dr.deepen(p, ["zelvoratide", "stroke"], lambda _: dr.parse_article(XML))

    prop = {"population": "", "exposure": "zelvoratide", "comparator": "", "outcome": "stroke", "direction": "decrease"}
    out = clp.run([paper, other], "q", prop, Client(), top_k=1, deepen=deepen,
                  expansion={"exposure_terms": ["zelvoratide"], "outcome_terms": ["stroke"], "queries": []})
    assert read == out["final_top"] and len(read) == 1
    adjudication = seen[-1]["papers"]
    assert any("hazard ratio 0.61" in s["text"] for s in adjudication[0]["sentences"])
