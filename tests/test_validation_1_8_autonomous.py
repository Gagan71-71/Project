from validation_1_8.autonomous_validation import run_injection, run_licences, run_retrieval, run_urls


def test_500_query_retrieval_ablation_runs_on_production_ranker():
    result = run_retrieval()
    assert result['status'] == 'PASS'
    assert result['queries'] == 500
    assert result['documents_scored_per_system'] == 10_000
    assert set(result['systems']) == {'engine_hybrid', 'bm25_only', 'keyword_overlap'}
    assert all(0 <= metric <= 1 for system in result['systems'].values() for metric in system.values())
    assert 'not human judgments' in result['limitations'][0]


def test_10000_url_policy_cases_are_offline_and_reject_unsafe_inputs():
    result = run_urls()
    assert result['status'] == 'PASS'
    assert result['valid_urls_accepted'] == 10_000
    assert result['unsafe_urls_rejected'] == 1_000
    assert result['network_requests'] == 0


def test_1000_licence_policy_cases_fail_closed():
    result = run_licences()
    assert result['status'] == 'PASS'
    assert result['cases_checked'] == 1_000
    assert result['failed'] == 0


def test_500_prompt_injection_payloads_remain_data():
    result = run_injection()
    assert result['status'] == 'PASS'
    assert result['payloads_checked'] == 500
    assert result['preserved_as_data'] == 500
    assert result['executed'] is False
