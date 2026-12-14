import os, sys, unittest, json, sqlite3, stat, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.providers import search_openalex, search_crossref, search_semantic_scholar

class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload; self.status_code = status_code; self.headers = headers or {}; self.closed = False
    def raise_for_status(self): pass
    def iter_content(self, chunk_size): yield json.dumps(self.payload).encode("utf-8")
    @property
    def text(self): return json.dumps(self.payload)
    def json(self): return self.payload
    def close(self): self.closed = True

class ProviderTests(unittest.TestCase):
    def test_provider_diagnostics_redact_api_keys_and_email_values(self):
        from sycophancy_search.providers import _redact_url, _redact_text
        self.assertNotIn("secret-token", _redact_url("https://api.example/work?api_key=secret-token&mailto=private@example.org"))
        self.assertNotIn("private@example.org", _redact_url("https://api.example/work?api_key=secret-token&mailto=private@example.org"))
        self.assertNotIn("secret-token", _redact_text("GET https://api.example/work?api_key=secret-token"))

    def _provider_session(self, response):
        factory=patch("sycophancy_search.providers.requests.Session")
        session_factory=factory.start(); self.addCleanup(factory.stop)
        session=session_factory.return_value
        session.get.return_value=response
        env=patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY":"http://proxy.example:8080"})
        env.start(); self.addCleanup(env.stop)
        dns=patch("sycophancy_search.providers.validate_public_host")
        dns.start(); self.addCleanup(dns.stop)
        for target in ("sycophancy_search.providers._cache_get", "sycophancy_search.providers._cache_put"):
            cache=patch(target,return_value=None); cache.start(); self.addCleanup(cache.stop)
        return session

    def test_openalex_abstract_reconstruction(self):
        response=FakeResponse({"results":[{"title":"LLM Sycophancy", "doi":"https://doi.org/10.1/test", "publication_year":2025,
            "authorships":[], "abstract_inverted_index":{"Language":[0],"models":[1],"agree":[2]}, "keywords":[], "primary_location":{}, "ids":{}, "cited_by_count":2, "referenced_works":[], "is_retracted":True, "updated_date":"2026-11-20"}]})
        session=self._provider_session(response)
        rows=search_openalex("Sycophancy in AI")
        self.assertEqual(rows[0]["abstract"], "Language models agree")
        self.assertEqual(rows[0]["doi"], "10.1/test")
        self.assertTrue(rows[0]["is_retracted"])
        self.assertEqual(rows[0]["updated_date"], "2026-11-20")
        self.assertFalse(session.trust_env)
        self.assertEqual(session.get.call_args.kwargs["proxies"], {"https":"http://proxy.example:8080"})
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_crossref_normalization(self):
        self._provider_session(FakeResponse({"message":{"items":[{"title":["Sycophancy in LLMs"],"DOI":"10.2/x","abstract":"<jats:p>LLM sycophancy</jats:p>","published":{"date-parts":[[2026]]},"author":[],"URL":"https://doi.org/10.2/x", "update-to":[{"type":"retraction"}]}]}}))
        rows=search_crossref("Sycophancy in AI")
        self.assertEqual(rows[0]["year"], 2026)
        self.assertIn("LLM sycophancy", rows[0]["abstract"])
        self.assertEqual(rows[0]["crossref_update_to"][0]["type"], "retraction")

    def test_semantic_scholar_mapping(self):
        self._provider_session(FakeResponse({"data":[{"title":"Sycophancy","abstract":"LLM agreement","year":2025,"authors":[{"name":"A"}],"externalIds":{"DOI":"10.3/x"},"url":"https://example.org","citationCount":3,"fieldsOfStudy":["Computer Science"],"paperId":"abc"}]}))
        rows=search_semantic_scholar("Sycophancy in AI")
        self.assertEqual(rows[0]["semantic_scholar_id"], "abc")
        self.assertEqual(rows[0]["doi"], "10.3/x")

    @patch("sycophancy_search.providers.time.sleep", return_value=None)
    @patch("sycophancy_search.providers.PROVIDERS")
    def test_search_all_reports_zero_results_and_errors(self, providers, sleep):
        providers.__iter__.return_value = iter(["OpenAlex", "Crossref"])
        providers.__contains__.side_effect = lambda k: k in ("OpenAlex", "Crossref")
        providers.__getitem__.side_effect = {"OpenAlex": lambda q,n: [], "Crossref": lambda q,n: (_ for _ in ()).throw(RuntimeError("offline"))}.__getitem__
        from sycophancy_search.providers import search_all
        rows, errors, diagnostics = search_all("Sycophancy in AI", 10, return_diagnostics=True)
        self.assertEqual(rows, [])
        self.assertEqual(len(errors), 1)
        self.assertEqual(diagnostics[0]["status"], "zero_results")
        self.assertEqual(diagnostics[1]["status"], "error")
        self.assertIn("offline", diagnostics[1]["error"])

    def test_provider_redirect_is_blocked_and_proxy_is_mandatory(self):
        from sycophancy_search.providers import _request
        session=self._provider_session(FakeResponse({},302,{"Location":"https://attacker.example/steal"}))
        with self.assertRaisesRegex(RuntimeError,"redirects are blocked"):
            _request("https://api.openalex.org/works",params={"api_key":"secret-provider-key"},cache=False)
        session.get.assert_called_once()
        with patch.dict("os.environ",{},clear=True), patch("sycophancy_search.providers.requests.Session") as factory:
            with self.assertRaisesRegex(RuntimeError,"SYCO_PUBLIC_EGRESS_PROXY"):
                _request("https://api.openalex.org/works",cache=False)
            factory.assert_not_called()

    def test_provider_http_errors_do_not_expose_query_secrets(self):
        from sycophancy_search.providers import _request, _REQUEST_EVENTS
        import requests
        class ErrorResponse(FakeResponse):
            def raise_for_status(self):
                raise requests.HTTPError("request failed at https://api.openalex.org/works?api_key=supersecret")
        self._provider_session(ErrorResponse({})); _REQUEST_EVENTS.clear()
        with self.assertRaises(RuntimeError) as raised:
            _request("https://api.openalex.org/works",params={"api_key":"supersecret"},cache=False)
        self.assertNotIn("supersecret",str(raised.exception))
        self.assertNotIn("supersecret",repr(_REQUEST_EVENTS))

    def test_provider_response_body_is_bounded_and_closed(self):
        from sycophancy_search.providers import _request, ProviderRequestError
        class OversizedResponse(FakeResponse):
            def iter_content(self, chunk_size):
                yield b"x" * (8_000_001)
        response=OversizedResponse({}, headers={})
        self._provider_session(response)
        with self.assertRaisesRegex(ProviderRequestError, "8 MB"):
            _request("https://api.openalex.org/works", cache=False)
        self.assertTrue(response.closed)

    def test_provider_requests_are_streamed(self):
        from sycophancy_search.providers import _request
        session=self._provider_session(FakeResponse({"results":[]}))
        _request("https://api.openalex.org/works", cache=False)
        self.assertTrue(session.get.call_args.kwargs["stream"])



    def test_provider_request_sends_the_exact_prepared_url_that_was_validated(self):
        from sycophancy_search.providers import _request

        response = FakeResponse({"results": []})
        with patch("sycophancy_search.providers.requests.Session") as factory, \
             patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": "http://proxy.example:8080"}), \
             patch("sycophancy_search.providers.validate_public_host") as validate, \
             patch("sycophancy_search.providers._cache_get", return_value=None), \
             patch("sycophancy_search.providers._cache_put"):
            session = factory.return_value
            session.get.return_value = response

            _request("https://api.openalex.org/works", params={"rows": 3}, cache=False)

            validate.assert_called_once_with("api.openalex.org", 443)
            args, kwargs = session.get.call_args
            self.assertEqual(args[0], "https://api.openalex.org/works?rows=3")
            self.assertNotIn("params", kwargs)
            self.assertFalse(session.trust_env)


    def test_provider_request_rejects_root_dot_alias_before_dns_or_session(self):
        from sycophancy_search.providers import _request

        with patch("sycophancy_search.providers.requests.Session") as factory, \
             patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": "http://proxy.example:8080"}), \
             patch("sycophancy_search.providers.validate_public_host") as validate:
            with self.assertRaisesRegex(ValueError, "allowlist"):
                _request("https://api.openalex.org./works", cache=False)

            factory.assert_not_called()
            validate.assert_not_called()



    def test_provider_request_rejects_ambiguous_raw_authorities_before_dns_or_session(self):
        from sycophancy_search.providers import _request

        invalid_urls = (
            "https://@api.openalex.org/works",
            "https://api.openalex.org%2e.attacker.org/works",
            "https://api.openalex.org\\attacker.org/works",
        )
        with patch("sycophancy_search.providers.requests.Session") as factory, \
             patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": "http://proxy.example:8080"}), \
             patch("sycophancy_search.providers.validate_public_host") as validate:
            for url in invalid_urls:
                with self.subTest(url=url):
                    with self.assertRaises(RuntimeError):
                        _request(url, cache=False)

            factory.assert_not_called()
            validate.assert_not_called()



    # --- PR #13: fixed API-key header boundary and exact-origin binding -------

    def test_provider_request_rejects_unapproved_headers_before_cache_or_network(self):
        from sycophancy_search.providers import _request, _REQUEST_EVENTS

        rejected_headers = (
            {"Host": "attacker.example.org"},
            {"Authorization": "Bearer secret"},
            {"Cookie": "session=secret"},
            {"Proxy-Authorization": "Basic secret"},
            {"X-API-Key": "first", "x-api-key": "second"},
            {"x-api-key": "line1\r\nHost:attacker.example.org"},
            {"x-api-key": ""},
            {"x-api-key": "contains whitespace"},
            {"x-api-key": 123},
            {" x-api-key": "padded-name"},
            ["x-api-key", "not-a-mapping"],
        )
        _REQUEST_EVENTS.clear()
        with patch("sycophancy_search.providers._cache_get") as cache_get, \
             patch("sycophancy_search.providers.requests.Session") as session_factory, \
             patch("sycophancy_search.providers.configured_public_egress_proxy") as proxy, \
             patch("sycophancy_search.providers.validate_public_host") as validate:
            for headers in rejected_headers:
                with self.subTest(headers=headers):
                    with self.assertRaisesRegex(ValueError, "unsupported or unsafe header") as ctx:
                        _request(
                            "https://api.semanticscholar.org/graph/v1/paper/search",
                            headers=headers,
                            cache=True,
                        )
                    # The refusal never echoes the rejected credential.
                    self.assertNotIn("secret", str(ctx.exception))

            cache_get.assert_not_called()
            session_factory.assert_not_called()
            proxy.assert_not_called()
            validate.assert_not_called()
        self.assertNotIn("secret", json.dumps(_REQUEST_EVENTS))

    def test_provider_request_forwards_only_valid_semantic_scholar_api_key(self):
        from sycophancy_search.providers import _request, UA

        session = self._provider_session(FakeResponse({"data": []}))
        _request(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            headers={"X-API-Key": "safe-provider-key"},
            cache=False,
        )

        sent_headers = session.get.call_args.kwargs["headers"]
        self.assertEqual(
            sent_headers,
            {"User-Agent": UA, "x-api-key": "safe-provider-key"},
        )

    def test_semantic_scholar_api_key_cannot_be_sent_to_other_provider_origins(self):
        from sycophancy_search.providers import _request, _REQUEST_EVENTS

        for url in ("https://api.openalex.org/works", "https://api.crossref.org/works",
                    "https://export.arxiv.org/api/query",
                    "https://www.ebi.ac.uk/europepmc/webservices/rest/search"):
            _REQUEST_EVENTS.clear()
            with self.subTest(url=url), \
                 patch("sycophancy_search.providers._cache_get") as cache_get, \
                 patch("sycophancy_search.providers.requests.Session") as session_factory, \
                 patch("sycophancy_search.providers.configured_public_egress_proxy") as proxy, \
                 patch("sycophancy_search.providers.validate_public_host") as validate:
                with self.assertRaisesRegex(ValueError, "only be sent to its fixed provider origin"):
                    _request(url, headers={"x-api-key": "semantic-scholar-secret"}, cache=True)

                cache_get.assert_not_called()
                session_factory.assert_not_called()
                proxy.assert_not_called()
                validate.assert_not_called()
                self.assertEqual(len(_REQUEST_EVENTS), 1)
                self.assertNotIn("semantic-scholar-secret", json.dumps(_REQUEST_EVENTS))

    def test_semantic_scholar_api_key_binding_uses_canonical_host(self):
        # A Unicode/upper-case spelling of the S2 host canonicalizes to the same
        # ASCII origin and is accepted; the key still goes only to that origin.
        from sycophancy_search.providers import _request

        session = self._provider_session(FakeResponse({"data": []}))
        _request("https://API.SemanticScholar.org/graph/v1/paper/search",
                 headers={"x-api-key": "safe-provider-key"}, cache=False)
        self.assertTrue(session.get.call_args.args[0].startswith("https://api.semanticscholar.org/"))

    def test_search_semantic_scholar_env_key_still_sent_and_bad_key_is_a_sanitized_provider_error(self):
        from sycophancy_search.providers import search_all
        session = self._provider_session(FakeResponse({"data": []}))
        with patch.dict("os.environ", {"SEMANTIC_SCHOLAR_API_KEY": "good-key"}), \
             patch("sycophancy_search.providers.time.sleep"):
            search_semantic_scholar("q")
            self.assertEqual(session.get.call_args.kwargs["headers"]["x-api-key"], "good-key")
        with patch.dict("os.environ", {"SEMANTIC_SCHOLAR_API_KEY": "bad\nkey-secret"}), \
             patch("sycophancy_search.providers.time.sleep"):
            _, errors = search_all("q", providers=["Semantic Scholar"])
        self.assertEqual(len(errors), 1)
        self.assertNotIn("key-secret", errors[0])

    # --- PR #16: exact prepared-URL validation before cache and network -------

    def test_query_params_cannot_change_the_validated_provider_authority(self):
        from sycophancy_search.providers import _request

        session = self._provider_session(FakeResponse({"results": []}))
        _request("https://api.openalex.org/works",
                 params={"search": "x@attacker.example.org/#", "q": "https://evil.example/"},
                 cache=False)
        sent = session.get.call_args.args[0]
        from urllib.parse import urlsplit
        self.assertEqual(urlsplit(sent).hostname, "api.openalex.org")
        self.assertNotIn("params", session.get.call_args.kwargs)

    def test_root_dot_and_control_character_provider_urls_fail_closed_before_cache(self):
        from sycophancy_search.providers import _request

        bad = (
            "https://api.openalex.org./works",
            "https://api.openalex.org\t/works",
            "https://api.openalex.org:8443/works",
            "http://api.openalex.org/works",
            "https://user:pw@api.openalex.org/works",
        )
        with patch("sycophancy_search.providers._cache_get", return_value={"poisoned": True}) as cache_get, \
             patch("sycophancy_search.providers.requests.Session") as session_factory, \
             patch("sycophancy_search.providers.validate_public_host") as validate:
            for url in bad:
                with self.subTest(url=url):
                    with self.assertRaises((ValueError, RuntimeError)):
                        _request(url, cache=True)
            cache_get.assert_not_called()
            session_factory.assert_not_called()
            validate.assert_not_called()

    def test_provider_cache_hit_cannot_bypass_fixed_origin_allowlist(self):
        from sycophancy_search.providers import _request

        disallowed_urls = (
            "https://attacker.example.org/works",
            "https://api.openalex.org.attacker.example.org/works",
            "https://api.openalex.org.evil/works",
        )
        with patch("sycophancy_search.providers._cache_get", return_value={"poisoned": True}) as cache_get:
            with patch("sycophancy_search.providers.requests.Session") as session_factory:
                with patch("sycophancy_search.providers.configured_public_egress_proxy") as proxy:
                    with patch("sycophancy_search.providers.validate_public_host") as validate:
                        for url in disallowed_urls:
                            with self.subTest(url=url):
                                with self.assertRaisesRegex(ValueError, "allowlist"):
                                    _request(url, cache=True)

                        cache_get.assert_not_called()
                        session_factory.assert_not_called()
                        proxy.assert_not_called()
                        validate.assert_not_called()

    def test_allowlisted_provider_cache_hit_returns_without_network_setup(self):
        from sycophancy_search.providers import _request

        cached = {"results": [{"id": "cached-provider-record"}]}
        with patch("sycophancy_search.providers._cache_get", return_value=cached) as cache_get:
            with patch("sycophancy_search.providers.requests.Session") as session_factory:
                with patch("sycophancy_search.providers.configured_public_egress_proxy") as proxy:
                    with patch("sycophancy_search.providers.validate_public_host") as validate:
                        result = _request(
                            "https://API.OPENALEX.ORG/works",
                            params={"rows": 1},
                            cache=True,
                        )

        self.assertEqual(result, cached)
        cache_get.assert_called_once()
        session_factory.assert_not_called()
        proxy.assert_not_called()
        validate.assert_not_called()


class ProviderCacheSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        os.chmod(self.root, 0o700)
        self.cache_dir = self.root / "cache"
        self.cache_dir.mkdir(mode=0o700)
        self.cache_path = self.cache_dir / "http_cache.sqlite3"
        self.cache_patch = patch("sycophancy_search.providers.CACHE_PATH", self.cache_path)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)

    def test_cache_creation_uses_private_directory_and_file_modes(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        _cache_put("safe-key", {"results": ["trusted-cache-path"]})

        self.assertEqual(stat.S_IMODE(self.cache_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.cache_path.stat().st_mode), 0o600)
        self.assertEqual(_cache_get("safe-key"), {"results": ["trusted-cache-path"]})

    def test_existing_cache_file_permissions_are_restricted(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        self.cache_path.write_bytes(b"")
        os.chmod(self.cache_path, 0o644)
        _cache_put("permission-key", {"ok": True})

        self.assertEqual(stat.S_IMODE(self.cache_path.stat().st_mode), 0o600)
        self.assertEqual(_cache_get("permission-key"), {"ok": True})

    def test_cache_file_symlink_is_rejected_without_opening_target(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        target = self.root / "outside.sqlite3"
        with sqlite3.connect(target) as db:
            db.execute("CREATE TABLE responses (cache_key TEXT PRIMARY KEY, created REAL, body TEXT)")
            db.execute("INSERT INTO responses VALUES(?,?,?)", ("outside-key", 1.0, "{\"outside\":true}"))
        self.cache_path.symlink_to(target)

        with patch("sycophancy_search.providers.sqlite3.connect") as connect:
            self.assertIsNone(_cache_get("outside-key"))
            _cache_put("attacker-key", {"poisoned": True})
            connect.assert_not_called()

        with sqlite3.connect(target) as db:
            rows = db.execute("SELECT cache_key, body FROM responses").fetchall()
        self.assertEqual(rows, [("outside-key", "{\"outside\":true}")])

    def test_hard_linked_cache_file_is_rejected_before_sqlite_open(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        self.cache_path.write_bytes(b"not-a-database")
        os.link(self.cache_path, self.root / "second-name.sqlite3")

        with patch("sycophancy_search.providers.sqlite3.connect") as connect:
            self.assertIsNone(_cache_get("key"))
            _cache_put("key", {"poisoned": True})
            connect.assert_not_called()

    def test_symlinked_cache_parent_is_rejected(self):
        from sycophancy_search.providers import _cache_put

        real_parent = self.root / "real-cache"
        real_parent.mkdir(mode=0o700)
        alias_parent = self.root / "alias-cache"
        alias_parent.symlink_to(real_parent, target_is_directory=True)

        with patch("sycophancy_search.providers.CACHE_PATH", alias_parent / "http_cache.sqlite3"):
            _cache_put("key", {"poisoned": True})

        self.assertFalse((real_parent / "http_cache.sqlite3").exists())

    def test_group_accessible_cache_directory_is_rejected_without_chmod(self):
        from sycophancy_search.providers import _cache_put

        shared_parent = self.root / "shared-cache"
        shared_parent.mkdir(mode=0o755)
        os.chmod(shared_parent, 0o755)

        with patch("sycophancy_search.providers.CACHE_PATH", shared_parent / "http_cache.sqlite3"):
            _cache_put("key", {"poisoned": True})

        self.assertFalse((shared_parent / "http_cache.sqlite3").exists())
        self.assertEqual(stat.S_IMODE(shared_parent.stat().st_mode), 0o755)

    def test_symlinked_sqlite_wal_sidecar_is_rejected_before_connect(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        _cache_put("seed", {"ok": True})
        outside = self.root / "outside-wal"
        outside.write_bytes(b"outside-sentinel")
        Path(str(self.cache_path) + "-wal").symlink_to(outside)

        with patch("sycophancy_search.providers.sqlite3.connect") as connect:
            self.assertIsNone(_cache_get("seed"))
            _cache_put("next", {"poisoned": True})
            connect.assert_not_called()

        self.assertEqual(outside.read_bytes(), b"outside-sentinel")

    def test_world_writable_nonsticky_cache_ancestor_is_rejected(self):
        from sycophancy_search.providers import _cache_put

        shared_parent = self.root / "world-writable-parent"
        shared_parent.mkdir(mode=0o700)
        os.chmod(shared_parent, 0o777)
        private_child = shared_parent / "private-cache"
        private_child.mkdir(mode=0o700)

        with patch("sycophancy_search.providers.CACHE_PATH", private_child / "http_cache.sqlite3"):
            _cache_put("key", {"poisoned": True})

        self.assertFalse((private_child / "http_cache.sqlite3").exists())
        self.assertEqual(stat.S_IMODE(shared_parent.stat().st_mode), 0o777)

    def test_new_cache_parent_is_created_private(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        new_parent = self.root / "new-private-cache"
        new_path = new_parent / "http_cache.sqlite3"
        with patch("sycophancy_search.providers.CACHE_PATH", new_path):
            _cache_put("new-key", {"ok": True})
            self.assertEqual(_cache_get("new-key"), {"ok": True})

        self.assertEqual(stat.S_IMODE(new_parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(new_path.stat().st_mode), 0o600)


    def _insert_cache_row(self, key, created, body):
        with sqlite3.connect(self.cache_path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS responses (cache_key TEXT PRIMARY KEY, created REAL, body TEXT)"
            )
            db.execute(
                "INSERT OR REPLACE INTO responses(cache_key,created,body) VALUES(?,?,?)",
                (key, created, body),
            )

    def test_cache_read_rejects_oversized_row_before_json_decode(self):
        from sycophancy_search.providers import _cache_get

        with patch("sycophancy_search.providers.MAX_PROVIDER_RESPONSE_BYTES", 64):
            self._insert_cache_row(
                "oversized-row",
                __import__("time").time(),
                json.dumps({"payload": "x" * 80}),
            )
            with patch("sycophancy_search.providers.json.loads") as loads:
                self.assertIsNone(_cache_get("oversized-row"))
                loads.assert_not_called()

    def test_cache_read_rejects_non_text_non_object_nonfinite_and_duplicate_json(self):
        from sycophancy_search.providers import _cache_get

        created = __import__("time").time()
        rows = (
            ("array-root", "[]"),
            ("nonfinite-number", '{"value":NaN}'),
            ("duplicate-key", '{"value":1,"value":2}'),
            ("text-as-json", '"not a provider object"'),
        )
        for key, body in rows:
            self._insert_cache_row(key, created, body)
        self._insert_cache_row("blob-body", created, sqlite3.Binary(b'{"ok":true}'))

        for key in ("array-root", "nonfinite-number", "duplicate-key", "text-as-json", "blob-body"):
            with self.subTest(key=key):
                self.assertIsNone(_cache_get(key))

    def test_cache_read_rejects_future_timestamp(self):
        from sycophancy_search.providers import _cache_get

        self._insert_cache_row(
            "future-created",
            __import__("time").time() + 3600,
            '{"ok":true}',
        )
        self.assertIsNone(_cache_get("future-created"))

    def test_cache_text_entries_are_type_checked_and_round_trip(self):
        from sycophancy_search.providers import _cache_get, _cache_put

        _cache_put("text-entry", "<feed/>", expect="text")

        self.assertEqual(_cache_get("text-entry", expect="text"), "<feed/>")
        self.assertIsNone(_cache_get("text-entry", expect="json"))

    def test_cache_write_rejects_oversized_and_wrong_root_payloads(self):
        from sycophancy_search.providers import _cache_put

        with patch("sycophancy_search.providers.MAX_PROVIDER_RESPONSE_BYTES", 64):
            _cache_put("oversized-write", {"payload": "x" * 80})
            _cache_put("wrong-root-write", ["not", "a", "provider", "object"])

        self.assertFalse(self.cache_path.exists())

if __name__ == "__main__":
    unittest.main()
