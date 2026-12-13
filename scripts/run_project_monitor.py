#!/usr/bin/env python3
"""Refresh saved project queries and persist citation/literature snapshots."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
except ImportError:
    pass
sys.path.insert(0,str(ROOT/'src'))
from sycophancy_search.engine import run_search
from sycophancy_search.workspace_store import WorkspaceStore
from sycophancy_search.citation_graph import build_citation_graph
from sycophancy_search.research_currency import check_paper_currency
import time


def refresh_project(store: WorkspaceStore, project: dict, *, query_limit: int=5, per_provider: int=20) -> dict:
    queries=[]
    for saved in reversed(project.get('searches', [])):
        query=str(saved.get('query') or '').strip()
        if query and query not in queries: queries.append(query)
        if len(queries)>=max(1,min(query_limit,10)): break
    if not queries:
        return {'project_id':project['id'],'status':'skipped_no_saved_queries','queries_run':0}
    refreshed=[]; errors=[]
    for query in queries:
        try:
            result=run_search(query,iterations=1,per_provider=max(5,min(per_provider,50)),
                use_citations=False,use_embeddings=False,use_reranker=False,use_llm_verifier=False,
                verify_records=False,top_k=50)
            refreshed.extend(result.get('papers', []))
            errors.extend(result.get('errors', []))
        except Exception as exc:
            errors.append({'query':query,'error':f'{type(exc).__name__}: {exc}'})
    combined=list(project.get('saved_items', []))+refreshed
    unique={}
    for row in combined:
        key=str(row.get('doi') or row.get('openalex_id') or row.get('title') or '').casefold()
        if key: unique.setdefault(key,row)
    monitor=store.save_monitor_snapshot('project_'+project['id'],list(unique.values()))
    graph=build_citation_graph(list(unique.values()))
    # Independently check saved DOI records against Crossref and OpenAlex.
    # Bounded to 50 records per scheduled run to respect public-provider limits.
    currency_checks=[]
    for row in [x for x in project.get('saved_items', []) if x.get('doi')][:50]:
        try:
            currency_checks.append(check_paper_currency(row))
        except Exception as exc:
            currency_checks.append({'doi':row.get('doi'),'status':'CHECK_FAILED','errors':[f'{type(exc).__name__}: {exc}']})
        time.sleep(0.15)
    currency_signals=[x for x in currency_checks if x.get('signals')]
    if currency_checks:
        store.add_artifact(project['id'],'publication_currency_check','Scheduled publication status checks',
            {'checks':currency_checks,'signal_count':len(currency_signals),
             'warning':'Provider metadata is not an exhaustive publisher notice feed. Confirm signals against official publisher notices.'},
            source_refs=[x.get('doi','') for x in currency_checks])
    store.add_artifact(project['id'],'scheduled_literature_monitor','Scheduled literature refresh',
        {'queries':queries,'monitor':monitor,'provider_errors':errors,
         'publication_currency_checks':currency_checks,
         'warning':'Provider search snapshots are incomplete. Disappearing records are not retractions; explicit retraction metadata is required.'})
    store.add_artifact(project['id'],'citation_graph_snapshot','Scheduled citation graph refresh',graph,
        source_refs=list(unique.keys()))
    return {'project_id':project['id'],'status':'completed','queries_run':len(queries),
        'records_refreshed':len(refreshed),'new_records':len(monitor['new_records']),
        'changed_records':len(monitor['changed_records']),'removed_records':len(monitor['removed_record_ids']),
        'retraction_flags':len(monitor['retraction_or_correction_flags']),'currency_checks':len(currency_checks),'currency_signals':len(currency_signals),'provider_errors':len(errors),
        'graph_nodes':graph.get('diagnostics',{}).get('unique_nodes',0),
        'graph_edges':graph.get('diagnostics',{}).get('citation_edges_in_corpus',0)}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project-id')
    parser.add_argument('--query-limit',type=int,default=5)
    parser.add_argument('--per-provider',type=int,default=20)
    args=parser.parse_args()
    store=WorkspaceStore(ROOT/'data'/'workspace')
    projects=store.list_projects()
    if args.project_id: projects=[p for p in projects if p['id']==args.project_id]
    reports=[refresh_project(store,p,query_limit=args.query_limit,per_provider=args.per_provider) for p in projects]
    out=ROOT/'data'/'monitor_logs'; out.mkdir(parents=True,exist_ok=True)
    import datetime
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    (out/f'monitor_{stamp}.json').write_text(json.dumps(reports,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(reports,indent=2,ensure_ascii=False))

if __name__=='__main__': main()
