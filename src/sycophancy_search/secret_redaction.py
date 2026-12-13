"""One shared secret-redaction helper for diagnostics, manifests and exports.

Before this module existed there were two independent, incomplete redactors:
``model_diagnostics._REDACTIONS`` (value patterns only, keyed on ``\\b`` so
``HUGGING_FACE_HUB_TOKEN=`` / ``access_token=`` slipped through) and
``scientific_assurance._safe_metadata`` (key names only, missing ``passwd`` /
``access_key`` and never looking at values). Both now delegate here.

Two complementary layers:

* **By key name** (:func:`is_secret_key`): case- and separator-insensitive
  (``Client-Secret`` == ``client_secret`` == ``CLIENTSECRET``). Mapping entries
  whose key is secret-named are dropped by :func:`redact_secrets`.
* **By value shape** (:func:`redact_text`): ``key=value`` / ``key: value``
  pairs with a secret-named key, ``Authorization`` headers (scheme and
  credential), URL userinfo and credential query parameters, JWTs and common
  provider token prefixes. Only the secret *substring* is replaced, so ordinary
  scientific prose (``"Token-level attention"``, DOIs, record ids) is untouched.

Redaction is best effort for unknown formats; it is not a substitute for not
putting credentials in records in the first place.
"""
from __future__ import annotations

import math
import re
from typing import Any

REDACTED = "<redacted>"
REDACTED_TOKEN = "<redacted-token>"

# Normalised (lower-case, alphanumerics only) fragments that make a key secret.
_SECRET_KEY_FRAGMENTS = (
    "password", "passwd", "passphrase", "secret", "apikey", "accesskey", "privatekey",
    "credential", "cookie", "authorization", "sessionid", "sessiontoken", "bearer",
)
# 'token' is secret, except obvious NLP / model-size fields.
_BENIGN_TOKEN_KEYS = re.compile(r"tokeniz|tokens$|tokencount|tokenlen|tokenlimit|numtoken|maxtoken|tokentype")


def is_secret_key(name: Any) -> bool:
    """True for credential-like key names, insensitive to case and separators."""
    raw = str(name)
    norm = re.sub(r"[^a-z0-9]", "", raw.lower())
    if not norm:
        return False
    if any(fragment in norm for fragment in _SECRET_KEY_FRAGMENTS):
        return True
    if "token" in norm and not _BENIGN_TOKEN_KEYS.search(norm):
        return True
    # Short forms only as whole separator-delimited words ('auth', not 'author').
    words = set(re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw).lower()))
    return bool(words & {"auth", "pwd", "pw", "pat"})


# ---------------------------------------------------------------- value layer
_KEY_BODY = (r"(?:pass(?:word|wd|phrase)|pwd|secret|token(?!iz|s\b)|api[_-]?key|apikey|"
             r"access[_-]?key(?:[_-]?id)?|private[_-]?key|credentials?|cookie|session[_-]?id|"
             r"auth(?![a-z]))")
_KV = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?P<key>[A-Za-z0-9_.-]*?" + _KEY_BODY + r"[A-Za-z0-9_-]*)"
    r"(?P<sep>\s*(?P<op>[=:])\s*)"
    r"(?P<val>\"[^\"]*\"|'[^']*'|[^\s,;&\"'<>]+)")
_AUTH_HEADER = re.compile(
    r"(?i)\b(?P<key>(?:proxy-)?authorization)(?P<sep>\s*(?P<op>[=:])\s*)"
    r"(?P<scheme>(?:basic|bearer|digest|token|negotiate|ntlm|aws4-hmac-sha256)\s+)?"
    r"(?P<val>\"[^\"]*\"|'[^']*'|[^\s,;&\"'<>]+)")
_TOKEN_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host -> scheme://<redacted>@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@?#]+@"), r"\1" + REDACTED + "@"),
    # Credential query parameters whose names are not otherwise secret-shaped.
    (re.compile(r"(?i)([?&;](?:key|sig|signature|code|x-amz-signature|x-amz-credential|"
                r"x-goog-signature|x-goog-credential)=)[^&#\s\"'<>]+"), r"\1" + REDACTED),
    (re.compile(r"(?i)\bbearer\s+(?=[A-Za-z0-9._~+/=-]*[0-9._~+/=-])[A-Za-z0-9._~+/=-]{6,}"), "Bearer " + REDACTED),
    # JSON Web Tokens: header.payload.signature, header always starts with base64 '{"'.
    (re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)?"), REDACTED_TOKEN),
    (re.compile(r"\bhf_[A-Za-z0-9]{8,}"), REDACTED_TOKEN),
    (re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}"), REDACTED_TOKEN),
    (re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{8,}"), REDACTED_TOKEN),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"), REDACTED_TOKEN),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}"), REDACTED_TOKEN),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"), REDACTED_TOKEN),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), REDACTED_TOKEN),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), REDACTED_TOKEN),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}"), REDACTED_TOKEN),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{12,}"), REDACTED_TOKEN),
)


def _looks_like_credential(value: str) -> bool:
    """For 'key: value' (colon) pairs, avoid eating prose such as 'Token: a survey'."""
    if value[:1] in {"'", '"'}:
        return True
    core = value.rstrip(".,:;)]}")
    return bool(re.search(r"[0-9_=+/!$%*#@~-]", core)) or len(core) >= 20


def _kv_sub(match: re.Match[str]) -> str:
    val = match.group("val")
    if val == REDACTED or val.startswith("<redacted"):
        return match.group(0)
    if match.group("op") == ":" and not _looks_like_credential(val):
        return match.group(0)
    return match.group("key") + match.group("sep") + REDACTED


def _auth_sub(match: re.Match[str]) -> str:
    val = match.group("val")
    if not match.group("scheme") and match.group("op") == ":" and not _looks_like_credential(val):
        return match.group(0)
    return match.group("key") + match.group("sep") + REDACTED


def redact_text(text: Any) -> str:
    """Replace secret-shaped substrings in free text; leaves surrounding prose intact."""
    value = text if isinstance(text, str) else str(text)
    if not value:
        return value
    value = _AUTH_HEADER.sub(_auth_sub, value)
    for pattern, replacement in _TOKEN_PATTERNS:
        value = pattern.sub(replacement, value)
    return _KV.sub(_kv_sub, value)


def redact_secrets(value: Any, *, drop_secret_keys: bool = True) -> Any:
    """Recursively redact a JSON-like structure.

    Secret-named mapping keys are dropped (``drop_secret_keys``) or have their
    value replaced by ``<redacted>``; every string anywhere is passed through
    :func:`redact_text`. Non-finite floats are rejected (manifests require
    canonical JSON); other non-JSON scalars are stringified and scrubbed.
    """
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if is_secret_key(k):
                if not drop_secret_keys:
                    out[redact_text(str(k))] = REDACTED
                continue
            out[redact_text(str(k))] = redact_secrets(v, drop_secret_keys=drop_secret_keys)
        return out
    if isinstance(value, (list, tuple)):
        return [redact_secrets(v, drop_secret_keys=drop_secret_keys) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("metadata cannot contain non-finite numbers")
        return value
    return redact_text(str(value))
