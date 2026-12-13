import json
from pathlib import Path
from sycophancy_search.disagreement_engine import compare_findings

ROOT=Path(__file__).resolve().parents[1]
CASES=json.loads((ROOT/'benchmark/disagreement/synthetic_50_cases.json').read_text())

import pytest
@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"]+"-"+c["scenario"].replace(" ","_"))
def test_synthetic_case_matches_expected_audit_classification(case):
    result=compare_findings(case['study_a'],case['study_b'])
    assert result['classification'] == case['expected'], json.dumps({"case":case,"actual":result},indent=2)

def test_real_literature_inventory_has_32_source_linked_effect_records():
    cases=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())
    assert len(cases)==32
    assert all(c['source_url'].startswith('https://') and c['doi'] for c in cases)
    assert all(c['audit_status']=='SOURCE_TABLE_TRANSCRIBED_AND_RULE_CHECKED_NOT_EXPERT_ADJUDICATED' for c in cases)

def test_missing_study_record_abstains():
    result=compare_findings({'study_id':'A','finding':'','direction':'positive'}, {'study_id':'B','finding':'Result','direction':'negative'})
    assert result['classification']=='insufficient_information'

def test_outcome_mismatch_never_becomes_direct_conflict():
    a={"study_id":"A","finding":"x","direction":"positive","population":"adult","intervention":"x","comparator":"y","outcome":"pain","timeframe":"12w","design":"rct","measurement":"scale"}
    b={**a,"study_id":"B","direction":"negative","outcome":"mobility"}
    assert compare_findings(a,b)['classification']=='not_comparable'

REAL_CASES=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())

@pytest.mark.parametrize("case", REAL_CASES, ids=lambda c: c["id"]+"-"+c["study_effect"].replace(" ","_"))
def test_each_real_literature_case_matches_published_ci_directional_triage(case):
    from sycophancy_search.disagreement_engine import classify_effect_pair
    actual=classify_effect_pair(case['original_effect'],case['original_ci_95'],case['replication_pooled_effect'],case['replication_ci_95'])['classification']
    assert actual == case['expected_statistical_pattern'], json.dumps({"case":case,"actual":actual},indent=2)

def test_real_case_inventory_has_valid_published_confidence_intervals():
    cases=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())
    for c in cases:
        for key in ('original_ci_95','replication_ci_95'):
            lo,hi=c[key]
            assert isinstance(lo,(int,float)) and isinstance(hi,(int,float)) and lo <= hi

def test_independent_effect_difference_test_detects_separated_estimates():
    from sycophancy_search.disagreement_engine import compare_independent_effects
    result = compare_independent_effects(0.50, [0.40, 0.60], 0.10, [0.00, 0.20])
    assert result['status'] == 'estimated'
    assert result['evidence_of_difference_at_0_05'] is True
    assert result['difference_ci_95'][0] > 0

def test_independent_effect_difference_test_does_not_call_non_significance_equivalence():
    from sycophancy_search.disagreement_engine import compare_independent_effects
    result = compare_independent_effects(0.20, [0.00, 0.40], 0.15, [-0.05, 0.35])
    assert result['status'] == 'estimated'
    assert result['evidence_of_difference_at_0_05'] is False
    assert 'does not establish equivalence' in result['interpretation']

def test_independent_effect_difference_test_abstains_for_dependent_estimates():
    from sycophancy_search.disagreement_engine import compare_independent_effects
    result = compare_independent_effects(0.5, [0.4, 0.6], 0.1, [0.0, 0.2], independent=False)
    assert result['status'] == 'not_estimable'
    assert 'covariance' in result['reason']

def test_all_30_many_labs_effect_pairs_are_statistically_estimable_under_declared_independence_assumption():
    from sycophancy_search.disagreement_engine import compare_independent_effects
    cases=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())
    results=[compare_independent_effects(c['original_effect'],c['original_ci_95'],c['replication_pooled_effect'],c['replication_ci_95']) for c in cases]
    assert len(results)==32
    assert all(r['status']=='estimated' for r in results)
    assert all('does not establish equivalence' in r['interpretation'] or r['evidence_of_difference_at_0_05'] for r in results)

def test_benjamini_hochberg_adjustment_is_monotonic_in_ranked_p_values():
    from sycophancy_search.disagreement_engine import benjamini_hochberg
    raw=[0.01,0.04,0.03,0.002]
    adj=benjamini_hochberg(raw)
    assert len(adj)==4
    assert all(0 <= p <= 1 for p in adj)
    assert adj[3] <= adj[0] <= adj[2] <= adj[1]

def test_real_literature_inventory_includes_both_construing_actions_subgroups():
    effects={c['study_effect'] for c in REAL_CASES}
    assert 'Construing actions as choices — WEIRD samples' in effects
    assert 'Construing actions as choices — less WEIRD samples' in effects
    assert len(REAL_CASES)==32
