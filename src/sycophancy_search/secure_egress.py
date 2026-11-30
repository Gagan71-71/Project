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
import socket
from urllib.parse import urlsplit

import requests


class SecureEgressError(RuntimeError):
    """A model request was blocked before credentials could be sent."""


def validate_public_host(hostname: str, port: int = 443) -> None:
    """Require every current DNS answer to be globally routable (not pinning)."""
    try:
        host = hostname.rstrip(".").lower()
        try:
            addresses = {ipaddress.ip_address(host)}
        except ValueError:
            answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses = {ipaddress.ip_address(answer[4][0]) for answer in answers}
        if not addresses or any(not address.is_global for address in addresses):
            raise SecureEgressError("Outbound destination must resolve only to public IP addresses.")
    except SecureEgressError:
        raise
    except (ValueError, OSError, UnicodeError):
        raise SecureEgressError("Outbound destination failed public DNS validation.") from None


def configured_public_egress_proxy() -> str:
    """Return a syntactically safe operator-configured proxy or fail closed."""
    proxy = os.getenv("SYCO_PUBLIC_EGRESS_PROXY", "").strip()
    if not proxy:
        raise SecureEgressError("Outbound network checks are blocked until SYCO_PUBLIC_EGRESS_PROXY is configured.")
    try:
        parts = urlsplit(proxy)
        if (parts.scheme.lower() not in {"http", "https"} or not parts.hostname or
                parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")):
            raise ValueError
        _ = parts.port
    except ValueError:
        raise SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY must be an HTTP(S) proxy URL without embedded credentials.") from None
    return proxy


def validate_model_endpoint(endpoint: str, *, resolve_public_dns: bool = True) -> str:
    """Validate configured model URL syntax and reject non-public destinations."""
    try:
        parts = urlsplit(str(endpoint).strip())
        if (parts.scheme.lower() != "https" or not parts.hostname or parts.username or
                parts.password or parts.port not in (None, 443) or parts.query or parts.fragment):
            raise SecureEgressError("Model endpoint must be a credential-free HTTPS URL on port 443 without query or fragment.")
        host = parts.hostname.rstrip(".").lower()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if resolve_public_dns:
                validate_public_host(host, 443)
        else:
            if not address.is_global:
                raise SecureEgressError("Model endpoint must resolve only to public IP addresses.")
    except SecureEgressError:
        raise
    except (ValueError, OSError, UnicodeError):
        raise SecureEgressError("Model endpoint failed public HTTPS destination validation.") from None
    return endpoint.strip().rstrip("/")


def model_post(url: str, *, headers: dict, json: dict, timeout: int):
    """POST through the managed proxy, with ambient proxies and redirects disabled."""
    proxy = configured_public_egress_proxy()
    validate_model_endpoint(url)
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.post(url, headers=headers, json=json, timeout=timeout,
                                proxies={"https": proxy}, allow_redirects=False, stream=True)
        if 300 <= response.status_code < 400:
            response.close()
            raise SecureEgressError("Model endpoint redirects are blocked to prevent credential forwarding.")
        length=response.headers.get("Content-Length") if response.headers else None
        if length and int(length)>8_000_000:
            response.close()
            raise SecureEgressError("Model response exceeds the 8 MB response limit.")
        body=bytearray()
        for chunk in response.iter_content(64*1024):
            body.extend(chunk)
            if len(body)>8_000_000:
                response.close()
                raise SecureEgressError("Model response exceeds the 8 MB response limit.")
        response._content=bytes(body)
        response._content_consumed=True
        return response
    finally:
        session.close()


def managed_get(url: str, *, allowed_hosts: set[str], headers: dict | None = None,
                params: dict | None = None, timeout: int = 20,
                max_response_bytes: int = 8_000_000, allow_redirect_response: bool = False):
    """Bounded HTTPS GET through the managed proxy to an exact host allowlist."""
    try:
        parts=urlsplit(url)
        if (parts.scheme.lower()!="https" or not parts.hostname or parts.username or parts.password or
                parts.port not in (None,443)):
            raise SecureEgressError("Outbound URL must be credential-free HTTPS on port 443.")
        host=parts.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if host not in allowed_hosts:
            raise SecureEgressError("Outbound URL is outside its fixed host allowlist.")
    except SecureEgressError:
        raise
    except (ValueError,UnicodeError):
        raise SecureEgressError("Outbound URL failed validation.") from None
    proxy=configured_public_egress_proxy()
    validate_public_host(host,443)
    session=requests.Session(); session.trust_env=False
    try:
        response=session.get(url,headers=headers,params=params,timeout=timeout,stream=True,
                             allow_redirects=False,proxies={"https":proxy})
        if 300<=response.status_code<400 and not allow_redirect_response:
            response.close()
            raise SecureEgressError("Outbound redirects are blocked; each destination must be checked explicitly.")
        if 300<=response.status_code<400:
            return response
        length=response.headers.get("Content-Length") if response.headers else None
        if length and int(length)>max_response_bytes:
            response.close(); raise SecureEgressError("Outbound response exceeds its configured size limit.")
        body=bytearray()
        for chunk in response.iter_content(64*1024):
            body.extend(chunk)
            if len(body)>max_response_bytes:
                response.close(); raise SecureEgressError("Outbound response exceeds its configured size limit.")
        response._content=bytes(body); response._content_consumed=True
        return response
    finally:
        session.close()
