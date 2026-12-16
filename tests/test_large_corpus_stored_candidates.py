"""Fetch once, store, then rank: stored candidates rank exactly like a live fetch."""
import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "large_corpus_ablation_stored",
    ROOT / "benchmark/run_large_corpus_retrieval_ablation.py",
)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

PILOT = mod.PILOT_TOPIC_FILE
PROVIDERS = ["openalex", "crossref"]


def _papers(query):
    words = query.split()
    return [
        {"title": f"{' '.join(words[:3])} study {i}", "abstract": f"{query} result {i}",
         "doi": f"10.1/{abs(hash(query)) % 997}-{i}", "year": 2020 + i % 5, "source": "openalex"}
        for i in range(12)
    ]


def _fake_search(calls):
    def run_search(*, query, **kwargs):
        calls.append(query)
        papers = _papers(query)
        return {"papers": papers, "errors": [],
                "retrieval_counts": {"provider_records_before_merge": len(papers)},
                "provider_summary": [{"provider": "openalex", "records": len(papers)}],
                "capability_status": {"openalex": "ok"}}
    return run_search


def _no_models():
    status = {"embeddings": {k: {"status": "failed", "error": "stubbed"} for k in mod.EMBEDDING_SPECS},
              "rerankers": {k: {"status": "failed", "error": "stubbed"} for k in mod.RERANKER_SPECS}}
    return {}, {}, status


def _run(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["runner", *argv])
    mod.main()


def _only_run(out: Path) -> Path:
    runs = [p for p in out.iterdir() if p.is_dir()]
    assert len(runs) == 1
    return runs[0]


def _rows(path: Path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def live_run(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(mod, "run_search", _fake_search(calls))
    monkeypatch.setattr(mod, "load_models", _no_models)
    monkeypatch.setattr(mod, "configured_public_egress_proxy", lambda: None)
    out = tmp_path / "live"
    _run(monkeypatch, ["--topic-suite", str(PILOT), "--limit", "3", "--per-provider", "10",
                       "--providers", *PROVIDERS, "--out", str(out)])
    return _only_run(out), calls


def test_live_run_stores_every_fetched_topic(live_run):
    run_dir, calls = live_run
    lines = (run_dir / mod.CANDIDATES_FILE).read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [r["topic_id"] for r in records] == [t["topic_id"] for t in mod.read_topics(3, 0, PILOT)]
    assert [r["query"] for r in records] == calls
    assert all(r["schema"] == mod.CANDIDATE_SCHEMA and r["per_provider"] == 10
               and r["providers"] == PROVIDERS for r in records)
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["retrieval_source"] == "live_providers"
    assert report["artifacts"]["stored_candidates"] == mod.CANDIDATES_FILE
    assert len(report["stored_candidates"]["sha256"]) == 64


def test_rank_only_run_makes_no_provider_calls_and_ranks_identically(live_run, tmp_path, monkeypatch):
    run_dir, _ = live_run

    def forbidden(**kwargs):
        raise AssertionError("rank-only run must not call providers")

    def no_proxy_needed():
        raise AssertionError("rank-only run must not need the egress proxy")

    monkeypatch.setattr(mod, "run_search", forbidden)
    monkeypatch.setattr(mod, "configured_public_egress_proxy", no_proxy_needed)
    monkeypatch.setattr(mod, "proxy_reachable", lambda *a, **k: pytest.fail("no proxy check"))
    out = tmp_path / "ranked"
    # Deliberately different per-provider/providers: the stored fetch must win.
    _run(monkeypatch, ["--topic-suite", str(PILOT), "--limit", "3", "--per-provider", "50",
                       "--providers", "arxiv", "--out", str(out),
                       "--from-candidates", str(run_dir / mod.CANDIDATES_FILE)])
    ranked_dir = _only_run(out)
    assert not (ranked_dir / mod.CANDIDATES_FILE).exists()
    live_rankings = _rows(run_dir / "rankings.csv")
    assert live_rankings and _rows(ranked_dir / "rankings.csv") == live_rankings
    assert _rows(ranked_dir / "blind_adjudication_pool.csv") == _rows(run_dir / "blind_adjudication_pool.csv")
    report = json.loads((ranked_dir / "report.json").read_text(encoding="utf-8"))
    live = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report["retrieval_source"] == "stored_candidates"
    assert report["per_provider_requested"] == 10 and report["providers"] == PROVIDERS
    assert report["stored_candidates"]["fetch_run_ids"] == [run_dir.name]
    assert report["status"] == live["status"] == "AWAITING_BLIND_HUMAN_ADJUDICATION"
    assert report["retrieval_design"]["frozen_topic_suite_sha256"] == live["retrieval_design"]["frozen_topic_suite_sha256"]
    assert "stored_candidates" not in report["artifacts"]


def _write(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def _record(topic, sha, **overrides):
    record = mod.candidate_record(topic, {"papers": _papers(topic["query"])}, run_id="R1",
                                  suite_sha256=sha, per_provider=10, providers=PROVIDERS)
    record.update(overrides)
    return record


@pytest.fixture
def suite():
    topics = mod.read_topics(2, 0, PILOT)
    import hashlib
    return topics, hashlib.sha256(PILOT.read_bytes()).hexdigest()


def test_loader_accepts_complete_matching_candidates(tmp_path, suite):
    topics, sha = suite
    path = _write(tmp_path / "c.jsonl", [_record(t, sha) for t in topics])
    selected, meta = mod.load_stored_candidates(path, topics, sha)
    assert list(selected) == [t["topic_id"] for t in topics]
    assert meta["per_provider"] == 10 and meta["providers"] == PROVIDERS
    assert meta["fetch_run_ids"] == ["R1"] and len(meta["file_sha256"]) == 64


@pytest.mark.parametrize("mutate, message", [
    (lambda recs, sha: recs[:1], "no stored candidates"),
    (lambda recs, sha: [dict(recs[0], topic_suite_sha256="0" * 64), recs[1]], "different topic suite"),
    (lambda recs, sha: [dict(recs[0], query="something else"), recs[1]], "differs from the frozen suite"),
    (lambda recs, sha: [dict(recs[0], schema="other"), recs[1]], "not a stored_topic_candidates_v1"),
    (lambda recs, sha: [recs[0], dict(recs[1], per_provider=20)], "mix retrieval settings"),
    (lambda recs, sha: [recs[0], dict(recs[0], papers=[]), recs[1]], "conflicting stored candidates"),
    (lambda recs, sha: [dict(recs[0], papers="x"), recs[1]], "not a list"),
])
def test_loader_refuses_mismatched_or_partial_candidates(tmp_path, suite, mutate, message):
    topics, sha = suite
    records = mutate([_record(t, sha) for t in topics], sha)
    path = _write(tmp_path / "c.jsonl", records)
    with pytest.raises(SystemExit, match=message):
        mod.load_stored_candidates(path, topics, sha)


def test_identical_duplicate_records_are_tolerated(tmp_path, suite):
    topics, sha = suite
    records = [_record(t, sha) for t in topics]
    path = _write(tmp_path / "c.jsonl", records + records[:1])
    selected, _ = mod.load_stored_candidates(path, topics, sha)
    assert len(selected) == 2


def test_candidate_record_is_json_round_tripped():
    topic = mod.read_topics(1, 0, PILOT)[0]
    record = mod.candidate_record(topic, {"papers": [{"title": "t", "authors": ("a", "b")}]},
                                  run_id="R", suite_sha256="s", per_provider=10, providers=PROVIDERS)
    assert record["papers"][0]["authors"] == ["a", "b"]
    assert record == json.loads(json.dumps(record))
