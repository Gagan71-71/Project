"""Launch Streamlit and exercise the default UI in installed Playwright engines."""
from __future__ import annotations
import argparse,json,os,shutil,subprocess,sys,time,socket
from pathlib import Path
from urllib.request import urlopen
from urllib.error import URLError
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]

def port_open(host,port):
    s=socket.socket(); s.settimeout(.2)
    try: return s.connect_ex((host,port))==0
    finally: s.close()

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--output',default='ui_browser.json'); ap.add_argument('--port',type=int,default=8765); a=ap.parse_args()
    report={'run_mode':'local_application_ui','engines':[],'limitations':[]}
    try: import streamlit  # noqa
    except ImportError:
        report['streamlit']='UNAVAILABLE_NOT_INSTALLED'; report['status']='NOT_RUN_STREAMLIT_MISSING'
        report['limitations'].append('Streamlit is not installed in this execution environment; the revised app cannot be launched or interacted with here.')
        Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2)); return
    env=os.environ.copy(); env['PYTHONPATH']=str(ROOT/'src')+os.pathsep+env.get('PYTHONPATH','')
    proc=None
    if not port_open('127.0.0.1',a.port):
        proc=subprocess.Popen([sys.executable,'-m','streamlit','run',str(ROOT/'app.py'),'--server.headless=true','--server.address=127.0.0.1',f'--server.port={a.port}'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    base=f'http://127.0.0.1:{a.port}'
    try:
        for _ in range(50):
            try:
                with urlopen(base+'/_stcore/health',timeout=1) as r:
                    if r.status==200: break
            except Exception: time.sleep(.5)
        else: raise RuntimeError('Streamlit health endpoint did not become ready')
        with sync_playwright() as pw:
            for name in ['chromium','webkit','firefox']:
                engine=getattr(pw,name)
                try:
                    executable=os.getenv(f'RESEARCH_BROWSER_{name.upper()}_EXECUTABLE')
                    launch={'headless':True}
                    if executable: launch['executable_path']=executable
                    elif name=='chromium' and Path('/usr/bin/chromium').exists(): launch['executable_path']='/usr/bin/chromium'
                    browser=engine.launch(**launch); page=browser.new_page(); errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    response=page.goto(base,wait_until='domcontentloaded',timeout=30000)
                    page.get_by_text('Independent Research Discovery Workspace',exact=False).first.wait_for(timeout=15000)
                    visible=page.locator('body').inner_text()
                    diag_default=('Show internal diagnostics (developer view)' in visible)
                    page.get_by_text('Show internal diagnostics (developer view)',exact=True).click()
                    page.wait_for_timeout(300)
                    diagnostics_visible='Provider coverage' in page.locator('body').inner_text()
                    report['engines'].append({'engine':name,'status':'PASS','http_status':response.status if response else None,'default_diagnostics_toggle_visible':diag_default,'developer_diagnostics_revealed':diagnostics_visible,'page_errors':errors})
                    browser.close()
                except Exception as e: report['engines'].append({'engine':name,'status':'UNAVAILABLE_OR_FAILED','error':str(e).splitlines()[0]})
        report['status']='PASS' if any(x['status']=='PASS' for x in report['engines']) else 'FAIL_NO_ENGINE_PASSED'
        report['limitations'].append('WebKit is not Safari certification. Chromium is not Microsoft Edge branding.')
    except Exception as e: report['status']='FAIL'; report['error']=str(e)
    finally:
        if proc: proc.terminate(); proc.wait(timeout=5)
    Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2))
if __name__=='__main__': main()
