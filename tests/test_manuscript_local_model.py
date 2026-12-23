"""The Manuscript chat uses only a local model, and runs workspace tools on request."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sycophancy_search import local_chat_client as lc
from sycophancy_search import manuscript_assistant as ma
from sycophancy_search import manuscript_tools as mt

PAPERS = [{"id": "a", "title": "Warfarin and stroke prevention", "doi": "10.1/a", "abstract": "Warfarin reduced stroke."},
          {"id": "b", "title": "Warfarin and stroke prevention", "doi": "10.1/a", "abstract": "Warfarin reduced stroke."}]


@pytest.fixture()
def ollama():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, value):
            body = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send({"models": [{"name": lc.DEFAULT_MODEL}]})

        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._send({"message": {"content": '{"ok": true}'}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_talks_to_local_ollama(ollama, monkeypatch):
    url, seen = ollama
    monkeypatch.setenv("SYCO_LOCAL_LLM_URL", url)
    client = ma.default_client()
    assert client.complete_json("system", {"q": 1}) == {"ok": True}
    assert seen[0]["model"] == lc.DEFAULT_MODEL and seen[0]["options"]["num_ctx"] == 8192


def test_remote_address_is_refused_and_paid_models_are_not_used(monkeypatch):
    monkeypatch.setenv("SYCO_LOCAL_LLM_URL", "https://api.example.com")
    monkeypatch.setenv("RESEARCH_LLM_ENDPOINT", "https://api.example.com/v1")
    monkeypatch.setenv("RESEARCH_LLM_API_KEY", "test")
    monkeypatch.setenv("RESEARCH_LLM_MODEL", "paid")
    assert ma.default_client() is None


def test_tools_run_only_when_asked(tmp_path, monkeypatch):
    from sycophancy_search import causal_engine_service as svc

    calls = []
    monkeypatch.setattr(svc, "answer_causal_question",
                        lambda q, **kw: calls.append(kw) or {"summary": {"verdict": "SUPPORTED"}})

    def run(question, client="local"):
        return mt.run(question, PAPERS, PAPERS[:1], client=client, store_root=tmp_path, project_id="project_x")

    assert run("Summarise this paper") == {}
    assert run("Does warfarin reduce stroke?")["neurosync"]["summary"]["verdict"] == "SUPPORTED"
    assert len(calls[0]["papers"]) == 1 and calls[0]["client"] == "local"
    assert "local model" in run("Does warfarin reduce stroke?", client=None)["neurosync"]["error"]
    assert run("Find duplicates across the whole project")["systematic_review"] == {
        "records": 2, "retained": 1, "duplicates": 1}
    assert "datasets" in run("Which datasets do we have?")
