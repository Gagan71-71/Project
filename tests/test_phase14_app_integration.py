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


def test_research_graph_is_wired_into_project_research_map():
    source=(ROOT/'app.py').read_text(encoding='utf-8')
    tree=ast.parse(source)
    panel=(ROOT/'src/sycophancy_search/ui_panels/research_graph_panel.py').read_text(encoding='utf-8')
    assert 'research_graph_panel.render(' in source
    assert 'ResearchMapStore' in panel
    assert 'ResearchMapService' in panel
    assert 'Research graph' in source
    assert 'Suggested search directions' in panel
    assert 'Export research map Mermaid' in panel
    # The publication-status action must remain outside the refresh-button branch;
    # otherwise Streamlit reruns hide it before the user can click it.
    refresh_branch=next(node for node in ast.walk(tree) if isinstance(node,ast.If)
        and isinstance(node.test,ast.Call) and getattr(node.test.func,'attr',None)=='button'
        and node.test.args and isinstance(node.test.args[0],ast.Constant)
        and node.test.args[0].value=='Refresh literature snapshot and citation graph')
    nested_text=[node.args[0].value for node in ast.walk(refresh_branch)
        if isinstance(node,ast.Call) and getattr(node.func,'attr',None)=='button'
        and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str)]
    assert 'Check saved papers for publication updates' not in nested_text
