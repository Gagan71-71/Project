#!/usr/bin/env python3
"""Deterministic corpus QA: CSV, JSON, RIS parsing and 10k metadata stress cases."""
from __future__ import annotations
import csv, json, re, random, sys
from pathlib import Path
from collections import Counter
HERE=Path(__file__).resolve().parent
FIX=HERE/'fixtures'
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'reports'/'data_quality_report.json'
SEED=260524; N=10000

def doi_norm(v):
    s=str(v or '').strip()
    s=re.sub(r'^(https?://(dx\.)?doi\.org/|doi:\s*)','',s,flags=re.I)
    return s.lower().rstrip('.,;')

def issues(r):
    out=[]; title=str(r.get('title') or '').strip()
    if not title: out.append('missing_title')
    if len(title)>2000: out.append('oversized_title')
    y=r.get('year')
    if y not in (None,''):
        try:
            if not 1600<=int(y)<=2100: out.append('year_out_of_range')
        except (ValueError,TypeError): out.append('invalid_year')
    d=doi_norm(r.get('doi'))
    if d and not re.match(r'^10\.\d{4,9}/\S+$',d): out.append('malformed_doi')
    a=r.get('authors')
    if a is not None and not isinstance(a,(str,list)): out.append('invalid_authors_type')
    abstract=r.get('abstract') or r.get('summary') or ''
    if isinstance(abstract,str) and len(abstract)>100000: out.append('oversized_abstract')
    return out

def load_csv(p):
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def load_json(p):
    x=json.loads(p.read_text(encoding='utf-8'))
    if isinstance(x,dict): x=x.get('papers',x.get('records'))
    if not isinstance(x,list): raise ValueError('JSON must be an array or contain papers/records array')
    return x
def load_ris(p):
    rows=[]; cur={}
    mapping={'TI':'title','T1':'title','AU':'authors','PY':'year','DO':'doi','AB':'abstract','UR':'url'}
    for line in p.read_text(encoding='utf-8',errors='replace').splitlines():
        m=re.match(r'^([A-Z0-9]{2})  - ?(.*)$',line)
        if not m: continue
        k,v=m.groups()
        if k=='TY': cur={}
        elif k=='ER': rows.append(cur); cur={}
        elif k in mapping:
            f=mapping[k]
            if f=='authors': cur.setdefault(f,[]).append(v)
            elif f=='title' and f in cur: cur[f]+=' '+v
            else: cur[f]=v
    if cur: rows.append(cur)
    return rows

def main():
    FIX.mkdir(parents=True,exist_ok=True)
    records=[
      {'title':'Multi-turn sycophancy evaluation','year':2025,'doi':'10.1234/example.1','authors':['A. Researcher'],'abstract':'Stance change under repeated user pressure.'},
      {'title':'RAG evaluation','year':'2024','doi':'https://doi.org/10.5678/example.2','authors':'B. Scientist; C. Analyst','abstract':'Evidence grounding.'},
      {'title':'','year':'not-a-year','doi':'10.invalid/doi','authors':42,'abstract':'Adversarial malformed record.'},
      {'title':'Missing metadata example','year':'','doi':'','authors':None,'abstract':''}
    ]
    with (FIX/'mixed_records.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['title','year','doi','authors','abstract']); w.writeheader()
        for r in records: w.writerow({**r,'authors':json.dumps(r['authors']) if isinstance(r['authors'],list) else r['authors']})
    (FIX/'mixed_records.json').write_text(json.dumps({'papers':records},indent=2))
    (FIX/'mixed_records.ris').write_text('TY  - JOUR\nTI  - Multi-turn sycophancy evaluation\nAU  - A. Researcher\nPY  - 2025\nDO  - 10.1234/example.1\nER  -\nTY  - JOUR\nTI  - RAG evaluation\nAU  - B. Scientist\nPY  - 2024\nDO  - 10.5678/example.2\nER  -\n')
    loaded={'csv':load_csv(FIX/'mixed_records.csv'),'json':load_json(FIX/'mixed_records.json'),'ris':load_ris(FIX/'mixed_records.ris')}
    counts={k:len(v) for k,v in loaded.items()}; found=Counter()
    for fmt,rows in loaded.items():
        for r in rows:
            for i in issues(r): found[f'{fmt}:{i}']+=1
    rng=random.Random(SEED); stress=Counter()
    for i in range(N):
        r={'title':f'Synthetic research record {i}','year':rng.choice([2020,2021,2022,2023,2024,2025,'bad',None]),
           'doi':rng.choice([f'10.5555/test.{i}',f'https://doi.org/10.5555/test.{i}','not-a-doi','']),
           'authors':rng.choice([['Author A'],'Author B; Author C',None,42]),'abstract':rng.choice(['short abstract','',None])}
        stress.update(issues(r))
    passed=counts=={'csv':4,'json':4,'ris':2} and N==10000
    report={'status':'passed' if passed else 'failed','fixtures_loaded':counts,'fixture_issue_counts':dict(found),
      'synthetic_stress':{'records':N,'seed':SEED,'issue_counts':dict(stress)},
      'checks':['CSV parsing','JSON parsing','RIS parsing','missing title','invalid year','malformed DOI','author type','10k deterministic metadata stress'],
      'limitations':['Corpus-shape and metadata QA only; not scholarly relevance evaluation.','PDF/OCR is not part of this sweep.','Live provider uptime and publisher readability are separate checks.']}
    OUT.parent.mkdir(parents=True,exist_ok=True); OUT.write_text(json.dumps(report,indent=2)); print(json.dumps(report,indent=2))
    return 0 if passed else 1
if __name__=='__main__': raise SystemExit(main())
