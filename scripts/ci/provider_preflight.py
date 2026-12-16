#!/usr/bin/env python3
"""OpenAlex / Crossref access pre-flight through the restricted egress proxy.

    python scripts/ci/provider_preflight.py openalex [--require]
    python scripts/ci/provider_preflight.py crossref [--require]

* OpenAlex: verifies OPENALEX_API_KEY exactly as the application sends it
  (``search_openalex`` in src/sycophancy_search/providers.py): as the
  ``api_key`` query parameter, with ``mailto`` when configured. OpenAlex
  documents the query parameter and a Bearer header as equivalent, but the
  application's secure transport deliberately refuses an Authorization header,
  so a Bearer pre-flight would validate a request the benchmark never makes.
  The URL is never printed. 401/403 fails at once; 429/5xx/network errors are
  retried with the same bounded backoff as the Semantic Scholar pre-flight.
* Crossref: has no free key. Verifies that a request carrying CROSSREF_MAILTO
  (or OPENALEX_MAILTO) succeeds and reports which pool Crossref served
  ("polite" means the contact address was accepted).
* Without --require, a missing key/mailto is reported and the run continues
  keyless (OpenAlex and Crossref both work without one). With --require it fails.

Never prints the key, the e-mail address, the proxy URL or any response body.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

_spec = importlib.util.spec_from_file_location(
    "s2_preflight", Path(__file__).with_name("semantic_scholar_preflight.py"))
_s2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_s2)
run_preflight = _s2.run_preflight  # shared retry/backoff policy

OPENALEX_URL = "https://api.openalex.org/works?per-page=1&select=id"
CROSSREF_URL = "https://api.crossref.org/works?rows=0"

# fetch() -> (status, retry_after, response_headers)
RichFetch = Callable[[], Tuple[int, Optional[str], Dict[str, str]]]


def _opener(proxy: str):
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"https": proxy, "http": proxy}))
    return urllib.request.build_opener(*handlers)


def live_fetch(url: str, headers: Dict[str, str], proxy: str) -> RichFetch:
    opener = _opener(proxy)

    def fetch():
        req = urllib.request.Request(url, headers=headers)
        try:
            with opener.open(req, timeout=30) as resp:
                return resp.status, None, {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            hdrs = {k.lower(): v for k, v in (exc.headers or {}).items()}
            return exc.code, hdrs.get("retry-after"), hdrs
        except (urllib.error.URLError, OSError):
            return 0, None, {}

    return fetch


def openalex_auth_params(key: str, mailto: str) -> Dict[str, str]:
    """The OpenAlex credential parameters, built the way search_openalex builds them."""
    params: Dict[str, str] = {}
    if mailto:
        params["mailto"] = mailto
    if key:
        params["api_key"] = key
    return params


def openalex_preflight_url(key: str, mailto: str) -> str:
    return OPENALEX_URL + "&" + urllib.parse.urlencode(openalex_auth_params(key, mailto))


def check_openalex(env, fetch_factory=live_fetch, sleep=None, log=print, require=False) -> bool:
    key = (env.get("OPENALEX_API_KEY") or "").strip()
    if not key:
        if require:
            log("::error::OPENALEX_API_KEY is not configured.")
            return False
        log("OpenAlex: no API key configured; continuing keyless (lower rate limits).")
        return True
    mailto = (env.get("OPENALEX_MAILTO") or "").strip()
    url = openalex_preflight_url(key, mailto)
    rich = fetch_factory(url, {}, env.get("SYCO_PUBLIC_EGRESS_PROXY", ""))
    ok = run_preflight(lambda: rich()[:2], **({"sleep": sleep} if sleep else {}),
                       log=lambda m: log(m.replace("Semantic Scholar", "OpenAlex")
                                          .replace("SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY")))
    if ok:
        log(f"OpenAlex API key accepted{' (with contact e-mail)' if mailto else ''}.")
    return ok


def check_crossref(env, fetch_factory=live_fetch, sleep=None, log=print, require=False) -> bool:
    mailto = (env.get("CROSSREF_MAILTO") or env.get("OPENALEX_MAILTO") or "").strip()
    if not mailto:
        if require:
            log("::error::CROSSREF_MAILTO (or OPENALEX_MAILTO) is not configured.")
            return False
        log("Crossref: no contact e-mail configured; using the public pool.")
        return True
    url = CROSSREF_URL + "&mailto=" + urllib.parse.quote(mailto)
    rich = fetch_factory(url, {}, env.get("SYCO_PUBLIC_EGRESS_PROXY", ""))
    seen: Dict[str, str] = {}

    def fetch():
        status, retry_after, hdrs = rich()
        seen.clear(); seen.update(hdrs)
        return status, retry_after

    ok = run_preflight(fetch, **({"sleep": sleep} if sleep else {}),
                       log=lambda m: log(m.replace("Semantic Scholar", "Crossref")
                                          .replace("rejected the API key", "refused the request")
                                          .replace("Check the SEMANTIC_SCHOLAR_API_KEY secret. ", "")))
    if ok:
        pool = seen.get("x-api-pool", "").strip().lower()
        if pool == "polite":
            log("Crossref: contact e-mail accepted (polite pool).")
        elif pool:
            log(f"Crossref: request served from the '{pool}' pool, not 'polite'.")
        else:
            log("Crossref: request succeeded; Crossref did not report its pool.")
    return ok


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    require = "--require" in argv
    names = [a for a in argv if not a.startswith("--")]
    checks = {"openalex": check_openalex, "crossref": check_crossref}
    if not names or any(n not in checks for n in names):
        print("usage: provider_preflight.py {openalex|crossref}... [--require]")
        return 2
    results = [checks[n](os.environ, require=require) for n in names]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
