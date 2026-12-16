#!/usr/bin/env python3
"""Run the scholarly providers against the five frozen biomedical pilot scenarios.

Providers: OpenAlex, Crossref, Semantic Scholar, arXiv, Europe PMC and PubMed
(NCBI E-utilities).

Scenarios are the pre-registered cohorts in
benchmark/topic_suite/research_acceptance_pilot_v1.csv (verified against
benchmark/FIXTURE_MANIFEST.json before any run). Every cell goes through the
real adapter and ``providers.search_all`` diagnostics.

  --offline (default)  Replays the SYNTHETIC fixtures in
                       benchmark/fixtures/provider_scenarios/ through the real
                       transport code with the socket layer replaced. No network.
                       Results are labelled ``synthetic_offline_fixture``.
  --live               Uses the real secure transport. When egress is not
                       configured each cell is recorded as blocked; nothing is
                       substituted.

The JSON report keeps machine diagnostics (status, counts, identifier coverage,
duplicates, latency, cache, errors) separate from human evaluation, which is
DEFERRED until two-reviewer relevance labels exist.

  python benchmark/provider_scenario_runner.py --offline --passes 2
  python benchmark/provider_scenario_runner.py --live --per-provider 20
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search import providers  # noqa: E402
from sycophancy_search.provider_health import (  # noqa: E402
    build_provider_health, percentile, redact, render_health_markdown,
)
from sycophancy_search.scholarly_identity import (  # noqa: E402
    primary_identity, record_identifiers, record_kind,
)

SCHEMA = "provider-scenario-report/1"
EXECUTION_RECORD_SCHEMA = "provider-execution-record/1"
SUITE_RELATIVE = "benchmark/topic_suite/research_acceptance_pilot_v1.csv"
SUITE_PATH = ROOT / SUITE_RELATIVE
FIXTURE_DIR = ROOT / "benchmark/fixtures/provider_scenarios"
MANIFEST_PATH = ROOT / "benchmark/FIXTURE_MANIFEST.json"
PROVIDER_NAMES = ["OpenAlex", "Crossref", "Semantic Scholar", "arXiv", "Europe PMC", "PubMed"]
FIXTURE_FILES = {"OpenAlex": "openalex.json", "Crossref": "crossref.json",
                 "Semantic Scholar": "semantic_scholar.json", "arXiv": "arxiv.json", "Europe PMC": "europe_pmc.json",
                 "PubMed": "pubmed.json"}
QUERY_PARAMS = {"api.openalex.org": "search", "api.crossref.org": "query.bibliographic",
                "api.semanticscholar.org": "query", "export.arxiv.org": "search_query", "www.ebi.ac.uk": "query",
                "eutils.ncbi.nlm.nih.gov": "term"}
DEFERRED = "DEFERRED: needs human labels"
HUMAN_METRICS = ("ndcg@5", "ndcg@10", "precision@10", "recall@10")


# ---------------------------------------------------------------------------
# Frozen scenarios
# ---------------------------------------------------------------------------

def _sha256_lf(path: Path) -> str:
    """Digest matching benchmark_fixtures (CRLF normalised to LF)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_scenarios(path: Path = SUITE_PATH, manifest: Path = MANIFEST_PATH) -> tuple[list[dict], dict]:
    """Load the five pilot scenarios and confirm the file matches its pinned digest."""
    digest = _sha256_lf(path)
    pinned = None
    try:
        pinned = json.loads(manifest.read_text(encoding="utf-8"))["files"].get(SUITE_RELATIVE)
    except (OSError, ValueError, KeyError):
        pass
    if path == SUITE_PATH and pinned != digest:
        raise SystemExit(f"{SUITE_RELATIVE} does not match its FIXTURE_MANIFEST digest; scenarios are not frozen.")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [{"topic_id": r["topic_id"], "query": r["query"], "role": r["role"], "domain": r["domain"]}
                for r in csv.DictReader(handle)]
    return rows, {"path": SUITE_RELATIVE if path == SUITE_PATH else str(path), "sha256": digest,
                  "manifest_sha256": pinned, "frozen": pinned == digest, "filters": "none (query strings verbatim)"}


# ---------------------------------------------------------------------------
# Offline replay transport (socket layer only; everything above it is real)
# ---------------------------------------------------------------------------

class ReplayMiss(RuntimeError):
    """The offline fixtures hold no (further) response for this request."""


class _ReplayResponse:
    def __init__(self, status: int, headers: dict, body: Any):
        self.status_code = status
        self.headers = dict(headers or {})
        self._bytes = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        self._content = b""

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        for start in range(0, len(self._bytes), chunk_size):
            yield self._bytes[start:start + chunk_size]

    @property
    def text(self) -> str:
        return (self._content or self._bytes).decode("utf-8")

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def close(self) -> None:
        pass


class ReplayTransport:
    """Serves recorded responses keyed by (host, scenario query), in order."""

    def __init__(self, fixture_dir: Path = FIXTURE_DIR):
        self.recorded: dict[tuple[str, str], list[dict]] = {}
        self.fixture_digests: dict[str, str] = {}
        for name, filename in FIXTURE_FILES.items():
            path = fixture_dir / filename
            document = json.loads(path.read_text(encoding="utf-8"))
            if document.get("synthetic") is not True:
                raise SystemExit(f"{path} is not marked synthetic; offline replay refuses it.")
            self.fixture_digests[filename] = _sha256_lf(path)
            for scenario in document["scenarios"].values():
                self.recorded[(document["host"], scenario["query"])] = list(scenario["responses"])
        self.served = 0
        self.virtual_sleep_s = 0.0
        # PubMed efetch carries PMIDs, not the query: it is served from the queue of
        # the last esearch query (the adapter always calls esearch, then efetch).
        self._last_query: dict[str, str] = {}
        self.reset()

    def reset(self) -> None:
        """Re-arm every recorded sequence (each pass replays the same provider behaviour)."""
        self.queues = {key: list(responses) for key, responses in self.recorded.items()}

    def get(self, url: str, **_: Any) -> _ReplayResponse:
        parts = urlsplit(url)
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        query = params.get(QUERY_PARAMS.get(parts.hostname or "", ""), "")
        if parts.hostname == "export.arxiv.org":
            query = re.sub(r"^all:", "", query)
        if parts.hostname == "eutils.ncbi.nlm.nih.gov":
            if parts.path.endswith("/efetch.fcgi"):
                query = self._last_query.get(parts.hostname, "")
            else:
                self._last_query[parts.hostname] = query
        queue = self.queues.get((parts.hostname or "", query))
        if not queue:
            raise ReplayMiss("No recorded offline response for this request.")
        recorded = queue.pop(0)
        self.served += 1
        return _ReplayResponse(recorded["status"], recorded.get("headers") or {}, recorded["body"])


class _ReplaySession:
    def __init__(self, transport: ReplayTransport):
        self.transport, self.trust_env = transport, True

    def get(self, url: str, **kwargs: Any) -> _ReplayResponse:
        return self.transport.get(url, **kwargs)

    def close(self) -> None:
        pass


class _VirtualTime:
    """The time module, except that sleep only adds to a counter (replay never waits)."""

    def __init__(self, transport: ReplayTransport):
        self._transport = transport

    def sleep(self, seconds: float) -> None:
        self._transport.virtual_sleep_s += max(0.0, float(seconds))

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


@contextmanager
def _patched(module: Any, **values: Any) -> Iterator[None]:
    saved = {k: getattr(module, k) for k in values}
    try:
        for k, v in values.items():
            setattr(module, k, v)
        yield
    finally:
        for k, v in saved.items():
            setattr(module, k, v)


@contextmanager
def offline_transport(transport: ReplayTransport) -> Iterator[None]:
    """Replace only the socket, proxy lookup, DNS check and sleep; URL policy, retries,
    response limits, validation, caching and diagnostics stay the production code."""
    import requests

    fake_requests = type("ReplayRequests", (), {
        "Session": staticmethod(lambda: _ReplaySession(transport)),
        "__getattr__": lambda self, name: getattr(requests, name)})()
    with _patched(providers, requests=fake_requests, time=_VirtualTime(transport),
                  configured_public_egress_proxy=lambda: "http://offline-replay.invalid:3128",
                  validate_public_host=lambda *a, **k: None):
        yield


@contextmanager
def isolated_cache(path: str | None) -> Iterator[str]:
    """Point the provider cache at a private temporary file (or the given path)."""
    if path:
        with _patched(providers, CACHE_PATH=Path(path)):
            yield "configured"
        return
    with tempfile.TemporaryDirectory(prefix="provider-scenarios-") as tmp:
        with _patched(providers, CACHE_PATH=Path(tmp) / "cache" / "http_cache.sqlite3"):
            yield "isolated_temporary"


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def _identity(record: dict) -> str:
    """Exact-identifier identity used for duplicate counting (title only as a last resort)."""
    doi = providers._clean_doi(record.get("doi")).lower()
    if doi:
        return "doi:" + doi
    for key in ("pmid", "pmcid", "arxiv_id", "openalex_id", "semantic_scholar_id", "europepmc_id"):
        if record.get(key):
            return f"{key}:{str(record[key]).strip().lower()}"
    return "title:" + " ".join(re.findall(r"[a-z0-9]+", str(record.get("title") or "").lower()))


def _coverage(records: list[dict], key: str) -> float | None:
    if not records:
        return None
    return round(sum(bool(str(r.get(key) or "").strip()) for r in records) / len(records), 4)


def record_metrics(records: list[dict]) -> dict[str, Any]:
    identities = [_identity(r) for r in records]
    unique = len(set(identities))
    return {
        "records": len(records), "unique_records": unique, "duplicates": len(records) - unique,
        "duplicate_rate": round((len(records) - unique) / len(records), 4) if records else None,
        "identifier_coverage": {"doi": _coverage(records, "doi"), "pmid": _coverage(records, "pmid"),
                                "pmcid": _coverage(records, "pmcid"), "abstract": _coverage(records, "abstract"),
                                "any_persistent_id": round(sum(not i.startswith("title:") for i in identities)
                                                           / len(records), 4) if records else None},
    }


def ranked_identities(records: list[dict]) -> list[dict]:
    """Rank-ordered identity of each record (no titles or abstracts): input for the metrics harness."""
    out = []
    for record in records:
        ids = record_identifiers(record)
        out.append({"identity": primary_identity(record), "doi": ids.get("doi"), "pmid": ids.get("pmid"),
                    "pmcid": ids.get("pmcid"), "arxiv": ids.get("arxiv"), "kind": record_kind(record)})
    return out


def _cell(provider: str, scenario: dict, records: list[dict], diag: dict, origin: str, pass_no: int,
          execution: dict | None = None) -> dict:
    events = diag.get("requests") or []
    network = [e for e in events if not e.get("cache_hit") and e.get("attempts")]
    latencies = [e.get("elapsed_ms") for e in network]
    return {
        "pass": pass_no, "provider": provider, "scenario": scenario["topic_id"], "role": scenario["role"],
        "query": scenario["query"], **(execution or {}),
        "data_origin": origin, "status": diag["status"], "status_group": diag.get("status_group"),
        "status_label": diag.get("status_label") or providers.status_label(diag["status"]),
        "error_class": diag.get("error_class", ""), "error": diag.get("error", ""),
        **record_metrics(records),
        "latency_ms": {"search": diag.get("elapsed_ms"), "request_p50": percentile(latencies, 50),
                       "request_p95": percentile(latencies, 95)},
        "cache": {"hits": diag.get("cache_hits", 0), "misses": diag.get("cache_misses", 0)},
        "errors": {"request_count": diag.get("request_count", 0),
                   "request_errors": sum(bool(e.get("error")) for e in events),
                   "retries": diag.get("retries", 0),
                   "retry_reasons": sorted({r for e in events for r in (e.get("retry_reasons") or [])}),
                   "http_statuses": diag.get("http_statuses", [])},
        "ranked_records": ranked_identities(records),
        "diagnostics": diag,
    }


def _scenario_summary(cells: list[dict], records_by_cell: dict[tuple, list[dict]]) -> list[dict]:
    out = []
    for (pass_no, scenario) in sorted({(c["pass"], c["scenario"]) for c in cells}):
        rows = [c for c in cells if c["pass"] == pass_no and c["scenario"] == scenario]
        pool = [r for c in rows for r in records_by_cell[(pass_no, c["provider"], scenario)]]
        merged = record_metrics(pool)
        out.append({"pass": pass_no, "scenario": scenario, "role": rows[0]["role"],
                    "providers_succeeded": [c["provider"] for c in rows if c["status"] in providers.SUCCESS_STATUSES],
                    "providers_failed": {c["provider"]: c["status"] for c in rows
                                         if c["status"] not in providers.SUCCESS_STATUSES},
                    "providers_empty": [c["provider"] for c in rows if c["status"] == "zero_results"],
                    "merged_pool": merged,
                    "provider_share": {c["provider"]: (round(c["records"] / merged["records"], 4)
                                                       if merged["records"] else None) for c in rows}})
    return out


def _provider_summary(cells: list[dict]) -> list[dict]:
    out = []
    for name in dict.fromkeys(c["provider"] for c in cells):
        rows = [c for c in cells if c["provider"] == name]
        records = sum(c["records"] for c in rows)
        out.append({"provider": name, "cells": len(rows),
                    "status_counts": {s: sum(c["status"] == s for c in rows) for s in sorted({c["status"] for c in rows})},
                    "records": records, "duplicates": sum(c["duplicates"] for c in rows),
                    "duplicate_rate": round(sum(c["duplicates"] for c in rows) / records, 4) if records else None})
    return out


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _run_cells(scenarios: list[dict], names: list[str], per_provider: int, origin: str, passes: int,
               save_dir: Path | None, replay: ReplayTransport | None = None) -> tuple[list[dict], dict]:
    cells, records_by_cell = [], {}
    for pass_no in range(1, passes + 1):
        if replay is not None:
            replay.reset()
        for scenario in scenarios:
            for name in names:
                execution = {"execution_id": uuid.uuid4().hex,
                             "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
                rows, _errors, diags = providers.search_all(scenario["query"], per_provider=per_provider,
                                                            providers=[name], return_diagnostics=True)
                records_by_cell[(pass_no, name, scenario["topic_id"])] = rows
                cells.append(_cell(name, scenario, rows, diags[0], origin, pass_no, execution))
                if save_dir is not None:
                    save_dir.mkdir(parents=True, exist_ok=True)
                    target = save_dir / f"pass{pass_no}_{scenario['topic_id']}_{FIXTURE_FILES[name].split('.')[0]}.jsonl"
                    target.write_text("".join(json.dumps(dict(r, data_origin=origin), sort_keys=True) + "\n"
                                              for r in rows), encoding="utf-8")
    return cells, records_by_cell


def run(mode: str = "offline", *, per_provider: int = 20, passes: int = 1, provider_names: list[str] | None = None,
        cache_path: str | None = None, save_records: Path | None = None,
        fixture_dir: Path = FIXTURE_DIR) -> dict[str, Any]:
    if mode not in {"offline", "live"}:
        raise ValueError("mode must be offline or live")
    scenarios, suite = load_scenarios()
    names = provider_names or list(PROVIDER_NAMES)
    unknown = [n for n in names if n not in PROVIDER_NAMES]
    if unknown:
        raise ValueError("Unknown provider(s): " + ", ".join(unknown))
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_id = uuid.uuid4().hex
    replay = ReplayTransport(fixture_dir) if mode == "offline" else None
    origin = "synthetic_offline_fixture" if mode == "offline" else "live_provider_api"
    with isolated_cache(cache_path) as cache_mode:
        if replay is not None:
            with offline_transport(replay):
                cells, records_by_cell = _run_cells(scenarios, names, per_provider, origin, passes, save_records,
                                                    replay)
        else:
            cells, records_by_cell = _run_cells(scenarios, names, per_provider, origin, passes, save_records)
    health = build_provider_health([c["diagnostics"] for c in cells])
    report = {
        "schema": SCHEMA,
        "mode": mode,
        "data_origin": origin,
        "notice": ("OFFLINE REPLAY OF SYNTHETIC FIXTURES: exercises adapters, transport and diagnostics; "
                   "the records are invented and say nothing about live provider coverage."
                   if mode == "offline" else
                   "LIVE RUN through the secure transport. Blocked, unavailable or rate-limited cells are "
                   "reported as such; no data is substituted."),
        "manifest": {"run_id": run_id, "commit": _git_sha(), "started_at": started,
                     "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "providers": names, "per_provider": per_provider, "passes": passes, "cache": cache_mode,
                     "scenario_suite": suite, "scenarios": scenarios,
                     "fixtures": ({"directory": str(fixture_dir.relative_to(ROOT)) if fixture_dir.is_relative_to(ROOT)
                                   else str(fixture_dir), "sha256": replay.fixture_digests,
                                   "responses_served": replay.served,
                                   "virtual_sleep_s": round(replay.virtual_sleep_s, 3)} if replay else None)},
        "machine_diagnostics": {
            "cells": cells,
            "scenarios": _scenario_summary(cells, records_by_cell),
            "providers": _provider_summary(cells),
            "operational": health,
        },
        "human_evaluation": {
            "status": DEFERRED,
            "metrics": {m: DEFERRED for m in HUMAN_METRICS},
            "reason": ("Relevance metrics need two-reviewer 0/1/2 labels with adjudication "
                       "(docs/RESEARCH_ACCEPTANCE_BENCHMARK_25.md). No labels exist for these pools; "
                       "none are inferred from machine signals."),
        },
    }
    return redact(report)


def execution_records(report: dict) -> list[dict]:
    """One record per provider per frozen query (per pass), as run through the application path.

    Fields: execution (request) id, run id, provider, scenario, query, start time,
    elapsed time, status / group / label, error class and the sanitised error,
    record count, request count, HTTP statuses and retries. Nothing here comes
    from anywhere but the cell diagnostics, and every string is redacted again.
    """
    manifest = report.get("manifest") or {}
    out = []
    for cell in (report.get("machine_diagnostics") or {}).get("cells") or []:
        diag = cell.get("diagnostics") or {}
        out.append({
            "schema": EXECUTION_RECORD_SCHEMA,
            "request_id": cell.get("execution_id"),
            "run_id": manifest.get("run_id"),
            "commit": manifest.get("commit"),
            "mode": report.get("mode"),
            "data_origin": cell.get("data_origin"),
            "pass": cell.get("pass"),
            "provider": cell.get("provider"),
            "scenario": cell.get("scenario"),
            "query": cell.get("query"),
            "started_at": cell.get("started_at"),
            "elapsed_ms": (cell.get("latency_ms") or {}).get("search"),
            "status": cell.get("status"),
            "status_group": cell.get("status_group"),
            "status_label": cell.get("status_label"),
            "error_class": cell.get("error_class", ""),
            "error": cell.get("error", ""),
            "records": cell.get("records", 0),
            "request_count": diag.get("request_count", 0),
            "http_statuses": diag.get("http_statuses", []),
            "retries": diag.get("retries", 0),
            "cache_hits": diag.get("cache_hits", 0),
        })
    return redact(out)


def write_execution_records(report: dict, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in execution_records(report)),
                    encoding="utf-8")
    return str(path)


def write_outputs(report: dict, out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"provider_scenarios_{report['mode']}"
    json_path, md_path = out_dir / f"{stem}.json", out_dir / f"{stem}_ops.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    title = ("Provider operational report (OFFLINE SYNTHETIC REPLAY)" if report["mode"] == "offline"
             else "Provider operational report (live)")
    md_path.write_text(render_health_markdown(report["machine_diagnostics"]["operational"], title=title),
                       encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", dest="mode", action="store_const", const="offline", help="Replay synthetic fixtures (default)")
    mode.add_argument("--live", dest="mode", action="store_const", const="live", help="Use the real secure transport")
    parser.set_defaults(mode="offline")
    parser.add_argument("--per-provider", type=int, default=20)
    parser.add_argument("--passes", type=int, default=1, help="Repeat the grid; later passes measure cache reuse")
    parser.add_argument("--providers", nargs="+", default=None, choices=PROVIDER_NAMES)
    parser.add_argument("--cache-path", default=None, help="Provider cache file (default: private temporary cache)")
    parser.add_argument("--save-records", type=Path, default=None, help="Write fetched records as JSONL here")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/provider_scenarios")
    parser.add_argument("--execution-records", type=Path, default=None,
                        help="Also write one JSONL execution record per provider per scenario here")
    args = parser.parse_args(argv)
    report = run(args.mode, per_provider=args.per_provider, passes=max(1, args.passes),
                 provider_names=args.providers, cache_path=args.cache_path, save_records=args.save_records)
    paths = write_outputs(report, args.out)
    if args.execution_records is not None:
        paths["execution_records"] = write_execution_records(report, args.execution_records)
    health = report["machine_diagnostics"]["operational"]
    print(json.dumps({"mode": report["mode"], "overall_status": health["overall_status"],
                      "cells": len(report["machine_diagnostics"]["cells"]), **paths}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
