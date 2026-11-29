"""Run a real network link audit; explicitly refuses to call <10k unique URLs a 10k test."""
from __future__ import annotations
import argparse,csv,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from sycophancy_search.browser_compatibility import normalize_url,tier1

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--input',required=True); ap.add_argument('--output',default='live_scale.json'); ap.add_argument('--min-unique',type=int,default=10000); ap.add_argument('--timeout',type=float,default=5); ap.add_argument('--concurrency',type=int,default=50); a=ap.parse_args()
    with Path(a.input).open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    urls=[]
    for r in rows:
        raw=r.get('url','')
        if raw:
            try: urls.append(normalize_url(raw))
            except ValueError: pass
    urls=sorted(set(urls)); hosts={__import__('urllib.parse',fromlist=['urlsplit']).urlsplit(u).hostname for u in urls}
    if len(urls)<a.min_unique:
        report={'status':'NOT_RUN_INSUFFICIENT_UNIQUE_URLS','unique_urls':len(urls),'required_unique_urls':a.min_unique,'allowlisted_hosts':sorted(hosts),'message':'Input corpus does not contain enough unique URLs. No duplication or synthetic endpoints are used to inflate the count.'}
    else:
        result=tier1(urls,hosts,a.concurrency,a.timeout,5,1024)
        report={'status':'COMPLETED_LIVE_NETWORK_ATTEMPT','unique_urls':len(urls),'allowlisted_hosts':sorted(hosts),'reachable':sum(x.get('http_state')=='reachable' for x in result),'unknown_or_rejected':sum(x.get('http_state')!='reachable' for x in result),'results':result,'note':'DNS and HTTP results are environment-dependent. Reachability does not prove bibliographic identity.'}
    Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
if __name__=='__main__': main()
