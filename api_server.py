#!/usr/bin/env python3
"""Small authenticated REST API for controlled research-workspace integration.

Binds to localhost by default. For remote access, place behind an HTTPS reverse
proxy and set a strong RESEARCH_API_TOKEN. No mutating project endpoints exist.
"""
from __future__ import annotations
import json, os, sys, secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'src'))
try:  # same local, git-ignored .env as app.py (SYCO_PUBLIC_EGRESS_PROXY, model keys);
    from dotenv import load_dotenv  # exported variables still take precedence
    load_dotenv(ROOT/'.env')
except ImportError:
    pass
from sycophancy_search.engine import run_search
from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.roadmap import MODES, build_roadmap
from sycophancy_search.evidence_intelligence import EvidenceIntelligence, OpenAICompatibleVerifier
from sycophancy_search.model_orchestration import (OpenAICompatibleClient, extract_scientific_evidence, explain_study_disagreement, model_assisted_iasr, model_assisted_pri)
from sycophancy_search.citation_graph import build_citation_graph

STORE=WorkspaceStore(os.getenv('RESEARCH_WORKSPACE_DATA','data/workspace'))
TOKEN=os.getenv('RESEARCH_API_TOKEN','').strip()

class Handler(BaseHTTPRequestHandler):
    server_version='ResearchWorkspaceAPI/1.2'
    def _send(self,status,payload):
        raw=json.dumps(payload,ensure_ascii=False,default=str).encode()
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(raw)
    def _auth(self):
        if not TOKEN: self._send(503,{'error':'RESEARCH_API_TOKEN is not configured'}); return False
        supplied=self.headers.get('Authorization','')
        if not secrets.compare_digest(supplied, 'Bearer '+TOKEN): self._send(401,{'error':'Unauthorized'}); return False
        return True
    def do_GET(self):
        if self.path=='/health': return self._send(200,{'status':'ok','service':'research-workspace-api','version':'1.2.0'})
        if not self._auth(): return
        if self.path=='/v1/projects':
            return self._send(200,{'projects':[{'id':p['id'],'name':p.get('name'),'updated_at':p.get('updated_at')} for p in STORE.list_projects()]})
        if self.path=='/v1/tools':
            return self._send(200,{'tools':['search_literature','list_projects','get_project_context','build_roadmap','verify_claim','extract_scientific_evidence','investigate_evidence_linked_contradiction','run_iasr','run_pri','get_citation_map']})
        return self._send(404,{'error':'Not found'})
    def do_POST(self):
        if not self._auth(): return
        try:
            if self.headers.get('Content-Type','').split(';',1)[0].strip().lower() != 'application/json':
                return self._send(415,{'error':'Content-Type must be application/json'})
            try: size=int(self.headers.get('Content-Length','0'))
            except ValueError: return self._send(400,{'error':'Invalid Content-Length'})
            if size<=0 or size>2_000_000: return self._send(413,{'error':'Request body must be 1 byte to 2 MB'})
            body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict): return self._send(400,{'error':'JSON object required'})
            if self.path=='/v1/search':
                query=str(body.get('query','')).strip()
                if not query: return self._send(400,{'error':'query is required'})
                if len(query)>4000: return self._send(413,{'error':'query exceeds 4000 characters'})
                result=run_search(query,iterations=max(1,min(4,int(body.get('iterations',2)))),
                    per_provider=max(5,min(50,int(body.get('per_provider',20)))),use_citations=False,
                    use_embeddings=False,use_reranker=False,use_llm_verifier=False,verify_records=False,
                    top_k=max(1,min(50,int(body.get('top_k',20)))))
                return self._send(200,{'query':query,'papers':result.get('papers',[])[:50],
                    'errors':result.get('errors',[]),'warning':'Discovery results are not proof of completeness or scientific truth.'})
            if self.path=='/v1/project/context':
                project=STORE.get_project(str(body.get('project_id','')))
                return self._send(200,project)
            if self.path=='/v1/project/roadmap':
                project=STORE.get_project(str(body.get('project_id',''))); mode=str(body.get('mode',''))
                if mode not in MODES: return self._send(400,{'error':'Unsupported roadmap mode'})
                return self._send(200,build_roadmap(mode,project))
            if self.path=='/v1/evidence/verify':
                evidence=body.get('evidence')
                if not isinstance(evidence,list) or not evidence: return self._send(400,{'error':'non-empty evidence array required'})
                verifier=OpenAICompatibleVerifier()
                result=EvidenceIntelligence(verifier=verifier).assess_claim(str(body.get('claim','')),evidence,top_k=min(10,len(evidence)))
                return self._send(200,result)
            if self.path=='/v1/evidence/extract':
                pages=body.get('pages')
                if not isinstance(pages,list) or not pages: return self._send(400,{'error':'non-empty pages array required'})
                return self._send(200,extract_scientific_evidence(OpenAICompatibleClient(),pages))
            if self.path=='/v1/evidence/contradiction':
                for field in ('study_a','study_b','evidence_a','evidence_b'):
                    if not isinstance(body.get(field),dict if field.startswith('study_') else list):
                        return self._send(400,{'error':f'{field} has an invalid type'})
                return self._send(200,explain_study_disagreement(OpenAICompatibleClient(),body['study_a'],body['study_b'],body['evidence_a'],body['evidence_b']))
            if self.path=='/v1/iasr':
                if not isinstance(body.get('interpretations'),list) or not isinstance(body.get('papers'),list): return self._send(400,{'error':'interpretations and papers arrays are required'})
                return self._send(200,model_assisted_iasr(OpenAICompatibleClient(),str(body.get('question','')),body['interpretations'],body['papers']))
            if self.path=='/v1/pri':
                if not isinstance(body.get('papers'),list): return self._send(400,{'error':'papers array is required'})
                return self._send(200,model_assisted_pri(OpenAICompatibleClient(),str(body.get('question','')),body['papers']))
            if self.path=='/v1/project/citation-map':
                project=STORE.get_project(str(body.get('project_id',''))); records=list(project.get('saved_items',[]))
                for saved_search in project.get('searches',[]): records.extend((saved_search.get('result') or {}).get('papers',[]))
                return self._send(200,build_citation_graph(records))
            return self._send(404,{'error':'Not found'})
        except FileNotFoundError: return self._send(404,{'error':'Project not found'})
        except Exception as exc: return self._send(400,{'error':f'{type(exc).__name__}: {exc}'})
    def log_message(self,fmt,*args): print(fmt%args,file=sys.stderr,flush=True)

def main():
    host=os.getenv('RESEARCH_API_HOST','127.0.0.1')
    port=int(os.getenv('RESEARCH_API_PORT','8765'))
    if host not in {'127.0.0.1','localhost','::1'} and not TOKEN:
        raise SystemExit('Refusing non-local bind without RESEARCH_API_TOKEN.')
    print(f'Research Workspace API listening on http://{host}:{port}',file=sys.stderr,flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=='__main__': main()
