#!/usr/bin/env python3
"""Read-only MCP stdio server for external research-model evaluation.

Implements the MCP JSON-RPC stdio transport for initialize, ping, tools/list and
 tools/call. It deliberately exposes no project mutation or filesystem tools.
"""
from __future__ import annotations
import json, os, sys, traceback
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
from sycophancy_search.research_intelligence_workflows import investigate_study_pair
from sycophancy_search.model_orchestration import (OpenAICompatibleClient, extract_scientific_evidence, explain_study_disagreement, model_assisted_iasr, model_assisted_pri)
from sycophancy_search.citation_graph import build_citation_graph
from sycophancy_search import causal_engine_service
from sycophancy_search.access_control import access_mode, scrub_payload

STORE=WorkspaceStore(os.getenv('RESEARCH_WORKSPACE_DATA','data/workspace'))
TOOLS=[
 {'name':'search_literature','description':'Search scholarly metadata providers and return ranked records with retrieval provenance. Live internet access and provider limits apply.','inputSchema':{'type':'object','properties':{'query':{'type':'string'},'iterations':{'type':'integer','minimum':1,'maximum':4,'default':2},'per_provider':{'type':'integer','minimum':5,'maximum':50,'default':20},'top_k':{'type':'integer','minimum':1,'maximum':50,'default':20}},'required':['query']}},
 {'name':'list_projects','description':'List local research projects by ID, name and update time. Read-only.','inputSchema':{'type':'object','properties':{}}},
 {'name':'get_project_context','description':'Read a project context including saved papers, searches, IASR/PRI runs and saved evidence artefacts. Read-only.','inputSchema':{'type':'object','properties':{'project_id':{'type':'string'}},'required':['project_id']}},
 {'name':'build_roadmap','description':'Build a format-specific research roadmap from a saved project.','inputSchema':{'type':'object','properties':{'project_id':{'type':'string'},'mode':{'type':'string','enum':list(MODES)}},'required':['project_id','mode']}},
 {'name':'verify_claim','description':'Assess a precise claim against caller-supplied evidence passages. Requires configured model credentials; every verdict is advisory and source-ID constrained.','inputSchema':{'type':'object','properties':{'claim':{'type':'string'},'evidence':{'type':'array','items':{'type':'object','properties':{'evidence_id':{'type':'string'},'paper_id':{'type':'string'},'title':{'type':'string'},'page':{'type':'integer'},'text':{'type':'string'}},'required':['evidence_id','text']}}},'required':['claim','evidence']}},
 {'name':'investigate_study_pair','description':'Compare two study records and generate follow-up questions. This deterministic comparison is not an evidence-backed explanation.','inputSchema':{'type':'object','properties':{'study_a':{'type':'object'},'study_b':{'type':'object'}},'required':['study_a','study_b']}},
 {'name':'extract_scientific_evidence','description':'Extract claims and study descriptors from caller-supplied page text. Requires configured model credentials; outputs are constrained to verbatim quotes and page evidence IDs.','inputSchema':{'type':'object','properties':{'pages':{'type':'array','items':{'type':'object','properties':{'evidence_id':{'type':'string'},'page':{'type':'integer'},'text':{'type':'string'}},'required':['page','text']}}},'required':['pages']}},
 {'name':'investigate_evidence_linked_contradiction','description':'Generate cautious hypotheses for differences between two studies, requiring valid evidence IDs from both studies. Requires configured model credentials.','inputSchema':{'type':'object','properties':{'study_a':{'type':'object'},'study_b':{'type':'object'},'evidence_a':{'type':'array','items':{'type':'object'}},'evidence_b':{'type':'array','items':{'type':'object'}}},'required':['study_a','study_b','evidence_a','evidence_b']}},
 {'name':'run_iasr','description':'Compare supplied interpretations against supplied scholarly records. Model scores are advisory and not calibrated probabilities. Requires configured model credentials.','inputSchema':{'type':'object','properties':{'question':{'type':'string'},'interpretations':{'type':'array','items':{'type':'string'}},'papers':{'type':'array','items':{'type':'object'}}},'required':['question','interpretations','papers']}},
 {'name':'run_pri','description':'Generate candidate research directions grounded in retrieved corpus record IDs. Does not establish field-wide gaps or novelty. Requires configured model credentials.','inputSchema':{'type':'object','properties':{'question':{'type':'string'},'papers':{'type':'array','items':{'type':'object'}}},'required':['question','papers']}},
 {'name':'answer_causal_question','description':'Answer a causal question (does X change Y in population P?) with the causal engine: PubMed search, Claude rerank and adjudication inside Formidable\'s rules and guardrails, then the evidence appraisal. Abstract-level reading; not an expert review. Uses Claude Code (subscription) and live PubMed access.','inputSchema':{'type':'object','properties':{'question':{'type':'string'},'proposition':{'type':'object','properties':{'population':{'type':'string'},'exposure':{'type':'string'},'comparator':{'type':'string'},'outcome':{'type':'string'},'direction':{'type':'string','enum':['decrease','increase']},'time_window':{'type':'string'},'dose':{'type':'string'}}},'harms':{'type':'integer','minimum':0,'maximum':2,'default':1},'patient':{'type':'object'},'verify':{'type':'boolean','default':True},'top_k':{'type':'integer','minimum':1,'maximum':8,'default':5}},'required':['question']}},
 {'name':'get_citation_map','description':'Build a descriptive citation graph from the references supplied in a saved project. Graph completeness depends on provider metadata.','inputSchema':{'type':'object','properties':{'project_id':{'type':'string'}},'required':['project_id']}},
]

# Tools that read the shared workspace files. The MCP server has no per-user
# sessions, so in invitation mode (FORMIDABLE_ACCESS_DIR set) these are refused
# rather than bypassing workspace isolation. The stateless tools still work.
WORKSPACE_TOOLS={'list_projects','get_project_context','build_roadmap','get_citation_map'}

def dispatch(name,args):
    if name in WORKSPACE_TOOLS and access_mode()!='local':
        raise PermissionError('Workspace tools are disabled in invitation mode; use the authenticated REST API.')
    if name=='search_literature':
        q=str(args.get('query','')).strip()
        if not q: raise ValueError('query is required')
        result=run_search(q,iterations=int(args.get('iterations',2)),per_provider=int(args.get('per_provider',20)),
            use_citations=False,use_embeddings=False,use_reranker=False,use_llm_verifier=False,
            verify_records=False,top_k=int(args.get('top_k',20)))
        return {'query':q,'papers':result.get('papers',[])[:int(args.get('top_k',20))],
                'errors':result.get('errors',[]),'convergence_note':result.get('convergence_note'),
                'capability_status':result.get('capability_status',{}),
                'warning':'Metadata search and ranking do not establish scientific truth or exhaustive coverage.'}
    if name=='list_projects':
        return [{'id':p['id'],'name':p.get('name'),'description':p.get('description'),'updated_at':p.get('updated_at')} for p in STORE.list_projects()]
    if name=='get_project_context':
        p=STORE.get_project(str(args['project_id']))
        return p
    if name=='build_roadmap':
        p=STORE.get_project(str(args['project_id'])); mode=str(args['mode'])
        if mode not in MODES: raise ValueError('Unsupported roadmap mode')
        return build_roadmap(mode,p)
    if name=='verify_claim':
        verifier=OpenAICompatibleVerifier()
        return EvidenceIntelligence(verifier=verifier).assess_claim(str(args['claim']),args['evidence'],top_k=min(10,len(args['evidence'])))
    if name=='investigate_study_pair':
        return investigate_study_pair(args['study_a'],args['study_b'])
    if name=='extract_scientific_evidence':
        return extract_scientific_evidence(OpenAICompatibleClient(),args['pages'])
    if name=='investigate_evidence_linked_contradiction':
        return explain_study_disagreement(OpenAICompatibleClient(),args['study_a'],args['study_b'],args['evidence_a'],args['evidence_b'])
    if name=='run_iasr':
        return model_assisted_iasr(OpenAICompatibleClient(),str(args['question']),args['interpretations'],args['papers'])
    if name=='run_pri':
        return model_assisted_pri(OpenAICompatibleClient(),str(args['question']),args['papers'])
    if name=='answer_causal_question':
        q=str(args.get('question','')).strip()
        if not q: raise ValueError('question is required')
        out=causal_engine_service.answer_causal_question(q,proposition=args.get('proposition'),patient=args.get('patient'),
            verify=bool(args.get('verify',True)),harms=max(0,min(2,int(args.get('harms',1)))),top_k=max(1,min(8,int(args.get('top_k',5)))))
        return {'summary':out.get('summary'),'proposition':out.get('proposition'),'search_log':out.get('search_log'),
                'pool_size':out.get('pool_size'),'appraisal':(out.get('result') or {}).get('appraisal'),
                'verdict':(out.get('result') or {}).get('final_verdict'),'providers':out.get('providers'),
                'harms':[{k:h.get(k) for k in ('outcome','question','summary','error')} for h in out.get('harms') or []],
                'error':out.get('error')}
    if name=='get_citation_map':
        project=STORE.get_project(str(args['project_id']))
        records=list(project.get('saved_items',[]))
        for search in project.get('searches',[]): records.extend((search.get('result') or {}).get('papers',[]))
        return build_citation_graph(records)
    raise ValueError('Unknown tool: '+str(name))

def reply(msgid,result=None,error=None):
    out={'jsonrpc':'2.0','id':msgid}
    if error is None: out['result']=result
    else: out['error']=error
    sys.stdout.write(json.dumps(out,ensure_ascii=False)+'\n'); sys.stdout.flush()

def handle(msg):
    method=msg.get('method'); mid=msg.get('id'); params=msg.get('params') or {}
    if method=='notifications/initialized' or method=='notifications/cancelled': return
    if method=='initialize':
        reply(mid,{'protocolVersion':'2024-11-05','capabilities':{'tools':{}},'serverInfo':{'name':'independent-research-workspace','version':'1.2.0'}}); return
    if method=='ping': reply(mid,{}); return
    if method=='tools/list': reply(mid,{'tools':TOOLS}); return
    if method=='tools/call':
        name=params.get('name'); args=params.get('arguments') or {}
        try:
            result=dispatch(name,args)
            reply(mid,{'content':[{'type':'text','text':json.dumps(scrub_payload(result),ensure_ascii=False,default=str)}],'isError':False})
        except Exception as exc:
            reply(mid,{'content':[{'type':'text','text':scrub_payload(f'{type(exc).__name__}: {exc}')}],'isError':True})
        return
    if mid is not None:
        reply(mid,error={'code':-32601,'message':'Method not found: '+str(method)})

def main():
    for line in sys.stdin:
        try:
            msg=json.loads(line)
            if isinstance(msg,dict): handle(msg)
        except Exception as exc:
            print(f'MCP server error: {type(exc).__name__}: {exc}',file=sys.stderr,flush=True)

if __name__=='__main__': main()
