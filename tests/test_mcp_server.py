import json, subprocess, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def test_mcp_stdio_initialize_and_tools_list():
    requests=[
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'test','version':'1'}}},
        {'jsonrpc':'2.0','method':'notifications/initialized','params':{}},
        {'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}},
    ]
    proc=subprocess.run([sys.executable,str(ROOT/'mcp_server.py')],input='\n'.join(map(json.dumps,requests))+'\n',
        text=True,capture_output=True,cwd=ROOT,timeout=20)
    assert proc.returncode==0
    rows=[json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
    assert rows[0]['result']['serverInfo']['name']=='independent-research-workspace'
    names={x['name'] for x in rows[1]['result']['tools']}
    assert {'search_literature','list_projects','get_project_context','build_roadmap','verify_claim','investigate_study_pair','extract_scientific_evidence','investigate_evidence_linked_contradiction','run_iasr','run_pri','get_citation_map'} <= names
    assert 'error' not in rows[0]

def test_mcp_unknown_method_returns_jsonrpc_error():
    req={'jsonrpc':'2.0','id':9,'method':'not/a/method','params':{}}
    proc=subprocess.run([sys.executable,str(ROOT/'mcp_server.py')],input=json.dumps(req)+'\n',text=True,capture_output=True,cwd=ROOT,timeout=20)
    row=json.loads(proc.stdout.strip())
    assert row['error']['code']==-32601
