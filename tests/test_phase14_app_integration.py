from pathlib import Path
import ast

ROOT=Path(__file__).resolve().parents[1]


def test_app_registers_access_evidence_page_and_its_workflows():
    source=(ROOT/'app.py').read_text(encoding='utf-8')
    tree=ast.parse(source)
    assert 'Access & Evidence' in source
    assert 'resolve_paper_access' in source
    assert 'map_reduce_documents' in source
    assert 'synthesize_evidence_with_model' in source
    assert 'check_paper_currency' in source
    assert 'FULL_TEXT_LOCATION_FOUND' in (ROOT/'src/sycophancy_search/access_resolver.py').read_text()


def test_daily_monitor_includes_bounded_doi_currency_checks():
    source=(ROOT/'scripts/run_project_monitor.py').read_text(encoding='utf-8')
    assert 'check_paper_currency' in source
    assert '[:50]' in source
    assert 'publication_currency_check' in source


def test_access_and_currency_modules_do_not_bypass_login_or_paywalls():
    access=(ROOT/'src/sycophancy_search/access_resolver.py').read_text(encoding='utf-8').lower()
    assert 'authentication_bypass": false' in access
    assert 'license_clearance' in access
