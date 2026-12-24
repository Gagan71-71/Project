import pytest

from sycophancy_search.access_resolver import resolve_paper_access
from sycophancy_search.licensing.reuse_verdict import reuse_verdict
from sycophancy_search.ui_panels.evidence_actions import remember_licences
from sycophancy_search.workspace_store import WorkspaceStore


@pytest.mark.parametrize("licence,code,label", [
    ("cc-by", "YES", "Yes, with credit (CC BY)"),
    ("https://creativecommons.org/publicdomain/zero/1.0/", "YES", "Yes (CC0)"),
    ("http://creativecommons.org/licenses/by-nc-sa/4.0/", "LIMITED",
     "Limited: credit required, non-commercial only, share adaptations under the same licence (CC BY-NC-SA)"),
    ("cc-by-nd", "LIMITED", "Limited: credit required, no sharing of adaptations (CC BY-ND)"),
    ("http://arxiv.org/licenses/nonexclusive-distrib/1.0/", "ASK_FIRST",
     "Ask first: arXiv's default licence grants no reuse"),
])
def test_recorded_licence_gives_a_definite_verdict_with_its_source(licence, code, label):
    verdict = reuse_verdict({"licence_records": [{"source": "arXiv", "licence": licence}]})
    assert (verdict["code"], verdict["label"]) == (code, label)
    assert verdict["rows"][0]["source"] == "arXiv"


@pytest.mark.parametrize("paper", [{}, {"access_status": "open_access", "is_oa": True}, {"license": "implied-oa"}])
def test_no_recorded_licence_is_ask_first(paper):
    assert reuse_verdict(paper)["code"] == "ASK_FIRST"


def test_disagreeing_sources_are_not_resolved_by_guessing():
    verdict = reuse_verdict({"source_access": {
        "OpenAlex": {"licence": {"terms": [{"raw": "cc-by"}]}},
        "Crossref": {"licence": {"terms": [{"raw": "cc-by-nc"}]}}}})
    assert verdict["code"] == "MIXED"
    assert {r["source"] for r in verdict["rows"]} == {"OpenAlex", "Crossref"}


# Markup copied from https://export.arxiv.org/abs/2511.12052 on 2026-12-24.
ABS_PAGE = '''<div class="abs-license"><a href="http://creativecommons.org/licenses/by-nc-sa/4.0/" title="Rights to this article" class="has_license">'''


class _Response:
    def __init__(self, payload=None, text=""):
        self.payload, self.text = payload, text

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class _Session:
    def __init__(self, hit_title):
        self.hit_title = hit_title

    def get(self, url, **kwargs):
        if "export.arxiv.org/abs/" in url:
            return _Response(text=ABS_PAGE)
        if url.endswith("/works"):
            return _Response({"results": [{"title": self.hit_title, "doi": "https://doi.org/10.1234/other",
                                           "locations": [{"license": "cc-by", "landing_page_url": "https://x.org/a"}]}]})
        return _Response({})


def test_arxiv_licence_is_read_for_an_arxiv_doi():
    out = resolve_paper_access({"doi": "10.48550/arxiv.2511.12052"}, session=_Session("unused"))
    assert reuse_verdict(out)["code"] == "LIMITED"
    assert reuse_verdict(out)["rows"][0]["source"] == "arXiv"


def test_title_search_never_borrows_another_papers_licence():
    wrong = resolve_paper_access({"title": "Real-time steganography"}, session=_Session("Another paper"))
    assert reuse_verdict(wrong)["code"] == "ASK_FIRST" and wrong["doi"] is None
    right = resolve_paper_access({"title": "Real-time steganography"}, session=_Session("Real-Time Steganography."))
    assert reuse_verdict(right)["code"] == "YES"


def test_found_licences_are_kept_on_the_saved_paper(tmp_path):
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("P")["id"]
    store.save_item(pid, {"title": "A paper", "doi": "10.1234/a"})
    found = {"licence_records": [{"source": "Crossref", "licence": "cc-by", "url": None}]}
    assert not remember_licences(store, pid, {"title": "A paper", "doi": "10.1234/b"}, found)
    assert remember_licences(store, pid, {"title": "A paper", "doi": "10.1234/a"}, found)
    items = store.get_project(pid)["saved_items"]
    assert len(items) == 1 and reuse_verdict(items[0])["code"] == "YES"
