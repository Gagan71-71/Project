"""Conservative parser for publisher/repository licence evidence; no legal clearance."""
from __future__ import annotations
import argparse,json,re,socket,ipaddress,time
from urllib.parse import urljoin,urlsplit
import requests
from html.parser import HTMLParser
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from sycophancy_search.licensing.paper_licensing import summarize_paper_licence
from sycophancy_search.browser_compatibility import normalize_url,validate_host

class LicenceHTML(HTMLParser):
    def __init__(self): super().__init__(); self.evidence=[]; self.links=[]
    def handle_starttag(self,tag,attrs):
        d={k.lower():v or '' for k,v in attrs}
        if tag.lower()=='meta' and d.get('name','').lower() in {'citation_license','dc.rights','dcterms.rights','license','licence'}:
            self.evidence.append(d.get('content',''))
        if tag.lower()=='link' and 'license' in d.get('rel','').lower().split(): self.links.append(d.get('href',''))

def inspect_page(page):
    p=LicenceHTML(); p.feed(page.get('html',''))
    evidence=[x for x in p.evidence+p.links if x]
    body=re.sub(r'<[^>]+>',' ',page.get('html',' ')); body=re.sub(r'\s+',' ',body)
    # Only take a licence declaration when explicit CC text or a canonical CC licence URI is present.
    cc=[]
    # Prefer explicit metadata/rel=license evidence. Only inspect body text when no
    # machine-readable declaration exists, and only for a compact licence identifier.
    for value in evidence:
        if re.search(r'creativecommons\.org/licenses/',value,re.I) or re.search(r'CC\s+BY(?:\s|[-\u2011])',value,re.I): cc.append(value)
    if not cc:
        match=re.search(r'CC\s+BY(?:[-\s](?:NC|ND|SA)){0,2}\s+\d\.\d',body,re.I)
        if match: cc.append(match.group(0))
    normalized=[]
    for value in cc:
        uri=re.search(r'creativecommons\.org/licenses/([a-z-]+)/([0-9]\.[0-9])',value,re.I)
        if uri:
            family=uri.group(1).upper().replace('BY','BY')
            normalized.append('CC '+family.replace('-', '-')+' '+uri.group(2))
        else:
            token=re.search(r'CC\s+BY(?:[-\s](?:NC|ND|SA)){0,2}\s+\d\.\d',value,re.I)
            if token: normalized.append(token.group(0))
    summary=summarize_paper_licence({'license':normalized}) if normalized else summarize_paper_licence({})
    third_party=bool(re.search(r'reproduced with permission|courtesy of|©\s*\d{4}|all rights reserved|used with permission|adapted from',body,re.I))
    return {'case_id':page.get('case_id'),'url':page.get('url'),'declared_evidence':evidence,
            'licence_state':summary['state'],'declared_licences':summary['declared_licences'],
            'conditions':summary['conditions'],'third_party_material_review_flag':third_party,
            'third_party_review_note':'Manual figure/table/image credit-line review required; this parser does not establish rights.' if third_party else 'No obvious credit-line phrase detected; absence is not proof of no third-party material.',
            'disclaimer':summary['disclaimer']}

def fetch_live(url,allow_hosts,timeout=10,max_bytes=1_000_000):
    current=normalize_url(url); history=[]
    for _ in range(6):
        host=urlsplit(current).hostname or ''; validate_host(host,allow_hosts)
        response=requests.get(current,headers={'User-Agent':'IndependentResearchWorkspace-LicenceAudit/1.0','Accept':'text/html'},timeout=timeout,allow_redirects=False,stream=True)
        if response.status_code in (301,302,303,307,308):
            loc=response.headers.get('location'); response.close()
            if not loc: raise ValueError('redirect missing Location header')
            current=normalize_url(urljoin(current,loc)); history.append(current); continue
        response.raise_for_status(); chunks=[]; total=0
        for chunk in response.iter_content(16384):
            total+=len(chunk)
            if total>max_bytes: response.close(); raise ValueError('publisher page exceeds 1 MB limit')
            chunks.append(chunk)
        ctype=response.headers.get('content-type',''); status=response.status_code; final=response.url; response.close()
        if 'html' not in ctype.lower(): raise ValueError('response is not HTML')
        return b''.join(chunks).decode('utf-8','replace'),{'http_status':status,'final_url':final,'content_type':ctype,'redirects':history}
    raise ValueError('redirect limit exceeded')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--input',required=True); ap.add_argument('--output',default='licence_probe.json'); ap.add_argument('--live',action='store_true'); ap.add_argument('--allow-host',action='append',default=[]); a=ap.parse_args()
    pages=json.loads(Path(a.input).read_text(encoding='utf-8')); results=[]; live_evidence=[]
    for page in pages:
        current=dict(page)
        if a.live:
            try:
                html,meta=fetch_live(page['url'],set(x.lower() for x in a.allow_host)); current['html']=html; current['fetch_metadata']=meta
                live_evidence.append({'case_id':page.get('case_id'),'url':page['url'],'fetch':meta,'html_sha256':__import__('hashlib').sha256(html.encode()).hexdigest(),'fetched_unix':int(time.time())})
            except Exception as exc:
                results.append({'case_id':page.get('case_id'),'url':page.get('url'),'licence_state':'NOT_VERIFIED','fetch_error':type(exc).__name__+': '+str(exc)[:300]}); continue
        results.append(inspect_page(current))
    report={'mode':'live_allowlisted_fetch' if a.live else 'fixture_or_saved_HTML_parse','records':len(results),'results':results,'live_fetch_evidence':live_evidence,
            'limitations':['Fixture mode parses saved HTML; live mode fetches only explicitly allowlisted HTTPS publisher/repository hosts and archives URL, timestamp, response headers and HTML hash.',
            'A publisher page statement is not legal clearance. Third-party rights require human inspection.',
            'Live mode requires explicit exact-host allowlisting and validates every redirect host.']}
    Path(a.output).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'records':len(results),'states':{s:sum(x['licence_state']==s for x in results) for s in sorted({x['licence_state'] for x in results})},'third_party_flags':sum(x.get('third_party_material_review_flag',False) for x in results)},indent=2))
if __name__=='__main__': main()
