"""Fail-closed transport for configured model endpoints.

Model requests carry bearer credentials and user research content. They must use
the explicitly configured egress proxy, ignore ambient proxy variables, target a
credential-free public HTTPS origin, and never follow redirects with credentials.
The proxy itself must enforce public-only destinations; application DNS checks
are defense in depth and are not connection pinning.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit, urlunsplit

import requests


class SecureEgressError(RuntimeError):
    """A model request was blocked before credentials could be sent."""


_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_SPECIAL_USE_DNS_SUFFIXES = frozenset({
    "localhost", "local", "internal", "test", "example", "invalid", "onion", "home.arpa",
})


def _normalize_dns_hostname(hostname: str) -> str:
    """Return one unambiguous ASCII DNS name, rejecting parser-special host forms.

    This deliberately accepts only multi-label public DNS names. It rejects
    empty/oversized labels, underscores, leading/trailing hyphens, root-dot
    aliases, special-use suffixes and numeric final labels that URL parsers may
    reinterpret as legacy IPv4 notation.
    """
    if not isinstance(hostname, str) or not hostname:
        raise SecureEgressError("Outbound DNS hostname must be a non-empty DNS name.")
    if hostname != hostname.strip() or any(
        ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in hostname
    ):
        raise SecureEgressError("Outbound DNS hostname contains whitespace or control characters.")
    try:
        ascii_host = hostname.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        raise SecureEgressError("Outbound DNS hostname is not valid IDNA.") from None

    if (
        not ascii_host
        or len(ascii_host) > 253
        or ascii_host.startswith(".")
        or ascii_host.endswith(".")
    ):
        raise SecureEgressError("Outbound DNS hostname has a non-canonical length or root-dot form.")

    labels = ascii_host.split(".")
    if len(labels) < 2 or any(
        len(label) > 63 or not _DNS_LABEL.fullmatch(label) for label in labels
    ):
        raise SecureEgressError("Outbound DNS hostname contains an invalid DNS label.")

    final_label = labels[-1]
    if final_label.isdecimal() or final_label.startswith("0x"):
        raise SecureEgressError("Outbound DNS hostname uses an ambiguous numeric address form.")
    if any(
        ascii_host == suffix or ascii_host.endswith("." + suffix)
        for suffix in _SPECIAL_USE_DNS_SUFFIXES
    ):
        raise SecureEgressError("Outbound DNS hostname uses a special-purpose namespace.")
    return ascii_host


def _reject_ipv4_mapped_ipv6(address) -> None:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        raise SecureEgressError("IPv4-mapped IPv6 destinations are not permitted for outbound requests.")
    _reject_translated_or_multicast(address)


# IPv6 forms that embed or translate to an IPv4 destination. Python's is_global
# treats some of them (NAT64 64:ff9b::/96, IPv4-compatible ::/96) as global on
# 3.13, so 64:ff9b::a9fe:a9fe would reach 169.254.169.254 through a NAT64 gateway.
_IPV4_TRANSLATING_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"),
)


def _reject_translated_or_multicast(address) -> None:
    """Reject multicast and IPv6 forms that translate to IPv4 (version-independent)."""
    if address.is_multicast:
        raise SecureEgressError("Multicast destinations are not permitted for outbound requests.")
    if not isinstance(address, ipaddress.IPv6Address):
        return
    if any(address in network for network in _IPV4_TRANSLATING_NETWORKS):
        raise SecureEgressError("IPv6 destinations that translate to IPv4 are not permitted for outbound requests.")
    embedded = [address.sixtofour] + list(address.teredo or ())
    if any(item is not None and not item.is_global for item in embedded):
        raise SecureEgressError("Outbound destination must resolve only to public IP addresses.")


def _normalize_host_or_ip(hostname: str) -> str:
    """Normalize one host token identically before DNS validation and HTTP use."""
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return _normalize_dns_hostname(hostname)
    _reject_ipv4_mapped_ipv6(address)
    return str(address)


def _canonical_https_url(parts, host: str) -> str:
    """Rebuild a validated HTTPS URL with the exact ASCII host that was checked."""
    authority = f"[{host}]" if ":" in host else host
    if parts.port is not None:
        authority += f":{parts.port}"
    return urlunsplit(("https", authority, parts.path, parts.query, parts.fragment))


def _strict_urlsplit(value: str):
    """Parse an absolute URL without parser-ambiguous whitespace or authority syntax.

    urllib.parse intentionally strips some control characters. Reject them before
    parsing so the URL validated here is the same URL handed to requests. Percent-
    encoded authority bytes, backslashes and even empty user-info are unnecessary
    for the fixed HTTPS destinations used by this module and are rejected.
    """
    if not isinstance(value, str) or not value:
        raise SecureEgressError("Outbound URL must be a non-empty absolute URL.")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in value):
        raise SecureEgressError("Outbound URL contains whitespace or control characters.")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except (ValueError, UnicodeError):
        raise SecureEgressError("Outbound URL failed strict parsing.") from None
    if not parts.netloc or any(ch in parts.netloc for ch in ("\\", "@", "%")):
        raise SecureEgressError("Outbound URL authority contains unsupported or ambiguous syntax.")
    return parts


def validate_public_host(hostname: str, port: int = 443) -> None:
    """Require every current DNS answer to be globally routable (not pinning)."""
    try:
        host = _normalize_host_or_ip(hostname)
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses = {ipaddress.ip_address(answer[4][0]) for answer in answers}
        else:
            addresses = {address}

        if not addresses:
            raise SecureEgressError("Outbound destination returned no DNS addresses.")
        for address in addresses:
            _reject_ipv4_mapped_ipv6(address)
            if not address.is_global:
                raise SecureEgressError("Outbound destination must resolve only to public IP addresses.")
    except SecureEgressError:
        raise
    except (ValueError, OSError, UnicodeError, TypeError, IndexError):
        raise SecureEgressError("Outbound destination failed public DNS validation.") from None





def canonicalize_public_https_url(url: str) -> str:
    """Validate and return the exact canonical HTTPS URL used for DNS/request routing."""
    parts = _strict_urlsplit(str(url))
    if (
        parts.scheme.lower() != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
    ):
        raise SecureEgressError("Outbound URL must be credential-free HTTPS on port 443.")
    host = _normalize_host_or_ip(parts.hostname)
    validate_public_host(host, 443)
    return _canonical_https_url(parts, host)


PUBLIC_EGRESS_PROXY_ENV = "SYCO_PUBLIC_EGRESS_PROXY"


def configured_public_egress_proxy() -> str:
    """Return a syntactically safe operator-configured proxy or fail closed."""
    return validate_public_egress_proxy_value(os.getenv(PUBLIC_EGRESS_PROXY_ENV, ""))


def validate_public_egress_proxy_value(raw_proxy: str | None) -> str:
    """Validate a proxy value against the secure-egress contract or fail closed.

    Error messages are fixed strings and never include the value.
    """
    raw_proxy = "" if raw_proxy is None else str(raw_proxy)
    proxy = raw_proxy.strip()
    if not proxy:
        raise SecureEgressError("Outbound network checks are blocked until SYCO_PUBLIC_EGRESS_PROXY is configured.")
    if raw_proxy != proxy:
        raise SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY must not contain surrounding whitespace.")
    try:
        parts = _strict_urlsplit(proxy)
        if (parts.scheme.lower() not in {"http", "https"} or not parts.hostname or
                parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")):
            raise ValueError
        # Degenerate forms urlsplit tolerates: an empty or zero port, and a bare "?" or
        # "#" that leaves query/fragment empty but still changes how clients parse it.
        if "?" in proxy or "#" in proxy or parts.netloc.endswith(":") or parts.port == 0:
            raise ValueError
    except (ValueError, SecureEgressError):
        raise SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY must be an unambiguous HTTP(S) proxy URL without embedded credentials.") from None
    return proxy


def validate_model_endpoint(endpoint: str, *, resolve_public_dns: bool = True) -> str:
    """Validate configured model URL syntax and reject non-public destinations."""
    try:
        parts = _strict_urlsplit(str(endpoint))
        if (parts.scheme.lower() != "https" or not parts.hostname or parts.username or
                parts.password or parts.port not in (None, 443) or parts.query or parts.fragment):
            raise SecureEgressError("Model endpoint must be a credential-free HTTPS URL on port 443 without query or fragment.")
        host = _normalize_host_or_ip(parts.hostname)
        if resolve_public_dns:
            validate_public_host(host, 443)
        else:
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                pass
            else:
                if not address.is_global:
                    raise SecureEgressError("Model endpoint must resolve only to public IP addresses.")
    except SecureEgressError:
        raise
    except (ValueError, OSError, UnicodeError):
        raise SecureEgressError("Model endpoint failed public HTTPS destination validation.") from None
    return _canonical_https_url(parts, host).rstrip("/")



def _read_bounded_response(response, max_response_bytes: int, size_error: str):
    """Read a streamed response within a hard byte limit and always release it."""
    try:
        raw_length = response.headers.get("Content-Length") if response.headers else None
        if raw_length is not None:
            try:
                declared_length = int(raw_length)
            except (TypeError, ValueError):
                raise SecureEgressError("Outbound response has an invalid Content-Length header.") from None
            if declared_length < 0:
                raise SecureEgressError("Outbound response has an invalid Content-Length header.")
            if declared_length > max_response_bytes:
                raise SecureEgressError(size_error)
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            body.extend(chunk)
            if len(body) > max_response_bytes:
                raise SecureEgressError(size_error)
        response._content = bytes(body)
        response._content_consumed = True
        response.close()
        return response
    except Exception:
        response.close()
        raise

def _redacted_transport_error(exc: requests.RequestException) -> requests.RequestException:
    """Same exception class, without the proxy host/port urllib3 puts in its message."""
    message = f"Outbound request failed ({type(exc).__name__}); details redacted."
    try:
        return type(exc)(message)
    except Exception:
        return requests.RequestException(message)


def model_post(url: str, *, headers: dict, json: dict, timeout: int):
    """POST through the managed proxy, with ambient proxies and redirects disabled."""
    proxy = configured_public_egress_proxy()
    url = validate_model_endpoint(url)
    session = requests.Session()
    session.trust_env = False
    try:
        try:
            response = session.post(url, headers=headers, json=json, timeout=timeout,
                                    proxies={"https": proxy}, allow_redirects=False, stream=True)
        except requests.RequestException as exc:
            raise _redacted_transport_error(exc) from None
        if 300 <= response.status_code < 400:
            response.close()
            raise SecureEgressError("Model endpoint redirects are blocked to prevent credential forwarding.")
        return _read_bounded_response(response, 8_000_000, "Model response exceeds the 8 MB response limit.")
    finally:
        session.close()


def managed_get(url: str, *, allowed_hosts: set[str], headers: dict | None = None,
                params: dict | None = None, timeout: int = 20,
                max_response_bytes: int = 8_000_000, allow_redirect_response: bool = False):
    """Bounded HTTPS GET through the managed proxy to an exact host allowlist."""
    try:
        parts=_strict_urlsplit(url)
        if (parts.scheme.lower()!="https" or not parts.hostname or parts.username or parts.password or
                parts.port not in (None,443)):
            raise SecureEgressError("Outbound URL must be credential-free HTTPS on port 443.")
        host = _normalize_host_or_ip(parts.hostname)
        normalized_allowed = {_normalize_host_or_ip(str(item)) for item in allowed_hosts}
        if host not in normalized_allowed:
            raise SecureEgressError("Outbound URL is outside its fixed host allowlist.")
    except SecureEgressError:
        raise
    except (ValueError,UnicodeError):
        raise SecureEgressError("Outbound URL failed validation.") from None
    proxy=configured_public_egress_proxy()
    validate_public_host(host,443)
    request_url = _canonical_https_url(parts, host)
    session=requests.Session(); session.trust_env=False
    try:
        try:
            response=session.get(request_url,headers=headers,params=params,timeout=timeout,stream=True,
                                 allow_redirects=False,proxies={"https":proxy})
        except requests.RequestException as exc:
            raise _redacted_transport_error(exc) from None
        if 300<=response.status_code<400 and not allow_redirect_response:
            response.close()
            raise SecureEgressError("Outbound redirects are blocked; each destination must be checked explicitly.")
        if 300<=response.status_code<400:
            return response
        return _read_bounded_response(response, max_response_bytes, "Outbound response exceeds its configured size limit.")
    finally:
        session.close()
