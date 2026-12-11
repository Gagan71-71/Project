"""Conservative validation for external links rendered from untrusted scholarly metadata."""
from __future__ import annotations
import ipaddress,re
from urllib.parse import urlsplit

def safe_external_url(value: object, allow_mailto: bool = True) -> str | None:
    raw=str(value or '').strip()
    if not raw or any(ord(c)<32 for c in raw): return None
    p=urlsplit(raw)
    if p.scheme.lower()=='mailto' and allow_mailto:
        address=p.path
        if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",address): return None
        if p.netloc or p.query or p.fragment: return None
        return 'mailto:'+address
    if p.scheme.lower()!='https' or not p.hostname or p.username or p.password: return None
    if p.port not in (None,443): return None
    try:
        host=p.hostname.encode('idna').decode('ascii').lower().rstrip('.')
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    if not re.fullmatch(r'[a-z0-9.-]+',host) or '..' in host: return None
    return raw
