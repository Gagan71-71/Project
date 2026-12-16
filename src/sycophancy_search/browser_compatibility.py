"""Two-tier, allowlisted citation-link audit with optional Playwright engines.

Tier 1 measures HTTP/TLS/redirect reachability only. It NEVER infers CORS success.
Tier 2 runs real browser fetch() from a controlled synthetic origin and separately
checks top-level navigation. WebKit is an engine proxy, not Safari/ITP certification.
"""
from __future__ import annotations
import argparse, asyncio, csv, ipaddress, json, socket, time, os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import requests
from .secure_egress import configured_public_egress_proxy, _reject_ipv4_mapped_ipv6
from .link_validation import redact_url

UA = "IndependentResearchWorkspace-LinkAudit/1.0 (+research citation validation)"


def normalize_url(raw: str) -> str:
    value = str(raw or "").strip()
    p = urlsplit(value)
    if p.scheme.lower() != "https" or not p.hostname or p.username or p.password:
        raise ValueError("Only credential-free HTTPS URLs are accepted")
    if p.port not in (None, 443):
        raise ValueError("Only default HTTPS port 443 is accepted")
    host = p.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-literal URLs are not accepted; use an explicitly allowlisted DNS hostname")
    return urlunsplit(("https", host, p.path or "/", p.query, ""))


def validate_host(host: str, allow_hosts: set[str]) -> None:
    host = host.lower().rstrip(".")
    if host not in allow_hosts:
        raise ValueError(f"Host not explicitly allowlisted: {host}")
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"DNS resolution failed: {type(exc).__name__}") from exc
    if not answers:
        raise ValueError("DNS returned no addresses")
    for answer in answers:
        ip = ipaddress.ip_address(answer[4][0])
        try:  # mapped, NAT64/IPv4-compatible and multicast answers
            _reject_ipv4_mapped_ipv6(ip)
        except RuntimeError:
            raise ValueError(f"Non-public destination rejected: {ip}") from None
        if not ip.is_global:
            raise ValueError(f"Non-public destination rejected: {ip}")


def _http_check(url: str, allow_hosts: set[str], timeout: float, max_redirects: int, max_bytes: int) -> dict:
    started = time.monotonic()
    current = url
    history = []
    proxy = configured_public_egress_proxy()
    session = requests.Session()
    session.trust_env = False
    session.headers.update({"User-Agent": UA, "Accept": "text/html,application/pdf,application/json,*/*"})
    try:
        for hop in range(max_redirects + 1):
            p = urlsplit(current)
            validate_host(p.hostname or "", allow_hosts)
            response = session.get(current, allow_redirects=False, timeout=timeout, stream=True,
                                   proxies={"https": proxy})
            status = response.status_code
            ctype = response.headers.get("content-type", "")
            length = response.headers.get("content-length")
            if status in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                response.close()
                if not location:
                    return {"http_status": status, "http_state": "redirect_without_location", "final_url": redact_url(current),
                            "redirects": history, "elapsed_ms": round((time.monotonic()-started)*1000)}
                from urllib.parse import urljoin
                nxt = normalize_url(urljoin(current, location))
                history.append({"status": status, "from": redact_url(current), "to": redact_url(nxt)})
                current = nxt
                continue
            sample = b""
            try:
                for chunk in response.iter_content(8192):
                    sample += chunk
                    if len(sample) >= max_bytes:
                        break
            finally:
                response.close()
            state = "reachable" if 200 <= status < 400 else ("blocked_or_rate_limited" if status in (401,403,429) else "http_error")
            return {"http_status": status, "http_state": state, "final_url": redact_url(current),
                    "content_type": ctype, "declared_content_length": length,
                    "sample_bytes": len(sample), "redirects": history,
                    "elapsed_ms": round((time.monotonic()-started)*1000)}
        return {"http_status": None, "http_state": "redirect_limit_exceeded", "final_url": redact_url(current),
                "redirects": history, "elapsed_ms": round((time.monotonic()-started)*1000)}
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        return {"http_status": None, "http_state": "unknown_or_rejected", "error": type(exc).__name__,
                "final_url": redact_url(current), "redirects": history,
                "elapsed_ms": round((time.monotonic()-started)*1000)}
    finally:
        session.close()


def browser_request_allowed(url: str, allow_hosts: set[str]) -> bool:
    """Return whether a browser request may proceed to DNS/public-address validation.

    The synthetic test origin is fulfilled locally by the route handler. All other
    requests must use HTTPS and an exact allowlisted hostname. This is a policy
    check only; it does not pin the eventual socket to the validated DNS address.
    """
    if url.startswith("http://research-validator.local/"):
        return True
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            return False
        if parsed.username or parsed.password or parsed.port not in (None, 443):
            return False
        host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        return host in allow_hosts
    except (UnicodeError, ValueError):
        return False


def load_urls(path: Path, column: str) -> list[str]:
    if path.suffix.lower() == ".txt":
        rows = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if column not in (reader.fieldnames or []):
                raise ValueError(f"CSV column {column!r} not found; columns={reader.fieldnames}")
            rows = [str(r.get(column) or "").strip() for r in reader]
    return list(dict.fromkeys(x for x in rows if x))


def tier1(urls: list[str], allow_hosts: set[str], concurrency: int, timeout: float,
          max_redirects: int, max_bytes: int) -> list[dict]:
    try:
        configured_public_egress_proxy()
    except RuntimeError:
        return [{"url":redact_url(url),"http_status":None,
                 "http_state":"blocked_egress_proxy_unconfigured","redirects":[]}
                for url in sorted(urls)]
    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(_http_check, u, allow_hosts, timeout, max_redirects, max_bytes): u for u in urls}
        for future in as_completed(futures):
            url = futures[future]
            try: row = future.result()
            except Exception as exc: row = {"http_state": "internal_error", "error": type(exc).__name__}
            results.append({"url": redact_url(url), **row})
    return sorted(results, key=lambda r: r["url"])


async def browser_engine_check(engine_name: str, urls: list[str], allow_hosts: set[str], workers: int, timeout_ms: int) -> dict:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"engine": engine_name, "availability": "playwright_not_installed", "results": []}
    try:
        proxy = configured_public_egress_proxy()
    except RuntimeError:
        return {"engine": engine_name, "availability": "egress_proxy_unconfigured", "results": []}
    async with async_playwright() as pw:
        browser_type = {"chromium": pw.chromium, "webkit": pw.webkit, "firefox": pw.firefox, "edge": pw.chromium}[engine_name]
        try:
            launch_args = {"headless": True, "proxy": {"server": proxy}}
            # Allow managed environments to supply preinstalled browser binaries.
            # Edge remains a distinct browser-brand launch target on Chromium.
            env_key = f"RESEARCH_BROWSER_{engine_name.upper()}_EXECUTABLE"
            executable = os.environ.get(env_key)
            if executable:
                launch_args["executable_path"] = executable
            elif engine_name == "edge":
                launch_args["channel"] = "msedge"
            browser = await browser_type.launch(**launch_args)
        except Exception as exc:
            return {"engine": engine_name, "availability": "browser_binary_unavailable", "error": str(exc).splitlines()[0], "results": []}
        sem = asyncio.Semaphore(workers)
        async def check(url: str) -> dict:
            async with sem:
                context = await browser.new_context(ignore_https_errors=False)
                page = await context.new_page()
                page.set_default_timeout(timeout_ms)
                result = {"url": redact_url(url), "fetch": {"state": "not_run"}, "navigation": {"state": "not_run"}}
                try:
                    # Synthetic origin is fulfilled locally. Only the requested HTTPS
                    # destination and explicitly allowlisted redirects can leave it.
                    async def guard(route):
                        req_url = route.request.url
                        if req_url.startswith("http://research-validator.local/"):
                            await route.fulfill(status=200, content_type="text/html", body="<html><body>validator</body></html>")
                            return
                        try:
                            if not browser_request_allowed(req_url, allow_hosts):
                                await route.abort("blockedbyclient")
                                return
                            p = urlsplit(req_url)
                            validate_host(p.hostname or "", allow_hosts)
                            await route.continue_()
                        except Exception:
                            await route.abort("blockedbyclient")
                    # Register at context scope so both the synthetic-origin page
                    # and the separate top-level navigation page share the same
                    # allowlist, HTTPS, redirect and public-DNS request guard.
                    await context.route("**/*", guard)
                    await page.goto("http://research-validator.local/", wait_until="domcontentloaded")
                    fetch = await page.evaluate("""async (url) => { try { const r = await fetch(url, {mode:'cors', credentials:'omit'}); return {state:'resolved', ok:r.ok, status:r.status, type:r.type, final_url:r.url}; } catch(e) { return {state:'rejected', error:e.name}; } }""", url)
                    if fetch.get("final_url"):
                        fetch["final_url"] = redact_url(fetch["final_url"])
                    result["fetch"] = fetch
                except Exception as exc:
                    result["fetch"] = {"state": "execution_error", "error": type(exc).__name__}
                try:
                    nav_page = await context.new_page()
                    response = await nav_page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    result["navigation"] = {"state": "loaded", "status": response.status if response else None,
                                             "final_url": redact_url(nav_page.url), "title": await nav_page.title()}
                except Exception as exc:
                    result["navigation"] = {"state": "failed", "error": type(exc).__name__}
                await context.close()
                return result
        results = await asyncio.gather(*(check(u) for u in urls))
        await browser.close()
        note = "WebKit engine test; not a Safari application or macOS ITP certification." if engine_name == "webkit" else None
        return {"engine": engine_name, "availability": "available", "note": note, "results": results}


def browser_sample(http_rows: list[dict], per_domain: int, include_http_failures: bool) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in http_rows:
        host = (urlsplit(row["url"]).hostname or "").lower()
        groups[host].append(row)
    chosen = []
    for host, rows in sorted(groups.items()):
        # Sample stable representatives across URL paths; also include HTTP failures
        # because browser navigation can succeed where HEAD/HTTP policy checks fail.
        chosen.extend(r["url"] for r in rows[:per_domain])
        if include_http_failures:
            chosen.extend(r["url"] for r in rows if r.get("http_state") != "reachable")
    return list(dict.fromkeys(chosen))


def run(args) -> dict:
    allow = {h.strip().lower().rstrip(".") for h in args.allow_host}
    normalized, rejected = [], []
    for raw in load_urls(Path(args.input), args.column):
        try:
            url = normalize_url(raw)
            if (urlsplit(url).hostname or "") not in allow:
                raise ValueError("Host not explicitly allowlisted")
            normalized.append(url)
        except ValueError as exc:
            rejected.append({"input": raw, "reason": str(exc)})
    normalized = list(dict.fromkeys(normalized))[:args.max_links]
    t0 = time.monotonic()
    http_rows = tier1(normalized, allow, args.concurrency, args.timeout, args.max_redirects, args.max_bytes)
    sample = browser_sample(http_rows, args.browser_samples_per_domain, True)
    engine_reports = []
    if not args.no_browser and sample:
        for engine in args.engines.split(","):
            engine = engine.strip().lower()
            if engine not in {"chromium", "webkit", "firefox", "edge"}: continue
            engine_reports.append(asyncio.run(browser_engine_check(engine, sample, allow, args.browser_workers, args.timeout_ms)))
    return {"schema_version": "1.0", "policy": {
                "tier1_is_http_only": True, "http_results_do_not_prove_cors": True,
                "browser_fetch_uses_synthetic_origin": True,
                "webkit_is_not_safari_itp_certification": True,
                "browser_sampling": f"first {args.browser_samples_per_domain} URL(s) per domain plus all HTTP non-reachable URLs",
                "allowlisted_hosts": sorted(allow)},
            "summary": {"input_unique_urls": len(load_urls(Path(args.input), args.column)),
                        "accepted_urls": len(normalized), "rejected_urls": len(rejected),
                        "http_reachable": sum(r.get("http_state")=="reachable" for r in http_rows),
                        "http_not_reachable_or_unknown": sum(r.get("http_state")!="reachable" for r in http_rows),
                        "browser_sample_urls": len(sample), "elapsed_seconds": round(time.monotonic()-t0,2)},
            "rejected": rejected, "http_results": http_rows, "browser_engines": engine_reports}


def main():
    from .runtime_config import load_local_env
    load_local_env()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", help="TXT (one URL per line) or CSV")
    ap.add_argument("--column", default="url", help="URL column for CSV")
    ap.add_argument("--allow-host", action="append", required=True, help="Exact public hostname; repeat for every permitted host")
    ap.add_argument("--max-links", type=int, default=10000)
    ap.add_argument("--concurrency", type=int, default=100)
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--max-redirects", type=int, default=5)
    ap.add_argument("--max-bytes", type=int, default=32768)
    ap.add_argument("--browser-samples-per-domain", type=int, default=1)
    ap.add_argument("--browser-workers", type=int, default=6)
    ap.add_argument("--timeout-ms", type=int, default=8000)
    ap.add_argument("--engines", default="chromium,webkit,firefox,edge")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--output", default="link_audit_report.json")
    args = ap.parse_args()
    if args.max_links < 1 or args.concurrency < 1 or args.browser_workers < 1 or args.browser_samples_per_domain < 1:
        ap.error("limits and concurrency values must be positive")
    report = run(args)
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    print(f"Report: {args.output}")

if __name__ == "__main__": main()
