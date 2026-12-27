from sycophancy_search.licence_lookup import enrich, has_full_text, load_cache, remembered, save_cache
from sycophancy_search.licensing.reuse_verdict import reuse_verdict
from sycophancy_search.pdf_collect import collect_pdf
from sycophancy_search.workspace_store import WorkspaceStore

TITLE = "Trends toward real-time network data steganography"
FEED = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1604.02778v1</id>'
        f'<title>{TITLE}</title></entry></feed>')
ABS = '<div class="abs-license"><a href="http://arxiv.org/licenses/nonexclusive-distrib/1.0/" title="x">'


def _json(url, params=None, **_):
    if "crossref" in url and "query.bibliographic" in params:
        return {"message": {"items": [{"DOI": "10.5121/ijnsa.2016.8201", "title": [TITLE]}]}}
    return {"message": {"items": []}, "results": []}


def _text(url, params=None, **_):
    return FEED if url.endswith("/api/query") else ABS


def _down(*_, **__):
    raise OSError("offline")


def test_paper_without_doi_gets_its_verdict_from_title_lookups():
    [paper] = enrich([{"title": TITLE}], {}, by_title=True, get_json=_json, text=_text)
    verdict = reuse_verdict(paper)
    assert verdict["code"] == "YES"
    assert verdict["label"] == "Yes, with credit (CC BY), for the publisher copy, not the arXiv one"
    assert {r["source"] for r in verdict["rows"]} == {"AIRCC publisher policy", "arXiv"}
    assert has_full_text(paper)


def test_failed_lookup_says_so_and_does_not_claim_there_is_no_licence():
    [paper] = enrich([{"title": "A", "doi": "10.1234/a"}], {}, get_json=_down, text=_down)
    assert reuse_verdict(paper)["label"] == "Ask first: could not check Crossref, OpenAlex"
    assert not has_full_text(paper)


def test_abstract_alone_is_not_full_text():
    assert not has_full_text({"abstract": "text", "access_status": "ABSTRACT_AVAILABLE"})
    assert has_full_text({"url": "https://arxiv.org/abs/2511.12052"})


def _pdf(text):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((40, 60), text)
    return doc.tobytes()


def test_pdf_is_saved_only_when_it_is_the_right_paper(tmp_path):
    store = WorkspaceStore(tmp_path)
    pid = store.create_project("P")["id"]
    paper = {"title": "Hidden data", "arxiv_id": "2511.12052"}
    assert collect_pdf(store, pid, paper, fetch=lambda _: b"<html>")["status"] == "failed"
    assert collect_pdf(store, pid, paper, fetch=lambda _: _pdf("Another paper"))["status"] == "failed"
    assert collect_pdf(store, pid, {"title": "Hidden data"})["status"] == "manual"
    assert collect_pdf(store, pid, paper, fetch=lambda _: _pdf("Hidden data"))["status"] == "saved"
    assert len(list((store.documents / pid).glob("*.pdf"))) == 1


def test_saved_results_come_back_without_going_online(tmp_path):
    cache = {}
    enrich([{"title": TITLE}], cache, by_title=True, get_json=_json, text=_text)
    save_cache(tmp_path / "lookups.json", cache)
    [paper] = remembered([{"title": TITLE}], load_cache(tmp_path / "lookups.json"), by_title=True)
    assert reuse_verdict(paper)["code"] == "YES"


def test_unchecked_paper_says_so(tmp_path):
    [paper] = remembered([{"title": "A"}], load_cache(tmp_path / "missing.json"))
    assert reuse_verdict(paper)["label"] == "Ask first: licence not checked yet"


def test_app_goes_online_only_when_the_button_is_pressed(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from sycophancy_search.ui_panels import access_panel

    calls = []

    def fake(papers, cache, *, by_title=False):
        calls.append(len(papers))
        return enrich(papers, cache, by_title=by_title, get_json=_json, text=_text)

    monkeypatch.setattr(access_panel, "enrich", fake)

    def page(root):
        from types import SimpleNamespace

        import streamlit as st

        from sycophancy_search.ui_panels import access_panel

        access_panel.looked_up(st, SimpleNamespace(root=root), [{"title": "A"}], key="t")

    app = AppTest.from_function(page, args=(str(tmp_path),)).run()
    app.run()
    assert calls == []
    app.button(key="run_licence_check_t").click().run()
    app.run()
    assert calls == [1]
    reopened = AppTest.from_function(page, args=(str(tmp_path),)).run()
    assert calls == [1]
    assert reopened.button(key="run_licence_check_t").label == "Check licences again"
