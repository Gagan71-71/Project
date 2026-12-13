"""Prepare independent blinded reviewer sheets from the pooled top-50 candidate set."""
import csv
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'benchmark/equal_top50_review/common_pool_blind_human_review.csv'
out=ROOT/'benchmark/validation_1_7_adjudication'; out.mkdir(parents=True,exist_ok=True)
rows=list(csv.DictReader(source.open(encoding='utf-8-sig')))
fields=['case_id','title','abstract_or_takeaway','year','authors','label_0_1_2','rationale','adjudicated_label','adjudication_rationale']
for reviewer in ('A','B'):
    with (out/f'reviewer_{reviewer}_blind.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for r in rows:
            w.writerow({'case_id':r['review_id'],'title':r['title'],'abstract_or_takeaway':r.get('abstract_or_takeaway',''),
                        'year':r.get('year',''),'authors':r.get('authors',''),'label_0_1_2':'','rationale':''})
print(f'Created two independent blank reviewer sheets with {len(rows)} pooled records each.')
