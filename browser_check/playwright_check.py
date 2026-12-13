"""Optional Chromium accessibility check for an already-verified endpoint.
Install separately: pip install playwright && playwright install chromium
Only HTTPS hosts explicitly allowlisted on the command line are opened.
"""
from __future__ import annotations
import argparse, json, socket, ipaddress
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

def safe(url, allowed):
    p=urlsplit(url)
    if p.scheme!="https" or not p.hostname or p.hostname.lower() not in allowed: return False
    try:
        for info in socket.getaddrinfo(p.hostname,None):
            ip=ipaddress.ip_address(info[4][0])
            if not ip.is_global: return False
    except OSError: return False
    return True

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--allow-host",action="append",required=True,help="Exact hostname; repeat for redirects")
    ap.add_argument("-o","--output",default="browser_accessibility.json")
    a=ap.parse_args(); allowed={h.lower() for h in a.allow_host}
    if not safe(a.url,allowed): raise SystemExit("URL rejected: HTTPS and explicit public-host allowlist required")
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        response=page.goto(a.url,wait_until="domcontentloaded",timeout=20000)
        result={"requested_url":a.url,"final_url":page.url,"http_status":response.status if response else None,
                "title":page.title(),"content_type":response.headers.get("content-type") if response else None,
                "body_text_chars":len(page.locator("body").inner_text(timeout=5000)) if page.locator("body").count() else 0,
                "browser_rendered":True,"host_allowlist":sorted(allowed)}
        browser.close()
    with open(a.output,"w",encoding="utf-8") as f: json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()
