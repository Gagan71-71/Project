"""Live DOI registry and HTTPS landing-page audit. Requires outbound network."""
from __future__ import annotations
import argparse, csv, json, sys, time
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.link_validation import verify_doi, title_similarity
from sycophancy_search.browser_compatibility import normalize_url, tier1


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--input',required=True); ap.add_argument('--limit',type=int,default=20)
    ap.add_argument('--output',default='live_citation_audit.json')
    ap.add_argument('--timeout',type=float,default=8)
    a=ap.parse_args(); path=Path(a.input)
    with path.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))[:a.limit]
    start=time.time(); output=[]; url_items=[]; url_map={}
    for i,r in enumerate(rows):
        title=str(r.get('title') or r.get('Paper') or r.get('Title') or '')
        doi=str(r.get('doi') or r.get('DOI') or '').strip()
        url=str(r.get('url') or r.get('Consensus URL') or r.get('Link') or '').strip()
        doi_result=verify_doi(doi,title,timeout=a.timeout) if doi else {'doi_status':'missing','doi':''}
        normalized=''
        if url:
            try:
                normalized=normalize_url(url)
                host=urlsplit(normalized).hostname
                url_items.append(normalized); url_map[normalized]=host
            except ValueError as exc:
                pass
        output.append({'row':i+1,'title':title,'doi':doi,'doi_result':doi_result,'url':url,
                       'url_normalized':normalized,'url_status':'pending' if normalized else ('rejected_or_invalid' if url else 'missing')})
    hosts=sorted(set(url_map.values()))
    # Explicitly allowlist only exact hosts present in the input. Every redirect is revalidated.
    url_results=tier1(sorted(set(url_items)),set(hosts),concurrency=4,timeout=a.timeout,max_redirects=5,max_bytes=2048) if url_items else []
    by_url={x['url']:x for x in url_results}
    for item in output:
        if item['url_normalized']:
            item['url_check']=by_url.get(item['url_normalized'],{'http_state':'not_run'})
            item['url_status']=item['url_check'].get('http_state','unknown')
    counts={}
    for x in output:
        k=x['doi_result'].get('doi_status','unknown'); counts[k]=counts.get(k,0)+1
    report={'schema_version':'1.0','run_mode':'live_network_attempt','started_unix':int(start),
            'elapsed_seconds':round(time.time()-start,2),'input_file':str(path),'records_checked':len(output),
            'allowlisted_hosts_from_input':hosts,'doi_status_counts':counts,
            'url_status_counts':{k:sum(x['url_status']==k for x in output) for k in sorted({x['url_status'] for x in output})},
            'records':output,
            'interpretation':'A live registry response with title match is evidence of DOI identity. Network errors are unknown. HTTP reachability is not proof of article identity or CORS.'}
    Path(a.output).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'records_checked':len(output),'doi_status_counts':counts,'url_status_counts':report['url_status_counts'],'elapsed_seconds':report['elapsed_seconds']},indent=2))
if __name__=='__main__': main()
