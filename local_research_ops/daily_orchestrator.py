#!/usr/bin/env python3
"""Scheduled QA runner. No source edits, auto-merge or auto-deploy."""
from __future__ import annotations
import json, os, subprocess, sys, datetime, pathlib, time
HERE=pathlib.Path(__file__).resolve().parent; ROOT=HERE.parent; REPORTS=HERE/'reports'; REPORTS.mkdir(exist_ok=True)
CFG=json.loads((HERE/'config.json').read_text()); stamp=datetime.datetime.now().astimezone().strftime('%Y%m%d_%H%M%S'); OUT=REPORTS/stamp; OUT.mkdir()
results=[]
def step(name,cmd,timeout=7200,extra_env=None):
    start=time.time(); env=os.environ.copy(); env['PYTHONPATH']=str(ROOT/'src'); env['DISABLE_EMBEDDINGS']='1'; env['OMP_NUM_THREADS']='1'
    if extra_env: env.update(extra_env)
    try:
        p=subprocess.run(cmd,cwd=ROOT,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
        status='passed' if p.returncode==0 else 'failed'; output=p.stdout; code=p.returncode
    except subprocess.TimeoutExpired as e:
        status='timeout'; output=(e.stdout or '')+'\nTIMEOUT'; code=124
    namefile=name.lower().replace(' ','_')+'.log'; (OUT/namefile).write_text(output or '')
    results.append({'stage':name,'status':status,'return_code':code,'seconds':round(time.time()-start,1),'log':namefile})
    return code
py=sys.executable
step('Full regression suite',[py,'-m','pytest','-q','tests'])
step('Python compilation',[py,'-m','compileall','-q','src','app.py'])
step('Corpus format and metadata sweep',[py,str(HERE/'data_quality_sweep.py'),str(OUT/'data_quality_report.json')])
# Separate feature-focused suites make regressions attributable.
step('PRI tests',[py,'-m','pytest','-q','tests/test_recommendations.py'])
step('IASR tests',[py,'-m','pytest','-q','tests/test_intent_alignment.py'])
step('Citation integrity and map tests',[py,'-m','pytest','-q','tests/test_citation_integrity_policy.py','tests/test_research_map.py'])
# Optional, bounded live test. Off by default; it makes external provider calls.
if CFG.get('run_live_provider_smoke',False):
    step('Live provider smoke',[py,'benchmark/run_100_topic_baseline.py','--out',str(OUT/'live_smoke'),'--iterations','1','--per-provider',str(CFG.get('max_live_records_per_provider',10)),'--limit','3','--disable-embeddings','--disable-reranker'],timeout=3600)
failed=[x for x in results if x['status']!='passed']
summary={'run_id':stamp,'started_local':datetime.datetime.now().astimezone().isoformat(),'overall_status':'attention_required' if failed else 'checks_passed','stages':results,
 'production_changes':'none','scope':'Offline regression, feature tests, compile check and synthetic data-format/metadata QA. Live provider smoke is optional and disabled by default.',
 'quality_caveat':'Passing software tests does not establish literature recall, relevance, semantic alignment, citation support or completeness.'}
(OUT/'summary.json').write_text(json.dumps(summary,indent=2))
lines=[f'# Autonomous Research QA — {stamp}','',f"**Overall:** {summary['overall_status']}",'','## Stages']
lines += [f"- {x['stage']}: **{x['status']}** ({x['seconds']}s); log `{x['log']}`" for x in results]
lines += ['','## Boundaries','- No production files changed.','- No automatic code generation, merge or deployment.','- Live provider test is opt-in.','- Human-labelled relevance benchmarks remain a separate acceptance gate.']
(OUT/'daily_report.md').write_text('\n'.join(lines)); print(json.dumps(summary,indent=2)); sys.exit(1 if failed else 0)
