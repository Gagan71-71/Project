"""Provisional seed-label retrieval metrics; unjudged results remain unjudged."""
from __future__ import annotations
import argparse,csv,json,math,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def norm(s): return re.sub(r'[^a-z0-9]+',' ',str(s or '').lower()).strip()
def dcg(labels,k): return sum((2**v-1)/math.log2(i+2) for i,v in enumerate(labels[:k]))
def metrics(ranked, gold, ks=(10,20,50)):
    rel_total=sum(v==2 for v in gold.values()); judged=[]
    for r in ranked:
        key=norm(r['title']); label=gold.get(key)
        judged.append({'title':r['title'],'rank':r['rank'],'label':label})
    result={'retrieved_records':len(ranked),'gold_titles':len(gold),'judged_retrieved':sum(x['label'] is not None for x in judged),
            'unjudged_retrieved':sum(x['label'] is None for x in judged),'relevant_gold_pool':rel_total}
    for k in ks:
        top=judged[:k]; jt=[x for x in top if x['label'] is not None]; labels=[int(x['label']) for x in jt]
        relevant=sum(x['label']==2 for x in jt)
        result[f'judged_coverage@{k}']=round(len(jt)/min(k,len(top)),4) if top else None
        result[f'P@{k}_judged_only']=round(relevant/len(jt),4) if jt else None
        result[f'Recall@{k}_seed_pool']=round(relevant/rel_total,4) if rel_total else None
        ideal=sorted((v for v in gold.values()),reverse=True)[:min(k,len(jt))]
        result[f'nDCG@{k}_judged_only']=round(dcg(labels,k)/dcg(ideal,k),4) if ideal and dcg(ideal,k)>0 else None
    positions=[x['rank'] for x in judged if x['label']==2]
    result['MRR_first_relevant']=round(1/min(positions),4) if positions else 0.0
    return result

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--output',default='provisional_retrieval_metrics.json'); a=ap.parse_args()
    with (ROOT/'data/gold_labels.csv').open(encoding='utf-8-sig',newline='') as f: gr=list(csv.DictReader(f))
    gold={norm(x['title']):int(x['label']) for x in gr if x.get('label','').strip() in {'0','1','2'}}
    sources={
      'Engine':(ROOT/'benchmark/input/engine_results_57.csv','title'),
      'Consensus':(ROOT/'benchmark/input/consensus_50.csv','Paper'),
      'Scopus':(ROOT/'benchmark/input/scopus_133_screened.csv','Title')}
    out={'protocol':'Exact normalized-title matching against data/gold_labels.csv; labels are provisional seed labels, not independently adjudicated.',
         'gold_label_count':len(gold),'gold_label_distribution':{str(v):sum(x==v for x in gold.values()) for v in (0,1,2)},'systems':{}}
    for name,(path,title_col) in sources.items():
        with path.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
        ranked=[{'rank':i+1,'title':r.get(title_col,'')} for i,r in enumerate(rows)]
        out['systems'][name]=metrics(ranked,gold)
    out['limitations']=['The seed set has only 12 labels and no recorded second-reviewer adjudication.',
      'Exact normalized-title matching misses title variants and therefore undercounts judged coverage.',
      'Unjudged results are not treated as irrelevant. P@K and nDCG are conditional on judged retrieved records.',
      'Recall is only against this small seed pool, not global recall.',
      'No statistically defensible platform superiority claim is supported.']
    Path(a.output).write_text(json.dumps(out,indent=2),encoding='utf-8'); print(json.dumps(out,indent=2))
if __name__=='__main__': main()
