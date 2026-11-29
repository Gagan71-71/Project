import json
from pathlib import Path
from sycophancy_search.licensing.paper_licensing import summarize_paper_licence
from sycophancy_search.evidence_pipeline import chunk_pages

ROOT = Path(__file__).resolve().parents[1]
CASE = json.loads((ROOT / 'benchmark/article_case/nature_2026_warmth_sycophancy.json').read_text())

def test_nature_article_explicit_cc_by_4_license_is_recognised():
    a = CASE['article']
    result = summarize_paper_licence({
        'title': a['title'], 'authors': a['authors'], 'doi': a['doi'],
        'url': a['publisher_url'], 'license': a['license'], 'license_url': a['license_url'],
        'license_text': a['license_evidence']
    })
    assert result['state'] == 'NO_KNOWN_BLOCKER'
    assert result['declared_licences'] == ['CC-BY-4.0']
    assert 'ATTRIBUTION_REQUIRED' in result['conditions']
    assert 'ATTRIBUTION_REQUIRED' in result['conditions']
    assert 'ACCESS_TERMS_ALSO_APPLY' not in result['conditions']
    assert result['license_url'] == a['license_url']

def test_nature_article_third_party_material_requires_separate_review():
    a = CASE['article']
    result = summarize_paper_licence({
        'title': a['title'], 'license': a['license'], 'license_url': a['license_url'],
        'license_text': a['license_evidence'], 'licence_notes': ['third_party_content']
    })
    assert result['state'] == 'REVIEW'
    assert 'THIRD_PARTY_RIGHTS_UNVERIFIED' in result['flags']

def test_article_passages_chunk_with_page_provenance():
    chunks = chunk_pages(CASE['pages'], CASE['article']['doi'], CASE['article']['title'], max_words=100, overlap_words=10)
    assert chunks
    assert {c.page_start for c in chunks} == {1159, 1161, 1163, 1165}
    assert all(c.source == 'pdf' and c.page_start == c.page_end for c in chunks)
    assert any('11 percentage points' in c.text for c in chunks)

def test_open_access_without_explicit_license_does_not_grant_reuse():
    result = summarize_paper_licence({'title': CASE['article']['title'], 'open_access': True})
    assert result['state'] == 'UNKNOWN_HOLD'
    assert result['reuse_decision'].startswith('HOLD')
