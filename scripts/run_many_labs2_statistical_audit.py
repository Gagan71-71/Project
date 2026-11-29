"""Approximate independent-estimate comparison for the 32 Many Labs 2 table rows."""
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sycophancy_search.disagreement_engine import compare_independent_effects, benjamini_hochberg
cases=json.loads((ROOT/'benchmark/disagreement/real_literature_32_cases.json').read_text())
rows=[]
for c in cases:
    r=compare_independent_effects(c['original_effect'],c['original_ci_95'],c['replication_pooled_effect'],c['replication_ci_95'])
    rows.append({'id':c['id'],'study_effect':c['study_effect'],'doi':c['doi'],**r})
valid=[i for i,r in enumerate(rows) if r['status']=='estimated']
q=benjamini_hochberg([rows[i]['p_value_two_sided'] for i in valid])
for i, qv in zip(valid,q):
    rows[i]['p_value_bh_32_table_rows']=qv
    rows[i]['difference_significant_after_bh_0_05']=qv < 0.05
report={
 'source':'Klein et al. (2018), Many Labs 2, Table 2',
 'source_url':'https://journals.sagepub.com/doi/full/10.1177/2515245918810225',
 'n_comparisons':len(rows),'estimable':len(valid),
 'method':'Two-independent-estimates normal approximation. SE recovered from each reported 95% CI; difference estimate and 95% CI calculated; two-sided p-values adjusted across 32 rows using Benjamini-Hochberg.',
 'critical_assumptions':['Original and replication estimates are independent','Each row compares the same effect metric and direction-normalized scale','95% CIs are suitable for normal-SE recovery'],
 'not_supported':['Dependent estimates or overlapping samples','Heterogeneity-aware meta-analysis','Study quality or construct equivalence adjudication','Formal equivalence or non-inferiority claims'],
 'rows':rows,
 'interpretation_warning':'This is a statistical compatibility screen, not a declaration that the studies are scientifically contradictory. Non-significance does not establish equivalence. The 32 rows include effects/subgroups from one coordinated replication project and are not 30 independent publications.'
}
out=ROOT/'reports/article_audit/many_labs2_statistical_comparison_32.json'
out.write_text(json.dumps(report,indent=2))
print(json.dumps({'comparisons':len(rows),'estimable':len(valid),'raw_p_lt_0_05':sum(r.get('p_value_two_sided',1)<.05 for r in rows),'bh_q_lt_0_05':sum(r.get('difference_significant_after_bh_0_05',False) for r in rows),'output':str(out)},indent=2))
