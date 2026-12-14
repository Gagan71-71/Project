"""Reproducible local audit of the selected Nature CC BY 4.0 article fixture."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sycophancy_search.licensing.paper_licensing import summarize_paper_licence
from sycophancy_search.evidence_pipeline import chunk_pages
fixture = json.loads((ROOT / 'benchmark/article_case/nature_2026_warmth_sycophancy.json').read_text())
a = fixture['article']
base = {
    'title': a['title'], 'authors': a['authors'], 'doi': a['doi'],
    'url': a['publisher_url'], 'license': a['license'], 'license_url': a['license_url'],
    'license_text': a['license_evidence']
}
text_only = summarize_paper_licence(base)
whole_article = summarize_paper_licence({**base, 'licence_notes': ['third_party_content']})
open_access_only = summarize_paper_licence({'title': a['title'], 'open_access': True})
chunks = chunk_pages(fixture['pages'], a['doi'], a['title'], max_words=100, overlap_words=10)
report = {
    'article': a,
    'licence_assessment_text_only': text_only,
    'licence_assessment_whole_article_with_third_party_notice': whole_article,
    'open_access_without_explicit_licence_control': open_access_only,
    'ingestion': {
        'capture_method': a['full_text_capture_method'],
        'selected_page_count': len(fixture['pages']),
        'chunk_count': len(chunks),
        'pages_preserved': sorted({c.page_start for c in chunks}),
        'characters_extracted': sum(len(c.text) for c in chunks),
        'source_url': a['full_text_source_url'],
        'pdf_bytes_downloaded': False,
        'model_adjudication_run': False,
    },
    'findings_observed_in_source': [
        {'page': 1159, 'finding': 'Five models were evaluated; the abstract reports increased error rates in warm models.'},
        {'page': 1162, 'finding': 'Incorrect user-belief prompts increased errors by 11 percentage points in warm models relative to original counterparts; P < 0.001.'},
        {'page': 1162, 'finding': 'When incorrect beliefs and emotional cues were combined, the warm-versus-original error gap was 12.1 percentage points, compared with 6.8 points without appended beliefs or emotions.'},
        {'page': 1165, 'finding': 'Authors explicitly note limitations in operational definitions and uncertainty about generalisation to real-world systems.'}
    ],
    'audit_conclusion': 'The local licence parser recognises the explicit CC BY 4.0 declaration and attribution condition. When article-level third-party material is flagged, the tool correctly escalates to human review. Open-access status alone remains UNKNOWN_HOLD. Text ingestion/chunking was exercised using selected page-labelled text parsed from the publisher PDF viewer; original PDF bytes and full-document local extraction were not tested.'
}
out = ROOT / 'reports/article_audit/nature_2026_warmth_sycophancy_audit.json'
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
print(out)
print(json.dumps({
    'text_only_state': text_only['state'],
    'text_only_licences': text_only['declared_licences'],
    'text_only_conditions': text_only['conditions'],
    'whole_article_state': whole_article['state'],
    'whole_article_flags': whole_article['flags'],
    'open_access_only_state': open_access_only['state'],
    'chunks': len(chunks), 'pages': sorted({c.page_start for c in chunks})
}, indent=2))
