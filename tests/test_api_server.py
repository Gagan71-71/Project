import json, os, subprocess, sys, time, urllib.request, urllib.error, socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def free_port():
    sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]; sock.close(); return port

def test_api_health_and_bearer_auth():
    port=free_port(); env={**os.environ,'RESEARCH_API_HOST':'127.0.0.1','RESEARCH_API_PORT':str(port),'RESEARCH_API_TOKEN':'test-token','RESEARCH_WORKSPACE_DATA':str(ROOT/'tests'/'tmp_api_workspace')}
    proc=subprocess.Popen([sys.executable,str(ROOT/'api_server.py')],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        base=f'http://127.0.0.1:{port}'
        for _ in range(50):
            try:
                with urllib.request.urlopen(base+'/health',timeout=1) as r: health=json.loads(r.read())
                break
            except Exception: time.sleep(.1)
        assert health['status']=='ok'
        try:
            urllib.request.urlopen(base+'/v1/projects',timeout=2)
            raise AssertionError('Unauthenticated request was accepted')
        except urllib.error.HTTPError as exc:
            assert exc.code==401
        req=urllib.request.Request(base+'/v1/projects',headers={'Authorization':'Bearer test-token'})
        with urllib.request.urlopen(req,timeout=2) as r: payload=json.loads(r.read())
        assert isinstance(payload['projects'],list)
        bad_type=urllib.request.Request(base+'/v1/search',data=b'{}',headers={'Authorization':'Bearer test-token','Content-Type':'text/plain'},method='POST')
        try: urllib.request.urlopen(bad_type,timeout=2); raise AssertionError('Bad content type accepted')
        except urllib.error.HTTPError as exc: assert exc.code==415
        empty_query=urllib.request.Request(base+'/v1/search',data=b'{"query":""}',headers={'Authorization':'Bearer test-token','Content-Type':'application/json'},method='POST')
        try: urllib.request.urlopen(empty_query,timeout=2); raise AssertionError('Empty query accepted')
        except urllib.error.HTTPError as exc: assert exc.code==400
    finally:
        proc.terminate(); proc.wait(timeout=5)


def test_api_rejects_project_path_traversal(tmp_path):
    port=free_port()
    workspace=tmp_path/'workspace'
    workspace.mkdir()
    outside=workspace/'outside.json'
    outside.write_text('{"sensitive":"must not be returned"}',encoding='utf-8')
    env={**os.environ,'RESEARCH_API_HOST':'127.0.0.1','RESEARCH_API_PORT':str(port),
         'RESEARCH_API_TOKEN':'test-token','RESEARCH_WORKSPACE_DATA':str(workspace)}
    proc=subprocess.Popen([sys.executable,str(ROOT/'api_server.py')],cwd=ROOT,env=env,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        base=f'http://127.0.0.1:{port}'
        for _ in range(50):
            try:
                urllib.request.urlopen(base+'/health',timeout=1).read(); break
            except Exception: time.sleep(.1)
        req=urllib.request.Request(base+'/v1/project/context',
            data=b'{"project_id":"../outside"}',
            headers={'Authorization':'Bearer test-token','Content-Type':'application/json'},method='POST')
        try:
            urllib.request.urlopen(req,timeout=2)
            raise AssertionError('Path traversal project ID was accepted')
        except urllib.error.HTTPError as exc:
            assert exc.code==400
            payload=json.loads(exc.read())
            assert 'Invalid project identifier' in payload['error']
        assert outside.read_text(encoding='utf-8')=='{"sensitive":"must not be returned"}'
    finally:
        proc.terminate(); proc.wait(timeout=5)
