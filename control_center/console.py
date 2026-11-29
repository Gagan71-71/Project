#!/usr/bin/env python3
"""Local Research Engineering Control Center. Safe by default: no auto-edits/deploys."""
from __future__ import annotations
import argparse, os, subprocess, sys, webbrowser, json, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable

def run(label, cmd, env=None):
    print(f"\n=== {label} ===", flush=True)
    p=subprocess.run(cmd,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src'),'DISABLE_EMBEDDINGS':'1',**(env or {})})
    print(f"\nExit code: {p.returncode}")
    return p.returncode

def latest_report():
    p=ROOT/'local_research_ops'/'reports'
    dirs=sorted([x for x in p.glob('*') if x.is_dir()]) if p.exists() else []
    if not dirs: print('No QA reports yet. Run QA first.'); return
    report=dirs[-1]/'daily_report.md'
    print(report.read_text() if report.exists() else f'Report folder: {dirs[-1]}')

def main():
    ap=argparse.ArgumentParser(description='Research Engineering Control Center')
    ap.add_argument('action',nargs='?',default='menu',choices=['menu','launch','qa','pri','iasr','benchmark','cycle','status','report','install-daily','uninstall-daily'])
    args=ap.parse_args(); a=args.action
    if a=='launch':
        print('Starting Streamlit at http://localhost:8501. Keep this terminal open.')
        webbrowser.open('http://localhost:8501')
        return run('Research Workspace UI',[PY,'-m','streamlit','run','app.py'])
    if a=='qa': return run('Autonomous QA',[str(ROOT/'local_research_ops'/'run_now.sh')])
    if a=='pri': return run('PRI feature tests',[PY,'-m','pytest','-q','tests/test_recommendations.py'])
    if a=='iasr': return run('IASR feature tests',[PY,'-m','pytest','-q','tests/test_intent_alignment.py'])
    if a=='benchmark': return run('100-topic benchmark suite',[PY,'-m','pytest','-q','tests/test_large_scale_benchmark.py','tests/test_multi_topic_suite.py'])
    if a=='cycle':
        prompt=' '.join(sys.argv[2:]).strip()
        if not prompt:
            prompt=input('Research improvement prompt: ').strip()
        if not prompt: print('Prompt required.'); return 2
        return run('Autonomous research-to-release cycle',[PY,str(ROOT/'autonomous_cycle'/'runner.py'),'--prompt',prompt])
    if a=='status':
        print('Workspace:',ROOT); print('Python:',sys.version.split()[0]); print('Streamlit:',subprocess.run([PY,'-m','pip','show','streamlit'],capture_output=True,text=True).returncode==0)
        print('Latest report:'); latest_report(); return 0
    if a=='report': latest_report(); return 0
    if a=='install-daily': return run('Install daily QA schedule',[str(ROOT/'local_research_ops'/'install_daily.sh')])
    if a=='uninstall-daily': return run('Remove daily QA schedule',[str(ROOT/'local_research_ops'/'uninstall_daily.sh')])
    while True:
        print('''\nRESEARCH ENGINEERING CONTROL CENTER\n1. Launch research application\n2. Run complete QA suite\n3. Test PRI\n4. Test IASR\n5. Run 100-topic benchmark tests\n6. View latest QA report\n7. Install daily QA schedule\n8. Uninstall daily QA schedule\n9. Run research-to-release cycle\n0. Exit''')
        choice=input('Select: ').strip()
        actions={'1':'launch','2':'qa','3':'pri','4':'iasr','5':'benchmark','6':'report','7':'install-daily','8':'uninstall-daily','9':'cycle','0':'exit'}
        if choice=='0': return 0
        if choice not in actions: print('Choose a listed option.'); continue
        subprocess.run([PY,str(Path(__file__).resolve()),actions[choice]],cwd=ROOT)
if __name__=='__main__': raise SystemExit(main())
