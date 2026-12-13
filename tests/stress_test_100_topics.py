"""Offline 100-topic smoke test using transparent synthetic records; not live retrieval."""
import csv, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from sycophancy_search.ranker import score_papers

def main():
    with (ROOT/'benchmark/topic_suite/topic_suite_100_v1.csv').open(encoding='utf-8-sig') as f:
        topics=list(csv.DictReader(f))
    failures=[]; scored_count=0
    for topic in topics:
        q=topic['query']
        direct={'title':q,'abstract':f'This empirical study evaluates {q} and reports methods, results, and limitations.'}
        decoy={'title':'Sycophancy in large language models','abstract':'This paper studies agreement behavior in AI assistants and user pressure.'}
        rows=score_papers([decoy,direct],q); scored_count+=len(rows)
        by={x['title']:x for x in rows}
        if by[q]['relevance_band']!='direct' or by[decoy['title']]['relevance_band']=='direct':
            failures.append({'topic_id':topic['topic_id'],'query':q,
                'direct_label':by[q]['relevance_band'],'decoy_label':by[decoy['title']]['relevance_band']})
    print({'topics':len(topics),'synthetic_records_scored':scored_count,
           'direct_topic_passes':len(topics)-len(failures),'failures':len(failures),
           'test_type':'synthetic exact-anchor smoke test; not live search or semantic paraphrase validation'})
    if failures: print(failures[:20]); raise SystemExit(1)
if __name__=='__main__': main()
