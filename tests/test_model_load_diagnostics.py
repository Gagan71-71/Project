"""Model-load diagnostics: failed semantic/reranker models are recorded, never silent.

Regression for the defect where engine._semantic_scores / _cross_encoder_scores
caught every exception and returned all-zero scores, so a missing package,
failed download, corrupt cache or OOM removed the ranking signal without any
trace in the search result or the real-corpus benchmark.

No real model is ever downloaded: ``sentence_transformers`` is replaced by
fakes via monkeypatch.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import logging
import math
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sycophancy_search import engine, ranker
from sycophancy_search import model_diagnostics as md

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "ablation_for_model_diag", ROOT / "benchmark/run_large_corpus_retrieval_ablation.py")
ablation = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ablation)
SCORER = ROOT / "benchmark/score_large_corpus_adjudication.py"

SEM, RER = md.SEMANTIC, md.RERANKER
COMPONENTS = [SEM, RER]


def make_papers(n):
    return [{"title": f"Sycophancy study {i}", "abstract": f"Language model sycophancy evaluation number {i}.",
             "doi": f"10.1/p{i}", "source": "OpenAlex"} for i in range(n)]


PAPERS = make_papers(3)

HOME = os.path.expanduser("~")
SECRETS = {
    "hf_token": "hf_AbCdEfGhIjKlMnOpQrStUv123456",
    "openai_key": "sk-proj-SECRETabcdef123456",
    "github_token": "ghp_SECRETabcdef1234567890",
    "url_credentials": "https://alice:pa55w0rdXYZ@hub.example.org/models/x",
    "api_key_kv": "api_key=SECRETKEY998877",
    "bearer": "Bearer eyJhbGciOiJIUzI1NiJ9.SECRETPAYLOAD",
    "home_cache": os.path.join(HOME, ".cache", "huggingface", "hub", "models--org--m", "SECRETDIR"),
    "posix_home": "/home/alice/.cache/torch/SECRETDIR/model.bin",
    "users_mac": "/Users/alice/Library/Caches/SECRETDIR/weights",
    "windows": "C:\\Users\\alice\\AppData\\SECRETDIR\\model.bin",
    "tilde": "~/models/SECRETDIR/config.json",
    "password_kv": "password: 'SECRETPW!'",
}
# Fragments that must never appear in any diagnostic / report text.
LEAK_MARKERS = {
    "hf_token": ["AbCdEfGhIjKlMnOpQrStUv123456"],
    "openai_key": ["SECRETabcdef123456"],
    "github_token": ["SECRETabcdef1234567890"],
    "url_credentials": ["pa55w0rdXYZ", "alice:"],
    "api_key_kv": ["SECRETKEY998877"],
    "bearer": ["SECRETPAYLOAD", "eyJhbGci"],
    "home_cache": [HOME + os.sep, "SECRETDIR"] if len(HOME) > 1 else ["SECRETDIR"],
    "posix_home": ["/home/alice", "SECRETDIR"],
    "users_mac": ["/Users/alice", "SECRETDIR"],
    "windows": ["alice", "SECRETDIR"],
    "tilde": ["SECRETDIR"],
    "password_kv": ["SECRETPW"],
}


# --------------------------------------------------------------------- fakes
class GoodEmbed:
    built = []

    def __init__(self, name, **kwargs):
        GoodEmbed.built.append(name)
        self.name = name

    def encode(self, texts, normalize_embeddings=True, **kwargs):
        out = []
        for t in texts:
            h = (sum(ord(c) for c in t) % 97) / 97.0
            v = np.asarray([1.0, h, 0.5])
            out.append(v / np.linalg.norm(v))
        return np.asarray(out)


class GoodCross:
    built = []

    def __init__(self, name, **kwargs):
        GoodCross.built.append(name)

    def predict(self, pairs, **kwargs):
        return [((len(p[1]) % 13) - 6) / 2.0 for p in pairs]


def raising_ctor(exc):
    class Broken:
        def __init__(self, name, **kwargs):
            raise exc
    return Broken


def raising_method(exc, method):
    class BrokenAtInference(GoodEmbed if method == "encode" else GoodCross):
        pass

    def boom(self, *a, **k):
        raise exc
    setattr(BrokenAtInference, method, boom)
    return BrokenAtInference


def install(monkeypatch, embed=GoodEmbed, cross=GoodCross):
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=embed, CrossEncoder=cross))


def call(component, papers, top_indices=None):
    if component == SEM:
        return engine._semantic_scores_with_diagnostic("sycophancy in AI", papers)
    return engine._cross_encoder_scores_with_diagnostic("sycophancy in AI", papers, top_indices)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name in ("DISABLE_EMBEDDINGS", "DISABLE_RERANKER", "EMBEDDING_MODEL", "RERANKER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    ranker._load_semantic_model.cache_clear()
    ranker._load_cross_encoder_model.cache_clear()
    md.reset_warning_registry()
    GoodEmbed.built.clear(); GoodCross.built.clear()
    yield
    ranker._load_semantic_model.cache_clear()
    ranker._load_cross_encoder_model.cache_clear()
    md.reset_warning_registry()


EXCEPTIONS = [
    ImportError("No module named 'sentence_transformers'"),
    ModuleNotFoundError("No module named 'torch'"),
    OSError("Can't load config for model"),
    FileNotFoundError("config.json not found"),
    PermissionError("cache is read-only"),
    ConnectionError("download failed"),
    RuntimeError("CUDA error: device-side assert"),
    MemoryError("Unable to allocate 3.2 GiB"),
    ValueError("corrupt safetensors header"),
    TypeError("unexpected keyword argument"),
]
EXC_IDS = [type(e).__name__ for e in EXCEPTIONS]


# ======================================================================= UNIT
@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("exc", EXCEPTIONS, ids=EXC_IDS)
def test_unit_load_failure_is_recorded_with_exception_type(monkeypatch, component, exc):
    if component == SEM:
        install(monkeypatch, embed=raising_ctor(exc))
    else:
        install(monkeypatch, cross=raising_ctor(exc))
    scores, diag = call(component, PAPERS)
    assert scores == [0.0] * len(PAPERS)
    assert diag["status"] == md.FAILED and diag["stage"] == "load"
    assert diag["error_type"] == type(exc).__name__
    assert diag["component"] == component and diag["signal_available"] is False


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("exc", [RuntimeError("oom in forward"), MemoryError("oom"),
                                 ValueError("bad input on encode"), OSError("tokenizer file missing"),
                                 TypeError("encode() got an unexpected keyword")],
                         ids=["RuntimeError", "MemoryError", "ValueError", "OSError", "TypeError"])
def test_unit_inference_failure_is_recorded(monkeypatch, component, exc):
    if component == SEM:
        install(monkeypatch, embed=raising_method(exc, "encode"))
    else:
        install(monkeypatch, cross=raising_method(exc, "predict"))
    scores, diag = call(component, PAPERS)
    assert scores == [0.0] * len(PAPERS)
    assert (diag["status"], diag["stage"], diag["error_type"]) == (md.FAILED, "inference", type(exc).__name__)


def test_unit_missing_package_is_import_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import -> ImportError
    for component in COMPONENTS:
        scores, diag = call(component, PAPERS)
        assert scores == [0.0, 0.0, 0.0]
        assert diag["error_type"] in ("ImportError", "ModuleNotFoundError")


class ShortEmbed(GoodEmbed):
    def encode(self, texts, normalize_embeddings=True, **kwargs):
        arr = super().encode(texts)
        return arr[:-1] if len(texts) > 1 else arr


class NanEmbed(GoodEmbed):
    def encode(self, texts, normalize_embeddings=True, **kwargs):
        arr = super().encode(texts)
        if len(texts) > 1:
            arr = arr.copy(); arr[1, :] = np.nan
        return arr


class SecondBatchFailsEmbed(GoodEmbed):
    def encode(self, texts, normalize_embeddings=True, **kwargs):
        if len(texts) > 1:
            raise RuntimeError("CUDA out of memory in batch 2")
        return super().encode(texts)


class ShortCross(GoodCross):
    def predict(self, pairs, **kwargs):
        return super().predict(pairs)[:-1]


class NanCross(GoodCross):
    def predict(self, pairs, **kwargs):
        vals = super().predict(pairs); vals[0] = float("nan"); return vals


class InfCross(GoodCross):
    def predict(self, pairs, **kwargs):
        vals = super().predict(pairs); vals[-1] = float("inf"); return vals


class MidBatchRaiseCross(GoodCross):
    def predict(self, pairs, **kwargs):
        def gen():
            for i, p in enumerate(pairs):
                if i == 1:
                    raise RuntimeError("batch 2 failed")
                yield 0.5
        return gen()


PARTIAL = [
    (SEM, ShortEmbed, "EmbeddingShapeMismatch"),
    (SEM, NanEmbed, "NonFiniteScores"),
    (SEM, SecondBatchFailsEmbed, "RuntimeError"),
    (RER, ShortCross, "RerankerShapeMismatch"),
    (RER, NanCross, "NonFiniteScores"),
    (RER, InfCross, "NonFiniteScores"),
    (RER, MidBatchRaiseCross, "RuntimeError"),
]


@pytest.mark.parametrize("component,cls,etype", PARTIAL, ids=[p[1].__name__ for p in PARTIAL])
def test_unit_partial_failure_mid_batch_fails_closed_to_all_zero(monkeypatch, component, cls, etype):
    install(monkeypatch, **({"embed": cls} if component == SEM else {"cross": cls}))
    papers = make_papers(4)
    scores, diag = call(component, papers)
    assert scores == [0.0] * 4, "partial output must not leave a half-scored candidate set"
    assert (diag["status"], diag["stage"], diag["error_type"]) == (md.FAILED, "inference", etype)


# ======================================================================= EDGE
@pytest.mark.parametrize("component", COMPONENTS)
def test_edge_empty_paper_list_does_not_load_model(monkeypatch, component):
    install(monkeypatch)
    scores, diag = call(component, [])
    assert scores == [] and diag["status"] == md.NOT_RUN
    assert GoodEmbed.built == [] and GoodCross.built == []


def test_edge_empty_shortlist_does_not_load_reranker(monkeypatch):
    install(monkeypatch)
    scores, diag = call(RER, PAPERS, top_indices=[])
    assert scores == [0.0] * 3 and diag["status"] == md.NOT_RUN and GoodCross.built == []


@pytest.mark.parametrize("component", COMPONENTS)
def test_edge_single_paper(monkeypatch, component):
    install(monkeypatch)
    scores, diag = call(component, make_papers(1))
    assert len(scores) == 1 and diag["status"] == md.LOADED and 0.0 <= scores[0] <= 1.0


@pytest.mark.parametrize("component", COMPONENTS)
def test_edge_model_name_change_between_calls(monkeypatch, component):
    env = "EMBEDDING_MODEL" if component == SEM else "RERANKER_MODEL"

    class ByName(GoodEmbed if component == SEM else GoodCross):
        def __init__(self, name, **kwargs):
            if name == "org/broken":
                raise OSError("404 not found")
            super().__init__(name)
    install(monkeypatch, **({"embed": ByName} if component == SEM else {"cross": ByName}))
    monkeypatch.setenv(env, "org/broken")
    _, first = call(component, PAPERS)
    monkeypatch.setenv(env, "org/good")
    _, second = call(component, PAPERS)
    assert (first["status"], first["model"]) == (md.FAILED, "org/broken")
    assert (second["status"], second["model"]) == (md.LOADED, "org/good")


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "True", "yes", "YES", " 1 ", "on", "true\n"])
def test_edge_disable_embeddings_truthy_variants(monkeypatch, value):
    install(monkeypatch, embed=raising_ctor(RuntimeError("must not load")))
    monkeypatch.setenv("DISABLE_EMBEDDINGS", value)
    with_warn = []
    monkeypatch.setattr(md, "warn_once", lambda d: with_warn.append(d))
    scores, diag = call(SEM, PAPERS)
    assert scores == [0.0] * 3 and diag["status"] == md.DISABLED and diag["reason"] == "DISABLE_EMBEDDINGS"
    assert with_warn == []


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "2", "disabled"])
def test_edge_disable_embeddings_falsy_variants_still_load(monkeypatch, value):
    install(monkeypatch)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", value)
    _, diag = call(SEM, PAPERS)
    assert diag["status"] == md.LOADED


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_edge_disable_reranker_env(monkeypatch, value):
    install(monkeypatch, cross=raising_ctor(RuntimeError("must not load")))
    monkeypatch.setenv("DISABLE_RERANKER", value)
    scores, diag = call(RER, PAPERS)
    assert scores == [0.0] * 3 and diag["status"] == md.DISABLED


def test_edge_disable_embeddings_does_not_disable_reranker(monkeypatch):
    install(monkeypatch)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    assert call(RER, PAPERS)[1]["status"] == md.LOADED


@pytest.mark.parametrize("name,expected_prefix", [
    ("sentence-transformers/all-MiniLM-L6-v2", "sentence-transformers/all-MiniLM-L6-v2"),
    ("/home/alice/models/my-model", "<local-path>/my-model"),
    ("~/models/my-model", "<local-path>/my-model"),
    ("C:\\Users\\alice\\models\\m", "<local-path>/m"),
    ("./relative/model", "<local-path>/model"),
    ("", "<unset>"),
])
def test_edge_model_name_sanitisation(name, expected_prefix):
    assert md.sanitize_model_name(name) == expected_prefix


# =================================================================== PROPERTY
MODES = ["ok", "load_fail", "infer_fail", "short_output"]


def _install_mode(monkeypatch, component, mode):
    if mode == "ok":
        install(monkeypatch)
    elif mode == "load_fail":
        install(monkeypatch, embed=raising_ctor(OSError("x")), cross=raising_ctor(OSError("x")))
    elif mode == "infer_fail":
        install(monkeypatch, embed=raising_method(RuntimeError("x"), "encode"),
                cross=raising_method(RuntimeError("x"), "predict"))
    else:
        install(monkeypatch, embed=ShortEmbed, cross=ShortCross)


@pytest.mark.parametrize("n", [0, 1, 2, 5, 13, 40])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("component", COMPONENTS)
def test_property_scores_length_equals_papers_length(monkeypatch, component, mode, n):
    _install_mode(monkeypatch, component, mode)
    scores, diag = call(component, make_papers(n))
    assert len(scores) == n
    assert all(isinstance(s, float) and math.isfinite(s) and 0.0 <= s <= 1.0 for s in scores)
    assert diag["status"] in (md.LOADED, md.FAILED, md.NOT_RUN)
    if mode != "ok" and n > (1 if mode == "short_output" and component == SEM else 0):
        assert diag["status"] == md.FAILED


@pytest.mark.parametrize("secret_key", sorted(SECRETS))
@pytest.mark.parametrize("component", COMPONENTS)
def test_property_diagnostics_never_leak_secrets_or_paths(monkeypatch, component, secret_key):
    exc = OSError(f"Failed to load from {SECRETS[secret_key]} (see logs)")
    install(monkeypatch, embed=raising_ctor(exc), cross=raising_ctor(exc))
    _, diag = call(component, PAPERS)
    blob = json.dumps(diag)
    for marker in LEAK_MARKERS[secret_key]:
        assert marker not in blob, (marker, blob)
    assert diag["error_type"] == "OSError"


@pytest.mark.parametrize("secret_key", sorted(SECRETS))
def test_property_secret_model_name_never_leaks(monkeypatch, secret_key):
    install(monkeypatch, embed=raising_ctor(OSError("nope")))
    # Local model paths keep only their final component (the model's own
    # name); every parent component, home dir and credential is hidden.
    monkeypatch.setenv("EMBEDDING_MODEL", SECRETS[secret_key] + "/final-model")
    _, diag = call(SEM, PAPERS)
    blob = json.dumps(diag)
    for marker in LEAK_MARKERS[secret_key]:
        assert marker not in blob, (marker, blob)


@pytest.mark.parametrize("calls", [1, 2, 5, 25])
@pytest.mark.parametrize("component", COMPONENTS)
def test_property_warning_emitted_once_per_component_model(monkeypatch, caplog, component, calls):
    install(monkeypatch, embed=raising_ctor(OSError("gone")), cross=raising_ctor(OSError("gone")))
    with caplog.at_level(logging.WARNING, logger="sycophancy_search.models"):
        for _ in range(calls):
            call(component, PAPERS)
    hits = [r for r in caplog.records if r.name == "sycophancy_search.models"]
    assert len(hits) == 1
    assert component in hits[0].getMessage()


def test_property_warning_once_per_distinct_model_and_component(monkeypatch, caplog):
    install(monkeypatch, embed=raising_ctor(OSError("gone")), cross=raising_ctor(OSError("gone")))
    with caplog.at_level(logging.WARNING, logger="sycophancy_search.models"):
        for model in ("org/a", "org/b", "org/a", "org/b"):
            monkeypatch.setenv("EMBEDDING_MODEL", model); monkeypatch.setenv("RERANKER_MODEL", model)
            call(SEM, PAPERS); call(RER, PAPERS)
    keys = sorted(r.getMessage().split(" unavailable")[0] for r in caplog.records
                  if r.name == "sycophancy_search.models")
    assert keys == sorted([f"{SEM} model org/a", f"{SEM} model org/b",
                           f"{RER} model org/a", f"{RER} model org/b"])


def test_property_successful_and_disabled_calls_never_warn(monkeypatch, caplog):
    install(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="sycophancy_search.models"):
        call(SEM, PAPERS); call(RER, PAPERS)
        monkeypatch.setenv("DISABLE_EMBEDDINGS", "1"); monkeypatch.setenv("DISABLE_RERANKER", "1")
        call(SEM, PAPERS); call(RER, PAPERS)
    assert not [r for r in caplog.records if r.name == "sycophancy_search.models"]


def test_property_warning_text_is_sanitised(monkeypatch, caplog):
    exc = OSError(f"cannot read {SECRETS['posix_home']} token={SECRETS['hf_token']}")
    install(monkeypatch, embed=raising_ctor(exc))
    with caplog.at_level(logging.WARNING, logger="sycophancy_search.models"):
        call(SEM, PAPERS)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "/home/alice" not in text and "AbCdEfGh" not in text and "SECRETDIR" not in text


@pytest.mark.parametrize("raw,max_len", [("x" * 5000, 160), ("a\n\n\tb", 160), ("y" * 50, 20)])
def test_property_sanitised_message_is_bounded_single_line(raw, max_len):
    out = md.sanitize_text(raw, max_len)
    assert len(out) <= max_len and "\n" not in out and "\t" not in out


# ================================================================ DETERMINISM
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("component", COMPONENTS)
def test_determinism_repeat_calls_identical(monkeypatch, component, mode):
    _install_mode(monkeypatch, component, mode)
    papers = make_papers(6)
    a = call(component, papers)
    b = call(component, papers)
    assert a == b


# ================================================================ INTEGRATION
def _run_search(monkeypatch, **kwargs):
    rows = make_papers(5)
    monkeypatch.setattr(engine, "search_all",
                        lambda *a, **k: ([dict(r) for r in rows], [], []))
    params = dict(query="Sycophancy in AI", iterations=1, providers=["OpenAlex"], use_citations=False,
                  use_llm_verifier=False, verify_records=False, exact_query_only=True,
                  use_research_dimensions=False, top_k=10)
    params.update(kwargs)
    return engine.run_search(**params)


INTEGRATION = [
    # (embed, cross, kwargs, env, expected semantic, expected reranker, degraded)
    ("ok", "ok", {}, {}, md.LOADED, md.LOADED, False),
    ("fail", "ok", {}, {}, md.FAILED, md.LOADED, True),
    ("ok", "fail", {}, {}, md.LOADED, md.FAILED, True),
    ("fail", "fail", {}, {}, md.FAILED, md.FAILED, True),
    ("fail", "fail", {"use_embeddings": False, "use_reranker": False}, {}, md.DISABLED, md.DISABLED, False),
    ("fail", "ok", {}, {"DISABLE_EMBEDDINGS": "1"}, md.DISABLED, md.LOADED, False),
    ("ok", "fail", {}, {"DISABLE_RERANKER": "true"}, md.LOADED, md.DISABLED, False),
    ("infer", "infer", {}, {}, md.FAILED, md.FAILED, True),
]


@pytest.mark.parametrize("embed,cross,kwargs,env,exp_sem,exp_rer,degraded", INTEGRATION)
def test_integration_search_result_carries_model_diagnostics(monkeypatch, embed, cross, kwargs, env,
                                                             exp_sem, exp_rer, degraded):
    choose = {"ok": (GoodEmbed, GoodCross), "fail": (raising_ctor(OSError(SECRETS["home_cache"])),) * 2,
              "infer": (raising_method(MemoryError("oom"), "encode"), raising_method(MemoryError("oom"), "predict"))}
    install(monkeypatch, embed=choose[embed][0], cross=choose[cross][1])
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    result = _run_search(monkeypatch, **kwargs)
    diag = result["model_diagnostics"]
    assert diag["semantic"]["status"] == exp_sem and diag["reranker"]["status"] == exp_rer
    assert diag["degraded"] is degraded
    cap = result["capability_status"]
    assert cap["semantic_ranking_status"] == exp_sem and cap["reranker_status"] == exp_rer
    assert cap["semantic_ranking_available"] is (exp_sem == md.LOADED)
    assert cap["model_ranking_degraded"] is degraded
    assert len(result["papers"]) == 5  # the search still returns results
    if exp_sem == md.FAILED:
        assert any("Semantic ranking unavailable" in w for w in diag["warnings"])
        assert diag["semantic"]["failures"] and diag["semantic"]["failed_calls"] >= 1
    assert "SECRETDIR" not in json.dumps(diag)
    # Model failures are not provider errors (benchmark counts errors as provider errors).
    assert result["errors"] == []


def test_integration_failure_in_one_call_marks_run_failed_even_if_later_call_loads(monkeypatch):
    attempts = []

    class FailsFirst(GoodEmbed):
        def __init__(self, name, **kwargs):
            attempts.append(name)
            if len(attempts) == 1:
                raise OSError("transient")
            super().__init__(name)
    install(monkeypatch, embed=FailsFirst)
    result = _run_search(monkeypatch)
    sem = result["model_diagnostics"]["semantic"]
    assert len(attempts) == 2  # iteration call failed, final corpus-wide call retried
    assert sem["status"] == md.FAILED and sem["failed_calls"] == 1 and sem["calls"] == 2


def test_integration_save_run_serialises_diagnostics(monkeypatch, tmp_path):
    install(monkeypatch, embed=raising_ctor(ImportError("nope")))
    result = _run_search(monkeypatch, output_dir=str(tmp_path))
    saved = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert saved["model_diagnostics"]["semantic"]["status"] == md.FAILED


# --------------------------------------------------- benchmark integration
def _status(emb_ok=("minilm", "bge_base", "e5_base"), rer_ok=("ms_marco", "bge_reranker")):
    return {
        "embeddings": {k: ({"model": s["model"], "status": "loaded"} if k in emb_ok else
                           {"model": s["model"], "status": "failed", "error": "OSError: x"})
                       for k, s in ablation.EMBEDDING_SPECS.items()},
        "rerankers": {k: ({"model": m, "status": "loaded"} if k in rer_ok else
                          {"model": m, "status": "failed", "error": "OSError: x"})
                      for k, m in ablation.RERANKER_SPECS.items()},
    }


@pytest.mark.parametrize("emb_ok,rer_ok,expected_invalid", [
    (("minilm", "bge_base", "e5_base"), ("ms_marco", "bge_reranker"), set()),
    (("bge_base", "e5_base"), ("ms_marco", "bge_reranker"),
     {"minilm_dense", "minilm_plus_ms_marco", "minilm_plus_bge_reranker"}),
    (("minilm", "bge_base", "e5_base"), ("bge_reranker",),
     {"minilm_plus_ms_marco", "bge_base_plus_ms_marco", "e5_base_plus_ms_marco"}),
    ((), (), set(ablation.requested_system_names()) - {"bm25_strict"}),
    (("e5_base",), (), set(ablation.requested_system_names()) - {"bm25_strict", "e5_base_dense"}),
])
def test_integration_benchmark_invalid_systems_from_model_status(emb_ok, rer_ok, expected_invalid):
    invalid = ablation.invalid_systems_from_model_status(_status(emb_ok, rer_ok))
    assert set(invalid) == expected_invalid
    assert "bm25_strict" not in invalid


def test_integration_benchmark_missing_status_entry_is_invalid():
    invalid = ablation.invalid_systems_from_model_status({"embeddings": {}, "rerankers": {}})
    assert set(invalid) == set(ablation.requested_system_names()) - {"bm25_strict"}


def test_integration_benchmark_load_models_without_package_marks_all_failed(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)
    embeddings, rerankers, status = ablation.load_models()
    assert embeddings == {} and rerankers == {}
    for group in ("embeddings", "rerankers"):
        assert status[group] and all(v["status"] == "failed" and v["stage"] == "import" for v in status[group].values())


def test_integration_benchmark_load_error_is_sanitised(monkeypatch):
    exc = OSError(f"cannot open {SECRETS['home_cache']} with {SECRETS['hf_token']}")
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    install(monkeypatch, embed=raising_ctor(exc), cross=raising_ctor(exc))
    _, _, status = ablation.load_models()
    blob = json.dumps(status)
    assert "SECRETDIR" not in blob and "AbCdEfGh" not in blob
    assert all(v["error"].startswith("OSError") for g in status.values() for v in g.values())


@pytest.mark.parametrize("cls,ok", [(GoodCross, True), (ShortCross, False), (NanCross, False),
                                    (InfCross, False), (raising_method(RuntimeError("x"), "predict"), False)])
def test_integration_benchmark_checked_rerank_scores(cls, ok):
    papers = make_papers(5)
    scores, failure = ablation.checked_rerank_scores(cls("m"), "q", papers, [0, 2, 4])
    if ok:
        assert failure is None and len(scores) == 5
    else:
        assert scores is None and failure


@pytest.mark.parametrize("cls,ok", [(GoodEmbed, True), (ShortEmbed, False), (NanEmbed, False),
                                    (SecondBatchFailsEmbed, False)])
def test_integration_benchmark_checked_embed_scores(cls, ok):
    scores, failure = ablation.checked_embed_scores(cls("m"), ablation.EMBEDDING_SPECS["minilm"], "q", make_papers(4))
    assert (failure is None) is ok and ((scores is not None) is ok)


def _run_benchmark(monkeypatch, tmp_path, embeddings, rerankers, status, limit=2):
    rows = make_papers(8)
    monkeypatch.setattr(ablation, "configured_public_egress_proxy", lambda: "")
    monkeypatch.setattr(ablation, "load_models", lambda: (embeddings, rerankers, status))
    monkeypatch.setattr(ablation, "run_search", lambda **k: {
        "papers": [dict(r) for r in rows], "errors": [],
        "retrieval_counts": {"provider_records_before_merge": len(rows)},
        "provider_summary": [], "capability_status": {}})
    monkeypatch.setattr(sys, "argv", ["x", "--limit", str(limit), "--out", str(tmp_path),
                                      "--per-provider", "10", "--pool-per-system", "5", "--top-k", "5"])
    ablation.main()
    run_dir = next(tmp_path.iterdir())
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    with (run_dir / "rankings.csv").open(encoding="utf-8-sig") as handle:
        ranking_systems = {r["system"] for r in csv.DictReader(handle)}
    return report, ranking_systems


def test_integration_benchmark_all_models_loaded_all_systems_valid(monkeypatch, tmp_path):
    embeddings = {k: GoodEmbed(k) for k in ablation.EMBEDDING_SPECS}
    rerankers = {k: GoodCross(k) for k in ablation.RERANKER_SPECS}
    report, systems = _run_benchmark(monkeypatch, tmp_path, embeddings, rerankers, _status())
    assert report["invalid_systems"] == {} and report["model_comparison_status"] == "COMPLETE"
    assert systems == set(ablation.requested_system_names())
    assert all(v["valid"] for v in report["systems"].values())


def test_integration_benchmark_failed_load_makes_system_invalid(monkeypatch, tmp_path):
    embeddings = {k: GoodEmbed(k) for k in ("bge_base", "e5_base")}
    rerankers = {"bge_reranker": GoodCross("r")}
    report, systems = _run_benchmark(monkeypatch, tmp_path, embeddings, rerankers,
                                     _status(("bge_base", "e5_base"), ("bge_reranker",)))
    assert report["model_comparison_status"] == "PARTIAL_MODEL_FAILURE"
    assert report["systems"]["minilm_dense"]["valid"] is False
    assert report["systems"]["minilm_dense"]["mean_top10_jaccard_vs_bm25"] is None
    assert report["systems"]["bge_base_plus_ms_marco"]["status"] == "INVALID_MODEL_UNAVAILABLE"
    assert "minilm_dense" not in systems and "e5_base_plus_ms_marco" not in systems
    assert {"bm25_strict", "bge_base_dense", "e5_base_plus_bge_reranker"} <= systems
    assert "minilm_dense" not in report["retrieval_design"]["ranking_variants"]
    assert "minilm_dense" in report["retrieval_design"]["requested_ranking_variants"]


def test_integration_benchmark_inference_failure_on_later_topic_invalidates_whole_system(monkeypatch, tmp_path):
    calls = {"n": 0}

    class FailsOnSecondTopic(GoodCross):
        def predict(self, pairs, **kwargs):
            calls["n"] += 1
            if calls["n"] > 3:  # one call per embedding on topic 1, then fails on topic 2
                raise MemoryError("oom")
            return super().predict(pairs)
    embeddings = {k: GoodEmbed(k) for k in ablation.EMBEDDING_SPECS}
    rerankers = {"ms_marco": FailsOnSecondTopic("m"), "bge_reranker": GoodCross("b")}
    report, systems = _run_benchmark(monkeypatch, tmp_path, embeddings, rerankers, _status())
    bad = {f"{e}_plus_ms_marco" for e in ablation.EMBEDDING_SPECS}
    assert set(report["invalid_systems"]) == bad
    assert not (bad & systems), "rows from topic 1 must be dropped too (paired comparison)"
    assert any("MemoryError" in r for r in report["invalid_systems"]["minilm_plus_ms_marco"])


def test_integration_benchmark_all_models_failed_keeps_bm25_only(monkeypatch, tmp_path):
    report, systems = _run_benchmark(monkeypatch, tmp_path, {}, {}, _status((), ()))
    assert systems == {"bm25_strict"}
    assert report["retrieval_design"]["ranking_variants"] == ["bm25_strict"]
    assert report["status"] == "AWAITING_BLIND_HUMAN_ADJUDICATION"  # BM25 run itself is valid


def test_integration_scorer_excludes_invalid_systems(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps({
        "status": "AWAITING_BLIND_HUMAN_ADJUDICATION",
        "invalid_systems": {"minilm_dense": ["embedding model minilm failed: OSError: x"]}}))
    fields = ["topic_id", "blind_paper_id", "reviewer_a_label_0_1_2", "reviewer_a_counterevidence_yes_no",
              "reviewer_b_label_0_1_2", "reviewer_b_counterevidence_yes_no",
              "adjudicated_label_0_1_2", "adjudicated_counterevidence_yes_no"]
    rankings, sheet = [], []
    for i in range(5):
        pid = f"p{i}"
        rankings.append({"topic_id": "T001", "system": "bm25_strict", "rank": i + 1, "blind_paper_id": pid})
        rankings.append({"topic_id": "T001", "system": "minilm_dense", "rank": 5 - i, "blind_paper_id": pid})
        sheet.append({"topic_id": "T001", "blind_paper_id": pid, "reviewer_a_label_0_1_2": "2",
                      "reviewer_b_label_0_1_2": "2", "reviewer_a_counterevidence_yes_no": "no",
                      "reviewer_b_counterevidence_yes_no": "no"})
    for name, flds, rows in (("rankings.csv", ["topic_id", "system", "rank", "blind_paper_id"], rankings),
                             ("blind_adjudication_pool.csv", fields, sheet)):
        with (tmp_path / name).open("w", newline="", encoding="utf-8-sig") as handle:
            w = csv.DictWriter(handle, fieldnames=flds); w.writeheader(); w.writerows(rows)
    proc = subprocess.run([sys.executable, str(SCORER), str(tmp_path), "--k", "5"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "adjudication_summary.json").read_text())
    assert {row["system"] for row in summary["systems"]} == {"bm25_strict"}
    assert summary["excluded_invalid_systems"] == ["minilm_dense"]


# ================================================================= REGRESSION
def test_regression_successful_semantic_scores_match_previous_formula(monkeypatch):
    install(monkeypatch)
    papers = make_papers(6)
    model = GoodEmbed("m")
    qv = model.encode(["sycophancy in AI"])[0]
    dv = model.encode([engine._candidate_search_text(p) for p in papers])
    expected = [max(0.0, float(np.dot(qv, v))) for v in dv]
    assert engine._semantic_scores("sycophancy in AI", papers) == expected


def test_regression_successful_cross_encoder_scores_match_previous_formula(monkeypatch):
    install(monkeypatch)
    papers = make_papers(40)
    raw = GoodCross("m").predict([("q", engine._candidate_search_text(p)[:4000]) for p in papers[:30]])
    expected = [1 / (1 + math.exp(-max(-20, min(20, float(v))))) for v in raw] + [0.0] * 10
    assert engine._cross_encoder_scores("q", papers) == expected  # default shortlist: first 30


def test_regression_legacy_wrappers_return_plain_lists(monkeypatch):
    install(monkeypatch, embed=raising_ctor(OSError("x")), cross=raising_ctor(OSError("x")))
    assert engine._semantic_scores("q", PAPERS) == [0.0, 0.0, 0.0]
    assert engine._cross_encoder_scores("q", PAPERS) == [0.0, 0.0, 0.0]


@pytest.mark.parametrize("component", COMPONENTS)
def test_regression_failed_load_is_not_cached_and_is_retried(monkeypatch, component):
    attempts = []
    base = GoodEmbed if component == SEM else GoodCross

    class Flaky(base):
        def __init__(self, name, **kwargs):
            attempts.append(name)
            if len(attempts) == 1:
                raise OSError("transient")
            super().__init__(name)
    install(monkeypatch, **({"embed": Flaky} if component == SEM else {"cross": Flaky}))
    first = call(component, PAPERS)[1]
    second = call(component, PAPERS)[1]
    assert (first["status"], second["status"]) == (md.FAILED, md.LOADED)
    assert len(attempts) == 2


@pytest.mark.parametrize("component", COMPONENTS)
def test_regression_successful_load_is_cached(monkeypatch, component):
    install(monkeypatch)
    for _ in range(4):
        call(component, PAPERS)
    built = GoodEmbed.built if component == SEM else GoodCross.built
    assert len(built) == 1


def test_regression_run_search_capability_status_keeps_existing_keys(monkeypatch):
    install(monkeypatch)
    cap = _run_search(monkeypatch)["capability_status"]
    for key in ("embeddings_requested", "reranker_requested", "semantic_model_loaded", "cross_encoder_loaded"):
        assert key in cap
    assert cap["semantic_model_loaded"] is True


# ============================================================ GAP REGRESSIONS
class _UnprintableError(Exception):
    def __str__(self):
        raise RuntimeError("__str__ is broken")


@pytest.mark.parametrize("stage", ["load", "inference"])
@pytest.mark.parametrize("component", COMPONENTS)
def test_gap_unprintable_exception_does_not_crash_search(monkeypatch, component, stage):
    exc = _UnprintableError()
    if stage == "load":
        install(monkeypatch, embed=raising_ctor(exc), cross=raising_ctor(exc))
    else:
        install(monkeypatch, embed=raising_method(exc, "encode"), cross=raising_method(exc, "predict"))
    scores, diag = call(component, PAPERS)
    assert scores == [0.0] * 3
    assert diag["error_type"] == "_UnprintableError" and diag["message"].startswith("<unprintable")


def test_gap_benchmark_model_error_survives_unprintable_exception():
    assert ablation.model_error(_UnprintableError()).startswith("_UnprintableError: <unprintable")


def test_gap_nan_logit_is_not_promoted_to_top_rerank_score(monkeypatch):
    # Old code: max(-20, min(20, nan)) == 20 -> sigmoid ~ 1.0, i.e. NaN became the best score.
    install(monkeypatch, cross=NanCross)
    scores, diag = call(RER, PAPERS)
    assert max(scores) == 0.0 and diag["error_type"] == "NonFiniteScores"


def test_gap_short_reranker_output_is_not_partially_applied(monkeypatch):
    # Old code: zip(indices, vals) silently scored only the first len(vals) shortlist items.
    install(monkeypatch, cross=ShortCross)
    scores, diag = call(RER, make_papers(10))
    assert scores == [0.0] * 10 and diag["status"] == md.FAILED


def test_gap_benchmark_rerank_scores_rejects_short_output():
    with pytest.raises(ValueError):
        ablation.rerank_scores(ShortCross("m"), "q", make_papers(5), [0, 1, 2])
