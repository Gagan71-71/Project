"""Scholarly metadata providers with polite retries and a local SQLite response cache."""
from __future__ import annotations
import email.utils
import hashlib
import json
import os
import random
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl, urlencode as encode_qs
import requests
from .secure_egress import configured_public_egress_proxy, validate_public_host

UA = "SycophancyResearchDiscovery/2.4 (academic literature discovery; contact via OPENALEX_MAILTO)"
CACHE_PATH = Path(os.getenv("SYCO_SEARCH_CACHE", str(Path.home() / ".sycophancy_search" / "http_cache.sqlite3")))
CACHE_TTL = int(os.getenv("SYCO_SEARCH_CACHE_TTL", "86400"))
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
ALLOWED_PROVIDER_HOSTS = {"api.openalex.org", "api.crossref.org", "api.semanticscholar.org",
                          "export.arxiv.org", "www.ebi.ac.uk"}


class ProviderRequestError(RuntimeError):
    """Sanitized provider failure safe to surface to callers."""


# Per-search request telemetry. Cleared by search_all before each provider call.
_REQUEST_EVENTS = []


def _redact_url(url):
    """Remove credential and personal contact query values from diagnostics."""
    try:
        parts = urlsplit(str(url))
        sensitive = {"api_key", "apikey", "key", "token", "access_token", "mailto", "email"}
        query = [(k, "[REDACTED]" if k.casefold() in sensitive else v)
                 for k, v in parse_qsl(parts.query, keep_blank_values=True)]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, encode_qs(query), parts.fragment))
    except Exception:
        return "[URL REDACTED]"

def _redact_text(value):
    text=str(value or "")
    return re.sub(r"(?i)([?&](?:api_key|apikey|key|token|access_token|mailto|email)=)[^&\s]+",
                  r"\1[REDACTED]",text)


MAX_PROVIDER_RESPONSE_BYTES = 8_000_000


def _buffer_provider_response(response, max_bytes=MAX_PROVIDER_RESPONSE_BYTES):
    """Consume a streamed provider response under a strict byte ceiling."""
    try:
        raw_length = response.headers.get("Content-Length") if response.headers else None
        if raw_length is not None:
            try:
                declared = int(raw_length)
            except (TypeError, ValueError):
                raise ProviderRequestError("Provider response has an invalid Content-Length header.") from None
            if declared < 0:
                raise ProviderRequestError("Provider response has an invalid Content-Length header.")
            if declared > max_bytes:
                raise ProviderRequestError("Provider response exceeds the 8 MB response limit.")
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            body.extend(chunk)
            if len(body) > max_bytes:
                raise ProviderRequestError("Provider response exceeds the 8 MB response limit.")
        response._content = bytes(body)
        response._content_consumed = True
    finally:
        response.close()


def _cache_get(key):
    try:
        if not CACHE_PATH.exists(): return None
        with sqlite3.connect(CACHE_PATH, timeout=3) as db:
            row = db.execute("SELECT created, body FROM responses WHERE cache_key=?", (key,)).fetchone()
        if row and time.time() - row[0] < CACHE_TTL:
            return json.loads(row[1])
    except Exception:
        return None
    return None


def _cache_put(key, payload):
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(CACHE_PATH, timeout=3) as db:
            db.execute("CREATE TABLE IF NOT EXISTS responses (cache_key TEXT PRIMARY KEY, created REAL, body TEXT)")
            db.execute("INSERT OR REPLACE INTO responses(cache_key,created,body) VALUES(?,?,?)",
                       (key, time.time(), json.dumps(payload)))
            db.commit()
    except Exception:
        pass


def _validated_provider_request_url(url, params=None):
    """Prepare once and validate both raw and prepared URLs before cache or I/O.

    Raw-authority checks run before Requests can normalize ambiguous user-info,
    percent-escaped hosts, root-dot aliases, or backslash forms. The returned
    prepared URL is the exact URL used for the cache key and outbound request.
    """
    message = "Provider URL is outside the fixed HTTPS host allowlist"
    if (
        not isinstance(url, str)
        or not url
        or chr(92) in url
        or any(ord(char) <= 0x20 or ord(char) == 0x7F for char in url)
    ):
        raise ValueError(message)

    def checked_origin(candidate):
        parts = urlsplit(candidate)
        if (
            parts.scheme.lower() != "https"
            or not parts.netloc
            or "@" in parts.netloc
            or "%" in parts.netloc
            or chr(92) in candidate
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError(message)
        host = parts.hostname
        if not host or host.endswith(".") or parts.port not in (None, 443):
            raise ValueError(message)
        host = host.encode("idna").decode("ascii").lower()
        if host not in ALLOWED_PROVIDER_HOSTS:
            raise ValueError(message)
        return parts.scheme.lower(), host, parts.port or 443

    try:
        raw_origin = checked_origin(url)
        prepared_url = requests.Request("GET", url, params=params).prepare().url
        prepared_origin = checked_origin(prepared_url)
        if prepared_origin != raw_origin:
            raise ValueError(message)
    except (TypeError, ValueError, UnicodeError, requests.RequestException):
        raise ValueError(message) from None
    return prepared_url, prepared_origin[1]


def _request(url, params=None, headers=None, timeout=25, expect="json", cache=True):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    started = time.perf_counter()
    event = {
        "host": "",
        "url": "[URL REDACTED]",
        "cache_hit": False,
        "http_status": None,
        "attempts": 0,
        "elapsed_ms": 0,
        "error": "",
    }
    try:
        request_url, host = _validated_provider_request_url(url, params=params)
    except ValueError:
        event.update({
            "error": "Provider URL is outside the fixed HTTPS host allowlist",
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        })
        _REQUEST_EVENTS.append(event)
        raise
    event.update({"host": host, "url": _redact_url(request_url)})
    key = hashlib.sha256((expect + "|" + request_url).encode()).hexdigest()

    # Validate the exact origin before consulting the cache. A poisoned or
    # stale cache must never make a disallowed URL appear to be an allowed one.
    if cache:
        hit = _cache_get(key)
        if hit is not None:
            event.update({
                "cache_hit": True,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            _REQUEST_EVENTS.append(event)
            return hit

    proxy = configured_public_egress_proxy()
    validate_public_host(host, 443)
    last = None
    for attempt in range(4):
        event["attempts"] = attempt + 1
        session = requests.Session()
        session.trust_env = False
        response = None
        try:
            # Send exactly the prepared URL whose origin and query were checked.
            # Do not pass params again: that would create a second preparation.
            response = session.get(
                request_url,
                headers=h,
                timeout=timeout,
                proxies={"https": proxy},
                allow_redirects=False,
                stream=True,
            )
            event["http_status"] = getattr(response, "status_code", None)
            if 300 <= getattr(response, "status_code", 200) < 400:
                response.close()
                raise ProviderRequestError(
                    "Provider redirects are blocked to prevent credential forwarding"
                )
            if getattr(response, "status_code", 200) in RETRYABLE:
                if attempt == 3:
                    response.raise_for_status()
                retry_after = getattr(response, "headers", {}).get("Retry-After", "")
                try:
                    delay = min(30.0, max(1.0, float(retry_after)))
                except ValueError:
                    try:
                        dt = email.utils.parsedate_to_datetime(retry_after)
                        delay = min(30.0, max(1.0, dt.timestamp() - time.time()))
                    except Exception:
                        delay = min(12.0, (2 ** attempt) + random.random())
                time.sleep(delay)
                continue
            response.raise_for_status()
            _buffer_provider_response(response)
            payload = response.json() if expect == "json" else response.text
            if cache:
                _cache_put(key, payload)
            event["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            _REQUEST_EVENTS.append(event)
            return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last = exc
            if attempt == 3:
                event["error"] = type(exc).__name__
                event["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
                _REQUEST_EVENTS.append(event)
                raise ProviderRequestError(
                    f"Provider request failed ({type(exc).__name__}); details redacted."
                ) from None
            time.sleep(min(12.0, (2 ** attempt) + random.random()))
        except ProviderRequestError as exc:
            event["error"] = type(exc).__name__
            event["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            _REQUEST_EVENTS.append(event)
            raise
        except Exception as exc:
            event["error"] = type(exc).__name__
            event["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            _REQUEST_EVENTS.append(event)
            raise ProviderRequestError(
                f"Provider request failed ({type(exc).__name__}); details redacted."
            ) from None
        finally:
            if response is not None:
                response.close()
            session.close()
    event["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    _REQUEST_EVENTS.append(event)
    if last:
        raise last
    raise RuntimeError("Request failed without a response")


def _get(url, params=None, headers=None, timeout=25):
    return _request(url, params=params, headers=headers, timeout=timeout, expect="json")


def _get_text(url, params=None, headers=None, timeout=35):
    return _request(url, params=params, headers=headers, timeout=timeout, expect="text")


def _abstract_from_inverted(inv):
    if not inv: return ""
    words = []
    for word, positions in inv.items():
        for pos in positions: words.append((pos, word))
    return " ".join(w for _, w in sorted(words))


def _openalex_record(x, source="OpenAlex"):
    loc = x.get("primary_location") or {}
    return {"title": x.get("title") or "", "doi": (x.get("doi") or "").replace("https://doi.org/", ""),
            "abstract": _abstract_from_inverted(x.get("abstract_inverted_index")),
            "year": x.get("publication_year"),
            "authors": "; ".join(a.get("author", {}).get("display_name", "") for a in x.get("authorships", [])[:8]),
            "source": source, "url": loc.get("landing_page_url") or x.get("doi") or "",
            "venue": (loc.get("source") or {}).get("display_name", ""),
            "publication_type": x.get("type", ""), "openalex_id": x.get("id"),
            "cited_by_count": x.get("cited_by_count", 0),
            "referenced_works": x.get("referenced_works", []),
            "is_retracted": x.get("is_retracted"), "updated_date": x.get("updated_date"),
            "publication_date": x.get("publication_date"),
            "keywords": [k.get("display_name", "") for k in x.get("keywords", [])]}


def search_openalex(query, per_page=50):
    params = {"search": query, "per-page": min(per_page, 100),
              "select": "id,doi,title,publication_year,publication_date,updated_date,is_retracted,authorships,abstract_inverted_index,keywords,primary_location,ids,cited_by_count,referenced_works,type"}
    mailto = os.getenv("OPENALEX_MAILTO")
    api_key = os.getenv("OPENALEX_API_KEY")
    if mailto: params["mailto"] = mailto
    if api_key: params["api_key"] = api_key
    data = _get("https://api.openalex.org/works", params)
    return [_openalex_record(x) for x in data.get("results", [])]


def search_crossref(query, per_page=50):
    params = {"query.bibliographic": query, "rows": min(per_page, 100),
              "select": "DOI,title,author,abstract,published,URL,container-title,type,update-to"}
    mailto = os.getenv("CROSSREF_MAILTO") or os.getenv("OPENALEX_MAILTO")
    if mailto: params["mailto"] = mailto
    data = _get("https://api.crossref.org/works", params)
    out = []
    for x in data.get("message", {}).get("items", []):
        title = (x.get("title") or [""])[0]
        date = x.get("published", {}).get("date-parts", [[None]])[0]
        authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in x.get("author", [])[:8]]
        abstract = (x.get("abstract") or "").replace("<jats:p>", " ").replace("</jats:p>", " ")
        out.append({"title": title, "doi": x.get("DOI", ""), "abstract": abstract,
                    "year": date[0] if date else None, "authors": "; ".join(authors),
                    "source": "Crossref", "url": x.get("URL", ""),
                    "venue": (x.get("container-title") or [""])[0],
                    "publication_type": x.get("type", ""), "keywords": [],
                    "crossref_update_to": x.get("update-to", [])})
    return out


def search_semantic_scholar(query, per_page=50):
    headers = {}
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")
    if key: headers["x-api-key"] = key
    params = {"query": query, "limit": min(per_page, 100),
              "fields": "title,abstract,year,authors,externalIds,url,citationCount,fieldsOfStudy,venue"}
    data = _get("https://api.semanticscholar.org/graph/v1/paper/search", params, headers=headers)
    out = []
    for x in data.get("data", []):
        ext = x.get("externalIds") or {}
        out.append({"title": x.get("title") or "", "doi": ext.get("DOI", ""),
                    "abstract": x.get("abstract") or "", "year": x.get("year"),
                    "authors": "; ".join(a.get("name", "") for a in x.get("authors", [])[:8]),
                    "source": "Semantic Scholar", "url": x.get("url", ""),
                    "venue": x.get("venue", ""), "semantic_scholar_id": x.get("paperId"),
                    "cited_by_count": x.get("citationCount", 0),
                    "keywords": x.get("fieldsOfStudy", []) or []})
    return out


def search_arxiv(query, per_page=50):
    """Search arXiv's public Atom API; no API key required."""
    params = {"search_query": f'all:{query}', "start": 0, "max_results": min(per_page, 100),
              "sortBy": "relevance", "sortOrder": "descending"}
    xml_text = _get_text("https://export.arxiv.org/api/query", params, timeout=45)
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(xml_text)
    out = []
    for entry in root.findall("a:entry", ns):
        title = " ".join((entry.findtext("a:title", default="", namespaces=ns)).split())
        abstract = " ".join((entry.findtext("a:summary", default="", namespaces=ns)).split())
        ident = entry.findtext("a:id", default="", namespaces=ns)
        arxiv_id = ident.rsplit("/", 1)[-1]
        doi_url = entry.findtext("arxiv:doi", default="", namespaces=ns)
        doi = doi_url.replace("https://doi.org/", "").replace("http://doi.org/", "").strip() if doi_url else ""
        authors = "; ".join(a.findtext("a:name", default="", namespaces=ns)
                            for a in entry.findall("a:author", ns)[:8])
        published = entry.findtext("a:published", default="", namespaces=ns)
        categories = [c.attrib.get("term", "") for c in entry.findall("a:category", ns)]
        out.append({"title": title, "doi": doi, "arxiv_id": arxiv_id, "abstract": abstract,
                    "year": int(published[:4]) if published[:4].isdigit() else None,
                    "authors": authors, "source": "arXiv", "url": ident,
                    "publication_type": "preprint", "keywords": categories})
    return out


def search_europe_pmc(query, per_page=50):
    """Search Europe PMC for life-science and interdisciplinary records."""
    params = {"query": query, "format": "json", "pageSize": min(per_page, 100),
              "resultType": "core"}
    data = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", params)
    out = []
    for x in data.get("resultList", {}).get("result", []):
        pmid, pmcid = x.get("pmid", ""), x.get("pmcid", "")
        doi = x.get("doi", "")
        url = (f"https://europepmc.org/articles/{pmcid}" if pmcid else
               f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else
               f"https://doi.org/{doi}" if doi else "")
        out.append({"title": x.get("title", ""), "doi": doi, "pmid": pmid, "pmcid": pmcid,
                    "abstract": x.get("abstractText", ""), "year": int(x["firstPublicationDate"][:4])
                    if x.get("firstPublicationDate", "")[:4].isdigit() else x.get("pubYear"),
                    "authors": x.get("authorString", ""), "source": "Europe PMC", "url": url,
                    "venue": x.get("journalTitle", ""), "publication_type": x.get("pubType", ""),
                    "keywords": [x.get("keyword", "")] if x.get("keyword") else []})
    return out


PROVIDERS = {
    "OpenAlex": search_openalex, "Crossref": search_crossref,
    "Semantic Scholar": search_semantic_scholar, "arXiv": search_arxiv,
    "Europe PMC": search_europe_pmc,
}


def search_all(query, per_provider=50, providers=None, return_diagnostics=False):
    """Run each configured provider and optionally return per-provider diagnostics."""
    names = providers or list(PROVIDERS)
    results, errors, diagnostics = [], [], []
    for name in names:
        before = len(results)
        _REQUEST_EVENTS.clear()
        started = time.perf_counter()
        error = ""
        try:
            if name not in PROVIDERS:
                raise KeyError(f"Unknown provider: {name}")
            rows = PROVIDERS[name](query, per_provider)
            results.extend(rows)
        except Exception as e:
            error = _redact_text(f"{type(e).__name__}: {e}")
            errors.append(f"{name}: {error}")
        elapsed = round((time.perf_counter()-started)*1000, 1)
        events = [dict(x) for x in _REQUEST_EVENTS]
        statuses = [x.get("http_status") for x in events if x.get("http_status") is not None]
        count = len(results) - before
        diagnostics.append({"provider": name, "query": query,
            "called": bool(events), "status": "error" if error else ("success" if count else "zero_results"),
            "records_returned": count, "request_count": len(events),
            "http_statuses": statuses, "cache_hits": sum(bool(x.get("cache_hit")) for x in events),
            "elapsed_ms": elapsed, "error": error, "requests": events})
        # arXiv explicitly requests considerate pacing between calls.
        if name == "arXiv": time.sleep(3.0)
        else: time.sleep(0.2)
    if return_diagnostics:
        return results, errors, diagnostics
    return results, errors
