#!/usr/bin/env python3
"""Small authenticated REST API for controlled research-workspace integration.

Binds to localhost by default. Two modes:

* Local single-user mode (default, no ``FORMIDABLE_ACCESS_DIR``): one shared
  bearer ``RESEARCH_API_TOKEN``, as before. For remote access, place behind an
  HTTPS reverse proxy and set a strong token. The only mutating project endpoints
  are those for saved collections.
* Invitation mode (``FORMIDABLE_ACCESS_DIR`` set): invitation-only accounts,
  per-user sessions, roles, workspace isolation, abuse limits and an audit
  log (see docs/TESTER_ACCESS_AND_SECURITY.md).

Every response body is scrubbed of configured secret values in both modes.
"""
from __future__ import annotations
import base64, hashlib, json, os, sys, secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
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
from sycophancy_search import causal_engine_service
from sycophancy_search.scientific_context import interpret_record_claim
from sycophancy_search.saved_collections import CollectionCorrupted, CollectionNotFound, project_collections
from sycophancy_search.collection_analysis import analyse_collection
from sycophancy_search.collection_exports import EXPORT_FORMATS, build_report, export
from sycophancy_search.access_control import (AccessControl, AccessError, AuthenticationRequired,
    NotInWorkspace, access_mode, apply_retention, authorize_route, delete_workspace_data, export_workspace,
    find_secret_leaks, has_permission, present_for_role, scrub_payload)
from sycophancy_search.access_control.roles import API_ROUTE_PERMISSIONS, PUBLIC_API_ROUTES

STORE=WorkspaceStore(os.getenv('RESEARCH_WORKSPACE_DATA','data/workspace'))
TOKEN=os.getenv('RESEARCH_API_TOKEN','').strip()
ACCESS=AccessControl.from_env()  # None -> local single-user mode
TOOLS=['search_literature','list_projects','get_project_context','build_roadmap','verify_claim','extract_scientific_evidence','investigate_evidence_linked_contradiction','run_iasr','run_pri','get_citation_map','answer_causal_question']
# Routes that call providers or a model: separately rate limited and run inside the concurrency budget.
EXPENSIVE=frozenset({'/v1/search','/v1/evidence/verify','/v1/evidence/extract','/v1/evidence/contradiction','/v1/iasr','/v1/pri','/v1/causal/answer'})

def configure(*, store=None, access=..., token=None):
    """Replace module state (tests, embedding). ``access=None`` selects local mode."""
    global STORE, ACCESS, TOKEN
    if store is not None: STORE=store
    if access is not ...: ACCESS=access
    if token is not None: TOKEN=token

def _project_records(project):
    records=list(project.get('saved_items',[]))
    for saved_search in project.get('searches',[]): records.extend((saved_search.get('result') or {}).get('papers',[]))
    return records

COLLECTION_ROUTES=('/v1/project/collections','/v1/project/collections/get','/v1/project/collections/analyse','/v1/project/collections/export',
    '/v1/project/collections/create','/v1/project/collections/update','/v1/project/collections/add','/v1/project/collections/remove',
    '/v1/project/collections/recover','/v1/project/collections/delete')

def collections_route(path, body, store):
    """Saved collections of one project. ``store.get_project`` is the access check: a workspace-scoped
    store refuses projects of other workspaces before any collection path is built."""
    if not isinstance(body.get('project_id'),str): return 400,{'error':'project_id is required'}
    project_id=store.get_project(body['project_id'])['id']
    collections=project_collections(store.root,project_id)
    action=path.rsplit('/',1)[1]; cid=body.get('collection_id')
    try:
        if action=='collections': return 200,collections.scan()
        if action=='create':
            return 201,collections.create(body.get('name'),body.get('description',''),tags=body.get('tags',[]),request_id=body.get('request_id'))
        if not isinstance(cid,str): return 400,{'error':'collection_id is required'}
        if action=='get': return 200,collections.get(cid)
        if action=='update':
            return 200,collections.update(cid,**{k:body[k] for k in ('name','description','tags','archived') if k in body})
        if action=='add':
            if not isinstance(body.get('records'),list) or not body['records']: return 400,{'error':'non-empty records array required'}
            return 200,collections.add_records(cid,body['records'])
        if action=='remove': return 200,collections.remove_record(cid,body.get('record_id'))
        if action=='recover': return 200,collections.recover_previous(cid)
        if action=='delete': return 200,{'deleted':collections.delete(cid)}
        analysis=analyse_collection(collections.get(cid),body.get('proposition'))
        if action=='analyse': return 200,analysis
        if body.get('format') not in EXPORT_FORMATS: return 400,{'error':'format must be one of: '+', '.join(EXPORT_FORMATS)}
        made=export(build_report(collections.get(cid),analysis=analysis),body['format'])
        return 200,{'file_name':made['file_name'],'mime':made['mime'],'sha256':hashlib.sha256(made['data']).hexdigest(),
            'data_base64':base64.b64encode(made['data']).decode('ascii')}
    except CollectionNotFound: return 404,{'error':'Collection not found'}
    except CollectionCorrupted: return 409,{'error':'This collection cannot be read. It was not changed.'}

def research_route(path, body, store):
    """Research endpoints shared by both modes. ``store`` is the full store
    (local mode) or a workspace-scoped view (invitation mode)."""
    if path=='/v1/search':
        query=str(body.get('query','')).strip()
        if not query: return 400,{'error':'query is required'}
        if len(query)>4000: return 413,{'error':'query exceeds 4000 characters'}
        result=run_search(query,iterations=max(1,min(4,int(body.get('iterations',2)))),
            per_provider=max(5,min(50,int(body.get('per_provider',20)))),use_citations=False,
            use_embeddings=False,use_reranker=False,use_llm_verifier=False,verify_records=False,
            top_k=max(1,min(50,int(body.get('top_k',20)))))
        return 200,{'query':query,'papers':result.get('papers',[])[:50],
            'errors':result.get('errors',[]),'warning':'Discovery results are not proof of completeness or scientific truth.'}
    if path=='/v1/project/context':
        return 200,store.get_project(str(body.get('project_id','')))
    if path=='/v1/project/roadmap':
        project=store.get_project(str(body.get('project_id',''))); mode=str(body.get('mode',''))
        if mode not in MODES: return 400,{'error':'Unsupported roadmap mode'}
        return 200,build_roadmap(mode,project)
    if path=='/v1/evidence/verify':
        evidence=body.get('evidence')
        if not isinstance(evidence,list) or not evidence: return 400,{'error':'non-empty evidence array required'}
        verifier=OpenAICompatibleVerifier()
        return 200,EvidenceIntelligence(verifier=verifier).assess_claim(str(body.get('claim','')),evidence,top_k=min(10,len(evidence)))
    if path in COLLECTION_ROUTES: return collections_route(path,body,store)
    if path=='/v1/evidence/context':
        record,claim,sections=body.get('record'),body.get('claim'),body.get('sections')
        if not isinstance(record,dict) or not isinstance(claim,str) or not claim.strip(): return 400,{'error':'record object and claim text are required'}
        if sections is not None and not isinstance(sections,dict): return 400,{'error':'sections must be an object'}
        return 200,interpret_record_claim(record,claim,sections=sections)
    if path=='/v1/evidence/extract':
        pages=body.get('pages')
        if not isinstance(pages,list) or not pages: return 400,{'error':'non-empty pages array required'}
        return 200,extract_scientific_evidence(OpenAICompatibleClient(),pages)
    if path=='/v1/evidence/contradiction':
        for field in ('study_a','study_b','evidence_a','evidence_b'):
            if not isinstance(body.get(field),dict if field.startswith('study_') else list):
                return 400,{'error':f'{field} has an invalid type'}
        return 200,explain_study_disagreement(OpenAICompatibleClient(),body['study_a'],body['study_b'],body['evidence_a'],body['evidence_b'])
    if path=='/v1/iasr':
        if not isinstance(body.get('interpretations'),list) or not isinstance(body.get('papers'),list): return 400,{'error':'interpretations and papers arrays are required'}
        return 200,model_assisted_iasr(OpenAICompatibleClient(),str(body.get('question','')),body['interpretations'],body['papers'])
    if path=='/v1/pri':
        if not isinstance(body.get('papers'),list): return 400,{'error':'papers array is required'}
        return 200,model_assisted_pri(OpenAICompatibleClient(),str(body.get('question','')),body['papers'])
    if path=='/v1/causal/answer':
        question=str(body.get('question','')).strip()
        if not question: return 400,{'error':'question is required'}
        if len(question)>4000: return 413,{'error':'question exceeds 4000 characters'}
        prop=body.get('proposition')
        if prop is not None and not isinstance(prop,dict): return 400,{'error':'proposition must be an object'}
        patient=body.get('patient')
        if patient is not None and not isinstance(patient,dict): return 400,{'error':'patient must be an object'}
        out=causal_engine_service.answer_causal_question(question,proposition=prop,patient=patient,
            verify=bool(body.get('verify',True)),harms=max(0,min(2,int(body.get('harms',1)))),top_k=max(1,min(8,int(body.get('top_k',5)))))
        return 200,out
    if path=='/v1/project/citation-map':
        project=store.get_project(str(body.get('project_id','')))
        return 200,build_citation_graph(_project_records(project))
    return 404,{'error':'Not found'}

class Handler(BaseHTTPRequestHandler):
    server_version='ResearchWorkspaceAPI/1.3'
    # ------------------------------------------------------------- output
    def _raw(self,status,raw,content_type,extra_headers=()):
        self.send_response(status); self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        for k,v in extra_headers: self.send_header(k,v)
        self.end_headers(); self.wfile.write(raw)
    def _send(self,status,payload,principal=None,*,credential_response=False,extra_headers=()):
        if credential_response:  # carries a token to its owner: exact configured-value scrub only
            payload=scrub_payload(payload,patterns=False)
        elif ACCESS is not None:
            payload=present_for_role(payload,principal.role if principal else None)
        else:
            payload=scrub_payload(payload)
        raw=json.dumps(payload,ensure_ascii=False,default=str).encode()
        if find_secret_leaks(raw):  # last line of defence: never emit a configured secret value
            status,raw=500,json.dumps({'error':'Response withheld: it contained configured secret material.'}).encode()
        self._raw(status,raw,'application/json; charset=utf-8',extra_headers)
    def _client(self): return str(self.client_address[0]) if self.client_address else 'unknown'
    def _path(self): return urlsplit(self.path).path
    def _read_json(self):
        if self.headers.get('Content-Type','').split(';',1)[0].strip().lower() != 'application/json':
            return 415,{'error':'Content-Type must be application/json'}
        try: size=int(self.headers.get('Content-Length','0'))
        except ValueError: return 400,{'error':'Invalid Content-Length'}
        if size<=0 or size>2_000_000: return 413,{'error':'Request body must be 1 byte to 2 MB'}
        try: body=json.loads(self.rfile.read(size))
        except ValueError: return 400,{'error':'Body is not valid JSON'}
        if not isinstance(body,dict): return 400,{'error':'JSON object required'}
        return None,body
    # ---------------------------------------------------- local single-user
    def _auth(self):
        if not TOKEN: self._send(503,{'error':'RESEARCH_API_TOKEN is not configured'}); return False
        supplied=self.headers.get('Authorization','')
        if not secrets.compare_digest(supplied, 'Bearer '+TOKEN): self._send(401,{'error':'Unauthorized'}); return False
        return True
    def _local_get(self,path):
        if not self._auth(): return
        if path=='/v1/projects':
            return self._send(200,{'projects':[{'id':p['id'],'name':p.get('name'),'updated_at':p.get('updated_at')} for p in STORE.list_projects()]})
        if path=='/v1/tools': return self._send(200,{'tools':TOOLS})
        return self._send(404,{'error':'Not found'})
    def _local_post(self,path):
        if not self._auth(): return
        try:
            err,body=self._read_json()
            if err: return self._send(err,body)
            status,payload=research_route(path,body,STORE)
            return self._send(status,payload)
        except FileNotFoundError: return self._send(404,{'error':'Project not found'})
        except Exception as exc: return self._send(400,{'error':f'{type(exc).__name__}: {exc}'})
    # ------------------------------------------------------- invitation mode
    def _session(self):
        header=self.headers.get('Authorization','')
        token=header[7:].strip() if header[:7].lower()=='bearer ' else ''
        return ACCESS.accounts.authenticate(token)
    def _access(self,method):
        path=self._path(); principal=None
        try:
            if (method,path) in PUBLIC_API_ROUTES: return self._public(method,path)
            if (method,path) not in API_ROUTE_PERMISSIONS: return self._send(404,{'error':'Not found'})
            try: principal=self._session()
            except AuthenticationRequired as exc:
                ACCESS.audit.record('auth.session_rejected',outcome='failure',client=self._client(),detail={'path':path,'reason':str(exc)})
                raise
            try: authorize_route(principal.role,method,path)
            except AccessError:
                ACCESS.log('access.denied',principal,outcome='denied',client=self._client(),detail={'route':f'{method} {path}'})
                raise
            ACCESS.abuse.check_request(principal.user_id,principal.role,expensive=path in EXPENSIVE)
            body={}
            if method=='POST':
                err,body=self._read_json()
                if err: return self._send(err,body,principal)
            if path in EXPENSIVE:
                with ACCESS.abuse.expensive_slot(principal.user_id,principal.role):
                    return self._dispatch(path,body,principal)
            return self._dispatch(path,body,principal)
        except AccessError as exc:
            if exc.status in (413,429) and principal is not None:
                ACCESS.log('limit.exceeded',principal,outcome='denied',client=self._client(),detail={'path':path})
            headers=[('Retry-After',str(exc.retry_after))] if getattr(exc,'retry_after',None) else []
            if exc.status==401: headers.append(('WWW-Authenticate','Bearer'))
            return self._send(exc.status,{'error':exc.public_message},principal,extra_headers=headers)
        except FileNotFoundError: return self._send(404,{'error':'Not found.'},principal)
        except Exception as exc:
            if principal is not None and has_permission(principal.role,'view.diagnostics'):
                detail=f'{type(exc).__name__}: {exc}'
            else:  # validation messages are user-facing; anything else stays generic
                detail=str(exc) if type(exc) is ValueError else 'The request could not be processed.'
            return self._send(400,{'error':detail},principal)
    def _public(self,method,path):
        if path=='/health': return self._send(200,{'status':'ok','service':'research-workspace-api','version':'1.3.0','access_mode':'invitation'})
        ACCESS.abuse.check_auth_attempt(self._client())
        err,body=self._read_json()
        if err: return self._send(err,body)
        if path=='/v1/auth/redeem':
            try: user=ACCESS.accounts.redeem_invite(str(body.get('invite_token','')),str(body.get('email','')),str(body.get('passphrase','')))
            except AuthenticationRequired:
                ACCESS.audit.record('auth.invite_redeemed',outcome='failure',client=self._client()); raise
            ACCESS.audit.record('auth.invite_redeemed',actor=user['id'],role=user['role'],workspace_id=user['workspaces'][-1],client=self._client())
            return self._send(201,{'user_id':user['id'],'email':user['email'],'role':user['role'],'next':'Sign in at /v1/auth/login.'})
        try: token,principal=ACCESS.accounts.login(str(body.get('email','')),str(body.get('passphrase','')),workspace_id=body.get('workspace_id') or None)
        except AccessError as exc:
            ACCESS.audit.record('auth.login_failed',outcome='failure',client=self._client(),detail={'reason':str(exc)}); raise
        ACCESS.log('auth.login',principal,client=self._client())
        session=next(s for s in ACCESS.accounts.list_sessions(principal.user_id) if s['id']==principal.session_id)
        return self._send(200,{'session_token':token,'token_type':'Bearer','expires_at':session['expires_at'],'principal':principal.public()},credential_response=True)
    def _dispatch(self,path,body,principal):
        scoped=ACCESS.scoped_store(STORE,principal)
        client=self._client()
        if path=='/v1/me': return self._send(200,principal.public(),principal)
        if path=='/v1/auth/logout':
            ACCESS.accounts.revoke_session(principal.session_id,reason='logout')
            ACCESS.log('auth.logout',principal,client=client); return self._send(200,{'status':'signed out'},principal)
        if path=='/v1/projects':
            rows=[{'id':p['id'],'name':p.get('name'),'updated_at':p.get('updated_at')} for p in scoped.list_projects()]
            ACCESS.log('data.access',principal,resource_kind='project',resource_id='*',client=client,detail={'count':len(rows)})
            return self._send(200,{'projects':rows},principal)
        if path=='/v1/tools': return self._send(200,{'tools':TOOLS},principal)
        if path=='/v1/diagnostics':
            return self._send(200,{'access_mode':access_mode(),
                'model_configured':all(os.getenv(k) for k in ('RESEARCH_LLM_ENDPOINT','RESEARCH_LLM_API_KEY','RESEARCH_LLM_MODEL')),
                'model_name':os.getenv('RESEARCH_LLM_MODEL') or None,
                'local_verifier_configured':bool(os.getenv('SYCO_LOCAL_VERIFIER_URL')),
                'egress_proxy_configured':bool(os.getenv('SYCO_PUBLIC_EGRESS_PROXY')),
                'audit_chain':ACCESS.audit.verify()},principal)
        if path=='/v1/workspace/export':
            data=export_workspace(STORE,ACCESS.registry,principal.workspace_id)
            ACCESS.log('data.export',principal,resource_kind='export',resource_id=principal.workspace_id,client=client,detail={'bytes':len(data)})
            return self._raw(200,data,'application/zip',[('Content-Disposition','attachment; filename="workspace-export.zip"')])
        if path.startswith('/v1/admin/'): return self._admin(path,body,principal)
        project_id=str(body.get('project_id','')) if 'project_id' in body else None
        if project_id is not None:
            try: ACCESS.registry.require('project',project_id,principal.workspace_id)
            except NotInWorkspace:
                ACCESS.log('access.denied',principal,outcome='denied',resource_kind='project',resource_id=project_id[:80],client=client,detail={'route':path,'reason':'not in workspace'})
                raise
        status,payload=research_route(path,body,scoped)
        ACCESS.log('investigation.action' if path in EXPENSIVE else 'data.access',principal,outcome='success' if status<400 else 'failure',
                   resource_kind='project' if project_id else None,resource_id=project_id,client=client,detail={'route':path,'status':status})
        return self._send(status,payload,principal)
    def _admin(self,path,body,principal):
        accounts=ACCESS.accounts; client=self._client()
        if path=='/v1/admin/audit':
            scope=None if principal.role=='administrator' else principal.workspace_id
            return self._send(200,{'entries':ACCESS.audit.query(workspace_id=scope,limit=500),'chain':ACCESS.audit.verify()},principal)
        if path=='/v1/admin/sessions/revoke':
            targets=[s for s in accounts.list_sessions() if s['id']==body.get('session_id') or s['user_id']==body.get('user_id')]
            if principal.role!='administrator': targets=[s for s in targets if s['workspace_id']==principal.workspace_id]
            if not targets: raise NotInWorkspace('no matching session')
            revoked=[s['id'] for s in targets if accounts.revoke_session(s['id'],reason=f'revoked_by:{principal.user_id}')]
            ACCESS.log('auth.session_revoked',principal,client=client,detail={'sessions':revoked})
            return self._send(200,{'revoked':revoked},principal)
        if path=='/v1/admin/invites':
            workspace_id=str(body.get('workspace_id') or principal.workspace_id)
            token,invite=accounts.create_invite(str(body.get('email','')),str(body.get('role','tester')),workspace_id,created_by=principal.user_id)
            ACCESS.log('auth.invite_created',principal,client=client,detail={'invite_id':invite['id'],'role':invite['role'],'invite_workspace':workspace_id,'expires_at':invite['expires_at']})
            return self._send(201,{'invite_token':token,'invite':invite,'note':'Shown once. Send it to the invitee over a private channel.'},principal,credential_response=True)
        if path=='/v1/admin/users/disable':
            status='active' if body.get('enable') is True else 'disabled'
            user=accounts.set_user_status(str(body.get('user_id','')),status)
            ACCESS.log('admin.change',principal,client=client,detail={'action':'user_status','user_id':user['id'],'status':status})
            return self._send(200,{'user':user},principal)
        if path=='/v1/admin/users/role':
            user=accounts.set_user_role(str(body.get('user_id','')),str(body.get('role','')))
            ACCESS.log('admin.change',principal,client=client,detail={'action':'user_role','user_id':user['id'],'role':user['role']})
            return self._send(200,{'user':user},principal)
        if path=='/v1/admin/workspace/delete':
            workspace_id=str(body.get('workspace_id',''))
            removed=delete_workspace_data(STORE,ACCESS.registry,workspace_id,confirm_name=str(body.get('confirm_name','')))
            ACCESS.log('data.delete',principal,client=client,detail={'deleted_workspace':workspace_id,**removed})
            return self._send(200,{'deleted':workspace_id,'removed':removed},principal)
        if path=='/v1/admin/retention/apply':
            result=apply_retention(ACCESS.accounts,ACCESS.audit)
            ACCESS.log('retention.apply',principal,client=client,detail=result)
            return self._send(200,result,principal)
        return self._send(404,{'error':'Not found'},principal)
    # ---------------------------------------------------------------- verbs
    def do_GET(self):
        if ACCESS is not None: return self._access('GET')
        path=self._path()
        if path=='/health': return self._send(200,{'status':'ok','service':'research-workspace-api','version':'1.3.0'})
        return self._local_get(path)
    def do_POST(self):
        if ACCESS is not None: return self._access('POST')
        return self._local_post(self._path())
    def log_message(self,fmt,*args): print(fmt%args,file=sys.stderr,flush=True)

def main():
    host=os.getenv('RESEARCH_API_HOST','127.0.0.1')
    port=int(os.getenv('RESEARCH_API_PORT','8765'))
    local_host=host in {'127.0.0.1','localhost','::1'}
    if ACCESS is None and not local_host and not TOKEN:
        raise SystemExit('Refusing non-local bind without RESEARCH_API_TOKEN.')
    if ACCESS is not None and not local_host and os.getenv('RESEARCH_API_ALLOW_REMOTE_BIND','')!='1':
        raise SystemExit('Invitation mode binds to loopback only. Plain HTTP must sit behind TLS; set '
                         'RESEARCH_API_ALLOW_REMOTE_BIND=1 only when that is in place.')
    print(f'Research Workspace API ({access_mode()} mode) listening on http://{host}:{port}',file=sys.stderr,flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=='__main__': main()
