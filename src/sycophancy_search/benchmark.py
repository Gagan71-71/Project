import math, re, hashlib, json, csv, io, os, stat
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlparse, unquote, parse_qsl, urlencode
from .engine import load_csv
from .text import normalize


DOI_RESOLVER_HOSTS = {"doi.org", "dx.doi.org"}
DOI_PATTERN = re.compile(r"10\.\d{4,9}/\S+", re.I)

_VALIDATED_GOLD_TOKEN = object()


class _ValidatedGold:
    """Opaque, immutable labels returned only after manifest and checksum checks."""

    __slots__ = ("_rows", "_token")

    def __init__(self, rows, token):
        if token is not _VALIDATED_GOLD_TOKEN:
            raise TypeError("Validated gold can only be created by load_independent_gold.")
        object.__setattr__(
            self,
            "_rows",
            tuple(MappingProxyType(dict(row)) for row in rows),
        )
        object.__setattr__(self, "_token", token)

    @property
    def rows(self):
        return self._rows

    def __len__(self):
        return len(self._rows)

    def __iter__(self):
        return iter(self._rows)

    def __getitem__(self, index):
        return self._rows[index]

    def __setattr__(self, name, value):
        raise AttributeError("Validated gold is immutable.")


def _canonical_doi(value):
    """Return a normalized DOI from a DOI value or an exact DOI-resolver URL.

    doi.org and dx.doi.org are aliases. Resolver query strings/fragments do not
    form part of DOI identity. User-info, non-HTTP schemes, lookalike hosts and
    non-default ports are deliberately not accepted as resolver URLs.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""

    resolver_prefix = re.match(
        r"^(?:https?://)?(?:www\.)?(?:dx\.)?doi\.org(?::\d+)?/",
        raw,
        flags=re.I,
    )
    if resolver_prefix:
        candidate = raw if re.match(r"^https?://", raw, flags=re.I) else "//" + raw
        try:
            parsed = urlparse(candidate)
            scheme = parsed.scheme.lower()
            host = (parsed.hostname or "").lower().rstrip(".")
            if host.startswith("www."):
                host = host[4:]
            if scheme not in {"", "http", "https"} or host not in DOI_RESOLVER_HOSTS:
                return ""
            if parsed.username is not None or parsed.password is not None:
                return ""
            port = parsed.port
            expected_port = 80 if scheme == "http" else 443 if scheme == "https" else None
            if port is not None and port != expected_port:
                return ""
            doi = unquote(parsed.path.lstrip("/"))
        except ValueError:
            return ""
    else:
        doi = re.sub(r"^doi:\s*", "", raw, flags=re.I)
        doi = unquote(doi)

    doi = doi.strip().rstrip(".,;/").casefold()
    return doi if DOI_PATTERN.fullmatch(doi) else ""


_TRACKING_QUERY_KEYS = frozenset({
    "fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid",
    "ref_src", "yclid", "gbraid", "wbraid", "_ga", "_gl", "mkt_tok",
})
_URL_UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)


def _normalize_url_percent_escapes(value):
    """Decode only RFC 3986 unreserved escapes; retain reserved delimiters."""
    def replace(match):
        encoded = match.group(1)
        character = chr(int(encoded, 16))
        return character if character in _URL_UNRESERVED else "%" + encoded.upper()

    return re.sub(r"%([0-9a-fA-F]{2})", replace, value)


def _canonical_url_identity(value):
    """Build a conservative HTTP(S) identity without dropping resource selectors.

    Semantic query parameters, fragments, non-default ports, scheme and path
    delimiters remain identity-bearing. Only a small explicit set of known
    tracking parameters is removed. Query order and repeated values are kept.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""

    try:
        parsed = urlparse(raw)
        scheme = parsed.scheme.lower()
        raw_host = parsed.hostname
        if (
            scheme not in {"http", "https"}
            or not raw_host
            or parsed.username is not None
            or parsed.password is not None
        ):
            return ""

        if ":" in raw_host:
            host = raw_host.lower()
        else:
            host = raw_host.encode("idna").decode("ascii").lower().rstrip(".")
        if not host:
            return ""

        port = parsed.port
    except (ValueError, UnicodeError):
        return ""

    default_port = 80 if scheme == "http" else 443
    authority_host = f"[{host}]" if ":" in host else host
    authority = authority_host
    if port is not None and port != default_port:
        authority += f":{port}"

    path = _normalize_url_percent_escapes(parsed.path or "/")
    query = ""
    if parsed.query:
        try:
            pairs = parse_qsl(
                parsed.query,
                keep_blank_values=True,
                strict_parsing=False,
                encoding="utf-8",
                errors="strict",
                max_num_fields=256,
            )
        except (ValueError, UnicodeDecodeError):
            # Preserve the raw query rather than falling back to a title key:
            # an unusually large/malformed query can still distinguish records.
            query = _normalize_url_percent_escapes(parsed.query)
        else:
            if not pairs:
                query = _normalize_url_percent_escapes(parsed.query)
            else:
                filtered = [
                    (name, item)
                    for name, item in pairs
                    if name.casefold() not in _TRACKING_QUERY_KEYS
                    and not name.casefold().startswith("utm_")
                ]
                query = urlencode(filtered, doseq=True)

    fragment = _normalize_url_percent_escapes(parsed.fragment)
    identity = f"url:{scheme}://{authority}{path}"
    if query:
        identity += "?" + query
    if fragment:
        identity += "#" + fragment
    return identity


def key(row):
    doi = _canonical_doi(row.get("doi")) or _canonical_doi(row.get("url"))
    if doi:
        return "doi:" + doi

    url_identity = _canonical_url_identity(row.get("url"))
    if url_identity:
        return url_identity

    title_key = re.sub(r"[^a-z0-9]", "", normalize(row.get("title", "")))
    return "title:" + title_key if title_key else ""

def dcg(rels):
    return sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(rels))


def _evaluate_rows(system_rows, gold_rows, ks=(10, 20, 50), *, gold_verified=False):
    """Calculate retrieval metrics only after the caller validates gold provenance.

    Set gold_verified=True only for load_independent_gold output or isolated
    synthetic unit tests. Unverified labels are never scored by default.
    """
    # Reject malformed cutoffs rather than silently returning misleading slices
    # (negative k values, booleans and fractional values have surprising Python
    # slicing behavior and are not meaningful retrieval cutoffs).
    try:
        ks = tuple(ks)
    except TypeError:
        raise ValueError("ks must be a non-empty iterable of positive integers.") from None
    if not ks or any(isinstance(k, bool) or not isinstance(k, int) or k <= 0 for k in ks):
        raise ValueError("ks must contain only positive integers.")
    ks = tuple(dict.fromkeys(ks))
    # An omitted/invalid label is unjudged. Treating it as irrelevant inflates
    # precision and nDCG. Valid labels alone are insufficient: callers must also
    # attest that the gold provenance passed independent-review validation.
    valid_labels = {0, 1, 2}
    gold = {}
    conflicting = set()
    invalid = 0
    for row in gold_rows:
        if not isinstance(row, Mapping):
            # A non-record gold row is malformed input, not an unjudged record.
            invalid += 1
            continue
        try:
            raw_label=row.get("label")
            if isinstance(raw_label,bool): raise ValueError
            numeric=float(raw_label)
            if not numeric.is_integer(): raise ValueError
            label=int(numeric)
        except (TypeError, ValueError):
            invalid += 1
            continue
        if label not in valid_labels:
            invalid += 1
            continue
        identity=key(row)
        if not identity:
            invalid+=1
            continue
        if identity in gold and gold[identity]!=label:
            if identity not in conflicting: invalid+=1
            conflicting.add(identity)
            invalid+=1
            continue
        gold[identity] = label
    for identity in conflicting:
        gold.pop(identity,None)
    ranked = []
    seen = set()
    unidentifiable = 0
    malformed = 0
    duplicates = 0
    for row in system_rows:
        if not isinstance(row, Mapping):
            # Malformed output rows are counted, never ranked and never silently
            # shift later records up the list.
            malformed += 1
            continue
        k = key(row)
        if not k:
            unidentifiable+=1
            continue
        if k in seen:
            duplicates += 1
            continue
        ranked.append((k, row)); seen.add(k)
    out = {"returned_unique": len(ranked), "gold_pool_size": len(gold), "invalid_or_unlabelled_gold_rows": invalid,
           "malformed_returned_rows": malformed, "duplicate_returned_rows": duplicates,
           "conflicting_duplicate_gold_identities": len(conflicting), "unidentifiable_returned_rows": unidentifiable,
           "gold_relevant_count": sum(1 for v in gold.values() if v == 2),
           "adjacent_gold_count": sum(1 for v in gold.values() if v == 1), "metrics": {},
           "metric_status": "available" if gold and gold_verified else ("unavailable_unverified_gold_labels" if gold else "unavailable_no_validated_labels")}
    if not gold:
        out["metric_note"] = "Relevance metrics require explicit gold labels 0, 1, or 2; unlabelled rows are not treated as irrelevant."
        out["unlabelled_returned"] = len(ranked)
        out["unmatched_gold"] = []
        return out
    if not gold_verified:
        out["metric_note"] = "Metrics withheld: gold label provenance has not been validated by load_independent_gold."
        out["unlabelled_returned"] = len(ranked)
        out["unmatched_gold"] = []
        return out
    relevant_keys = {k for k, v in gold.items() if v == 2}
    for n in ks:
        top = ranked[:n]
        labels = [gold.get(k) for k, _ in top]
        judged = [v for v in labels if v is not None]
        judged_count=len(judged)
        retrieved_relevant = sum(1 for v in judged if v == 2)
        precision = retrieved_relevant / judged_count if judged_count else None
        recall = retrieved_relevant / len(relevant_keys) if relevant_keys else None
        ideal = sorted(gold.values(), reverse=True)[:n]
        ndcg_available=(bool(labels) and all(v is not None for v in labels) and bool(ideal) and bool(dcg(ideal)))
        ndcg = dcg(labels) / dcg(ideal) if ndcg_available else None
        out["metrics"][str(n)] = {"precision_at_k": round(precision, 4) if precision is not None else None,
                                  "precision_denominator": "judged_records_in_top_k",
                                  "recall_at_k_within_labelled_pool": round(recall, 4) if recall is not None else None,
                                  "ndcg_at_k": round(ndcg, 4) if ndcg is not None else None,
                                  "ndcg_status": "available" if ndcg_available else "unavailable_unjudged_or_empty_top_k_or_no_relevant_gold",
                                  "judged_count_at_k": judged_count,"unjudged_count_at_k":len(labels)-judged_count,
                                  "judged_coverage_at_k":round(judged_count/len(labels),4) if labels else None,
                                  "adjacent_rate_at_k_judged": round(sum(v == 1 for v in judged) / judged_count, 4) if judged_count else None,
                                  "irrelevant_rate_at_k_judged": round(sum(v == 0 for v in judged) / judged_count, 4) if judged_count else None}
    out["unlabelled_returned"] = sum(1 for k, _ in ranked if k not in gold)
    out["unmatched_gold"] = sorted(relevant_keys - {k for k, _ in ranked})
    return out


def evaluate(system_rows, gold_rows, ks=(10, 20, 50)):
    """Evaluate only opaque gold objects returned by load_independent_gold.

    Raw label lists remain useful for diagnostics, but never authorize relevance
    metrics. Synthetic metric arithmetic tests use the private _evaluate_rows helper.
    """
    validated = (
        isinstance(gold_rows, _ValidatedGold)
        and gold_rows._token is _VALIDATED_GOLD_TOKEN
    )
    rows = gold_rows.rows if validated else (() if gold_rows is None else gold_rows)
    return _evaluate_rows(system_rows, rows, ks, gold_verified=validated)


LABEL_SCALE = {"0": "irrelevant", "1": "adjacent", "2": "direct"}


def _unique_gold_manifest_object(pairs):
    """Reject duplicate manifest keys instead of silently keeping the last value."""
    result = {}
    for key_name, value in pairs:
        if key_name in result:
            raise ValueError(f"Duplicate JSON key in independent gold manifest: {key_name!r}")
        result[key_name] = value
    return result


def _reject_gold_json_constant(value):
    raise ValueError(f"Non-finite JSON constant is not allowed: {value}")


def _read_regular_gold_input(path, description):
    """Read one regular, non-symlink input exactly once."""
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise ValueError(f"{description} is unavailable or unreadable.") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError(f"{description} must be a regular non-symlink file.")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ValueError(f"{description} is unavailable or unreadable.") from exc


def _parse_independent_gold_csv(payload):
    """Parse gold labels from the exact checksum-verified bytes (no second read)."""
    try:
        text = payload.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames
        if (
            not headers
            or any(not name or name != name.strip() for name in headers)
            or len(set(headers)) != len(headers)
        ):
            raise ValueError("Independent gold CSV must have unique, non-empty, trimmed column names.")
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("Independent gold CSV is not valid UTF-8 CSV.") from exc

    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError("Independent gold CSV contains rows with inconsistent column counts.")
    return rows


def load_independent_gold(gold_path, manifest_path):
    """Load labels only when a checksum-bound independent-review manifest is supplied.

    The exact bytes covered by dataset_sha256 are also the bytes parsed as CSV;
    both inputs must be regular non-symlink files and the manifest must be
    unambiguous JSON (no duplicate keys, no NaN/Infinity, integer schema_version).
    Manifest validation is structural. It cannot authenticate reviewer identities
    or prove that blinding and adjudication actually occurred.
    """
    if not gold_path and not manifest_path:
        return None, {
            "status": "unavailable_no_independent_blind_gold_manifest",
            "metrics_emitted": False,
        }
    if not gold_path or not manifest_path:
        raise ValueError("Both an independent gold CSV and its manifest are required.")

    gold_file = Path(gold_path)
    manifest_file = Path(manifest_path)
    if not os.path.lexists(gold_file) or not os.path.lexists(manifest_file):
        raise ValueError("Independent gold CSV and manifest must both exist.")
    manifest_bytes = _read_regular_gold_input(manifest_file, "Independent gold manifest")
    gold_bytes = _read_regular_gold_input(gold_file, "Independent gold CSV")

    try:
        manifest = json.loads(
            manifest_bytes.decode("utf-8-sig"),
            object_pairs_hook=_unique_gold_manifest_object,
            parse_constant=_reject_gold_json_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Independent gold manifest is unreadable, ambiguous or invalid JSON.") from exc
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("schema_version")) is not int
        or manifest.get("schema_version") != 1
    ):
        raise ValueError("Independent gold manifest must use schema_version 1.")
    if manifest.get("independent_blind_adjudication") is not True:
        raise ValueError("Manifest must attest independent blind adjudication.")
    if manifest.get("blinded_to_platform_rank_and_model_scores") is not True:
        raise ValueError("Manifest must attest blinding to platform, rank and model scores.")
    if manifest.get("adjudication_complete") is not True:
        raise ValueError("Manifest must attest completed adjudication.")

    reviewer_values = manifest.get("independent_annotator_ids")
    if not isinstance(reviewer_values, list):
        raise ValueError("Manifest must list independent_annotator_ids.")
    if (
        len(reviewer_values) < 2
        or any(
            not isinstance(value, str) or not value.strip() or value != value.strip()
            for value in reviewer_values
        )
        or len(set(reviewer_values)) != len(reviewer_values)
    ):
        raise ValueError(
            "At least two distinct independent annotator IDs are required; "
            "IDs must be unique, non-empty, trimmed strings."
        )
    reviewer_ids = set(reviewer_values)
    for field in ("protocol_version", "adjudication_method"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Manifest field {field} must be a non-empty string.")
    if manifest.get("label_scale") != LABEL_SCALE:
        raise ValueError("Gold labels must use the fixed 0=irrelevant, 1=adjacent, 2=direct scale.")

    declared_digest = manifest.get("dataset_sha256")
    if not isinstance(declared_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_digest):
        raise ValueError("Independent gold dataset_sha256 must be 64 lowercase hexadecimal characters.")
    dataset_digest = hashlib.sha256(gold_bytes).hexdigest()
    if declared_digest != dataset_digest:
        raise ValueError("Independent gold CSV SHA-256 does not match its manifest.")

    rows = _parse_independent_gold_csv(gold_bytes)
    if not rows:
        raise ValueError("Independent gold CSV contains no labelled records.")
    identities = [key(row) for row in rows]
    if any(not identity for identity in identities) or len(set(identities)) != len(identities):
        raise ValueError("Independent gold CSV must have unique, identifiable records.")
    audit = _evaluate_rows([], rows, ks=(1,), gold_verified=True)
    if (
        audit["metric_status"] != "available"
        or audit["invalid_or_unlabelled_gold_rows"] != 0
        or audit["conflicting_duplicate_gold_identities"] != 0
    ):
        raise ValueError("Every independent gold record must have one valid explicit 0/1/2 label.")

    return _ValidatedGold(rows, _VALIDATED_GOLD_TOKEN), {
        "status": "available_manifest_checked",
        "metrics_emitted": True,
        "dataset_sha256": dataset_digest,
        "protocol_version": manifest["protocol_version"],
        "independent_annotator_count": len(reviewer_ids),
        "validation_scope": "structural manifest and dataset-integrity checks only",
        "limitation": "The manifest is an attestation; reviewer identities and the actual blinding/adjudication process are not authenticated by this code.",
    }


def _input_digest(path):
    """Content digest of a benchmark input so a result can be tied to exact data."""
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return {"path": str(path), "sha256": None, "status": "missing"}
    return {"path": str(path), "sha256": hashlib.sha256(file_path.read_bytes()).hexdigest(), "status": "read"}


def compare(ours_path, baseline_path, gold_path=None, ks=(10,20,50), gold_manifest_path=None):
    inputs = {"ours": _input_digest(ours_path), "baseline": _input_digest(baseline_path),
              "gold": _input_digest(gold_path), "gold_manifest": _input_digest(gold_manifest_path)}
    gold, metadata = load_independent_gold(gold_path, gold_manifest_path)
    methodology = "Labels 2=directly relevant, 1=adjacent, 0=irrelevant. Recall is limited to the supplied independently labelled pool, not the universe of all papers. Results outside the gold pool are unjudged, not automatically irrelevant."
    if gold is None:
        unavailable = {"metric_status": metadata["status"], "metrics": {}}
        return {"ours": dict(unavailable), "baseline": dict(unavailable),
                "independent_gold_evaluation": metadata, "methodology": methodology, "inputs": inputs}
    ours = load_csv(ours_path); baseline = load_csv(baseline_path)
    return {"ours": evaluate(ours, gold, ks), "baseline": evaluate(baseline, gold, ks),
            "independent_gold_evaluation": metadata, "methodology": methodology, "inputs": inputs}
