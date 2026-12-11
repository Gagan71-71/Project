"""Score completed dual-reviewer pooled relevance labels; refuses incomplete adjudication."""
from __future__ import annotations
import argparse,csv,json,math,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def norm(s): return re.sub(r'[^a-z0-9]+',' ',str(s or '').lower()).strip()
def kappa(a,b):
    n=len(a)
    if not n:return None
    po=sum(x==y for x,y in zip(a,b))/n
    cats=(0,1,2); pa={c:sum(x==c for x in a)/n for c in cats}; pb={c:sum(x==c for x in b)/n for c in cats}
    pe=sum(pa[c]*pb[c] for c in cats)
    return None if pe==1 else (po-pe)/(1-pe)
def dcg(xs,k):return sum((2**v-1)/math.log2(i+2) for i,v in enumerate(xs[:k]))
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--reviewer-a',required=True); ap.add_argument('--reviewer-b',required=True); ap.add_argument('--output',default='adjudicated_metrics.json'); a=ap.parse_args()
    A={r['case_id']:r for r in csv.DictReader(open(a.reviewer_a,encoding='utf-8-sig'))}; B={r['case_id']:r for r in csv.DictReader(open(a.reviewer_b,encoding='utf-8-sig'))}
    only_a=sorted(set(A)-set(B)); only_b=sorted(set(B)-set(A))
    ids=sorted(set(A)&set(B)); missing=[]; labels={}; aa=[];bb=[]
    if only_a or only_b:
        report={'status':'INCOMPLETE_ADJUDICATION','paired_cases':len(ids),'reviewer_a_only':len(only_a),'reviewer_b_only':len(only_b),'examples_a_only':only_a[:10],'examples_b_only':only_b[:10],
                'message':'Reviewer sheets do not contain identical case IDs. No final quality metrics calculated.'}
        Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2)); return
    for cid in ids:
        ra,rb=A[cid],B[cid]; la=(ra.get('label_0_1_2') or '').strip(); lb=(rb.get('label_0_1_2') or '').strip()
        if la not in {'0','1','2'} or lb not in {'0','1','2'}: missing.append(cid); continue
        aa.append(int(la));bb.append(int(lb))
        if la==lb: labels[norm(ra['title'])]=int(la)
        else:
            adj=(ra.get('adjudicated_label') or rb.get('adjudicated_label') or '').strip()
            if adj not in {'0','1','2'}: missing.append(cid+' (adjudication required)')
            else: labels[norm(ra['title'])]=int(adj)
    if missing:
        report={'status':'INCOMPLETE_ADJUDICATION','paired_cases':len(ids),'fully_reviewed_pairs':len(aa),'missing_or_unadjudicated':len(missing),'examples':missing[:20],
                'message':'No final quality metrics calculated. Both reviewers must label every pooled record; disagreements need a third adjudication label.'}
        Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2)); return
    sources={'Engine':ROOT/'benchmark/equal_top50_review/engine_top50.csv','Consensus':ROOT/'benchmark/equal_top50_review/consensus_top50.csv','Scopus':ROOT/'benchmark/equal_top50_review/scopus_top50.csv'}
    systems={}
    for name,path in sources.items():
        rows=list(csv.DictReader(path.open(encoding='utf-8-sig'))); rows.sort(key=lambda x:int(x.get('original_rank') or 999999))
        labs=[labels.get(norm(r['title'])) for r in rows]
        if any(x is None for x in labs):
            systems[name]={'status':'INCOMPLETE_POOL_COVERAGE','unjudged':sum(x is None for x in labs)};continue
        rel_total=sum(v==2 for v in labels.values()); metrics={}
        for k in (10,20,50):
            top=labs[:k]; metrics[f'P@{k}']=sum(v==2 for v in top)/len(top) if top else None
            metrics[f'Recall@{k}_pooled']=sum(v==2 for v in top)/rel_total if rel_total else None
            ideal=sorted(labels.values(),reverse=True)[:min(k,len(top))]
            metrics[f'nDCG@{k}']=dcg(top,k)/dcg(ideal,k) if ideal and dcg(ideal,k)>0 else None
        first=next((i+1 for i,v in enumerate(labs) if v==2),None); metrics['MRR']=1/first if first else 0
        systems[name]={'status':'PASS','judged_records':len(labs),'metrics':{k:round(v,4) if v is not None else None for k,v in metrics.items()}}
    report={'status':'COMPLETED_DUAL_REVIEWER_BENCHMARK','reviewed_pairs':len(aa),'label_distribution':{str(c):sum(v==c for v in labels.values()) for c in (0,1,2)},
            'cohens_kappa':round(kappa(aa,bb),4) if kappa(aa,bb) is not None else None,'systems':systems,
            'protocol':'Two independent 0/1/2 reviewers. Disagreements require adjudicated_label 0/1/2 in either sheet. Metrics are against this pooled top-50 candidate set, not global recall.'}
    Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2))
if __name__=='__main__':main()
