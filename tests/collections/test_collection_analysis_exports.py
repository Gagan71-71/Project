"""Collection analysis and every export format: traceability, restricted text, escaping and file validity (issue #213)."""
import io
import json
import re
import stat
import xml.etree.ElementTree as ET
import zipfile

import pytest

from sycophancy_search.collection_analysis import analyse_collection, extract_study
from sycophancy_search.collection_exports import (EXPORT_FORMATS, audio_engine, build_report, export, narration, render_audio,
                                                  verify_citations)
from sycophancy_search.pptx_writer import Slide, write_pptx
from sycophancy_search.proposition_evidence import verify_synthesis_links
from sycophancy_search.saved_collections import SavedCollectionStore, record_from_item
from sycophancy_search.scientific_context import verify_locator
from sycophancy_search.unified_research_item import UnifiedResearchItem

PROP = {"exposure": "statins", "outcome": "stroke", "direction": "decrease", "population": "adults"}
SECRET = "Statins reduced stroke compared with placebo by the restricted route."


def article(n, text, **extra):
    return {"record_id": f"r{n}", "facet": "articles", "title": f"Paper {n}", "abstract": text,
            "identifiers": {"doi": f"10.5555/col{n}"}, "doi": f"10.5555/col{n}", "provider": "OpenAlex",
            "access_status": "abstract_available", "license_status": "licence_unknown", **extra}


TRIAL = article(1, "We aimed to test whether statins prevent stroke. We randomly assigned 1,200 adults to statins or placebo. "
                   "The primary outcome was stroke. Statins reduced stroke compared with placebo (hazard ratio 0.75, 95% CI 0.60 to 0.94). "
                   "A limitation was short follow-up of 24 months.")
OPPOSITE = article(2, "We randomly assigned 800 adults to statins or placebo. Statins increased stroke compared with placebo.")
COHORT = article(3, "We followed a cohort of 5,000 adults. Statins were associated with lower stroke.")
RESTRICTED = article(4, "We randomly assigned 90 adults to statins or placebo. " + SECRET, access_status="paywalled")
DATASET = {"record_id": "r5", "facet": "datasets", "title": "Stroke data", "identifiers": {"dataset_doi": "10.5061/x"}, "provider": "DataCite"}


def collection(*records, name="Statins and stroke"):
    return {"id": "collection_000000000000", "name": name, "description": "", "records": list(records)}


ALL = collection(TRIAL, OPPOSITE, COHORT, RESTRICTED, DATASET)


def text_of(made):
    """All readable text in an export, whatever the format."""
    if not made["file_name"].endswith(".pptx"):
        return made["data"].decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(made["data"])) as archive:
        return "\n".join(t for n in archive.namelist() if n.endswith(".xml") for t in ET.fromstring(archive.read(n)).itertext())


def test_structured_extraction_is_traceable():
    study = extract_study(TRIAL)
    fields = study["fields"]
    assert fields["study_design"]["value"] == "randomized_controlled_trial"
    assert fields["sample_size"]["value"] == 1200
    assert fields["research_question"]["value"].startswith("We aimed")
    assert fields["primary_outcome"]["value"] == "The primary outcome was stroke."
    assert study["effects"][0]["estimate"] == 0.75
    assert study["bias"]["status"] == "not_assessed" and study["bias"]["suggested_tool"]["framework"] == "RoB 2"
    locators = [x for f in fields.values() for x in f["locators"]] + [f["locator"] for f in study["findings"]]
    assert locators and all(verify_locator(x, TRIAL) for x in locators)


def test_record_without_text_is_reported_not_guessed():
    study = extract_study({"record_id": "x", "facet": "articles", "title": "A randomised controlled trial of statins"})
    assert study["status"] == "no_text_available" and study["fields"] == {} and study["findings"] == []


def test_synthesis_separates_support_conflict_and_context():
    out = analyse_collection(ALL, PROP)
    counts = out["synthesis"]["primary_study_counts"]
    assert (counts["direct_support"], counts["partial_support"], counts["contradiction"]) == (2, 1, 1)
    assert out["synthesis"]["conclusion"] == "conflicting_evidence"
    assert out["context_only_records"] == ["r5"]
    assert verify_synthesis_links(out["synthesis"])["valid"]
    assert any(d["dimension"] == "study design" and d["differs"] for d in out["differences"])


def test_without_a_proposition_agreement_is_not_judged():
    out = analyse_collection(ALL)
    assert out["synthesis"] is None
    report = build_report(ALL, analysis=out)
    assert "not judged" in report["key_findings"][0]["text"] and report["confidence"]["level"] == "not judged"
    for kind in EXPORT_FORMATS:
        assert export(report, kind)["data"]


def test_papers_that_do_not_address_the_proposition_are_gaps_not_votes():
    other = article(9, "We randomly assigned adults to yoga or rest. Yoga improved balance.")
    out = analyse_collection(collection(TRIAL, other), PROP)
    assert out["unmatched_records"] == ["r9"]
    assert out["synthesis"]["paper_count"] == 1


def test_duplicate_cohort_is_not_independent_replication():
    one = article(1, TRIAL["abstract"] + " Registered as NCT01234567.")
    two = article(2, TRIAL["abstract"] + " This analysis used NCT01234567.")
    out = analyse_collection(collection(one, two), PROP)
    assert out["synthesis"]["primary_study_count"] == 1 and out["synthesis"]["confidence"]["level"] == "low"
    report = build_report(collection(one, two), analysis=out)
    assert any("same participants" in d["text"] and d["refs"] == [1, 2] for d in report["differences"])


def test_every_statement_has_a_reference_and_broken_reports_are_refused():
    report = build_report(ALL, PROP)
    check = verify_citations(report)
    assert check["valid"] and check["checked"] > 10
    report["evidence"]["direct_support"][0]["refs"] = []
    with pytest.raises(ValueError, match="no valid reference"):
        export(report, "executive_brief")


@pytest.mark.parametrize("kind", EXPORT_FORMATS)
def test_exports_cite_sources_and_never_leak_restricted_text(kind):
    text = text_of(export(build_report(ALL, PROP), kind))
    assert "restricted route" not in text
    for n in (1, 2, 3):
        assert f"Paper {n}" in text
    if kind != "narration":
        assert "10.5555/col1" in text and "Licence: unknown" in text and "paywalled" in text
    assert "not expert review" in text or "not been reviewed by an expert" in text


@pytest.mark.parametrize("kind", EXPORT_FORMATS)
def test_hostile_source_text_is_escaped(kind):
    bad = article(1, "Adults were randomised to statins or placebo. Statins reduced stroke <script>alert(1)</script> compared with placebo.",
                  title="<img src=x onerror=alert(1)> [x](javascript:alert(1)) \x00\x0b", source_url="javascript:alert(1)")
    made = export(build_report(collection(bad, name="A/../..\\b <b>"), PROP), kind)
    assert re.fullmatch(r"[a-z0-9-]+\.(md|html|pptx)", made["file_name"])
    if kind == "evidence_report":
        assert "<script" not in text_of(made) and "<img" not in text_of(made) and "href" not in text_of(made)
    elif kind != "slides":
        # Every bracket that could start a tag or close a link label must be backslash-escaped.
        assert not re.search(r"(?<!\\)(?:<|\]\()", text_of(made))


@pytest.mark.parametrize("kind", EXPORT_FORMATS)
def test_empty_collection_exports_say_so(kind):
    made = export(build_report(collection()), kind)
    expected = {"evidence_report": "No data in the saved records", "narration": "covers 0 saved records"}.get(kind, "None")
    assert expected in text_of(made)


def test_exports_are_reproducible():
    for kind in EXPORT_FORMATS:
        assert export(build_report(ALL, PROP), kind) == export(build_report(ALL, PROP), kind)


# ---------------------------------------------------------------- PowerPoint

def test_slides_are_a_consistent_package_with_editable_text():
    made = export(build_report(ALL, PROP), "slides")
    with zipfile.ZipFile(io.BytesIO(made["data"])) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
        types = ET.fromstring(archive.read("[Content_Types].xml"))
        declared = {e.get("PartName").lstrip("/") for e in types if e.tag.endswith("Override")}
        assert declared <= names
        for rel in (n for n in names if n.endswith(".rels")):
            base = rel.split("_rels/")[0]
            for item in ET.fromstring(archive.read(rel)):
                parts = []
                for piece in (base + item.get("Target")).split("/"):
                    parts = parts[:-1] if piece == ".." else [*parts, piece]
                assert "/".join(parts) in names, (rel, item.get("Target"))
        slide = archive.read("ppt/slides/slide2.xml").decode()
        assert 'type="title"' in slide and "<a:t>" in slide and "<p:pic" not in slide
        assert any("<a:tbl>" in archive.read(n).decode() for n in names if n.startswith("ppt/slides/slide"))
        notes = [n for n in names if n.startswith("ppt/notesSlides/notesSlide")]
        slides = [n for n in names if n.startswith("ppt/slides/slide")]
        assert len(notes) == len(slides)


def test_slides_open_and_can_be_edited_with_python_pptx():
    pptx = pytest.importorskip("pptx")
    deck = pptx.Presentation(io.BytesIO(export(build_report(ALL, PROP), "slides")["data"]))
    titles = [s.shapes.title.text for s in deck.slides]
    assert {"Summary", "Study characteristics", "Evidence for", "Evidence against", "Limitations", "Research gaps"} <= set(titles)
    deck.slides[0].shapes.title.text = "Edited title"
    deck.slides[1].placeholders[1].text_frame.text = "Edited body"
    out = io.BytesIO()
    deck.save(out)
    again = pptx.Presentation(io.BytesIO(out.getvalue()))
    assert again.slides[0].shapes.title.text == "Edited title" and again.slides[1].placeholders[1].text_frame.text == "Edited body"
    assert "[1]" in again.slides[1].notes_slide.notes_text_frame.text


def test_long_text_is_split_and_kept_in_full_in_the_notes():
    long = "Statins reduced stroke compared with placebo " + "in every prespecified clinic and region " * 12 + "overall."
    records = [article(n, "Adults were randomised to statins or placebo. " + long) for n in range(1, 9)]
    made = export(build_report(collection(*records), PROP), "slides")
    with zipfile.ZipFile(io.BytesIO(made["data"])) as archive:
        slides = [archive.read(n).decode() for n in archive.namelist() if n.startswith("ppt/slides/slide")]
        notes = "".join(archive.read(n).decode() for n in archive.namelist() if n.startswith("ppt/notesSlides/notesSlide"))
    assert any("Evidence for (2 of" in s for s in slides)
    assert all(sum(map(len, re.findall(r"<a:t>(.*?)</a:t>", s))) < 900 for s in slides if "<a:tbl>" not in s)
    assert long in notes


def test_writer_rejects_invalid_decks():
    with pytest.raises(ValueError):
        write_pptx([], title="x")
    with pytest.raises(ValueError):
        write_pptx([Slide("t", table=[["a", "b"], ["c"]])], title="x")


# ---------------------------------------------------------------- narration and audio

def test_narration_is_labelled_as_a_script_with_numbered_sources():
    script = narration(build_report(ALL, PROP))
    assert script["audio"]["status"] == "not_generated"
    assert [s["number"] for s in script["segments"]] == list(range(1, len(script["segments"]) + 1))
    assert "Source 1." in script["script"] and "restricted route" not in script["script"]
    assert "no audio" in export(build_report(ALL, PROP), "narration")["data"].decode()


def _engine(tmp_path, body):
    program = tmp_path / "espeak-ng"
    program.write_text("#!/bin/sh\n" + body)
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    return {"available": True, "engine": "espeak-ng", "path": str(program)}


def test_audio_is_returned_only_when_a_real_wav_was_written(tmp_path):
    script = {"script": "Hello."}
    good = _engine(tmp_path, 'printf "RIFF0000WAVEfmt " > "$4"; head -c 100 /dev/zero >> "$4"\n')
    assert render_audio(script, engine=good)[:4] == b"RIFF"
    for body in ("exit 0\n", 'echo text > "$4"\n', 'printf "RIFF0000WAVEfmt " > "$4"; head -c 100 /dev/zero >> "$4"; exit 1\n'):
        with pytest.raises(RuntimeError, match="not generated"):
            render_audio(script, engine=_engine(tmp_path, body))


def test_missing_speech_program_is_reported(monkeypatch):
    monkeypatch.setattr("sycophancy_search.collection_exports.shutil.which", lambda name: None)
    assert audio_engine()["available"] is False
    with pytest.raises(RuntimeError, match="No speech program"):
        render_audio({"script": "x"})


# ---------------------------------------------------------------- across workstreams

def test_search_result_to_saved_collection_to_cited_export(tmp_path):
    items = [UnifiedResearchItem.from_native({**r, "provenance": {"provider": r["provider"], "endpoint": "works"}},
                                             facet=r["facet"], provider=r["provider"]) for r in (TRIAL, OPPOSITE, DATASET)]
    cid = SavedCollectionStore(tmp_path).create("End to end")["id"]
    SavedCollectionStore(tmp_path).add_records(cid, [record_from_item(i) for i in items])
    reopened = SavedCollectionStore(tmp_path).get(cid)
    report = build_report(reopened, PROP)
    assert [r["facet"] for r in report["references"]] == ["articles", "articles", "datasets"]
    assert report["references"][0]["provenance"]["endpoint"] == "works"
    assert "genuine contradiction" in export(report, "study_guide")["data"].decode()
    json.dumps(analyse_collection(reopened, PROP))
