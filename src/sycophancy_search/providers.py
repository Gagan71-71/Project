"""Scholarly metadata providers with polite retries and a local SQLite response cache."""
from __future__ import annotations
from collections.abc import Mapping
from contextlib import contextmanager
import base64
import email.utils
import hashlib
import json
import math
import os
import random
import re
import sqlite3
import stat
import sys
import time
import threading
import xml.etree.ElementTree as ET
from datetime import timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl, urlencode as encode_qs
import requests
from .secure_egress import (
    configured_public_egress_proxy, validate_public_host, _strict_urlsplit,
    _normalize_host_or_ip, _canonical_https_url, SecureEgressError,
)

UA = "SycophancyResearchDiscovery/2.4 (academic literature discovery; contact via OPENALEX_MAILTO)"
CACHE_PATH = Path(os.getenv("SYCO_SEARCH_CACHE", str(Path.home() / ".sycophancy_search" / "http_cache.sqlite3")))
CACHE_TTL = int(os.getenv("SYCO_SEARCH_CACHE_TTL", "86400"))
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
ALLOWED_PROVIDER_HOSTS = {"api.openalex.org", "api.crossref.org", "api.semanticscholar.org",
                          "export.arxiv.org", "www.ebi.ac.uk", "eutils.ncbi.nlm.nih.gov"}
# Research-facet origins (datasets, journals, patents, primary sources). They
# share this transport, cache, retry and redirect policy; the Squid allowlist on
# the egress host must list them too before live requests can succeed.
FACET_PROVIDER_HOSTS = {"api.datacite.org", "zenodo.org", "doaj.org",
                        "search.patentsview.org", "www.federalregister.gov",
                        "clinicaltrials.gov", "www.courtlistener.com", "api.uspto.gov"}
# Sources added by the research-source expansion (see source_registry.v1.json and
# config/egress/research_providers_domains.txt). Exact hosts only: each is the
# documented API origin of one provider, never a parent domain.
EXTENDED_SOURCE_HOSTS = {
    "api.core.ac.uk",              # CORE v3
    "www.wikidata.org",            # Wikidata Action API
    "ops.epo.org",                 # EPO Open Patent Services 3.2 (token + REST)
    "api.lens.org",                # Lens.org patent API
    "api.opencorporates.com",      # OpenCorporates v0.4
    "archive.org",                 # Internet Archive advanced search + metadata
    "api.www.documentcloud.org",   # DocumentCloud
    "www.muckrock.com",            # MuckRock FOIA requests
    "www.loc.gov",                 # Library of Congress / Chronicling America
    "api.govinfo.gov",             # GovInfo (GPO)
    "www.sec.gov",                 # SEC EDGAR company ticker index
    "data.sec.gov",                # SEC EDGAR submissions API
}


class ProviderRequestError(RuntimeError):
    """Sanitized provider failure safe to surface to callers.

    ``error_class`` is a short machine label (for example ``timeout`` or
    ``http_429``) used by diagnostics; it never carries URLs or secrets.
    """

    def __init__(self, *args, error_class=""):
        super().__init__(*args)
        self.error_class = error_class


class ProviderResponseError(ProviderRequestError):
    """A provider answered, but not with the documented response shape."""

    def __init__(self, *args, error_class="malformed_response"):
        super().__init__(*args, error_class=error_class)


# Per-search request telemetry. Cleared by search_all before each provider call.
_REQUEST_EVENTS = []

# Semantic Scholar's one-request-per-second account quota is shared across API
# endpoints. This lock coordinates concurrent threads in this process. The
# benchmark workflow also serializes shards and workflow events so separate
# GitHub workers cannot issue concurrent benchmark requests with this account.
_SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS = 1.0
_SEMANTIC_SCHOLAR_RATE_LOCK = threading.Lock()
_SEMANTIC_SCHOLAR_LAST_REQUEST_AT = None


def _pace_semantic_scholar_request(host):
    """Enforce a one-request-per-second start interval for Semantic Scholar."""
    global _SEMANTIC_SCHOLAR_LAST_REQUEST_AT
    if host != "api.semanticscholar.org":
        return
    with _SEMANTIC_SCHOLAR_RATE_LOCK:
        now = time.monotonic()
        if _SEMANTIC_SCHOLAR_LAST_REQUEST_AT is not None:
            remaining = (_SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS
                         - (now - _SEMANTIC_SCHOLAR_LAST_REQUEST_AT))
            if remaining > 0:
                time.sleep(remaining)
        _SEMANTIC_SCHOLAR_LAST_REQUEST_AT = time.monotonic()


# NCBI E-utilities allow 3 requests/second without an API key and 10 with one
# (https://www.ncbi.nlm.nih.gov/books/NBK25497/). Every PubMed attempt is paced.
_NCBI_HOST = "eutils.ncbi.nlm.nih.gov"
_NCBI_RATE_LOCK = threading.Lock()
_NCBI_LAST_REQUEST_AT = None


def _ncbi_min_interval():
    return 0.11 if os.getenv("NCBI_API_KEY") else 0.34


def _pace_ncbi_request(host):
    """Keep PubMed E-utilities requests under NCBI's per-second limit."""
    global _NCBI_LAST_REQUEST_AT
    if host != _NCBI_HOST:
        return
    with _NCBI_RATE_LOCK:
        now = time.monotonic()
        if _NCBI_LAST_REQUEST_AT is not None:
            remaining = _ncbi_min_interval() - (now - _NCBI_LAST_REQUEST_AT)
            if remaining > 0:
                time.sleep(remaining)
        _NCBI_LAST_REQUEST_AT = time.monotonic()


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
MAX_ATTEMPTS = 4
# A Retry-After longer than this is not slept through: the request fails at once
# as rate limited / unavailable instead of blocking a search for minutes.
MAX_RETRY_AFTER_SECONDS = 30.0
MAX_BACKOFF_SECONDS = 12.0
# A 429 whose Retry-After is at least this long means the account or IP has used
# its quota for the period (daily budgets), not a short burst limit: retrying is
# wasteful and a different network path must not be used to get around it.
QUOTA_RETRY_AFTER_SECONDS = 3600.0

# Response headers kept (truncated and redacted) on a request event so a failed
# provider can be diagnosed without the body: rate-limit state, request ids,
# the answering server and caches. Nothing else is recorded.
_DIAGNOSTIC_HEADERS = ("retry-after", "x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset",
                       "ratelimit-limit", "ratelimit-remaining", "ratelimit-reset", "x-request-id",
                       "x-amzn-requestid", "x-amz-cf-id", "cf-ray", "x-cache", "server", "via", "date",
                       "content-type", "x-served-by", "x-backend")


def _diagnostic_headers(response):
    """An allowlisted, redacted copy of a response's diagnostic headers."""
    try:
        headers = {str(k).lower(): v for k, v in (getattr(response, "headers", None) or {}).items()}
    except Exception:
        return {}
    out = {}
    for name in _DIAGNOSTIC_HEADERS:
        value = headers.get(name)
        if value:
            out[name] = _redact_text(str(value))[:120]
    return out


def _proxy_tunnel_status(exc):
    """The status the egress proxy gave a refused CONNECT (e.g. 403, 503), or None."""
    if not isinstance(exc, requests.exceptions.ProxyError):
        return None
    seen, stack = set(), [exc]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        match = re.search(r"Tunnel connection failed:\s*(\d{3})\b", str(item))
        if match:
            return int(match.group(1))
        if isinstance(item, BaseException):
            stack.extend(arg for arg in item.args if isinstance(arg, BaseException))
            for linked in (item.__cause__, item.__context__):
                if linked is not None:
                    stack.append(linked)
    return None


def _connection_error_class(exc):
    """Name the network failure precisely; the proxy and TLS cases are not retried.

    * ``proxy_tunnel_refused`` - the egress proxy answered the CONNECT with 403/407 (policy).
    * ``proxy_upstream_failed`` - the proxy accepted the CONNECT but could not reach the
      provider (Squid answers 502/503/504): a network-path failure, retried.
    * ``proxy_unreachable`` - the configured proxy did not answer at all. The request is
      never retried directly: there is no fallback to direct networking.
    * ``tls_error`` - certificate or handshake failure with the provider.
    """
    if isinstance(exc, requests.exceptions.ProxyError):
        status = _proxy_tunnel_status(exc)
        if status in (403, 407):
            return "proxy_tunnel_refused"
        if status is not None and status >= 500:
            return "proxy_upstream_failed"
        return "proxy_unreachable"
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls_error"
    if isinstance(exc, requests.Timeout):
        return "timeout"
    return "connection_error"


# A proxy that does not answer is still retried (it may be restarting or reloading), but it is
# reported as egress blocked, never as a provider outage, and never falls back to direct.
_NOT_RETRIED_CONNECTION_CLASSES = frozenset({"proxy_tunnel_refused", "tls_error"})


def _retry_after_seconds(value, now=None):
    """Parse a Retry-After header (delta-seconds or HTTP-date); None if absent or unusable."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = when.timestamp() - (time.time() if now is None else now)
    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


def _backoff_delay(attempt):
    """Exponential back-off (1, 2, 4 ... s) plus up to 1 s of random jitter, capped."""
    return min(MAX_BACKOFF_SECONDS, (2 ** attempt) + random.random())


def _http_error_class(status):
    if status == 429:
        return "http_429"
    if status in (401, 403):
        return f"http_{status}"
    if isinstance(status, int) and status >= 500:
        return "http_5xx"
    return "http_4xx"


def _buffer_provider_response(response, max_bytes=MAX_PROVIDER_RESPONSE_BYTES):
    """Consume a streamed provider response under a strict byte ceiling."""
    try:
        raw_length = response.headers.get("Content-Length") if response.headers else None
        if raw_length is not None:
            try:
                declared = int(raw_length)
            except (TypeError, ValueError):
                raise ProviderResponseError("Provider response has an invalid Content-Length header.") from None
            if declared < 0:
                raise ProviderResponseError("Provider response has an invalid Content-Length header.")
            if declared > max_bytes:
                raise ProviderRequestError("Provider response exceeds the 8 MB response limit.",
                                           error_class="response_too_large")
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            body.extend(chunk)
            if len(body) > max_bytes:
                raise ProviderRequestError("Provider response exceeds the 8 MB response limit.",
                                           error_class="response_too_large")
        response._content = bytes(body)
        response._content_consumed = True
    finally:
        response.close()


class _CacheSecurityError(OSError):
    """The optional provider cache is not stored in a safely owned location."""


def _cache_absolute_path():
    configured = Path(CACHE_PATH).expanduser()
    absolute = Path(os.path.abspath(str(configured)))
    # On macOS, /var is a system-managed symlink to /private/var. Walking from
    # / with O_NOFOLLOW therefore rejects ordinary tempfile paths such as
    # /var/folders/... before reaching the user-owned private cache directory.
    # Canonicalize only this documented OS alias; all user-configured path
    # components remain subject to the no-follow checks in _open_cache_parent.
    if sys.platform == "darwin" and absolute.parts[:2] == (os.path.sep, "var"):
        absolute = Path("/private") / Path(*absolute.parts[1:])
    return absolute


def _validate_cache_directory_component(opened, *, final):
    if not stat.S_ISDIR(opened.st_mode):
        raise _CacheSecurityError("Provider cache parent contains a non-directory component.")
    owner = os.geteuid()
    mode = stat.S_IMODE(opened.st_mode)
    if final:
        if opened.st_uid != owner or mode & 0o077:
            raise _CacheSecurityError("Provider cache directory must be user-owned and private.")
        return
    if opened.st_uid not in (0, owner):
        raise _CacheSecurityError("Provider cache path crosses a directory owned by another user.")
    # A sticky, world-writable temporary directory (for example /tmp) is safe
    # as an ancestor of a private child. Other group/world-writable ancestors
    # could let another user rename the private cache directory after open.
    if mode & 0o022 and not (mode & stat.S_ISVTX and mode & 0o002):
        raise _CacheSecurityError("Provider cache path crosses a writable shared directory.")


def _open_cache_parent(path, create):
    """Open every cache-parent component without following symlinks."""
    required = ("O_NOFOLLOW", "O_DIRECTORY", "geteuid", "fchmod")
    if os.name != "posix" or any(not hasattr(os, item) for item in required):
        raise _CacheSecurityError("Secure provider cache requires POSIX no-follow filesystem operations.")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(os.path.sep, flags)
    try:
        components = path.parent.parts[1:]
        for index, component in enumerate(components):
            _validate_cache_directory_component(os.fstat(descriptor), final=False)
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(component, mode=0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
                child = os.open(component, flags, dir_fd=descriptor)
            try:
                _validate_cache_directory_component(
                    os.fstat(child), final=index == len(components) - 1
                )
            except Exception:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child

        opened = os.fstat(descriptor)
        _validate_cache_directory_component(opened, final=True)
        current = os.stat(path.parent, follow_symlinks=False)
        if (not stat.S_ISDIR(current.st_mode) or
                (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)):
            raise _CacheSecurityError("Provider cache directory changed during validation.")
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _validate_cache_sidecars(parent_fd, filename, owner):
    """Reject symlinked, multiply-linked or broadly accessible SQLite sidecars."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    for suffix in ("-journal", "-wal", "-shm"):
        name = filename + suffix
        try:
            before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
                before.st_uid != owner or stat.S_IMODE(before.st_mode) & 0o077):
            raise _CacheSecurityError("Provider cache contains an unsafe SQLite sidecar.")
        try:
            descriptor = os.open(name, flags, dir_fd=parent_fd)
        except FileNotFoundError:
            continue
        try:
            opened = os.fstat(descriptor)
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or
                    opened.st_uid != owner or
                    (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)):
                raise _CacheSecurityError("Provider cache sidecar changed during validation.")
        finally:
            os.close(descriptor)


@contextmanager
def _cache_connection(*, create=False, read_only=False):
    """Open the optional SQLite cache only through a private, no-follow path."""
    path = _cache_absolute_path()
    if not path.name or path.name in {".", ".."}:
        raise _CacheSecurityError("Provider cache path must name a regular file.")

    parent_fd = _open_cache_parent(path, create)
    cache_fd = None
    db = None
    try:
        flags = os.O_RDWR | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        try:
            cache_fd = os.open(path.name, flags, dir_fd=parent_fd)
        except FileNotFoundError:
            if not create:
                raise
            try:
                cache_fd = os.open(
                    path.name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent_fd
                )
            except FileExistsError:
                cache_fd = os.open(path.name, flags, dir_fd=parent_fd)

        opened = os.fstat(cache_fd)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or
                opened.st_uid != os.geteuid()):
            raise _CacheSecurityError("Provider cache must be a current-user-owned single-link regular file.")
        os.fchmod(cache_fd, 0o600)
        opened = os.fstat(cache_fd)
        current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        if (not stat.S_ISREG(current.st_mode) or
                (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)):
            raise _CacheSecurityError("Provider cache file changed during validation.")

        _validate_cache_sidecars(parent_fd, path.name, os.geteuid())
        # mode=rw prevents SQLite from silently creating a replacement after a
        # concurrent deletion. The already-open descriptor and parent remain
        # held until SQLite has closed.
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)
        parent_opened = os.fstat(parent_fd)
        parent_current = os.stat(path.parent, follow_symlinks=False)
        cache_opened = os.fstat(cache_fd)
        cache_current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        if ((parent_opened.st_dev, parent_opened.st_ino) !=
                (parent_current.st_dev, parent_current.st_ino) or
                (cache_opened.st_dev, cache_opened.st_ino) !=
                (cache_current.st_dev, cache_current.st_ino) or
                not stat.S_ISREG(cache_current.st_mode) or cache_current.st_nlink != 1):
            raise _CacheSecurityError("Provider cache path changed while SQLite opened it.")
        _validate_cache_sidecars(parent_fd, path.name, os.geteuid())
        db.execute("PRAGMA trusted_schema=OFF")
        if read_only:
            db.execute("PRAGMA query_only=ON")
        yield db
    finally:
        try:
            if db is not None:
                db.close()
        finally:
            try:
                if cache_fd is not None:
                    os.close(cache_fd)
            finally:
                os.close(parent_fd)


def _reject_cache_json_constant(value):
    raise ValueError("Non-finite JSON values are not valid provider cache records.")


def _unique_cache_object(pairs):
    """Reject duplicate JSON object keys instead of accepting parser-dependent values."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Provider cache JSON contains a duplicate object key.")
        result[key] = value
    return result


def _cache_get(key, *, expect="json"):
    """Return only a bounded, fresh cache record with the expected provider payload type."""
    if expect not in {"json", "text"}:
        return None
    try:
        with _cache_connection(read_only=True) as db:
            row = db.execute(
                "SELECT created, "
                "CASE WHEN typeof(body)='text' "
                "AND length(CAST(body AS BLOB)) <= ? THEN body END, "
                "typeof(body), length(CAST(body AS BLOB)) "
                "FROM responses WHERE cache_key=?",
                (MAX_PROVIDER_RESPONSE_BYTES, key),
            ).fetchone()
        if row is None:
            return None
        created, body, body_type, body_size = row
        now = time.time()
        if (
            type(created) not in (int, float)
            or not math.isfinite(created)
            or created < 0
            or created > now + 60
            or now - created >= CACHE_TTL
        ):
            return None
        if (
            body_type != "text"
            or type(body_size) is not int
            or body_size < 0
            or body_size > MAX_PROVIDER_RESPONSE_BYTES
            or not isinstance(body, str)
        ):
            return None
        payload = json.loads(
            body,
            parse_constant=_reject_cache_json_constant,
            object_pairs_hook=_unique_cache_object,
        )
        if expect == "json" and not isinstance(payload, dict):
            return None
        if expect == "text" and not isinstance(payload, str):
            return None
        return payload
    except Exception:
        # A corrupt, stale, oversized or otherwise invalid cache entry is a miss.
        return None


def _cache_put(key, payload, *, expect="json"):
    """Store only bounded provider payloads matching the expected response type."""
    try:
        if expect == "json" and not isinstance(payload, dict):
            return
        if expect == "text" and not isinstance(payload, str):
            return
        if expect not in {"json", "text"}:
            return
        body = json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
        if len(body.encode("utf-8")) > MAX_PROVIDER_RESPONSE_BYTES:
            return
        with _cache_connection(create=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS responses (cache_key TEXT PRIMARY KEY, created REAL, body TEXT)")
            db.execute("INSERT OR REPLACE INTO responses(cache_key,created,body) VALUES(?,?,?)",
                       (key, time.time(), body))
            db.commit()
    except Exception:
        pass


# The only caller-supplied header any provider needs, and the only origin it
# may ever be sent to. Everything else (Host, Authorization, Cookie, proxy
# credentials, duplicate spellings, CR/LF-bearing values) is refused.
_API_KEY_HEADER = "x-api-key"
_API_KEY_ORIGIN = "api.semanticscholar.org"

# Named credential profiles for facet providers. The transport reads the secret
# from the named environment variable itself, so callers never handle it, and
# binds it to exactly one HTTPS origin. Header names and values never appear in
# errors or telemetry.
_CREDENTIAL_PROFILES = {
    "patentsview": {"env": "PATENTSVIEW_API_KEY", "header": "X-Api-Key",
                    "origin": "search.patentsview.org", "format": "{}"},
    "courtlistener": {"env": "COURTLISTENER_API_TOKEN", "header": "Authorization",
                      "origin": "www.courtlistener.com", "format": "Token {}"},
    "uspto_odp": {"env": "USPTO_ODP_API_KEY", "header": "X-API-KEY",
                  "origin": "api.uspto.gov", "format": "{}"},
    # Research-source expansion. Same rules: one env var, one header, bound to
    # its documented origin(s), never logged.
    "core": {"env": "CORE_API_KEY", "header": "Authorization",
             "origin": "api.core.ac.uk", "format": "Bearer {}"},
    "lens": {"env": "LENS_API_TOKEN", "header": "Authorization",
             "origin": "api.lens.org", "format": "Bearer {}"},
    # MuckRock answered an anonymous API request with HTTP 401 on 2026-12-17,
    # so a token is sent when one is configured (Django REST "Token" scheme).
    "muckrock": {"env": "MUCKROCK_API_TOKEN", "header": "Authorization",
                 "origin": "www.muckrock.com", "format": "Token {}"},
    "opencorporates": {"env": "OPENCORPORATES_API_TOKEN", "header": "X-API-TOKEN",
                       "origin": "api.opencorporates.com", "format": "{}"},
    # api.data.gov key (GovInfo). DEMO_KEY is api.data.gov's published public
    # demonstration key with a low hourly limit; it is used only when no key is
    # configured, and the request event records that it was the demo key.
    "govinfo": {"env": "GOVINFO_API_KEY", "header": "X-Api-Key",
                "origin": "api.govinfo.gov", "format": "{}", "public_fallback": "DEMO_KEY"},
    # SEC EDGAR fair access: a declared User-Agent naming the requester and a
    # contact address. Not a secret, but it is personal contact data, so it is
    # handled like one (never logged). Spaces are allowed in this value only.
    "sec_edgar": {"env": "SEC_EDGAR_USER_AGENT", "header": "User-Agent",
                  "origins": ("www.sec.gov", "data.sec.gov"), "format": "{}", "allow_spaces": True},
    # EPO OPS: OAuth 2 client credentials. The transport exchanges the consumer
    # key/secret for a short-lived bearer token at ops.epo.org and sends only the
    # token, only to ops.epo.org.
    "epo_ops": {"oauth": True, "env": "EPO_OPS_CONSUMER_KEY", "secret_env": "EPO_OPS_CONSUMER_SECRET",
                "header": "Authorization", "origin": "ops.epo.org", "format": "Bearer {}",
                "token_url": "https://ops.epo.org/3.2/auth/accesstoken"},
}


class MissingProviderCredential(ProviderRequestError):
    """A provider that requires a credential has none configured."""


def _credential_header(profile_name, host, *, required):
    if profile_name is None:
        return {}
    profile = _CREDENTIAL_PROFILES.get(profile_name)
    if profile is None:
        raise ValueError("Provider request names an unknown credential profile.")
    origins = tuple(profile.get("origins") or (profile["origin"],))
    if host not in origins:
        raise ValueError("Provider credential may only be sent to its fixed provider origin.")
    if profile.get("oauth"):
        return {profile["header"]: profile["format"].format(_oauth_bearer_token(profile_name, profile))}
    value = os.getenv(profile["env"], "")
    if not value and profile.get("public_fallback"):
        value = profile["public_fallback"]
    if not value:
        if required:
            raise MissingProviderCredential(
                f"{profile['env']} is not configured; this provider requires a key.")
        return {}
    low = 32 if profile.get("allow_spaces") else 33
    if (len(value) > 4096 or value != value.strip()
            or any(ord(char) < low or ord(char) > 126 for char in value)):
        raise ValueError("Provider credential is malformed; value withheld.")
    return {profile["header"]: profile["format"].format(value)}


def credential_profile_status(profile_name):
    """Presence-only view of a credential profile: never the value.

    Returns ``configured`` / ``public_fallback`` / ``missing`` and the env names.
    """
    profile = _CREDENTIAL_PROFILES.get(profile_name)
    if profile is None:
        raise ValueError("Unknown credential profile.")
    names = [profile["env"]] + ([profile["secret_env"]] if profile.get("secret_env") else [])
    present = all(bool(os.getenv(n, "")) for n in names)
    if present:
        state = "configured"
    elif profile.get("public_fallback") and not os.getenv(profile["env"], ""):
        state = "public_fallback"
    else:
        state = "missing"
    return {"profile": profile_name, "env": names, "state": state}


# In-process cache of OAuth bearer tokens: profile -> (token, expires_monotonic).
_OAUTH_TOKENS = {}
_OAUTH_LOCK = threading.Lock()
MAX_OAUTH_RESPONSE_BYTES = 64_000


def _oauth_bearer_token(profile_name, profile):
    """Exchange client credentials for a bearer token at the profile's token URL.

    Same egress rules as provider requests: configured proxy only, ambient proxy
    variables ignored, public DNS check, no redirects, bounded response. Neither
    the client secret nor the token ever reaches an event, error or cache.
    """
    key = os.getenv(profile["env"], "")
    secret = os.getenv(profile.get("secret_env", ""), "")
    if not key or not secret:
        raise MissingProviderCredential(
            f"{profile['env']} and {profile['secret_env']} are not configured; this provider requires them.")
    for value in (key, secret):
        if len(value) > 4096 or any(ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("Provider credential is malformed; value withheld.")
    with _OAUTH_LOCK:
        cached = _OAUTH_TOKENS.get(profile_name)
        if cached and cached[1] > time.monotonic() + 30:
            return cached[0]
    token_url = profile["token_url"]
    parts = _strict_urlsplit(token_url)
    host = _normalize_host_or_ip(parts.hostname or "")
    if parts.scheme != "https" or host != profile["origin"] or parts.port not in (None, 443):
        raise ValueError("OAuth token URL must be HTTPS on the provider's own origin.")
    proxy = configured_public_egress_proxy()
    validate_public_host(host, 443)
    basic = base64.b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
    session = requests.Session()
    session.trust_env = False
    response = None
    try:
        response = session.post(token_url, data={"grant_type": "client_credentials"},
                                headers={"User-Agent": UA, "Authorization": f"Basic {basic}",
                                         "Content-Type": "application/x-www-form-urlencoded"},
                                timeout=25, proxies={"https": proxy}, allow_redirects=False, stream=True)
        status = getattr(response, "status_code", 0)
        if 300 <= status < 400:
            raise ProviderRequestError("Token endpoint redirect blocked.", error_class="redirect_blocked")
        if status in (400, 401, 403):
            raise ProviderRequestError(f"Token request refused (HTTP {status}); details redacted.",
                                       error_class="invalid_credential")
        if status >= 400:
            raise ProviderRequestError(f"Token request failed (HTTP {status}); details redacted.",
                                       error_class=_http_error_class(status))
        _buffer_provider_response(response, max_bytes=MAX_OAUTH_RESPONSE_BYTES)
        try:
            payload = response.json()
        except ValueError:
            raise ProviderResponseError("Token endpoint returned a response that is not valid JSON.") from None
        token = payload.get("access_token") if isinstance(payload, Mapping) else None
        if not isinstance(token, str) or not token or len(token) > 4096 or any(
                ord(char) < 33 or ord(char) > 126 for char in token):
            raise ProviderResponseError("Token endpoint returned no usable access token.")
        try:
            lifetime = max(60, min(int(payload.get("expires_in") or 1200), 3600))
        except (TypeError, ValueError):
            lifetime = 1200
    except (requests.Timeout, requests.ConnectionError) as exc:
        raise ProviderRequestError(f"Token request failed ({type(exc).__name__}); details redacted.",
                                   error_class="proxy_tunnel_refused" if _proxy_refused_tunnel(exc)
                                   else "timeout" if isinstance(exc, requests.Timeout) else "connection_error") from None
    finally:
        if response is not None:
            response.close()
        session.close()
    with _OAUTH_LOCK:
        _OAUTH_TOKENS[profile_name] = (token, time.monotonic() + lifetime)
    return token


def _validated_provider_headers(headers):
    """Allow only the one provider-specific credential header; reject routing or ambient credentials.

    Error messages never echo header names or values, so a rejected credential
    cannot leak into diagnostics.
    """
    if headers is None:
        headers = {}
    if not isinstance(headers, Mapping):
        raise ValueError("Provider request contains an unsupported or unsafe header.")

    result = {"User-Agent": UA}
    seen = set()
    for name, value in headers.items():
        if not isinstance(name, str) or name != name.strip():
            raise ValueError("Provider request contains an unsupported or unsafe header.")
        normalized = name.casefold()
        if normalized != _API_KEY_HEADER or normalized in seen:
            raise ValueError("Provider request contains an unsupported or unsafe header.")
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 4096
            or any(ord(char) < 33 or ord(char) > 126 for char in value)
        ):
            raise ValueError("Provider request contains an unsupported or unsafe header.")
        seen.add(normalized)
        result[_API_KEY_HEADER] = value
    return result


_PROXY_REFUSAL = re.compile(r"Tunnel connection failed:\s*40[37]\b")


def _proxy_refused_tunnel(exc: BaseException) -> bool:
    """True when the egress proxy answered the CONNECT with 403 or 407.

    Walks the exception chain and arguments (Requests wraps urllib3's
    ProxyError, which wraps the OSError carrying the proxy's status line).
    """
    if not isinstance(exc, requests.exceptions.ProxyError):
        return False
    seen, stack = set(), [exc]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if _PROXY_REFUSAL.search(str(item)):
            return True
        if isinstance(item, BaseException):
            stack.extend(arg for arg in item.args if isinstance(arg, BaseException))
            for linked in (item.__cause__, item.__context__):
                if linked is not None:
                    stack.append(linked)
    return False


# Shape validator for the adapter call in progress. Adapters keep calling
# ``_get``/``_get_text`` with their historical signatures (callers and tests patch
# them), and the transport picks the validator up here so a malformed payload is
# never cached.
_SHAPE = threading.local()


@contextmanager
def _expect_shape(validator):
    previous = getattr(_SHAPE, "validator", None)
    _SHAPE.validator = validator
    try:
        yield
    finally:
        _SHAPE.validator = previous


def _elapsed_ms(started):
    return round((time.perf_counter() - started) * 1000, 1)


def _fail_event(event, started, error, error_class):
    """Record a request that failed before or without a provider response."""
    event.update({"error": error, "error_class": error_class, "elapsed_ms": _elapsed_ms(started)})
    _REQUEST_EVENTS.append(event)


# Query parameters that carry a provider credential (not contact details).
_CREDENTIAL_QUERY_KEYS = {"api_key", "apikey", "key", "token", "access_token"}


def _sends_credential(request_url, headers):
    """True when this request carries a provider credential (header or query key).

    Used only to tell "the provider rejected the key we sent" apart from "the
    provider refused an anonymous request"; the value itself is never read here.
    """
    if any(name.casefold() in {_API_KEY_HEADER, "authorization", "x-api-key", "x-api-token"} for name in headers):
        return True
    try:
        query = parse_qsl(urlsplit(request_url).query, keep_blank_values=False)
    except ValueError:
        return False
    return any(k.casefold() in _CREDENTIAL_QUERY_KEYS and v for k, v in query)


def _refusal_error_class(status, credential_sent):
    """401/403 with a credential attached means the credential was rejected."""
    if status in (401, 403) and credential_sent:
        return "invalid_credential"
    return _http_error_class(status)


def _request(url, params=None, headers=None, timeout=25, expect="json", cache=True,
             credential=None, credential_required=False, validate=None, classify_error=None,
             method="GET", json_body=None):
    """Fetch one provider response through the secure egress transport.

    ``validate`` (optional) checks the decoded payload's shape. A payload that
    fails it raises :class:`ProviderResponseError` and is never cached, and a
    cached payload that fails it is treated as a cache miss.

    ``classify_error`` (optional) receives ``(http_status, body_text)`` for a
    non-retryable 4xx answer and may return a more precise ``error_class`` (for
    example NCBI's HTTP 400 "API key invalid"). The body is read under the same
    size ceiling and is never logged or returned.
    """
    if validate is None:
        validate = getattr(_SHAPE, "validator", None)
    if method not in ("GET", "POST"):
        raise ValueError("Provider requests are GET, or POST with a JSON search body.")
    if method == "GET" and json_body is not None:
        raise ValueError("A JSON body is only sent with POST.")
    if method == "POST":
        if not isinstance(json_body, Mapping):
            raise ValueError("A provider POST needs a JSON object body.")
        body_bytes = json.dumps(json_body, sort_keys=True, ensure_ascii=True).encode("utf-8")
        if len(body_bytes) > 64_000:
            raise ValueError("Provider POST body is too large.")
    else:
        body_bytes = b""
    # Header policy is enforced before any cache lookup, DNS check or socket.
    h = _validated_provider_headers(headers)
    # Reject ambiguous raw authorities before Requests can normalize them.
    raw_parts = _strict_urlsplit(str(url))
    if (
        raw_parts.scheme.lower() != "https"
        or not raw_parts.hostname
        or raw_parts.username is not None
        or raw_parts.password is not None
        or raw_parts.port not in (None, 443)
    ):
        raise ValueError("Provider URL is outside the fixed HTTPS host allowlist")
    request_url = requests.Request("GET", url, params=params).prepare().url
    parts = _strict_urlsplit(request_url)
    host = (parts.hostname or "").lower()
    started = time.perf_counter()
    event = {"host": host, "url": _redact_url(request_url), "cache_hit": False,
             "cache_enabled": bool(cache), "http_status": None, "attempts": 0, "retries": 0,
             "retry_reasons": [], "backoff_s": 0.0, "retry_after_s": None,
             "elapsed_ms": 0, "error": "", "error_class": ""}
    # The fixed-origin policy is checked before cache access. A cache hit is still
    # a response to a provider request and must not turn an arbitrary URL into an
    # accepted source merely because a matching key happens to exist locally.
    try:
        if (
            parts.scheme.lower() != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
        ):
            raise ValueError("invalid provider origin")
        host = _normalize_host_or_ip(parts.hostname)
        raw_host = _normalize_host_or_ip(raw_parts.hostname)
        if host != raw_host:
            raise ValueError("provider authority changed during URL preparation")
        if (host not in ALLOWED_PROVIDER_HOSTS and host not in FACET_PROVIDER_HOSTS
                and host not in EXTENDED_SOURCE_HOSTS):
            raise ValueError("provider origin is not allowlisted")
        # Use the same canonical ASCII host for the cache identity and the
        # eventual request, not a separately interpreted Unicode spelling.
        request_url = _canonical_https_url(parts, host)
        event["host"] = host
        event["url"] = _redact_url(request_url)
    except (ValueError, RuntimeError, UnicodeError):
        _fail_event(event, started, "SecureEgressError: provider URL is outside the fixed HTTPS host allowlist",
                    "origin_not_allowed")
        raise ValueError("Provider URL is outside the fixed HTTPS host allowlist") from None

    # Bind the API credential to its exact provider origin (after the host has
    # been canonicalized above), so it can never be forwarded to another
    # allowlisted provider, and refuse before cache or network.
    if _API_KEY_HEADER in h and host != _API_KEY_ORIGIN:
        _fail_event(event, started, "ProviderRequestError: API key restricted to Semantic Scholar origin",
                    "credential_refused")
        raise ValueError("Semantic Scholar API key may only be sent to its fixed provider origin.")

    try:
        credential_headers = _credential_header(credential, host, required=credential_required)
    except MissingProviderCredential:
        _fail_event(event, started, "MissingProviderCredential", "missing_credential")
        raise
    except ProviderRequestError as exc:
        # OAuth token exchange failed (refused, unavailable or malformed).
        _fail_event(event, started, type(exc).__name__, getattr(exc, "error_class", "") or "provider_error")
        raise
    except SecureEgressError:
        _fail_event(event, started, "SecureEgressError: credential exchange blocked", "egress_not_configured")
        raise
    except ValueError as exc:
        _fail_event(event, started, "ProviderRequestError: credential refused", "credential_refused")
        raise ValueError(str(exc)) from None
    if credential_headers and _API_KEY_HEADER in h:
        raise ValueError("Provider request contains an unsupported or unsafe header.")
    h.update(credential_headers)
    credential_sent = _sends_credential(request_url, h)
    event["credential_sent"] = credential_sent

    event["method"] = method
    if credential and credential_headers and _CREDENTIAL_PROFILES.get(credential, {}).get("public_fallback"):
        configured = bool(os.getenv(_CREDENTIAL_PROFILES[credential]["env"], ""))
        event["credential_mode"] = "configured" if configured else "public_demo_key"
    key = hashlib.sha256((expect + "|" + method + "|" + request_url + "|").encode() + body_bytes).hexdigest()
    if method == "GET":
        # Keep historical cache keys for GET so existing caches still hit.
        key = hashlib.sha256((expect + "|" + request_url).encode()).hexdigest()
    if cache:
        hit = _cache_get(key, expect=expect)
        if hit is not None and validate is not None:
            try:
                validate(hit)
            except Exception:
                hit = None  # an invalid cached payload is a miss, never a result
        if hit is not None:
            event.update({"cache_hit": True, "elapsed_ms": _elapsed_ms(started)})
            _REQUEST_EVENTS.append(event)
            return hit
    try:
        proxy = configured_public_egress_proxy()
    except SecureEgressError:
        _fail_event(event, started, "SecureEgressError: egress proxy not configured", "egress_not_configured")
        raise
    try:
        validate_public_host(host, 443)
    except SecureEgressError:
        _fail_event(event, started, "SecureEgressError: public DNS validation failed", "dns_validation_failed")
        raise
    last = None
    for attempt in range(MAX_ATTEMPTS):
        event["attempts"] = attempt + 1
        event["retries"] = attempt
        session = requests.Session()
        session.trust_env = False
        response = None
        try:
            # Pace every attempt, including retries, before opening the socket.
            _pace_semantic_scholar_request(host)
            _pace_ncbi_request(host)
            # Send the exact Requests-prepared URL whose hostname was checked above.
            if method == "POST":
                response = session.post(request_url, data=body_bytes,
                                        headers=dict(h, **{"Content-Type": "application/json"}),
                                        timeout=timeout, proxies={"https": proxy},
                                        allow_redirects=False, stream=True)
            else:
                response = session.get(request_url, headers=h, timeout=timeout,
                                       proxies={"https":proxy}, allow_redirects=False, stream=True)
            status = getattr(response, "status_code", 200)
            event["http_status"] = status
            if isinstance(status, int) and status >= 300:
                event["response_headers"] = _diagnostic_headers(response)
            if 300 <= status < 400:
                response.close()
                raise ProviderRequestError("Provider redirects are blocked to prevent credential forwarding",
                                           error_class="redirect_blocked")
            if status in RETRYABLE:
                retry_after = _retry_after_seconds((getattr(response, "headers", None) or {}).get("Retry-After"))
                if retry_after is not None:
                    event["retry_after_s"] = round(retry_after, 3)
                if attempt == MAX_ATTEMPTS - 1 or (retry_after is not None and
                                                   retry_after > MAX_RETRY_AFTER_SECONDS):
                    event["error_class"] = _http_error_class(status)
                    if status == 429 and retry_after is not None and retry_after >= QUOTA_RETRY_AFTER_SECONDS:
                        event["error_class"] = "quota_exhausted"
                    # Message carries the status only, never the URL.
                    raise requests.HTTPError(f"HTTP {status}")
                delay = max(1.0, retry_after) if retry_after is not None else _backoff_delay(attempt)
                event["retry_reasons"].append(f"http_{status}")
                event["backoff_s"] = round(event["backoff_s"] + delay, 3)
                time.sleep(delay)
                continue
            if isinstance(status, int) and status >= 400:
                error_class = _refusal_error_class(status, credential_sent)
                if classify_error is not None:
                    try:
                        _buffer_provider_response(response)
                        refined = classify_error(status, response.text)
                    except Exception:
                        refined = None
                    if refined:
                        error_class = str(refined)
                event["error_class"] = error_class
                raise requests.HTTPError(f"HTTP {status}")
            response.raise_for_status()
            _buffer_provider_response(response)
            try:
                payload = response.json() if expect == "json" else response.text
            except ValueError:
                raise ProviderResponseError("Provider returned a response that is not valid JSON.") from None
            if validate is not None:
                validate(payload)
            if cache: _cache_put(key, payload, expect=expect)
            event["elapsed_ms"] = _elapsed_ms(started)
            _REQUEST_EVENTS.append(event)
            return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last = exc
            # The egress proxy refusing the tunnel (403/407) is a policy answer,
            # not a transient fault: retrying only adds back-off delay to every
            # topic (arXiv when it is not on the Squid allowlist).
            error_class = _connection_error_class(exc)
            if error_class != "proxy_tunnel_refused" and _proxy_refused_tunnel(exc):
                error_class = "proxy_tunnel_refused"
            refused = error_class == "proxy_tunnel_refused"
            tunnel_status = _proxy_tunnel_status(exc)
            if tunnel_status is not None:
                event["proxy_tunnel_status"] = tunnel_status
            if attempt == MAX_ATTEMPTS - 1 or error_class in _NOT_RETRIED_CONNECTION_CLASSES:
                event["error"] = "ProxyTunnelRefused" if refused else f"{type(exc).__name__}"
                event["error_class"] = error_class
                event["elapsed_ms"] = _elapsed_ms(started)
                _REQUEST_EVENTS.append(event)
                raise ProviderRequestError(f"Provider request failed ({type(exc).__name__}); details redacted.",
                                           error_class=error_class) from None
            delay = _backoff_delay(attempt)
            event["retry_reasons"].append(error_class)
            event["backoff_s"] = round(event["backoff_s"] + delay, 3)
            time.sleep(delay)
        except ProviderRequestError as exc:
            event["error"] = type(exc).__name__
            event["error_class"] = getattr(exc, "error_class", "") or "provider_error"
            event["elapsed_ms"] = _elapsed_ms(started)
            _REQUEST_EVENTS.append(event)
            raise
        except Exception as exc:
            event["error"] = f"{type(exc).__name__}"
            if not event.get("error_class"):
                status = event.get("http_status")
                event["error_class"] = (_http_error_class(status) if isinstance(status, int) and status >= 400
                                        else "unexpected_error")
            event["elapsed_ms"] = _elapsed_ms(started)
            _REQUEST_EVENTS.append(event)
            status = event.get("http_status")
            # Only the integer status is surfaced; the exception text may carry the URL.
            status_note = f" HTTP {status}" if isinstance(status, int) and status >= 400 else ""
            raise ProviderRequestError(
                f"Provider request failed ({type(exc).__name__}{status_note}); details redacted.",
                error_class=event["error_class"]) from None
        finally:
            # Keep no open sockets after this bounded request attempt.
            if response is not None:
                response.close()
            session.close()
    event["elapsed_ms"] = _elapsed_ms(started)
    _REQUEST_EVENTS.append(event)
    if last: raise last
    raise RuntimeError("Request failed without a response")


def _get(url, params=None, headers=None, timeout=25, credential=None, credential_required=False,
         validate=None, classify_error=None):
    extra = {"classify_error": classify_error} if classify_error is not None else {}
    return _request(url, params=params, headers=headers, timeout=timeout, expect="json",
                    credential=credential, credential_required=credential_required, validate=validate, **extra)


def _post_json(url, body, params=None, timeout=25, credential=None, credential_required=False,
               validate=None, cache=True):
    """POST a JSON search body (for search APIs that only take POST, such as GovInfo)."""
    return _request(url, params=params, timeout=timeout, expect="json", cache=cache, credential=credential,
                    credential_required=credential_required, validate=validate, method="POST", json_body=body)


def _get_text(url, params=None, headers=None, timeout=35, validate=None, classify_error=None,
              credential=None, credential_required=False):
    extra = {"classify_error": classify_error} if classify_error is not None else {}
    if credential is not None:
        extra.update(credential=credential, credential_required=credential_required)
    return _request(url, params=params, headers=headers, timeout=timeout, expect="text", validate=validate,
                    **extra)


def _abstract_from_inverted(inv):
    if not inv: return ""
    words = []
    for word, positions in inv.items():
        for pos in positions: words.append((pos, word))
    return " ".join(w for _, w in sorted(words))


# ---------------------------------------------------------------------------
# Identifier and shape helpers shared by the adapters
# ---------------------------------------------------------------------------

PAGE_SIZE = 100
# Hard ceiling on pages per provider call, so a large per_page cannot turn one
# search into an unbounded crawl (default 5 pages = 500 records).
MAX_PAGES = max(1, min(10, int(os.getenv("SYCO_PROVIDER_MAX_PAGES", "5") or 5)))

_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)


def _clean_doi(value):
    """Strip resolver/`doi:` prefixes and whitespace; keep the DOI's own case."""
    return _DOI_PREFIX.sub("", str(value or "").strip()).strip()


def _clean_pmid(value):
    text = re.sub(r"^https?://pubmed\.ncbi\.nlm\.nih\.gov/", "", str(value or "").strip(), flags=re.I).strip("/")
    return text if text.isdigit() else ""


def _clean_pmcid(value):
    text = re.sub(r"^https?://(?:www\.)?ncbi\.nlm\.nih\.gov/pmc/articles/", "", str(value or "").strip(),
                  flags=re.I).strip("/")
    if text.isdigit():
        text = "PMC" + text
    return text.upper() if re.fullmatch(r"(?i)PMC\d+", text) else ""


def _year(value):
    text = str(value or "")[:4]
    return int(text) if text.isdigit() else None


_CORE_FIELDS = {"title": "", "doi": "", "abstract": "", "year": None, "authors": "", "source": "",
                "url": "", "venue": "", "publication_type": "", "keywords": []}


def _normalized(row):
    """Give every provider record the same core fields; add identifiers only when present."""
    for key, default in _CORE_FIELDS.items():
        if row.get(key) is None and default is not None:
            row[key] = list(default) if isinstance(default, list) else default
        row.setdefault(key, default)
    row["doi"] = _clean_doi(row.get("doi"))
    return row


def _access_evidence(provider, pairs):
    """Licence/access facts exactly as the provider stated them (RS-08).

    Only present, non-empty values are kept; nothing is inferred here. The
    classification lives in ``licensing.source_access``.
    """
    out = []
    for field, value in pairs:
        if value is None or value == "" or value == [] or value == {}:
            continue
        if isinstance(value, (dict, list)):
            value = json.loads(json.dumps(value, default=str))
        out.append({"provider": provider, "field": field, "value": value})
    return out


def _require(condition, provider):
    if not condition:
        raise ProviderResponseError(f"{provider} returned an unexpected response shape.")


def _list_at(data, provider, *path, empty_ok_when=None):
    """Return the list at ``path``; a missing list is malformed unless the provider reported zero hits."""
    _require(isinstance(data, dict), provider)
    node = data
    for key in path:
        if not isinstance(node, dict) or key not in node:
            if empty_ok_when is not None and empty_ok_when(data):
                return []
            raise ProviderResponseError(f"{provider} returned an unexpected response shape.")
        node = node[key]
    _require(isinstance(node, list), provider)
    return node


def _collect_pages(fetch_page, per_page, *, max_total=None):
    """Fetch fixed-size pages until ``per_page`` records, a short page, or the page cap.

    ``fetch_page(page_index, page_size, offset, state)`` returns ``(rows, more, state)``.
    The page size is constant across pages so page-number pagination stays aligned.
    """
    want = max(1, int(per_page or 1))
    if max_total is not None:
        want = min(want, max_total)
    size = min(PAGE_SIZE, want)
    rows, state = [], None
    for page in range(MAX_PAGES):
        batch, more, state = fetch_page(page, size, len(rows), state)
        rows.extend(batch)
        if len(rows) >= want or not more or len(batch) < size:
            break
    return rows[:want]


def _validate_openalex(data):
    _list_at(data, "OpenAlex", "results")


def _openalex_record(x, source="OpenAlex"):
    loc = x.get("primary_location") or {}
    ids = x.get("ids") or {}
    row = {"title": x.get("title") or "", "doi": _clean_doi(x.get("doi")),
            "abstract": _abstract_from_inverted(x.get("abstract_inverted_index")),
            "year": x.get("publication_year"),
            "authors": "; ".join((a.get("author") or {}).get("display_name", "") or ""
                                 for a in (x.get("authorships") or [])[:8]),
            "source": source, "url": loc.get("landing_page_url") or x.get("doi") or "",
            "venue": (loc.get("source") or {}).get("display_name", ""),
            "publication_type": x.get("type", ""), "openalex_id": x.get("id"),
            "cited_by_count": x.get("cited_by_count", 0),
            "referenced_works": x.get("referenced_works", []),
            "is_retracted": x.get("is_retracted"), "updated_date": x.get("updated_date"),
            "publication_date": x.get("publication_date"),
            "keywords": [k.get("display_name", "") for k in (x.get("keywords") or [])]}
    pmid, pmcid = _clean_pmid(ids.get("pmid")), _clean_pmcid(ids.get("pmcid"))
    if pmid: row["pmid"] = pmid
    if pmcid: row["pmcid"] = pmcid
    evidence = _access_evidence(source, [("primary_location.license", loc.get("license")),
                                         ("primary_location.is_oa", loc.get("is_oa")),
                                         ("primary_location.version", loc.get("version"))])
    if evidence: row["access_evidence"] = evidence
    return _normalized(row)


def search_openalex(query, per_page=50):
    # Key order matches the pre-pagination URLs so existing cache entries still hit.
    params = {"search": query, "per-page": None,
              "select": "id,doi,title,publication_year,publication_date,updated_date,is_retracted,authorships,abstract_inverted_index,keywords,primary_location,ids,cited_by_count,referenced_works,type"}
    mailto = os.getenv("OPENALEX_MAILTO")
    api_key = os.getenv("OPENALEX_API_KEY")
    if mailto: params["mailto"] = mailto
    if api_key: params["api_key"] = api_key

    def fetch(page, size, offset, state):
        page_params = dict(params, **{"per-page": size})
        if page:
            page_params["page"] = page + 1
        with _expect_shape(_validate_openalex):
            data = _get("https://api.openalex.org/works", page_params)
        items = _list_at(data, "OpenAlex", "results")
        total = (data.get("meta") or {}).get("count")
        more = not isinstance(total, int) or offset + len(items) < total
        return [_openalex_record(x) for x in items if isinstance(x, dict)], more, None

    return _collect_pages(fetch, per_page, max_total=10_000)


def _validate_crossref(data):
    _list_at(data, "Crossref", "message", "items")


def search_crossref(query, per_page=50):
    params = {"query.bibliographic": query, "rows": None,
              "select": "DOI,title,author,abstract,published,URL,container-title,type,update-to,license"}
    mailto = os.getenv("CROSSREF_MAILTO") or os.getenv("OPENALEX_MAILTO")
    if mailto: params["mailto"] = mailto

    def fetch(page, size, offset, state):
        page_params = dict(params, rows=size)
        if offset:
            page_params["offset"] = offset
        with _expect_shape(_validate_crossref):
            data = _get("https://api.crossref.org/works", page_params)
        items = _list_at(data, "Crossref", "message", "items")
        total = data["message"].get("total-results")
        out = []
        for x in items:
            if not isinstance(x, dict):
                continue
            title = (x.get("title") or [""])[0]
            date = ((x.get("published") or {}).get("date-parts") or [[None]])[0] or [None]
            authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in (x.get("author") or [])[:8]]
            abstract = (x.get("abstract") or "").replace("<jats:p>", " ").replace("</jats:p>", " ")
            row = {"title": title, "doi": x.get("DOI", ""), "abstract": abstract,
                   "year": date[0] if date else None, "authors": "; ".join(authors),
                   "source": "Crossref", "url": x.get("URL", ""),
                   "venue": (x.get("container-title") or [""])[0],
                   "publication_type": x.get("type", ""), "keywords": [],
                   "crossref_update_to": x.get("update-to", [])}
            licences = [{k: item.get(k) for k in ("URL", "content-version", "start", "delay-in-days")
                         if item.get(k) is not None}
                        for item in (x.get("license") or []) if isinstance(item, dict)]
            evidence = _access_evidence("Crossref", [("license", licences)])
            if evidence: row["access_evidence"] = evidence
            out.append(_normalized(row))
        more = not isinstance(total, int) or offset + len(items) < total
        return out, more, None

    # Crossref rejects offsets beyond 10,000 (cursor paging is needed past that).
    return _collect_pages(fetch, per_page, max_total=10_000)


def _semantic_scholar_empty(data):
    return data.get("total") == 0


def _validate_semantic_scholar(data):
    _list_at(data, "Semantic Scholar", "data", empty_ok_when=_semantic_scholar_empty)


def search_semantic_scholar(query, per_page=50):
    headers = {}
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")
    if key: headers["x-api-key"] = key
    params = {"query": query, "limit": None,
              "fields": "title,abstract,year,authors,externalIds,url,citationCount,fieldsOfStudy,venue,"
                        "isOpenAccess,openAccessPdf"}

    def fetch(page, size, offset, state):
        page_params = dict(params, limit=size)
        if offset:
            page_params["offset"] = offset
        with _expect_shape(_validate_semantic_scholar):
            data = _get("https://api.semanticscholar.org/graph/v1/paper/search", page_params, headers=headers)
        items = _list_at(data, "Semantic Scholar", "data", empty_ok_when=_semantic_scholar_empty)
        out = []
        for x in items:
            if not isinstance(x, dict):
                continue
            ext = x.get("externalIds") or {}
            row = {"title": x.get("title") or "", "doi": ext.get("DOI", ""),
                   "abstract": x.get("abstract") or "", "year": x.get("year"),
                   "authors": "; ".join(a.get("name", "") or "" for a in (x.get("authors") or [])[:8]),
                   "source": "Semantic Scholar", "url": x.get("url", ""),
                   "venue": x.get("venue", ""), "semantic_scholar_id": x.get("paperId"),
                   "cited_by_count": x.get("citationCount", 0),
                   "keywords": x.get("fieldsOfStudy", []) or []}
            pmid, pmcid = _clean_pmid(ext.get("PubMed")), _clean_pmcid(ext.get("PubMedCentral"))
            if pmid: row["pmid"] = pmid
            if pmcid: row["pmcid"] = pmcid
            if ext.get("ArXiv"): row["arxiv_id"] = str(ext["ArXiv"])
            pdf = x.get("openAccessPdf") if isinstance(x.get("openAccessPdf"), dict) else {}
            evidence = _access_evidence("Semantic Scholar", [("isOpenAccess", x.get("isOpenAccess")),
                                                             ("openAccessPdf.license", pdf.get("license")),
                                                             ("openAccessPdf.status", pdf.get("status"))])
            if evidence: row["access_evidence"] = evidence
            out.append(_normalized(row))
        return out, "next" in data, None

    # The search endpoint only serves offset + limit below 1,000.
    return _collect_pages(fetch, per_page, max_total=999)


_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
         "opensearch": "http://a9.com/-/spec/opensearch/1.1/"}
_ARXIV_ABS = re.compile(r"^https?://arxiv\.org/abs/", re.I)


def _parse_arxiv_feed(xml_text):
    """Parse an arXiv Atom feed; an error entry or a non-feed document is malformed."""
    try:
        root = ET.fromstring(xml_text)
    except (ET.ParseError, TypeError, ValueError):
        raise ProviderResponseError("arXiv returned a response that is not valid Atom XML.") from None
    if root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ProviderResponseError("arXiv returned an unexpected response shape.")
    for entry in root.findall("a:entry", _ATOM):
        if "/api/errors" in (entry.findtext("a:id", default="", namespaces=_ATOM) or ""):
            raise ProviderResponseError("arXiv answered with an API error entry.", error_class="provider_error_entry")
    return root


def search_arxiv(query, per_page=50):
    """Search arXiv's public Atom API; no API key required."""
    ns = _ATOM

    def fetch(page, size, offset, state):
        if page:
            time.sleep(3.0)  # arXiv asks for at least three seconds between calls
        params = {"search_query": f'all:{query}', "start": offset, "max_results": size,
                  "sortBy": "relevance", "sortOrder": "descending"}
        with _expect_shape(_parse_arxiv_feed):
            xml_text = _get_text("https://export.arxiv.org/api/query", params, timeout=45)
        root = _parse_arxiv_feed(xml_text)
        out = []
        entries = root.findall("a:entry", ns)
        for entry in entries:
            title = " ".join((entry.findtext("a:title", default="", namespaces=ns)).split())
            abstract = " ".join((entry.findtext("a:summary", default="", namespaces=ns)).split())
            ident = entry.findtext("a:id", default="", namespaces=ns).strip()
            # Keep old-style identifiers whole (hep-th/9901001v1), not just the last segment.
            arxiv_id = _ARXIV_ABS.sub("", ident) if _ARXIV_ABS.match(ident) else ident.rsplit("/", 1)[-1]
            doi = _clean_doi(entry.findtext("arxiv:doi", default="", namespaces=ns))
            authors = "; ".join(a.findtext("a:name", default="", namespaces=ns)
                                for a in entry.findall("a:author", ns)[:8])
            published = entry.findtext("a:published", default="", namespaces=ns)
            categories = [c.attrib.get("term", "") for c in entry.findall("a:category", ns)]
            out.append(_normalized({"title": title, "doi": doi, "arxiv_id": arxiv_id, "abstract": abstract,
                        "year": _year(published), "authors": authors, "source": "arXiv",
                        # The Atom id is an http:// URI; arXiv serves the same page over HTTPS.
                        "url": ("https://" + ident[len("http://"):]) if ident.startswith("http://arxiv.org/") else ident,
                        "publication_type": "preprint", "keywords": categories}))
        total = root.findtext("opensearch:totalResults", default="", namespaces=ns).strip()
        more = not total.isdigit() or offset + len(entries) < int(total)
        return out, more, None

    return _collect_pages(fetch, per_page, max_total=2_000)


def _europe_pmc_empty(data):
    return str(data.get("hitCount", "")) == "0"


def _validate_europe_pmc(data):
    _list_at(data, "Europe PMC", "resultList", "result", empty_ok_when=_europe_pmc_empty)


def _europe_pmc_record(x):
    pmid, pmcid = _clean_pmid(x.get("pmid")), _clean_pmcid(x.get("pmcid"))
    doi = _clean_doi(x.get("doi"))
    url = (f"https://europepmc.org/articles/{pmcid}" if pmcid else
           f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else
           f"https://doi.org/{doi}" if doi else "")
    journal = ((x.get("journalInfo") or {}).get("journal") or {}).get("title", "")
    pub_types = (x.get("pubTypeList") or {}).get("pubType") or []
    keywords = (x.get("keywordList") or {}).get("keyword") or ([x["keyword"]] if x.get("keyword") else [])
    row = {"title": x.get("title", ""), "doi": doi, "pmid": pmid, "pmcid": pmcid,
           "abstract": x.get("abstractText", ""),
           "year": _year(x.get("firstPublicationDate")) or _year(x.get("pubYear")),
           "authors": x.get("authorString", ""), "source": "Europe PMC", "url": url,
           "venue": x.get("journalTitle") or journal,
           "publication_type": x.get("pubType") or "; ".join(str(t) for t in pub_types if t),
           "keywords": [str(k) for k in keywords if k]}
    if x.get("id"): row["europepmc_id"] = str(x["id"])
    if x.get("source"): row["europepmc_source"] = str(x["source"])
    evidence = _access_evidence("Europe PMC", [("license", x.get("license")), ("isOpenAccess", x.get("isOpenAccess")),
                                               ("inPMC", x.get("inPMC")), ("inEPMC", x.get("inEPMC"))])
    if evidence: row["access_evidence"] = evidence
    return _normalized(row)


def search_europe_pmc(query, per_page=50):
    """Search Europe PMC for life-science and interdisciplinary records."""
    params = {"query": query, "format": "json", "pageSize": None, "resultType": "core"}
    paginate = int(per_page or 1) > PAGE_SIZE

    def fetch(page, size, offset, cursor):
        page_params = dict(params, pageSize=size)
        if paginate:
            page_params["cursorMark"] = cursor or "*"
        with _expect_shape(_validate_europe_pmc):
            data = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", page_params)
        items = _list_at(data, "Europe PMC", "resultList", "result", empty_ok_when=_europe_pmc_empty)
        next_cursor = data.get("nextCursorMark")
        more = paginate and bool(next_cursor) and next_cursor != (cursor or "*")
        return [_europe_pmc_record(x) for x in items if isinstance(x, dict)], more, next_cursor

    return _collect_pages(fetch, per_page)


# ---------------------------------------------------------------------------
# PubMed (NCBI E-utilities): esearch for ranked PMIDs, efetch for the records
# ---------------------------------------------------------------------------

PUBMED_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
PUBMED_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
NCBI_TOOL = "SycophancyResearchDiscovery"
# ESearch serves at most the first 10,000 PMIDs of a PubMed query.
PUBMED_MAX_RECORDS = 9_999


def _ncbi_error_class(status, body):
    """NCBI answers HTTP 400 with an ``API key invalid`` JSON body for a bad key."""
    text = str(body or "")[:2000].casefold()
    if "api key invalid" in text or '"type":"invalid"' in text.replace(" ", ""):
        return "invalid_credential"
    if status == 429 or "rate limit" in text:
        return "http_429"
    return None


def _ncbi_params(extra):
    """E-utilities etiquette: tool name, optional contact email, optional API key.

    The key is read from ``NCBI_API_KEY`` here only; the transport redacts the
    ``api_key`` and ``email`` query values from every event and error.
    """
    params = dict(extra)
    params["tool"] = NCBI_TOOL
    email = os.getenv("NCBI_EMAIL")
    key = os.getenv("NCBI_API_KEY")
    if email:
        params["email"] = email
    if key:
        params["api_key"] = key
    return params


def _validate_pubmed_esearch(data):
    _require(isinstance(data, dict), "PubMed")
    result = data.get("esearchresult")
    _require(isinstance(result, dict), "PubMed")
    if result.get("ERROR"):
        raise ProviderResponseError("PubMed answered with an E-utilities error.", error_class="provider_error_entry")
    count = str(result.get("count", ""))
    _require(count.isdigit(), "PubMed")
    ids = result.get("idlist")
    if ids is None and count == "0":
        return
    _require(isinstance(ids, list) and all(str(i).isdigit() for i in ids), "PubMed")


def _parse_pubmed_xml(xml_text):
    """Parse an efetch PubmedArticleSet; anything else is malformed."""
    try:
        root = ET.fromstring(xml_text)
    except (ET.ParseError, TypeError, ValueError):
        raise ProviderResponseError("PubMed returned a response that is not valid PubMed XML.") from None
    if root.tag != "PubmedArticleSet":
        raise ProviderResponseError("PubMed returned an unexpected response shape.")
    return root


def _xml_text(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def _pubmed_year(article):
    for path in ("Journal/JournalIssue/PubDate/Year", "ArticleDate/Year"):
        year = _year(article.findtext(path))
        if year:
            return year
    match = re.search(r"\b(1[89]\d\d|20\d\d)\b", article.findtext("Journal/JournalIssue/PubDate/MedlineDate") or "")
    return int(match.group(1)) if match else None


# CommentsCorrections RefTypes kept on the record so correction / retraction
# notices stay linked to (and distinct from) the article they concern.
_PUBMED_RELATIONS = {"RetractionIn", "RetractionOf", "ErratumIn", "ErratumFor", "ExpressionOfConcernIn",
                     "ExpressionOfConcernFor", "UpdateIn", "UpdateOf", "RepublishedIn", "RepublishedFrom",
                     "CorrectedandRepublishedIn", "CorrectedandRepublishedFrom", "RetractionAndRepublicationIn",
                     "RetractionAndRepublicationOf"}


def _pubmed_record(node):
    citation = node.find("MedlineCitation")
    if citation is None:
        return None
    article = citation.find("Article")
    pmid = _clean_pmid(citation.findtext("PMID"))
    if article is None or not pmid:
        return None
    ids = {}
    for item in node.findall("PubmedData/ArticleIdList/ArticleId"):
        id_type = (item.get("IdType") or "").lower()
        if id_type and (item.text or "").strip():
            ids.setdefault(id_type, item.text.strip())
    doi = ids.get("doi", "")
    if not doi:
        for loc in article.findall("ELocationID"):
            if (loc.get("EIdType") or "").lower() == "doi" and (loc.text or "").strip():
                doi = loc.text.strip()
                break
    abstract_parts = []
    for part in article.findall("Abstract/AbstractText"):
        text = _xml_text(part)
        if text:
            label = part.get("Label")
            abstract_parts.append(f"{label}: {text}" if label else text)
    authors = []
    for author in article.findall("AuthorList/Author")[:8]:
        collective = author.findtext("CollectiveName")
        name = collective or " ".join(filter(None, [author.findtext("LastName"), author.findtext("Initials")]))
        if name:
            authors.append(name.strip())
    pub_types = [_xml_text(p) for p in article.findall("PublicationTypeList/PublicationType")]
    keywords = [_xml_text(k) for k in citation.findall("KeywordList/Keyword") if _xml_text(k)]
    relations = []
    for ref in citation.findall("CommentsCorrectionsList/CommentsCorrections"):
        ref_type = ref.get("RefType") or ""
        if ref_type in _PUBMED_RELATIONS:
            relation = {"relation": ref_type, "pmid": _clean_pmid(ref.findtext("PMID"))}
            source = " ".join((ref.findtext("RefSource") or "").split())
            if source:
                relation["ref_source"] = source[:300]
            relations.append(relation)
    row = {"title": _xml_text(article.find("ArticleTitle")), "doi": _clean_doi(doi), "pmid": pmid,
           "abstract": " ".join(abstract_parts), "year": _pubmed_year(article),
           "authors": "; ".join(authors), "source": "PubMed",
           "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
           "venue": _xml_text(article.find("Journal/Title")),
           "publication_type": "; ".join(t for t in pub_types if t), "keywords": keywords,
           "mesh_terms": [_xml_text(d) for d in citation.findall("MeshHeadingList/MeshHeading/DescriptorName")],
           "is_retracted": True if "Retracted Publication" in pub_types else None}
    pmcid = _clean_pmcid(ids.get("pmc"))
    if pmcid:
        row["pmcid"] = pmcid
        row["access_evidence"] = _access_evidence("PubMed", [("ArticleIdList.pmc", pmcid)])
    if relations:
        row["pubmed_relations"] = relations
    return _normalized(row)


def search_pubmed(query, per_page=50):
    """Search PubMed through NCBI E-utilities (esearch, then efetch for the records).

    No key is required; ``NCBI_API_KEY`` (optional, from the environment only)
    raises NCBI's limit from 3 to 10 requests per second. Records come back in
    PubMed's relevance ("Best Match") order.
    """
    def fetch(page, size, offset, state):
        search_params = _ncbi_params({"db": "pubmed", "term": query, "retmode": "json", "retmax": size,
                                      "retstart": offset, "sort": "relevance"})
        with _expect_shape(_validate_pubmed_esearch):
            data = _get(PUBMED_ESEARCH, search_params, classify_error=_ncbi_error_class)
        _validate_pubmed_esearch(data)
        result = data["esearchresult"]
        ids = [str(i) for i in (result.get("idlist") or [])]
        total = int(result["count"])
        if not ids:
            return [], False, None
        fetch_params = _ncbi_params({"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
        with _expect_shape(_parse_pubmed_xml):
            xml_text = _get_text(PUBMED_EFETCH, fetch_params, timeout=35, classify_error=_ncbi_error_class)
        root = _parse_pubmed_xml(xml_text)
        by_pmid = {}
        for node in root.findall("PubmedArticle"):
            record = _pubmed_record(node)
            if record is not None:
                by_pmid.setdefault(record["pmid"], record)
        # Keep esearch's ranking; a PMID efetch did not return is simply absent.
        out = [by_pmid[i] for i in ids if i in by_pmid]
        return out, offset + len(ids) < total, None

    return _collect_pages(fetch, per_page, max_total=PUBMED_MAX_RECORDS)


PROVIDERS = {
    "OpenAlex": search_openalex, "Crossref": search_crossref,
    "Semantic Scholar": search_semantic_scholar, "arXiv": search_arxiv,
    "Europe PMC": search_europe_pmc, "PubMed": search_pubmed,
}

PROVIDER_HOSTS = {"OpenAlex": "api.openalex.org", "Crossref": "api.crossref.org",
                  "Semantic Scholar": "api.semanticscholar.org", "arXiv": "export.arxiv.org",
                  "Europe PMC": "www.ebi.ac.uk", "PubMed": "eutils.ncbi.nlm.nih.gov"}


# ---------------------------------------------------------------------------
# Status vocabulary (shared with facets/search.py) and failure classification
# ---------------------------------------------------------------------------

# Fine-grained status -> coarse group. The fine statuses reuse the facet search
# vocabulary; ``provider_unavailable`` and ``blocked_egress_dns_failed`` are
# scholarly-transport refinements of the facet code's generic ``error``.
STATUS_GROUPS = {
    "success": "success",
    "zero_results": "success_empty",
    "blocked_egress_not_configured": "egress_blocked",
    "blocked_egress_host_not_allowed": "egress_blocked",
    "blocked_egress_dns_failed": "egress_blocked",
    "blocked_egress_proxy_unreachable": "egress_blocked",
    "blocked_tls_failed": "tls_failed",
    "blocked_missing_credential": "credentials_missing",
    "blocked_invalid_credential": "credentials_invalid",
    "blocked_provider_refused": "access_refused",
    "rate_limited": "rate_limited",
    "quota_exhausted": "quota_exhausted",
    "provider_paused": "paused",
    "provider_unavailable": "unavailable",
    "provider_timeout": "timeout",
    "provider_malformed_response": "malformed_response",
    "error": "error",
}
# What a person sees for each status (RS-03/RS-04). Every failure class has its
# own wording, so "no results" can never be confused with "could not search".
STATUS_LABELS = {
    "success": "Searched: results returned",
    "zero_results": "Searched: the provider reported no matching records",
    "blocked_egress_not_configured": "Not searched: the secure egress proxy is not configured",
    "blocked_egress_host_not_allowed": "Not searched: the egress proxy does not allow this provider",
    "blocked_egress_dns_failed": "Not searched: the provider host failed public DNS validation",
    "blocked_egress_proxy_unreachable": "Not searched: the secure egress proxy did not answer (no direct fallback is used)",
    "blocked_tls_failed": "Not searched: the secure connection to the provider failed (certificate or handshake)",
    "blocked_missing_credential": "Not searched: this provider needs an API key that is not configured",
    "blocked_invalid_credential": "Not searched: the provider rejected the configured API key",
    "blocked_provider_refused": "Not searched: the provider refused the request (HTTP 401/403)",
    "rate_limited": "Not searched: the provider rate limit was hit; try again later",
    "quota_exhausted": "Not searched: the provider quota for this period is used up; retrying now will not help",
    "provider_paused": "Not searched: the provider has paused this service upstream",
    "provider_unavailable": "Not searched: the provider was unavailable (server error or connection failure)",
    "provider_timeout": "Not searched: the provider did not answer before the timeout",
    "provider_malformed_response": "Search failed: the provider answered with an unexpected or malformed response",
    "error": "Search failed: unexpected error (see the error column)",
}


def status_label(status):
    """Plain-language label shown to a person for a provider status."""
    return STATUS_LABELS.get(str(status or ""), STATUS_LABELS["error"])


SUCCESS_STATUSES = frozenset({"success", "zero_results"})

_ERROR_CLASS_STATUS = {
    "egress_not_configured": "blocked_egress_not_configured",
    "proxy_tunnel_refused": "blocked_egress_host_not_allowed",
    "dns_validation_failed": "blocked_egress_dns_failed",
    "missing_credential": "blocked_missing_credential",
    "invalid_credential": "blocked_invalid_credential",
    "http_401": "blocked_provider_refused",
    "http_403": "blocked_provider_refused",
    "http_429": "rate_limited",
    "quota_exhausted": "quota_exhausted",
    "proxy_unreachable": "blocked_egress_proxy_unreachable",
    "proxy_upstream_failed": "provider_unavailable",
    "tls_error": "blocked_tls_failed",
    "http_5xx": "provider_unavailable",
    "provider_busy": "provider_unavailable",
    "connection_error": "provider_unavailable",
    "timeout": "provider_timeout",
    "malformed_response": "provider_malformed_response",
    "provider_error_entry": "provider_malformed_response",
}


def classify_provider_failure(exc, events=()):
    """Map a provider exception (and its request events) to ``(status, error_class)``.

    No failure ever maps to ``success`` or ``zero_results``.
    """
    if type(exc).__name__ == "ProviderPaused":
        return "provider_paused", "provider_paused"
    if isinstance(exc, MissingProviderCredential):
        return "blocked_missing_credential", "missing_credential"
    error_class = getattr(exc, "error_class", "") or ""
    if not error_class:
        failed = [e for e in events if e.get("error_class")]
        error_class = failed[-1]["error_class"] if failed else ""
    if not error_class:
        if isinstance(exc, SecureEgressError):
            text = str(exc)
            error_class = "egress_not_configured" if "SYCO_PUBLIC_EGRESS_PROXY" in text else "dns_validation_failed"
        elif isinstance(exc, ET.ParseError):
            error_class = "malformed_response"
        else:
            error_class = "unexpected_error"
    return _ERROR_CLASS_STATUS.get(error_class, "error"), error_class


def search_all(query, per_provider=50, providers=None, return_diagnostics=False):
    """Run each configured provider and optionally return per-provider diagnostics.

    A failed provider is reported with a blocked/unavailable/error status, never
    as ``zero_results``; ``status_group`` gives the coarse category.
    """
    names = providers or list(PROVIDERS)
    results, errors, diagnostics = [], [], []
    for name in names:
        before = len(results)
        _REQUEST_EVENTS.clear()
        started = time.perf_counter()
        error, error_class, failure = "", "", None
        try:
            if name not in PROVIDERS:
                raise KeyError(f"Unknown provider: {name}")
            rows = PROVIDERS[name](query, per_provider)
            results.extend(rows)
        except Exception as e:
            failure = e
            error = _redact_text(f"{type(e).__name__}: {e}")
            errors.append(f"{name}: {error}")
        elapsed = round((time.perf_counter()-started)*1000, 1)
        events = [dict(x) for x in _REQUEST_EVENTS]
        statuses = [x.get("http_status") for x in events if x.get("http_status") is not None]
        count = len(results) - before
        if failure is None:
            status = "success" if count else "zero_results"
        else:
            status, error_class = classify_provider_failure(failure, events)
        network = [x for x in events if not x.get("cache_hit") and x.get("attempts")]
        diagnostics.append({"provider": name, "query": query,
            "called": bool(events), "status": status, "status_group": STATUS_GROUPS.get(status, "error"),
            "status_label": status_label(status),
            "error_class": error_class,
            "records_returned": count, "request_count": len(events),
            "http_statuses": statuses, "cache_hits": sum(bool(x.get("cache_hit")) for x in events),
            "cache_misses": sum(bool(x.get("cache_enabled")) and not x.get("cache_hit") for x in events),
            "retries": sum(int(x.get("retries") or 0) for x in network),
            "elapsed_ms": elapsed, "error": error, "requests": events})
        # arXiv explicitly requests considerate pacing between calls.
        if name == "arXiv": time.sleep(3.0)
        else: time.sleep(0.2)
    if return_diagnostics:
        return results, errors, diagnostics
    return results, errors
