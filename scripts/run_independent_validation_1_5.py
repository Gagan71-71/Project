"""Reproduce the synthetic and real-data disagreement validation inventory."""
from __future__ import annotations
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from sycophancy_search.disagreement_engine import compare_findings, classify_effect_pair
synthetic=json.loads((ROOT/'benchmark/disagreement/synthetic_50_cases.json').read_text())
real=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())
syn=[]
for c in synthetic:
    actual=compare_findings(c['study_a'],c['study_b'])['classification']
    syn.append({'id':c['id'],'scenario':c['scenario'],'expected':c['expected'],'actual':actual,'passed':actual==c['expected']})
rea=[]
for c in real:
    actual=classify_effect_pair(c['original_effect'],c['original_ci_95'],c['replication_pooled_effect'],c['replication_ci_95'])['classification']
    rea.append({'id':c['id'],'study_effect':c['study_effect'],'expected':c['expected_statistical_pattern'],'actual':actual,'passed':actual==c['expected_statistical_pattern'],'source_doi':c['doi'],'source_table':c['source_table'],'label_status':c['audit_status']})
report={
 'release':'Validation 1.5',
 'synthetic':{'total':len(syn),'passed':sum(x['passed'] for x in syn),'failed':sum(not x['passed'] for x in syn),'cases':syn},
 'real_literature':{'total':len(rea),'passed':sum(x['passed'] for x in rea),'failed':sum(not x['passed'] for x in rea),'cases':rea,
   'source':'Klein et al. (2018), Many Labs 2, Table 2, DOI 10.1177/2515245918810225',
   'source_verification':'Publisher full text inspected; all 32 Table 2 display rows represented, including four subgroup expansions. This is source-table transcription plus deterministic CI-direction rule checking, not independent expert adjudication.',
   'interpretation_limit':'These are original-versus-replication directional patterns, not 32 independent scientific contradictions. CI overlap/direction rules are descriptive triage and do not establish equivalence or a formal difference test.'},
 'acceptance':{'all_synthetic_expected_labels_match':all(x['passed'] for x in syn),'all_real_directional_labels_match':all(x['passed'] for x in rea),'expert_adjudication_complete':False,'live_provider_http_tests_run':False,'full_pdf_bytes_ingested_for_nature_article':False}
}
out=ROOT/'reports/validation_1_5/independent_case_audit.json'
out.write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k in ('release','synthetic','real_literature','acceptance') and k!='synthetic' and k!='real_literature'},indent=2))
print('SYNTHETIC',report['synthetic']['passed'],'/',report['synthetic']['total'])
print('REAL',report['real_literature']['passed'],'/',report['real_literature']['total'])
